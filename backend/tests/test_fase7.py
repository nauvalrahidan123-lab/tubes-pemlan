from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models  # noqa: F401
from ai_evaluator.mock_evaluator import MockAIEvaluator
from database import Base
from main import create_app
from realtime.publisher import InMemoryPublisher
from retry_fallback.event_log import InMemoryEventLogger
from retry_fallback.policy import RetryPolicy

PASSWORD = "Passw0rdOk"


def make_client(internal_api_key=""):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def enable_fk(dbapi_conn, _):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False)
    app = create_app(
        session_factory,
        evaluator=MockAIEvaluator(),
        retry_policy=RetryPolicy(base_delay=0),
        event_logger=InMemoryEventLogger(),
        publisher=InMemoryPublisher(),
        internal_api_key=internal_api_key,
    )
    return TestClient(app, raise_server_exceptions=False)


def signup(client, username, role="player"):
    email = f"{username}@mail.com"
    r = client.post(
        "/api/auth/register",
        json={"username": username, "email": email, "password": PASSWORD, "role": role},
    )
    assert r.status_code == 201, r.text
    token = client.post(
        "/api/auth/login", json={"email": email, "password": PASSWORD}
    ).json()["access_token"]
    client.cookies.clear()
    return {"id": r.json()["id"], "headers": {"Authorization": f"Bearer {token}"}}


def test_internal_live_stats_disabled_when_key_unset():
    with make_client(internal_api_key="") as client:
        r = client.get("/internal/live-stats")
        assert r.status_code == 503


def test_internal_live_stats_rejects_missing_or_wrong_key():
    with make_client(internal_api_key="secret-key-123") as client:
        assert client.get("/internal/live-stats").status_code == 401
        assert client.get("/internal/live-stats", headers={"X-Internal-Key": "wrong"}).status_code == 401


def test_internal_live_stats_returns_real_stats_without_polluting_audit_logs():
    key = "super-secret-key"
    with make_client(internal_api_key=key) as client:
        org = signup(client, "org1", "organizer")
        p1 = signup(client, "player1")
        p2 = signup(client, "player2")
        game = client.post(
            "/api/games",
            json={"name": "SF6 Live", "participant_type": "individual", "team_size": 1, "scoring_type": "win_loss"},
            headers=org["headers"],
        ).json()
        t = client.post(
            "/api/tournaments",
            json={"name": "Live Cup", "game_id": game["id"], "format": "single_elimination", "max_participants": 4},
            headers=org["headers"],
        ).json()
        client.post(f"/api/tournaments/{t['id']}/status", json={"status": "open"}, headers=org["headers"])
        client.post(f"/api/tournaments/{t['id']}/register", headers=p1["headers"])
        client.post(f"/api/tournaments/{t['id']}/register", headers=p2["headers"])
        client.post(f"/api/tournaments/{t['id']}/start", headers=org["headers"])
        match = client.get(f"/api/tournaments/{t['id']}/matches").json()[0]

        # Chat endpoint sets X-Realtime-Published when non-null publisher is active
        chat_res = client.post(
            f"/api/matches/{match['id']}/chat",
            json={"content": "halo live"},
            headers=p1["headers"],
        )
        assert chat_res.status_code == 201
        assert chat_res.headers.get("X-Realtime-Published") == "1"

        before_total = client.app.state.tracker.get_total_requests()
        for _ in range(3):
            r = client.get("/internal/live-stats", headers={"X-Internal-Key": key})
            assert r.status_code == 200, r.text
            data = r.json()
            assert data["users"] == 3
            assert data["tournaments"] == 1
            assert data["active_tournaments"] == 1
            assert data["registrations"] == 2
            assert data["live_matches"] == 1
            assert "timestamp" in data

        after_total = client.app.state.tracker.get_total_requests()
        assert after_total == before_total

        logs = client.get("/api/audit/history?limit=100", headers=org["headers"]).json()
        assert not any("/internal/live-stats" in (row["endpoint"] or "") for row in logs)
