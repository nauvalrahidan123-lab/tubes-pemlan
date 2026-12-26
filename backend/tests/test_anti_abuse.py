from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models  # noqa: F401
from ai_evaluator.mock_evaluator import MockAIEvaluator
from business_logic.rate_limiter import SlidingWindowRateLimiter
from database import Base
from main import create_app
from models import User
from realtime.publisher import InMemoryPublisher
from retry_fallback.event_log import InMemoryEventLogger
from retry_fallback.policy import RetryPolicy
from security import hash_password

PASSWORD = "Passw0rdOk"


def make_strict_env(with_rate_limiter: bool = False):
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
        rate_limiter=SlidingWindowRateLimiter() if with_rate_limiter else None,
        strict_guards=True,
    )
    return TestClient(app, raise_server_exceptions=False), sf


def signup(client: TestClient, username: str):
    email = f"{username}@mail.com"
    r = client.post(
        "/api/auth/register",
        json={"username": username, "email": email, "password": PASSWORD},
    )
    assert r.status_code == 201, r.text
    login = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert login.status_code == 200, login.text
    client.cookies.clear()
    return {
        "id": r.json()["id"],
        "username": username,
        "email": email,
        "headers": {"Authorization": f"Bearer {login.json()['access_token']}"},
    }


def seed_user(client: TestClient, sf, username: str, role: str = "user"):
    email = f"{username}@mail.com"
    with sf() as db:
        u = User(
            username=username,
            email=email,
            password_hash=hash_password(PASSWORD),
            role=role,
            email_verified=(role == "admin"),
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        uid = u.id
    login = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert login.status_code == 200, login.text
    client.cookies.clear()
    return {
        "id": uid,
        "username": username,
        "email": email,
        "headers": {"Authorization": f"Bearer {login.json()['access_token']}"},
    }


def make_admin(client: TestClient, sf, username: str = "admin_aa"):
    return seed_user(client, sf, username, role="admin")


def verify_and_setup_profile(client: TestClient, user: dict, game_id: int | None = None):
    req = client.post("/api/auth/email/request-verification", headers=user["headers"])
    assert req.status_code == 200, req.text
    code = req.json()["dev_code"]
    assert code
    assert client.post("/api/auth/email/verify", json={"code": "000000"}, headers=user["headers"]).status_code == 422
    ver = client.post("/api/auth/email/verify", json={"code": code}, headers=user["headers"])
    assert ver.status_code == 200, ver.text
    client.patch(
        "/api/users/me/profile",
        json={"display_name": user["username"].title()},
        headers=user["headers"],
    )
    if game_id is not None:
        r = client.put(
            f"/api/users/me/game-accounts/{game_id}",
            json={"in_game_id": f"{user['username']}_ign"},
            headers=user["headers"],
        )
        assert r.status_code == 200, r.text


def make_game(client: TestClient, user: dict, name: str, participant_type: str = "team", team_size: int = 2):
    r = client.post(
        "/api/games",
        json={
            "name": name,
            "participant_type": participant_type,
            "team_size": team_size,
            "scoring_type": "win_loss",
        },
        headers=user["headers"],
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_team_limits_ign_requirement_and_pending_cap():
    client, sf = make_strict_env(with_rate_limiter=True)
    with client:
        caps = [seed_user(client, sf, f"cap{i}") for i in range(1, 6)]
        player = seed_user(client, sf, "seeker")
        games = [make_game(client, caps[0], f"TeamGame{i}") for i in range(6)]

        # Create 4 teams in different games for cap1? No, rate limit create_team is 3/day!
        for i in range(3):
            r = client.post(
                "/api/teams",
                json={"name": f"Alpha {i}", "tag": f"A{i}", "game_id": games[i]["id"]},
                headers=caps[0]["headers"],
            )
            assert r.status_code == 201, r.text
        # 4th team creation within 24h is rate limited (429)
        r_rl = client.post(
            "/api/teams",
            json={"name": "Alpha Extra", "tag": "AX", "game_id": games[3]["id"]},
            headers=caps[0]["headers"],
        )
        assert r_rl.status_code == 429

        # Same game second team blocked by 1-team-per-game rule for cap2
        t_same1 = client.post(
            "/api/teams",
            json={"name": "Beta One", "tag": "B1", "game_id": games[0]["id"]},
            headers=caps[1]["headers"],
        )
        assert t_same1.status_code == 201
        t_same2 = client.post(
            "/api/teams",
            json={"name": "Beta Two", "tag": "B2", "game_id": games[0]["id"]},
            headers=caps[1]["headers"],
        )
        assert t_same2.status_code == 409

        # Seeker cannot request_join without IGN for that game
        tid_0 = t_same1.json()["id"]
        assert client.post(f"/api/teams/{tid_0}/join-requests", headers=player["headers"]).status_code == 409

        # Give seeker IGN for games 0..4 and create 4 target teams in games 1..4
        target_team_ids = [tid_0]
        for i in range(5):
            client.put(
                f"/api/users/me/game-accounts/{games[i]['id']}",
                json={"in_game_id": f"seeker_{i}"},
                headers=player["headers"],
            )
        for idx, g_idx in enumerate((1, 2, 3), start=2):
            tr = client.post(
                "/api/teams",
                json={"name": f"Target {idx}", "tag": f"T{idx}", "game_id": games[g_idx]["id"]},
                headers=caps[idx]["headers"],
            )
            assert tr.status_code == 201, tr.text
            target_team_ids.append(tr.json()["id"])

        # Pending join request limit is 3
        for tid in target_team_ids[:3]:
            assert client.post(f"/api/teams/{tid}/join-requests", headers=player["headers"]).status_code == 204
        assert client.post(f"/api/teams/{target_team_ids[3]}/join-requests", headers=player["headers"]).status_code == 409


def test_tournament_verification_quota_ign_penalty_and_auto_cancel():
    client, sf = make_strict_env()
    with client:
        org = signup(client, "new_org")
        p1 = signup(client, "comp1")
        p2 = signup(client, "comp2")
        admin = make_admin(client, sf)
        game = make_game(client, org, "SoloDuel", participant_type="individual", team_size=1)

        # New unverified user cannot create public tournament
        r_unver = client.post(
            "/api/tournaments",
            json={"name": "Public Cup", "game_id": game["id"], "format": "single_elimination", "max_participants": 4},
            headers=org["headers"],
        )
        assert r_unver.status_code == 409

        # Verify email + profile via profile endpoints
        verify_and_setup_profile(client, org, game["id"])
        assert client.get("/api/auth/me", headers=org["headers"]).json()["email_verified"] is True

        # Now can create up to 3 active tournaments
        t_ids = []
        for i in range(3):
            r = client.post(
                "/api/tournaments",
                json={"name": f"Cup {i}", "game_id": game["id"], "format": "single_elimination", "max_participants": 4},
                headers=org["headers"],
            )
            assert r.status_code == 201, r.text
            t_ids.append(r.json()["id"])
        # 4th active tournament blocked for regular user
        r4 = client.post(
            "/api/tournaments",
            json={"name": "Cup 4", "game_id": game["id"], "format": "single_elimination", "max_participants": 4},
            headers=org["headers"],
        )
        assert r4.status_code == 409

        # Admin bypasses quota
        assert client.post(
            "/api/tournaments",
            json={"name": "Admin Cup", "game_id": game["id"], "format": "single_elimination", "max_participants": 4},
            headers=admin["headers"],
        ).status_code == 201

        # Registration requires IGN
        tid = t_ids[0]
        assert client.post(f"/api/tournaments/{tid}/status", json={"status": "open"}, headers=org["headers"]).status_code == 200
        assert client.post(f"/api/tournaments/{tid}/register", headers=p1["headers"]).status_code == 409

        # Setup IGN for p1 and p2
        for u in (p1, p2):
            verify_and_setup_profile(client, u, game["id"])

        # Auto-cancel expired empty tournament (< 2 participants past start_at)
        past = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        client.patch(f"/api/tournaments/{tid}", json={"start_at": past}, headers=org["headers"])
        assert client.get(f"/api/tournaments/{tid}").status_code == 404
        assert client.get(f"/api/tournaments/{tid}", headers=org["headers"]).json()["status"] == "cancelled"

        # Penalty: 2x late cancels (<24h before start_at) triggers 48h cooldown
        soon = (datetime.now(timezone.utc) + timedelta(hours=4)).isoformat()
        for t_check in t_ids[1:3]:
            client.patch(f"/api/tournaments/{t_check}", json={"start_at": soon}, headers=org["headers"])
            client.post(f"/api/tournaments/{t_check}/status", json={"status": "open"}, headers=org["headers"])
            assert client.post(f"/api/tournaments/{t_check}/register", headers=p1["headers"]).status_code == 201
            assert client.delete(f"/api/tournaments/{t_check}/register", headers=p1["headers"]).status_code == 204
        # Now p1 is blocked from registering
        blocked = client.post(f"/api/tournaments/{t_ids[1]}/register", headers=p1["headers"])
        assert blocked.status_code == 409


def test_social_rate_limits_duplicates_and_auto_hide_reports():
    client, sf = make_strict_env(with_rate_limiter=True)
    with client:
        author = seed_user(client, sf, "poster")
        reporters = [seed_user(client, sf, f"rep{i}") for i in range(1, 5)]
        admin = make_admin(client, sf)

        # First post OK
        p1 = client.post("/api/posts", json={"content": "Halo arena esports"}, headers=author["headers"])
        assert p1.status_code == 201, p1.text
        post_id = p1.json()["id"]

        # Duplicate post blocked
        dup = client.post("/api/posts", json={"content": "  halo   arena esports "}, headers=author["headers"])
        assert dup.status_code == 409

        # Unique post 2 OK, then duplicate post counts as 3rd attempt (409), 4th attempt is rate-limited (429)
        assert client.post("/api/posts", json={"content": "Post unik kedua"}, headers=author["headers"]).status_code == 201
        assert client.post("/api/posts", json={"content": "Post unik ketiga"}, headers=author["headers"]).status_code == 429

        # Duplicate comment blocked
        assert client.post(f"/api/posts/{post_id}/comments", json={"content": "Mantap!"}, headers=reporters[0]["headers"]).status_code == 201
        assert client.post(f"/api/posts/{post_id}/comments", json={"content": "mantap!"}, headers=reporters[0]["headers"]).status_code == 409

        # Duplicate report by same reporter blocked
        r_rep1 = client.post(
            "/api/reports",
            json={"target_type": "post", "target_id": post_id, "reason": "Konten spam berulang"},
            headers=reporters[0]["headers"],
        )
        assert r_rep1.status_code == 201
        assert client.post(
            "/api/reports",
            json={"target_type": "post", "target_id": post_id, "reason": "Laporan ganda saya"},
            headers=reporters[0]["headers"],
        ).status_code == 409

        # 2 more unique reporters -> auto-hide post
        r_rep2 = client.post(
            "/api/reports",
            json={"target_type": "post", "target_id": post_id, "reason": "Mengandung spam jelas"},
            headers=reporters[1]["headers"],
        )
        r_rep3 = client.post(
            "/api/reports",
            json={"target_type": "post", "target_id": post_id, "reason": "Spam mengganggu feed"},
            headers=reporters[2]["headers"],
        )
        assert r_rep2.status_code == 201 and r_rep3.status_code == 201

        # Hidden from public list and non-admin detail
        public_ids = [p["id"] for p in client.get("/api/posts").json()]
        assert post_id not in public_ids
        assert client.get(f"/api/posts/{post_id}").status_code == 404
        # Visible to admin
        assert client.get(f"/api/posts/{post_id}", headers=admin["headers"]).json()["is_hidden"] is True

        # Dismissing 1 report brings open reporters < 3 -> auto-unhide
        assert client.patch(
            f"/api/admin/reports/{r_rep3.json()['id']}",
            json={"status": "dismissed"},
            headers=admin["headers"],
        ).status_code == 200
        assert client.get(f"/api/posts/{post_id}").status_code == 200


def test_chat_duplicate_auto_mute_and_moderator_controls():
    client, _sf = make_strict_env()
    with client:
        cap = signup(client, "chatcap")
        mem = signup(client, "chatmem")
        game = make_game(client, cap, "ChatGame", participant_type="team", team_size=2)
        client.put(f"/api/users/me/game-accounts/{game['id']}", json={"in_game_id": "mem_ign"}, headers=mem["headers"])

        team = client.post(
            "/api/teams",
            json={"name": "Squad Chat", "tag": "SC", "game_id": game["id"]},
            headers=cap["headers"],
        ).json()
        assert client.post(f"/api/teams/{team['id']}/join-requests", headers=mem["headers"]).status_code == 204
        assert client.post(
            f"/api/teams/{team['id']}/join-requests/{mem['id']}/approve",
            headers=cap["headers"],
        ).status_code == 204

        room = client.post(
            "/api/chat/rooms",
            json={"room_type": "team", "team_id": team["id"]},
            headers=cap["headers"],
        ).json()
        assert room["can_moderate"] is True
        rid = room["id"]

        # Send 1 normal message, then spam duplicates 3x -> auto-mute!
        m1 = client.post(f"/api/chat/rooms/{rid}/messages", json={"content": "halo tim"}, headers=mem["headers"])
        assert m1.status_code == 201
        assert client.post(f"/api/chat/rooms/{rid}/messages", json={"content": "halo tim"}, headers=mem["headers"]).status_code == 409
        assert client.post(f"/api/chat/rooms/{rid}/messages", json={"content": "halo tim"}, headers=mem["headers"]).status_code == 409
        r_mute = client.post(f"/api/chat/rooms/{rid}/messages", json={"content": "halo tim"}, headers=mem["headers"])
        assert r_mute.status_code == 429

        # While muted, even unique message is blocked (403)
        assert client.post(f"/api/chat/rooms/{rid}/messages", json={"content": "maaf min"}, headers=mem["headers"]).status_code == 403

        # Moderator sees active mute & deletes spam message
        mutes = client.get(f"/api/chat/rooms/{rid}/mutes", headers=cap["headers"]).json()
        assert len(mutes) == 1 and mutes[0]["user_id"] == mem["id"]
        assert client.delete(f"/api/chat/rooms/{rid}/messages/{m1.json()['id']}", headers=cap["headers"]).status_code == 204

        # Moderator unmutes user -> can chat again
        assert client.delete(f"/api/chat/rooms/{rid}/mutes/{mem['id']}", headers=cap["headers"]).status_code == 204
        assert client.post(f"/api/chat/rooms/{rid}/messages", json={"content": "sudah aman"}, headers=mem["headers"]).status_code == 201


def test_email_verification_uses_gmail_smtp_and_strips_app_password_spaces(monkeypatch):
    import re
    import smtplib

    captured = {"starttls": False, "login": None, "message": None, "init": None}

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            captured["init"] = (host, port, timeout)

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def ehlo(self):
            pass

        def starttls(self):
            captured["starttls"] = True

        def login(self, user, password):
            captured["login"] = (user, password)

        def send_message(self, msg):
            captured["message"] = msg

    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USER", "battlehub.sender@gmail.com")
    monkeypatch.setenv("SMTP_PASSWORD", "abcd efgh ijkl mnop")
    monkeypatch.setenv("SMTP_FROM", "")
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)

    client, _sf = make_strict_env()
    with client:
        user = signup(client, "gmail_user")
        req = client.post("/api/auth/email/request-verification", headers=user["headers"])
        assert req.status_code == 200, req.text
        data = req.json()
        assert data["dev_code"] is None
        assert "gmail_user@mail.com" in data["message"]

        assert captured["init"] == ("smtp.gmail.com", 587, 15)
        assert captured["starttls"] is True
        assert captured["login"] == ("battlehub.sender@gmail.com", "abcdefghijklmnop")

        msg = captured["message"]
        assert msg is not None
        assert msg["To"] == "gmail_user@mail.com"
        assert "BattleHub" in msg["Subject"]
        match = re.search(r"\b(\d{6})\b", msg["Subject"])
        assert match is not None
        code = match.group(1)

        # Multipart text + html
        payloads = msg.get_payload()
        assert isinstance(payloads, list) and len(payloads) == 2
        assert code in payloads[0].get_content()
        assert code in payloads[1].get_content()

        ver = client.post("/api/auth/email/verify", json={"code": code}, headers=user["headers"])
        assert ver.status_code == 200, ver.text
        assert client.get("/api/auth/me", headers=user["headers"]).json()["email_verified"] is True
