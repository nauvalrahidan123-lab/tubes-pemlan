from pathlib import Path
import tempfile
import time

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.exc import DisconnectionError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models  # noqa: F401
from ai_evaluator.mock_evaluator import MockAIEvaluator
from business_logic.read_cache import TTLCache
from database import Base, attach_idle_pre_ping
from main import create_app
from models import User
from realtime.publisher import InMemoryPublisher
from retry_fallback.event_log import InMemoryEventLogger
from retry_fallback.policy import RetryPolicy
from security import hash_password

PASSWORD = "Passw0rdOk"


def build_env():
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
        strict_guards=False,
        uploads_dir=Path(tempfile.mkdtemp(prefix="bh_perf_uploads_")),
    )
    return TestClient(app, raise_server_exceptions=False), sf, engine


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
    return {"id": uid, "headers": {"Authorization": f"Bearer {token}"}}


class SqlCounter:
    def __init__(self, engine):
        self.engine = engine
        self.count = 0

    def _cb(self, conn, cursor, statement, parameters, context, executemany):
        self.count += 1

    def __enter__(self):
        self.count = 0
        event.listen(self.engine, "before_cursor_execute", self._cb)
        return self

    def __exit__(self, exc_type, exc, tb):
        event.remove(self.engine, "before_cursor_execute", self._cb)


def test_ttl_cache_hit_expiry_eviction_and_clear():
    cache = TTLCache(max_entries=2, enabled=True)
    assert cache.get(("a",)) == (False, None)

    cache.set(("a",), 1, 0.2)
    cache.set(("b",), 2, 10.0)
    assert cache.get(("a",)) == (True, 1)  # refreshes LRU order -> "b" is oldest

    cache.set(("c",), 3, 10.0)  # evicts "b"
    assert cache.get(("b",)) == (False, None)
    assert cache.get(("a",)) == (True, 1)
    assert cache.get(("c",)) == (True, 3)

    time.sleep(0.25)
    assert cache.get(("a",)) == (False, None)

    cache.clear()
    assert cache.get(("c",)) == (False, None)


def test_games_cache_control_and_zero_sql_on_hit():
    client, sf, engine = build_env()
    with client:
        u = seed_user(client, sf, "cache_user")
        res_create = client.post(
            "/api/games",
            json={
                "name": "CacheGame",
                "participant_type": "individual",
                "team_size": 1,
                "scoring_type": "win_loss",
            },
            headers=u["headers"],
        )
        assert res_create.status_code == 201

        with SqlCounter(engine) as c1:
            r1 = client.get("/api/games")
        assert r1.status_code == 200
        assert "max-age=300" in r1.headers.get("cache-control", "")
        assert c1.count >= 1
        assert len(r1.json()) == 1

        with SqlCounter(engine) as c2:
            r2 = client.get("/api/games")
        assert r2.status_code == 200
        assert c2.count == 0
        assert r2.json() == r1.json()


def test_mutation_invalidates_read_cache_immediately():
    client, sf, _engine = build_env()
    with client:
        u = seed_user(client, sf, "inv_user")
        r1 = client.get("/api/posts?limit=20&offset=0")
        assert r1.status_code == 200
        assert r1.json() == []

        p = client.post(
            "/api/posts",
            json={"content": "Halo dunia esports!"},
            headers=u["headers"],
        )
        assert p.status_code == 201

        r2 = client.get("/api/posts?limit=20&offset=0")
        assert r2.status_code == 200
        assert len(r2.json()) == 1
        assert r2.json()[0]["content"] == "Halo dunia esports!"


def test_my_joined_ids_and_bounded_history_queries():
    client, sf, engine = build_env()
    with client:
        host = seed_user(client, sf, "perf_host")
        p1 = seed_user(client, sf, "perf_p1")
        p2 = seed_user(client, sf, "perf_p2")

        ind_game = client.post(
            "/api/games",
            json={
                "name": "PerfInd",
                "participant_type": "individual",
                "team_size": 1,
                "scoring_type": "win_loss",
            },
            headers=host["headers"],
        ).json()
        team_game = client.post(
            "/api/games",
            json={
                "name": "PerfTeam",
                "participant_type": "team",
                "team_size": 2,
                "min_accounts": 1,
                "scoring_type": "win_loss",
            },
            headers=host["headers"],
        ).json()

        # Individual tournaments (5x) with started matches
        joined_tids = set()
        for i in range(5):
            t = client.post(
                "/api/tournaments",
                json={
                    "game_id": ind_game["id"],
                    "name": f"Ind Cup {i}",
                    "format": "single_elimination",
                    "max_participants": 4,
                },
                headers=host["headers"],
            ).json()
            assert client.post(
                f"/api/tournaments/{t['id']}/status",
                json={"status": "open"},
                headers=host["headers"],
            ).status_code == 200
            assert client.post(
                f"/api/tournaments/{t['id']}/register",
                json={},
                headers=p1["headers"],
            ).status_code == 201
            assert client.post(
                f"/api/tournaments/{t['id']}/register",
                json={},
                headers=p2["headers"],
            ).status_code == 201
            assert client.post(
                f"/api/tournaments/{t['id']}/start",
                headers=host["headers"],
            ).status_code == 200
            joined_tids.add(t["id"])

        # Team tournament
        team = client.post(
            "/api/teams",
            json={"name": "Perf Squad", "tag": "PRF", "game_id": team_game["id"]},
            headers=p1["headers"],
        ).json()
        assert client.post(
            f"/api/teams/{team['id']}/invitations",
            json={"username": "perf_p2"},
            headers=p1["headers"],
        ).status_code == 201
        assert client.post(
            f"/api/teams/{team['id']}/invitation/accept",
            headers=p2["headers"],
        ).status_code == 200
        tt = client.post(
            "/api/tournaments",
            json={
                "game_id": team_game["id"],
                "name": "Team Cup",
                "format": "single_elimination",
                "max_participants": 4,
            },
            headers=host["headers"],
        ).json()
        assert client.post(
            f"/api/tournaments/{tt['id']}/status",
            json={"status": "open"},
            headers=host["headers"],
        ).status_code == 200
        r_reg = client.post(
            f"/api/tournaments/{tt['id']}/register",
            json={"team_id": team["id"]},
            headers=p1["headers"],
        )
        assert r_reg.status_code == 201, r_reg.text
        joined_tids.add(tt["id"])

        # Verify /api/tournaments/my-joined-ids
        r_ids = client.get("/api/tournaments/my-joined-ids", headers=p1["headers"])
        assert r_ids.status_code == 200, r_ids.text
        assert set(r_ids.json()) == joined_tids

        # Verify uncached /api/users/{id}/history stays bounded (O(1), <= 15 SQL queries)
        with SqlCounter(engine) as c_hist:
            r_hist = client.get(f"/api/users/{p1['id']}/history", headers=p1["headers"])
        assert r_hist.status_code == 200, r_hist.text
        assert len(r_hist.json()["tournaments"]) == 6
        assert len(r_hist.json()["matches"]) == 5
        assert c_hist.count <= 15, f"Expected <= 15 SQL queries, got {c_hist.count}"


def test_attach_idle_pre_ping_behavior(monkeypatch):
    import database

    ping_calls = {"count": 0, "result": True}

    class FakeDialect:
        def do_ping(self, _conn):
            ping_calls["count"] += 1
            if isinstance(ping_calls["result"], Exception):
                raise ping_calls["result"]
            return ping_calls["result"]

    class FakeEngine:
        dialect = FakeDialect()

    listeners = {}

    def fake_listens_for(_target, name):
        def decorator(fn):
            listeners[name] = fn
            return fn
        return decorator

    monkeypatch.setattr(database.event, "listens_for", fake_listens_for)
    attach_idle_pre_ping(FakeEngine(), idle_seconds=45.0)

    class FakeRecord:
        def __init__(self):
            self.info = {}

    rec = FakeRecord()
    # Checkin records timestamp
    listeners["checkin"](object(), rec)
    # Fresh checkout skips ping
    listeners["checkout"](object(), rec, object())
    assert ping_calls["count"] == 0

    # Idle checkout calls ping and succeeds when True
    rec.info["last_used"] = time.monotonic() - 60.0
    listeners["checkout"](object(), rec, object())
    assert ping_calls["count"] == 1

    # Idle checkout raises DisconnectionError when ping returns False
    ping_calls["result"] = False
    rec.info["last_used"] = time.monotonic() - 60.0
    try:
        listeners["checkout"](object(), rec, object())
        raise AssertionError("Expected DisconnectionError when do_ping returns False")
    except DisconnectionError:
        pass

    # Idle checkout raises DisconnectionError when ping raises
    ping_calls["result"] = RuntimeError("broken pipe")
    rec.info["last_used"] = time.monotonic() - 60.0
    try:
        listeners["checkout"](object(), rec, object())
        raise AssertionError("Expected DisconnectionError when do_ping raises")
    except DisconnectionError:
        pass


def test_chat_rooms_and_notifications_zero_sql_on_hit_and_invalidate():
    client, sf, engine = build_env()
    with client:
        u1 = seed_user(client, sf, "hot_u1")
        u2 = seed_user(client, sf, "hot_u2")

        # Create a post so u2 can trigger a notification to u1
        post = client.post(
            "/api/posts",
            json={"content": "Ping cache test"},
            headers=u1["headers"],
        ).json()
        assert client.post(
            f"/api/posts/{post['id']}/like",
            headers=u2["headers"],
        ).status_code == 201

        # Warm and verify /api/notifications executes 0 SQL on second call
        r_n1 = client.get("/api/notifications", headers=u1["headers"])
        assert r_n1.status_code == 200
        assert len(r_n1.json()) == 1
        assert r_n1.json()[0]["is_read"] is False

        with SqlCounter(engine) as c_n:
            r_n2 = client.get("/api/notifications", headers=u1["headers"])
        assert r_n2.status_code == 200
        assert c_n.count == 0
        assert r_n2.json() == r_n1.json()

        # Marking read immediately invalidates cache
        nid = r_n1.json()[0]["id"]
        assert client.patch(
            f"/api/notifications/{nid}/read", headers=u1["headers"]
        ).status_code == 200
        r_n3 = client.get("/api/notifications", headers=u1["headers"])
        assert r_n3.status_code == 200
        assert r_n3.json()[0]["is_read"] is True

        # Create team so u1 has a chat room
        game = client.post(
            "/api/games",
            json={
                "name": "ChatCacheGame",
                "participant_type": "team",
                "team_size": 2,
                "min_accounts": 1,
                "scoring_type": "win_loss",
            },
            headers=u1["headers"],
        ).json()
        team = client.post(
            "/api/teams",
            json={"name": "CacheSquad", "tag": "CSQ", "game_id": game["id"]},
            headers=u1["headers"],
        ).json()
        room = client.post(
            "/api/chat/rooms",
            json={"room_type": "team", "team_id": team["id"]},
            headers=u1["headers"],
        ).json()

        r_c1 = client.get("/api/chat/rooms", headers=u1["headers"])
        assert r_c1.status_code == 200
        assert len(r_c1.json()) == 1

        with SqlCounter(engine) as c_c:
            r_c2 = client.get("/api/chat/rooms", headers=u1["headers"])
        assert r_c2.status_code == 200
        assert c_c.count == 0

        # Sending a chat message invalidates /api/chat/rooms cache immediately
        assert client.post(
            f"/api/chat/rooms/{room['id']}/messages",
            json={"content": "Halo tim!"},
            headers=u1["headers"],
        ).status_code == 201
        with SqlCounter(engine) as c_c3:
            r_c3 = client.get("/api/chat/rooms", headers=u1["headers"])
        assert r_c3.status_code == 200
        assert len(r_c3.json()) == 1
        assert c_c3.count >= 1
