import tempfile
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models  # noqa: F401
from ai_evaluator.mock_evaluator import MockAIEvaluator
from database import Base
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
        uploads_dir=Path(tempfile.mkdtemp(prefix="bh_privacy_uploads_")),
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
    return {"id": uid, "headers": {"Authorization": f"Bearer {token}"}}


def test_profile_privacy_enforced_server_side_for_visitors_and_bypassed_for_owner_admin():
    client, sf = build_env()
    with client:
        owner = seed_user(client, sf, "priv_owner")
        host = seed_user(client, sf, "priv_host")
        visitor = seed_user(client, sf, "priv_visitor")
        opp = seed_user(client, sf, "priv_opp")
        admin = seed_user(client, sf, "priv_admin", role="admin")

        # Seed game, IGN, one hosted tournament by owner, one played tournament by owner (hosted by host)
        game = client.post(
            "/api/games",
            json={
                "name": "PrivMLBB",
                "participant_type": "individual",
                "team_size": 1,
                "scoring_type": "win_loss",
            },
            headers=host["headers"],
        ).json()

        ign = client.put(
            f"/api/users/me/game-accounts/{game['id']}",
            json={"in_game_id": "123456789", "server_id": "2024"},
            headers=owner["headers"],
        )
        assert ign.status_code == 200, ign.text

        hosted_t = client.post(
            "/api/tournaments",
            json={
                "name": "Owner Hosted Cup",
                "game_id": game["id"],
                "format": "single_elimination",
                "max_participants": 4,
            },
            headers=owner["headers"],
        ).json()
        assert (
            client.post(
                f"/api/tournaments/{hosted_t['id']}/status",
                json={"status": "open"},
                headers=owner["headers"],
            ).status_code
            == 200
        )

        t = client.post(
            "/api/tournaments",
            json={
                "name": "Priv Cup",
                "game_id": game["id"],
                "format": "single_elimination",
                "max_participants": 2,
            },
            headers=host["headers"],
        ).json()
        assert (
            client.post(
                f"/api/tournaments/{t['id']}/status",
                json={"status": "open"},
                headers=host["headers"],
            ).status_code
            == 200
        )
        assert client.post(f"/api/tournaments/{t['id']}/register", headers=owner["headers"]).status_code == 201
        assert client.post(f"/api/tournaments/{t['id']}/register", headers=opp["headers"]).status_code == 201
        assert client.post(f"/api/tournaments/{t['id']}/start", headers=host["headers"]).status_code == 200
        match_id = client.get(f"/api/tournaments/{t['id']}/matches").json()[0]["id"]
        assert (
            client.post(
                f"/api/matches/{match_id}/result",
                json={"score_p1": 2, "score_p2": 0},
                headers=owner["headers"],
            ).status_code
            == 201
        )
        assert (
            client.post(
                f"/api/matches/{match_id}/verify", headers=host["headers"]
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/tournaments/{t['id']}/status",
                json={"status": "finished"},
                headers=host["headers"],
            ).status_code
            == 200
        )

        # Default: all privacy flags are False and visitor sees everything
        default_prof = client.get(f"/api/users/{owner['id']}", headers=visitor["headers"]).json()
        assert default_prof["hide_match_history"] is False
        assert default_prof["hide_game_accounts"] is False
        assert default_prof["hide_tournament_history"] is False
        assert default_prof["hide_trophies"] is False
        assert len(default_prof["trophies"]) == 1
        assert default_prof["tournaments_played"] == 1
        assert len(client.get(f"/api/users/{owner['id']}/game-accounts").json()) == 1
        assert len(client.get(f"/api/users/{owner['id']}/trophies").json()) == 1
        default_hist = client.get(
            f"/api/users/{owner['id']}/history", headers=visitor["headers"]
        ).json()
        assert default_hist["tournaments_hidden"] is False
        assert default_hist["matches_hidden"] is False
        assert len(default_hist["tournaments"]) == 1
        assert len(default_hist["matches"]) == 1
        assert len(default_hist["hosted_tournaments"]) == 1

        # Owner enables all 4 privacy toggles
        patch = client.patch(
            "/api/users/me/profile",
            json={
                "hide_match_history": True,
                "hide_game_accounts": True,
                "hide_tournament_history": True,
                "hide_trophies": True,
            },
            headers=owner["headers"],
        )
        assert patch.status_code == 200, patch.text
        owner_prof = patch.json()
        assert owner_prof["hide_match_history"] is True
        assert owner_prof["hide_game_accounts"] is True
        assert owner_prof["hide_tournament_history"] is True
        assert owner_prof["hide_trophies"] is True
        assert len(owner_prof["trophies"]) == 1
        assert owner_prof["tournaments_played"] == 1

        # Visitor (authenticated other user) & Guest cannot see private data
        for hdrs in (visitor["headers"], {}):
            vp = client.get(f"/api/users/{owner['id']}", headers=hdrs).json()
            assert vp["trophies"] == []
            assert vp["tournaments_played"] == 0
            assert vp["wins"] == 0
            assert vp["hide_match_history"] is True
            assert vp["hide_game_accounts"] is True
            assert vp["hide_tournament_history"] is True
            assert vp["hide_trophies"] is True

            assert client.get(f"/api/users/{owner['id']}/game-accounts", headers=hdrs).json() == []
            assert client.get(f"/api/users/{owner['id']}/trophies", headers=hdrs).json() == []

            vh = client.get(f"/api/users/{owner['id']}/history", headers=hdrs).json()
            assert vh["tournaments_hidden"] is True
            assert vh["matches_hidden"] is True
            assert vh["tournaments"] == []
            assert vh["matches"] == []
            # Hosted tournaments remain public for organizer trust
            assert len(vh["hosted_tournaments"]) == 1

        # Owner and Admin still see all private data
        for hdrs in (owner["headers"], admin["headers"]):
            ap = client.get(f"/api/users/{owner['id']}", headers=hdrs).json()
            assert len(ap["trophies"]) == 1
            assert ap["tournaments_played"] == 1
            assert len(client.get(f"/api/users/{owner['id']}/game-accounts", headers=hdrs).json()) == 1
            assert len(client.get(f"/api/users/{owner['id']}/trophies", headers=hdrs).json()) == 1

            ah = client.get(f"/api/users/{owner['id']}/history", headers=hdrs).json()
            assert ah["tournaments_hidden"] is False
            assert ah["matches_hidden"] is False
            assert len(ah["tournaments"]) == 1
            assert len(ah["matches"]) == 1
            assert len(ah["hosted_tournaments"]) == 1
