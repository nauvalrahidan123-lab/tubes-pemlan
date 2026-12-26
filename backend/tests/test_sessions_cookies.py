from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models  # noqa: F401
from ai_evaluator.mock_evaluator import MockAIEvaluator
from database import Base
from main import create_app
from models import User, UserSession
from retry_fallback.event_log import InMemoryEventLogger
from retry_fallback.policy import RetryPolicy
from realtime.publisher import InMemoryPublisher
from security import SESSION_COOKIE_NAME, hash_password

PASSWORD = "Passw0rdOk"


def build_app_and_sf():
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
    app = create_app(
        sf,
        evaluator=MockAIEvaluator(),
        retry_policy=RetryPolicy(base_delay=0),
        event_logger=InMemoryEventLogger(),
        publisher=InMemoryPublisher(),
    )
    return app, sf


def register_user(client: TestClient, username: str, email: str | None = None):
    email = email or f"{username}@mail.com"
    r = client.post(
        "/api/auth/register",
        json={"username": username, "email": email, "password": PASSWORD},
    )
    assert r.status_code == 201, r.text
    return r.json(), email


def test_login_sets_httponly_cookie_and_authenticates_without_bearer():
    app, sf = build_app_and_sf()
    with TestClient(app, raise_server_exceptions=False) as client:
        user, email = register_user(client, "cookie_user")
        r = client.post(
            "/api/auth/login",
            json={"email": email, "password": PASSWORD},
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/120.0.0.0"},
        )
        assert r.status_code == 200, r.text
        set_cookie = r.headers.get("set-cookie", "")
        assert f"{SESSION_COOKIE_NAME}=" in set_cookie
        assert "httponly" in set_cookie.lower()
        assert SESSION_COOKIE_NAME in client.cookies

        # Authenticate using cookie ONLY (no Authorization header)
        me = client.get("/api/auth/me")
        assert me.status_code == 200, me.text
        assert me.json()["id"] == user["id"]

        # DB row exists
        with sf() as db:
            rows = db.query(UserSession).filter(UserSession.user_id == user["id"]).all()
            assert len(rows) == 1
            assert rows[0].revoked_at is None
            assert "Chrome" in (rows[0].user_agent or "")


def test_list_sessions_and_logout_revokes_cookie_and_jwt():
    app, sf = build_app_and_sf()
    with TestClient(app, raise_server_exceptions=False) as client:
        user, email = register_user(client, "logout_user")
        login_res = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
        assert login_res.status_code == 200
        jwt_token = login_res.json()["access_token"]
        raw_cookie = client.cookies.get(SESSION_COOKIE_NAME)
        assert raw_cookie

        sessions_res = client.get("/api/auth/sessions")
        assert sessions_res.status_code == 200
        sessions = sessions_res.json()
        assert len(sessions) == 1
        assert sessions[0]["is_current"] is True

        # Logout revokes session and clears cookie
        logout_res = client.post("/api/auth/logout")
        assert logout_res.status_code == 200
        assert "max-age=0" in logout_res.headers.get("set-cookie", "").lower() or '=""' in logout_res.headers.get("set-cookie", "")

        # Both old cookie and old JWT are now rejected with 401
        client.cookies.set(SESSION_COOKIE_NAME, raw_cookie)
        assert client.get("/api/auth/me").status_code == 401
        client.cookies.clear()
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {jwt_token}"}).status_code == 401

        with sf() as db:
            row = db.query(UserSession).filter(UserSession.user_id == user["id"]).first()
            assert row is not None and row.revoked_at is not None


def test_multi_device_revoke_single_and_logout_all():
    app, _sf = build_app_and_sf()
    with (
        TestClient(app, raise_server_exceptions=False) as dev1,
        TestClient(app, raise_server_exceptions=False) as dev2,
        TestClient(app, raise_server_exceptions=False) as dev3,
    ):
        _user, email = register_user(dev1, "multidev")
        assert dev1.post("/api/auth/login", json={"email": email, "password": PASSWORD}, headers={"User-Agent": "Chrome Windows"}).status_code == 200
        assert dev2.post("/api/auth/login", json={"email": email, "password": PASSWORD}, headers={"User-Agent": "Safari iPhone"}).status_code == 200
        assert dev3.post("/api/auth/login", json={"email": email, "password": PASSWORD}, headers={"User-Agent": "Firefox Linux"}).status_code == 200

        sessions = dev1.get("/api/auth/sessions").json()
        assert len(sessions) == 3
        others = [s for s in sessions if not s["is_current"]]
        assert len(others) == 2

        # Revoke one specific other session
        target_id = others[0]["id"]
        r = dev1.delete(f"/api/auth/sessions/{target_id}")
        assert r.status_code == 200
        assert dev1.get("/api/auth/me").status_code == 200

        # Remaining count is 2
        assert len(dev1.get("/api/auth/sessions").json()) == 2

        # Logout all other devices keeps dev1 alive
        out = dev1.post("/api/auth/logout-all")
        assert out.status_code == 200
        assert out.json()["revoked_count"] == 1
        assert dev1.get("/api/auth/me").status_code == 200
        assert dev2.get("/api/auth/me").status_code == 401
        assert dev3.get("/api/auth/me").status_code == 401


def test_change_password_revokes_other_sessions_only():
    app, _sf = build_app_and_sf()
    with (
        TestClient(app, raise_server_exceptions=False) as dev1,
        TestClient(app, raise_server_exceptions=False) as dev2,
    ):
        _user, email = register_user(dev1, "pwchange")
        assert dev1.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200
        assert dev2.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200

        r = dev1.post(
            "/api/auth/change-password",
            json={"current_password": PASSWORD, "new_password": "NewPassword1"},
        )
        assert r.status_code == 200
        assert dev1.get("/api/auth/me").status_code == 200
        assert dev2.get("/api/auth/me").status_code == 401


def test_admin_suspend_revokes_all_user_sessions():
    app, sf = build_app_and_sf()
    with (
        TestClient(app, raise_server_exceptions=False) as admin_client,
        TestClient(app, raise_server_exceptions=False) as user_client,
    ):
        with sf() as db:
            admin = User(
                username="bossadmin",
                email="bossadmin@mail.com",
                password_hash=hash_password(PASSWORD),
                role="admin",
            )
            db.add(admin)
            db.commit()

        user, email = register_user(user_client, "targetuser")
        assert user_client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200
        assert user_client.get("/api/auth/me").status_code == 200

        assert admin_client.post("/api/auth/login", json={"email": "bossadmin@mail.com", "password": PASSWORD}).status_code == 200
        suspend = admin_client.patch(f"/api/admin/users/{user['id']}/status", json={"is_active": False})
        assert suspend.status_code == 200

        assert user_client.get("/api/auth/me").status_code == 401
        with sf() as db:
            rows = db.query(UserSession).filter(UserSession.user_id == user["id"]).all()
            assert rows and all(row.revoked_at is not None for row in rows)
