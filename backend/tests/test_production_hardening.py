import base64
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models  # noqa: F401
from ai_evaluator.mock_evaluator import MockAIEvaluator
from audit_log.log_entry import LogEntry
from audit_log.memory_tracker import MemoryLogTracker
from business_logic.rate_limiter import SlidingWindowRateLimiter
from database import Base
from main import create_app
from models import AuditLog, Post, User, UserSession
from realtime.publisher import InMemoryPublisher
from retry_fallback.event_log import InMemoryEventLogger
from retry_fallback.policy import RetryPolicy
from security import SESSION_COOKIE_NAME, get_client_ip, hash_password

PASSWORD = "Passw0rdOk"
VALID_PNG_B64 = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32).decode()


def build_env(
    app_env: str = "development",
    rate_limiter=None,
    internal_api_key: str = "strong-internal-key-123456",
    uploads_dir: Path | None = None,
):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def enable_fk(dbapi_conn, _):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    sf = sessionmaker(bind=engine, autoflush=False)
    resolved_uploads = Path(uploads_dir) if uploads_dir is not None else Path(tempfile.mkdtemp(prefix="bh_test_uploads_"))
    app = create_app(
        sf,
        evaluator=MockAIEvaluator(),
        retry_policy=RetryPolicy(base_delay=0),
        event_logger=InMemoryEventLogger(),
        publisher=InMemoryPublisher(),
        rate_limiter=rate_limiter,
        internal_api_key=internal_api_key,
        app_env=app_env,
        strict_guards=False,
        uploads_dir=resolved_uploads,
    )
    return TestClient(app, raise_server_exceptions=False), sf


def seed_user(client: TestClient, sf, username: str, role: str = "user"):
    email = f"{username}@mail.com"
    with sf() as db:
        u = User(
            username=username,
            email=email,
            password_hash=hash_password(PASSWORD),
            role=role,
            email_verified=True,
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        uid = u.id
    login = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    client.cookies.clear()
    return {"id": uid, "email": email, "headers": {"Authorization": f"Bearer {token}"}}


def test_production_rejects_weak_secrets(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "change-me-in-production")
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        build_env(app_env="production")

    monkeypatch.setenv("JWT_SECRET", "super-strong-jwt-secret-key-for-production-tests-123456")
    with pytest.raises(RuntimeError, match="INTERNAL_API_KEY"):
        build_env(app_env="production", internal_api_key="change-me-internal-key")


def test_security_headers_and_docs_disabled_in_production(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "super-strong-jwt-secret-key-for-production-tests-123456")
    client, _sf = build_env(app_env="production")
    with client:
        r = client.get("/health")
        assert r.status_code == 200
        assert r.headers.get("x-content-type-options") == "nosniff"
        assert r.headers.get("x-frame-options") == "DENY"
        assert r.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
        assert "max-age=31536000" in (r.headers.get("strict-transport-security") or "")

        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        assert client.get("/openapi.json").status_code == 404


def test_csrf_origin_guard_protects_cookie_mutations():
    client, sf = build_env()
    with client:
        user = seed_user(client, sf, "csrfuser")
        login = client.post("/api/auth/login", json={"email": user["email"], "password": PASSWORD})
        assert login.status_code == 200
        assert SESSION_COOKIE_NAME in client.cookies

        # Evil cross-origin cookie mutation blocked (403)
        evil = client.post(
            "/api/posts",
            json={"content": "Hack CSRF"},
            headers={"Origin": "https://evil.example"},
        )
        assert evil.status_code == 403

        # Allowed origin succeeds (201)
        ok = client.post(
            "/api/posts",
            json={"content": "Post aman dari origin resmi"},
            headers={"Origin": "http://localhost:3000"},
        )
        assert ok.status_code == 201

        # Bearer token bypasses CSRF cookie check
        client.cookies.clear()
        bearer_ok = client.post(
            "/api/posts",
            json={"content": "Post via Bearer API"},
            headers={**user["headers"], "Origin": "https://evil.example"},
        )
        assert bearer_ok.status_code == 201


def test_real_client_ip_respects_trust_proxy_flag(monkeypatch):
    class DummyClient:
        host = "10.0.0.1"

    class DummyReq:
        def __init__(self, headers):
            self.headers = headers
            self.client = DummyClient()

    req = DummyReq({"cf-connecting-ip": "203.0.113.5", "x-forwarded-for": "198.51.100.7, 10.0.0.1"})

    monkeypatch.setenv("TRUST_PROXY_HEADERS", "false")
    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)
    monkeypatch.setenv("APP_ENV", "development")
    assert get_client_ip(req) == "10.0.0.1"

    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    assert get_client_ip(req) == "203.0.113.5"

    bad_req = DummyReq({"cf-connecting-ip": "not-an-ip", "x-forwarded-for": "198.51.100.7, 10.0.0.1"})
    assert get_client_ip(bad_req) == "198.51.100.7"


def test_upload_magic_bytes_streaming_limit_and_rate_limit(tmp_path):
    client, sf = build_env(rate_limiter=SlidingWindowRateLimiter(), uploads_dir=tmp_path)
    with client:
        user = seed_user(client, sf, "uploader")
        game = client.post(
            "/api/games",
            json={"name": "EvGame", "participant_type": "individual", "team_size": 1, "scoring_type": "win_loss"},
            headers=user["headers"],
        ).json()
        t = client.post(
            "/api/tournaments",
            json={"name": "EvCup", "game_id": game["id"], "format": "single_elimination", "max_participants": 2},
            headers=user["headers"],
        ).json()
        p2 = seed_user(client, sf, "evp2")
        p3 = seed_user(client, sf, "evp3")
        client.post(f"/api/tournaments/{t['id']}/status", json={"status": "open"}, headers=user["headers"])
        client.post(f"/api/tournaments/{t['id']}/register", headers=p2["headers"])
        client.post(f"/api/tournaments/{t['id']}/register", headers=p3["headers"])
        client.post(f"/api/tournaments/{t['id']}/start", headers=user["headers"])
        match_id = client.get(f"/api/tournaments/{t['id']}/matches").json()[0]["id"]

        # Fake non-PNG evidence rejected by magic bytes check
        fake_b64 = base64.b64encode(b"<html>not an image</html>").decode()
        bad_ev = client.post(
            f"/api/matches/{match_id}/evidence",
            json={"images": [{"filename": "bad.png", "content_type": "image/png", "data_base64": fake_b64}]},
            headers=p2["headers"],
        )
        assert bad_ev.status_code == 422

        # Valid PNG evidence accepted
        good_ev = client.post(
            f"/api/matches/{match_id}/evidence",
            json={"images": [{"filename": "ok.png", "content_type": "image/png", "data_base64": VALID_PNG_B64}]},
            headers=p2["headers"],
        )
        assert good_ev.status_code == 201

        # Video upload rejects declared Content-Length > 30 MB
        oversize = client.post(
            "/api/posts/video",
            content=b"\x00" * 16,
            headers={**user["headers"], "Content-Type": "video/mp4", "Content-Length": str(31 * 1024 * 1024)},
        )
        assert oversize.status_code == 422

        # Rate limit on video upload (5 / 600s)
        for _ in range(4):
            client.post(
                "/api/posts/video",
                content=b"not-a-video",
                headers={**user["headers"], "Content-Type": "video/mp4"},
            )
        rl = client.post(
            "/api/posts/video",
            content=b"not-a-video",
            headers={**user["headers"], "Content-Type": "video/mp4"},
        )
        assert rl.status_code == 429


def test_memory_tracker_and_rate_limiter_are_bounded():
    tracker = MemoryLogTracker(max_history=5, max_endpoints_per_status=3, max_unique_ips=3)
    for i in range(10):
        tracker.record_log(LogEntry(f"10.0.0.{i}", f"/api/p/{i}", 200))
    assert tracker.get_total_requests() == 10
    assert len(tracker.get_history()) == 5
    assert len(tracker.get_endpoints_by_status()[200]) == 3
    assert tracker.get_unique_ip_count() == 3

    clock = [0.0]
    limiter = SlidingWindowRateLimiter(time_fn=lambda: clock[0], cleanup_interval=2, max_keys=10)
    limiter.check_and_record("k1", limit=2, window_seconds=10)
    clock[0] = 20.0
    limiter.check_and_record("k2", limit=2, window_seconds=10)
    assert "k1" not in limiter._buckets


def test_admin_maintenance_cleanup_and_get_audit_optimization(tmp_path):
    client, sf = build_env(uploads_dir=tmp_path)
    posts_dir = tmp_path / "posts"
    posts_dir.mkdir(parents=True, exist_ok=True)
    referenced_file = posts_dir / "keep_me.png"
    referenced_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
    orphan_file = posts_dir / "orphan_old.png"
    orphan_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
    old_ts = (datetime.now(timezone.utc) - timedelta(hours=48)).timestamp()
    os.utime(referenced_file, (old_ts, old_ts))
    os.utime(orphan_file, (old_ts, old_ts))

    with client:
        admin = seed_user(client, sf, "maint_admin", role="admin")
        old_dt = datetime.now(timezone.utc) - timedelta(days=120)

        with sf() as db:
            db.add(
                Post(
                    author_id=admin["id"],
                    content="Post dengan gambar aktif",
                    image_url="/uploads/posts/keep_me.png",
                )
            )
            db.add(
                UserSession(
                    user_id=admin["id"],
                    token_hash="old-expired-hash-123456",
                    expires_at=old_dt,
                    revoked_at=old_dt,
                )
            )
            db.add(
                AuditLog(
                    ip_address="10.0.0.1",
                    endpoint="/api/old",
                    status_code=200,
                    action="OLD_LOG",
                    created_at=old_dt,
                )
            )
            db.commit()

        # Routine GET should NOT write a new DB audit row
        with sf() as db:
            before_count = db.query(AuditLog).count()
        assert client.get("/api/games").status_code == 200
        with sf() as db:
            after_count = db.query(AuditLog).count()
        assert after_count == before_count

        # Run retention cleanup as admin
        res = client.post("/api/admin/maintenance/cleanup", headers=admin["headers"])
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["deleted_sessions"] >= 1
        assert data["deleted_audit_logs"] >= 1
        assert data["deleted_orphan_files"] == 1
        assert referenced_file.exists()
        assert not orphan_file.exists()


def test_ws_token_bound_to_session_and_invalidated_on_logout():
    client, sf = build_env()
    with client:
        user = seed_user(client, sf, "wstokuser")
        login = client.post("/api/auth/login", json={"email": user["email"], "password": PASSWORD})
        assert login.status_code == 200
        assert SESSION_COOKIE_NAME in client.cookies

        ws_res = client.get("/api/auth/ws-token")
        assert ws_res.status_code == 200, ws_res.text
        ws_token = ws_res.json()["access_token"]
        assert ws_token

        # Token works on /api/auth/me without cookie
        saved_cookie = client.cookies.get(SESSION_COOKIE_NAME)
        client.cookies.clear()
        me_ok = client.get("/api/auth/me", headers={"Authorization": f"Bearer {ws_token}"})
        assert me_ok.status_code == 200
        assert me_ok.json()["id"] == user["id"]

        # After logout via cookie, the issued ws-token is also revoked (401)
        client.cookies.set(SESSION_COOKIE_NAME, saved_cookie)
        assert client.post("/api/auth/logout").status_code == 200
        client.cookies.clear()
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {ws_token}"}).status_code == 401


def test_csrf_production_allows_trusted_internal_key_without_origin(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "super-strong-jwt-secret-key-for-production-tests-123456")
    client, sf = build_env(app_env="production", internal_api_key="prod-internal-key-987654")
    with client:
        user = seed_user(client, sf, "prodcsrf")
        login = client.post("/api/auth/login", json={"email": user["email"], "password": PASSWORD})
        assert login.status_code == 200
        assert SESSION_COOKIE_NAME in client.cookies

        # Cookie mutation without Origin and without internal key -> blocked (403)
        blocked = client.post("/api/posts", json={"content": "Tanpa origin"})
        assert blocked.status_code == 403

        # Trusted WebSocket server forwarding cookie with X-Internal-Key -> allowed (201)
        allowed = client.post(
            "/api/posts",
            json={"content": "Internal forward aman"},
            headers={"X-Internal-Key": "prod-internal-key-987654"},
        )
        assert allowed.status_code == 201

        # Evil Origin is still blocked even with X-Internal-Key
        evil = client.post(
            "/api/posts",
            json={"content": "Origin jahat"},
            headers={
                "X-Internal-Key": "prod-internal-key-987654",
                "Origin": "https://evil.example",
            },
        )
        assert evil.status_code == 403
