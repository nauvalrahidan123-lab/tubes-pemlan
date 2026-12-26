from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models  # noqa: F401
from ai_evaluator.checks import registration_checks
from ai_evaluator.mock_evaluator import MockAIEvaluator
from business_logic.exceptions import InvalidInputError
from business_logic.formats import get_format
from business_logic.formats.implementations import SingleEliminationFormat
from business_logic.rate_limiter import SlidingWindowRateLimiter
from business_logic.scoring.base import ScoreEntry
from business_logic.scoring.strategies import RoundScoring
from data_access.repository import TournamentRepository
from database import Base
from main import create_app
from models import User
from realtime.publisher import InMemoryPublisher
from retry_fallback.event_log import InMemoryEventLogger
from retry_fallback.policy import RetryPolicy
from security import create_access_token, hash_password

PASSWORD = "Passw0rdOk"


def make_env(rate_limiter=None, internal_api_key="test-internal-key"):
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
    publisher = InMemoryPublisher()
    app = create_app(
        session_factory,
        evaluator=MockAIEvaluator(),
        retry_policy=RetryPolicy(base_delay=0),
        event_logger=InMemoryEventLogger(),
        publisher=publisher,
        internal_api_key=internal_api_key,
        rate_limiter=rate_limiter,
    )
    client = TestClient(app, raise_server_exceptions=False)
    return client, session_factory, publisher


@pytest.fixture
def env():
    client, session_factory, publisher = make_env()
    with client:
        yield client, session_factory, publisher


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
    return {
        "id": r.json()["id"],
        "username": username,
        "email": email,
        "headers": {"Authorization": f"Bearer {token}"},
    }


def create_admin(client, session_factory, username="superadmin"):
    email = f"{username}@mail.com"
    db = session_factory()
    try:
        user = User(
            username=username,
            email=email,
            password_hash=hash_password(PASSWORD),
            role="admin",
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        uid = user.id
    finally:
        db.close()
    token = client.post(
        "/api/auth/login", json={"email": email, "password": PASSWORD}
    ).json()["access_token"]
    client.cookies.clear()
    return {"id": uid, "username": username, "headers": {"Authorization": f"Bearer {token}"}}


def make_game(client, org, **overrides):
    body = {
        "name": "Tekken Test",
        "participant_type": "individual",
        "team_size": 1,
        "scoring_type": "win_loss",
        "default_best_of": 1,
    }
    body.update(overrides)
    r = client.post("/api/games", json=body, headers=org["headers"])
    assert r.status_code == 201, r.text
    return r.json()


def make_tournament(client, org, game, **overrides):
    body = {
        "name": "Cup AB",
        "game_id": game["id"],
        "format": "single_elimination",
        "max_participants": 8,
    }
    body.update(overrides)
    r = client.post("/api/tournaments", json=body, headers=org["headers"])
    assert r.status_code == 201, r.text
    return r.json()


def test_a3_token_privacy_dashboard_rbac_and_expired_optional_jwt(env):
    client, session_factory, _ = env
    org = signup(client, "org1", "organizer")
    admin = create_admin(client, session_factory)
    p1 = signup(client, "player1")
    p2 = signup(client, "player2")
    game = make_game(client, org)
    t = make_tournament(client, org, game)
    tid = t["id"]
    client.post(f"/api/tournaments/{tid}/status", json={"status": "open"}, headers=org["headers"])
    reg = client.post(f"/api/tournaments/{tid}/register", headers=p1["headers"]).json()

    # Guest & other player cannot see UUID token, participant_name is enriched
    guest_regs = client.get(f"/api/tournaments/{tid}/registrations").json()
    assert guest_regs[0]["token"] is None
    assert guest_regs[0]["participant_name"] == "player1"

    p2_regs = client.get(f"/api/tournaments/{tid}/registrations", headers=p2["headers"]).json()
    assert p2_regs[0]["token"] is None

    # Owner, organizer, admin DO see UUID token
    for viewer in (p1, org, admin):
        regs = client.get(f"/api/tournaments/{tid}/registrations", headers=viewer["headers"]).json()
        assert regs[0]["token"] == reg["token"]

    # Dashboard: tamu 401, user hanya turnamen sendiri, admin seluruh platform
    assert client.get("/api/dashboard").status_code == 401
    assert client.get("/api/dashboard", headers=p1["headers"]).json()["tournaments"] == 0
    assert client.get("/api/dashboard", headers=org["headers"]).json()["tournaments"] == 1
    assert client.get("/api/dashboard", headers=admin["headers"]).json()["users"] >= 4
    # Ringkasan audit seluruh platform tetap khusus admin
    assert client.get("/api/audit/summary", headers=org["headers"]).status_code == 403
    summary = client.get("/api/audit/summary", headers=admin["headers"]).json()
    assert summary["total_requests"] >= 5 and summary["unique_ips"] >= 1

    # Expired / tampered Bearer JWT on public routes succeeds as Guest (not 401)
    bad_hdr = {"Authorization": f"Bearer {create_access_token(p1['id'])}tampered"}
    assert client.get("/api/posts", headers=bad_hdr).status_code == 200
    assert client.get(f"/api/tournaments/{tid}", headers=bad_hdr).status_code == 200
    assert client.get(f"/api/tournaments/{tid}/registrations", headers=bad_hdr).status_code == 200


def test_a4_rate_limit_change_password_moderation_and_user_status():
    limiter = SlidingWindowRateLimiter()
    client, session_factory, _ = make_env(rate_limiter=limiter)
    with client:
        # Register rate limit: 5/60s per IP
        for i in range(5):
            r = client.post(
                "/api/auth/register",
                json={"username": f"rluser{i}", "email": f"rl{i}@mail.com", "password": PASSWORD},
            )
            assert r.status_code == 201
        r6 = client.post(
            "/api/auth/register",
            json={"username": "rluser5", "email": "rl5@mail.com", "password": PASSWORD},
        )
        assert r6.status_code == 429

        # Login rate limit: 10/60s per IP+email
        for _ in range(10):
            r = client.post(
                "/api/auth/login", json={"email": "rl0@mail.com", "password": "wrong"}
            )
            assert r.status_code == 401
        assert (
            client.post(
                "/api/auth/login", json={"email": "rl0@mail.com", "password": "wrong"}
            ).status_code
            == 429
        )

        # Change password
        tok = client.post(
            "/api/auth/login", json={"email": "rl1@mail.com", "password": PASSWORD}
        ).json()["access_token"]
        hdr = {"Authorization": f"Bearer {tok}"}
        assert (
            client.post(
                "/api/auth/change-password",
                json={"current_password": "wrong", "new_password": "NewPassword1"},
                headers=hdr,
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/api/auth/change-password",
                json={"current_password": PASSWORD, "new_password": "weak"},
                headers=hdr,
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/auth/change-password",
                json={"current_password": PASSWORD, "new_password": PASSWORD},
                headers=hdr,
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/auth/change-password",
                json={"current_password": PASSWORD, "new_password": "NewPassword1"},
                headers=hdr,
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/auth/login", json={"email": "rl1@mail.com", "password": "NewPassword1"}
            ).status_code
            == 200
        )

        # Admin moderation & user deactivation
        admin = create_admin(client, session_factory)
        target_id = client.get("/api/auth/me", headers=hdr).json()["id"]
        post = client.post("/api/posts", json={"content": "Spam post"}, headers=hdr).json()
        cmt = client.post(
            f"/api/posts/{post['id']}/comments", json={"content": "Spam comment"}, headers=hdr
        ).json()
        assert (
            client.delete(
                f"/api/posts/{post['id']}/comments/{cmt['id']}", headers=admin["headers"]
            ).status_code
            == 204
        )
        assert client.delete(f"/api/posts/{post['id']}", headers=admin["headers"]).status_code == 204
        logs = client.get("/api/audit/history?limit=20", headers=admin["headers"]).json()
        actions = [lg.get("action") or "" for lg in logs]
        assert any(a.startswith("DELETE_COMMENT_ADMIN") for a in actions)
        assert any(a.startswith("DELETE_POST_ADMIN") for a in actions)

        # Self-deactivation blocked, non-admin blocked
        assert (
            client.patch(
                f"/api/admin/users/{admin['id']}/status",
                json={"is_active": False},
                headers=admin["headers"],
            ).status_code
            == 409
        )
        assert (
            client.patch(
                f"/api/admin/users/{target_id}/status",
                json={"is_active": False},
                headers=hdr,
            ).status_code
            == 403
        )
        # Deactivate -> active session/JWT revoked (401) & login returns 403
        assert (
            client.patch(
                f"/api/admin/users/{target_id}/status",
                json={"is_active": False},
                headers=admin["headers"],
            ).status_code
            == 200
        )
        assert client.get("/api/auth/me", headers=hdr).status_code == 401
        assert (
            client.post(
                "/api/auth/login", json={"email": "rl1@mail.com", "password": "NewPassword1"}
            ).status_code
            == 403
        )
        # Reactivate -> old session remains revoked (401), new login works (200)
        assert (
            client.patch(
                f"/api/admin/users/{target_id}/status",
                json={"is_active": True},
                headers=admin["headers"],
            ).status_code
            == 200
        )
        assert client.get("/api/auth/me", headers=hdr).status_code == 401
        new_login = client.post(
            "/api/auth/login", json={"email": "rl1@mail.com", "password": "NewPassword1"}
        )
        assert new_login.status_code == 200
        new_hdr = {"Authorization": f"Bearer {new_login.json()['access_token']}"}
        client.cookies.clear()
        assert client.get("/api/auth/me", headers=new_hdr).status_code == 200


def test_b1_cancel_tournament_schedule_readonly_chat_and_admin_override(env):
    client, session_factory, _ = env
    org = signup(client, "org1", "organizer")
    admin = create_admin(client, session_factory)
    p1 = signup(client, "player1")
    p2 = signup(client, "player2")
    game = make_game(client, org)

    now = datetime.now(timezone.utc)
    start_at = (now + timedelta(days=2)).isoformat()
    close_at = (now + timedelta(days=1)).isoformat()
    # Invalid schedule (close > start)
    bad = client.post(
        "/api/tournaments",
        json={
            "name": "Bad Schedule",
            "game_id": game["id"],
            "format": "single_elimination",
            "max_participants": 8,
            "start_at": close_at,
            "registration_close_at": start_at,
        },
        headers=org["headers"],
    )
    assert bad.status_code == 422

    t = make_tournament(client, org, game, start_at=start_at, registration_close_at=close_at)
    tid = t["id"]
    assert t["start_at"] is not None and t["registration_close_at"] is not None

    client.post(f"/api/tournaments/{tid}/status", json={"status": "open"}, headers=org["headers"])
    client.post(f"/api/tournaments/{tid}/register", headers=p1["headers"])
    client.post(f"/api/tournaments/{tid}/register", headers=p2["headers"])
    assert client.post(f"/api/tournaments/{tid}/start", headers=admin["headers"]).status_code == 200

    # Cancel requires reason (5-300 char)
    assert (
        client.post(
            f"/api/tournaments/{tid}/status",
            json={"status": "cancelled", "reason": "no"},
            headers=admin["headers"],
        ).status_code
        == 422
    )
    cancel = client.post(
        f"/api/tournaments/{tid}/status",
        json={"status": "cancelled", "reason": "Server gangguan berkepanjangan"},
        headers=admin["headers"],
    )
    assert cancel.status_code == 200 and cancel.json()["status"] == "cancelled"

    # Further transition blocked
    assert (
        client.post(
            f"/api/tournaments/{tid}/status",
            json={"status": "finished"},
            headers=admin["headers"],
        ).status_code
        == 409
    )

    # Participants notified
    notifs = client.get("/api/notifications", headers=p1["headers"]).json()
    assert any("dibatalkan" in n["message"].lower() for n in notifs)

    # Tournament chat & match chat are read-only
    t_room = client.post(
        "/api/chat/rooms",
        json={"room_type": "tournament", "tournament_id": tid},
        headers=p1["headers"],
    ).json()
    assert t_room["is_read_only"] is True
    assert (
        client.post(
            f"/api/chat/rooms/{t_room['id']}/messages",
            json={"content": "halo"},
            headers=p1["headers"],
        ).status_code
        == 409
    )

    match = client.get(f"/api/tournaments/{tid}/matches").json()[0]
    m_room = client.post(
        "/api/chat/rooms",
        json={"room_type": "match", "match_id": match["id"]},
        headers=p1["headers"],
    ).json()
    assert m_room["is_read_only"] is True
    assert (
        client.post(
            f"/api/chat/rooms/{m_room['id']}/messages",
            json={"content": "halo"},
            headers=p1["headers"],
        ).status_code
        == 409
    )

    # Audit logs contain admin_override: True
    logs = client.get("/api/audit/history?limit=50", headers=admin["headers"]).json()
    start_log = [lg for lg in logs if (lg.get("action") or "").startswith(f"START_TOURNAMENT tournament={tid}")][0]
    cancel_log = [lg for lg in logs if (lg.get("action") or "").startswith(f"CHANGE_STATUS tournament={tid} status=cancelled")][0]
    assert start_log["details"]["admin_override"] is True
    assert cancel_log["details"]["admin_override"] is True
    assert cancel_log["details"]["reason"] == "Server gangguan berkepanjangan"


def test_b2_team_invite_transfer_delete_and_open_roster_guard(env):
    client, session_factory, _ = env
    org = signup(client, "org1", "organizer")
    game = make_game(client, org, name="MLBB AB", participant_type="team", team_size=2)
    cap = signup(client, "cap1")
    mem = signup(client, "mem1")
    sub = signup(client, "sub1")

    team = client.post(
        "/api/teams",
        json={"name": "Alpha Squad", "tag": "ALP", "game_id": game["id"]},
        headers=cap["headers"],
    ).json()
    assert team["invite_code"] and len(team["invite_code"]) == 8

    # Join via invite code (case-insensitive)
    assert (
        client.post(
            "/api/teams/join", json={"invite_code": "ZZZZ9999"}, headers=mem["headers"]
        ).status_code
        == 404
    )
    j = client.post(
        "/api/teams/join",
        json={"invite_code": team["invite_code"].lower()},
        headers=mem["headers"],
    )
    assert j.status_code == 201 and j.json()["member_count"] == 2
    # Kode sekali pakai: kode lama langsung tidak berlaku, kode baru ada di tangan kapten
    assert (
        client.post(
            "/api/teams/join", json={"invite_code": team["invite_code"]}, headers=sub["headers"]
        ).status_code
        == 404
    )
    new_code = client.get(f"/api/teams/{team['id']}", headers=cap["headers"]).json()["invite_code"]
    assert new_code != team["invite_code"]
    assert (
        client.post(
            "/api/teams/join", json={"invite_code": new_code}, headers=mem["headers"]
        ).status_code
        == 409
    )

    # Register in open tournament -> roster guard blocks dropping below team_size even while open
    t = make_tournament(client, org, game)
    tid = t["id"]
    client.post(f"/api/tournaments/{tid}/status", json={"status": "open"}, headers=org["headers"])
    assert (
        client.post(
            f"/api/tournaments/{tid}/register",
            json={"team_id": team["id"]},
            headers=cap["headers"],
        ).status_code
        == 201
    )
    assert client.post(f"/api/teams/{team['id']}/leave", headers=mem["headers"]).status_code == 409
    assert client.delete(f"/api/teams/{team['id']}", headers=cap["headers"]).status_code == 409

    # Add sub, transfer leader
    assert client.post(
        "/api/teams/join", json={"invite_code": new_code}, headers=sub["headers"]
    ).status_code == 201
    assert (
        client.post(
            f"/api/teams/{team['id']}/transfer-leader",
            json={"new_leader_id": mem["id"]},
            headers=sub["headers"],
        ).status_code
        == 403
    )
    tr = client.post(
        f"/api/teams/{team['id']}/transfer-leader",
        json={"new_leader_id": mem["id"]},
        headers=cap["headers"],
    )
    assert tr.status_code == 200 and tr.json()["leader_id"] == mem["id"]

    # Idle team can be deleted cleanly
    idle = client.post(
        "/api/teams",
        json={"name": "Idle Squad", "tag": "IDL", "game_id": game["id"]},
        headers=sub["headers"],
    ).json()
    assert client.delete(f"/api/teams/{idle['id']}", headers=sub["headers"]).status_code == 204
    assert client.get(f"/api/teams/{idle['id']}").status_code == 404

    # Repository lock helper works on SQLite
    db = session_factory()
    try:
        assert TournamentRepository(db).get_tournament_for_update(tid) is not None
    finally:
        db.close()


def test_b3_anti_overwrite_confirm_dispute_reject_walkover_and_live_stats(env):
    client, session_factory, publisher = env
    org = signup(client, "org1", "organizer")
    admin = create_admin(client, session_factory)
    game = make_game(client, org)
    t = make_tournament(client, org, game, format="single_elimination")
    tid = t["id"]
    client.post(f"/api/tournaments/{tid}/status", json={"status": "open"}, headers=org["headers"])
    players = [signup(client, f"pl{i}") for i in range(1, 5)]
    hdr_by_id = {p["id"]: p["headers"] for p in players}
    for p in players:
        client.post(f"/api/tournaments/{tid}/register", headers=p["headers"])
    client.post(f"/api/tournaments/{tid}/start", headers=org["headers"])

    matches = client.get(f"/api/tournaments/{tid}/matches").json()
    m1 = [m for m in matches if m["round_number"] == 1 and m["match_number"] == 1][0]
    m2 = [m for m in matches if m["round_number"] == 1 and m["match_number"] == 2][0]

    # Same side cannot overwrite pending report
    assert (
        client.post(
            f"/api/matches/{m1['id']}/result",
            json={"score_p1": 2, "score_p2": 0},
            headers=hdr_by_id[m1["player1_id"]],
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/matches/{m1['id']}/result",
            json={"score_p1": 2, "score_p2": 1},
            headers=hdr_by_id[m1["player1_id"]],
        ).status_code
        == 409
    )

    # Confirm endpoint blocks self-confirm, opponent confirm succeeds
    assert (
        client.post(
            f"/api/matches/{m1['id']}/confirm", headers=hdr_by_id[m1["player1_id"]]
        ).status_code
        == 409
    )
    conf = client.post(f"/api/matches/{m1['id']}/confirm", headers=hdr_by_id[m1["player2_id"]])
    assert conf.status_code == 200 and conf.json()["details"]["confirmed"] is True

    # Opponent submits DIFFERENT score on m2 -> disputed, blocks verify, live-stats counts it
    client.post(
        f"/api/matches/{m2['id']}/result",
        json={"score_p1": 2, "score_p2": 0},
        headers=hdr_by_id[m2["player1_id"]],
    )
    disp = client.post(
        f"/api/matches/{m2['id']}/result",
        json={"score_p1": 0, "score_p2": 2},
        headers=hdr_by_id[m2["player2_id"]],
    )
    assert disp.status_code == 201 and disp.json()["details"]["dispute"] is True
    assert client.post(f"/api/matches/{m2['id']}/verify", headers=org["headers"]).status_code == 409

    stats = client.get(
        "/internal/live-stats", headers={"X-Internal-Key": "test-internal-key"}
    ).json()
    assert stats["matches_by_status"]["disputed"] == 1
    assert stats["live_matches"] == 3  # m1 reported + m2 disputed + final pending

    # Reject disputed report -> back to pending
    rej = client.post(
        f"/api/matches/{m2['id']}/reject",
        json={"reason": "Bukti kedua pihak tidak terbaca"},
        headers=admin["headers"],
    )
    assert rej.status_code == 200 and rej.json()["status"] == "pending"

    # Walkover on m2 -> verified with walkover flag & advances winner
    wo = client.post(
        f"/api/matches/{m2['id']}/walkover",
        json={"winner_id": m2["player2_id"], "reason": "Lawan tidak hadir 15 menit"},
        headers=admin["headers"],
    )
    assert wo.status_code == 200 and wo.json()["winner_id"] == m2["player2_id"]
    assert wo.json()["status"] == "verified"

    # Verify m1 then correct winner -> emits winner_changed & evicted_participant_id
    client.post(f"/api/matches/{m1['id']}/verify", headers=org["headers"])
    corr = client.patch(
        f"/api/matches/{m1['id']}/score",
        json={"score_p1": 0, "score_p2": 2, "reason": "Koreksi skor final"},
        headers=org["headers"],
    )
    assert corr.status_code == 200
    assert any(
        ev["event"] == "tournament_update"
        and ev["payload"].get("reason") == "score_corrected"
        and ev["payload"].get("winner_changed") is True
        and ev["payload"].get("evicted_participant_id") == m1["player1_id"]
        for ev in publisher.events
    )


def test_b4_round_scoring_fold_seeding_br_rounds_wins_and_team_ai(env):
    # 1. RoundScoring Bo3 allow_draw allows 1-1, rejects 2-2 & 3-3
    rs = RoundScoring(best_of=3, allow_draw=True)
    assert rs.compute_points([ScoreEntry(1, 1), ScoreEntry(2, 1)]) == {1: 1, 2: 1}
    with pytest.raises(InvalidInputError):
        rs.compute_points([ScoreEntry(1, 2), ScoreEntry(2, 2)])
    with pytest.raises(InvalidInputError):
        rs.compute_points([ScoreEntry(1, 3), ScoreEntry(2, 3)])

    # 2. SE fold seeding distributes byes across top & bottom halves
    r1_5 = [p for p in SingleEliminationFormat().generate_matches([1, 2, 3, 4, 5]) if p.round_number == 1]
    assert (r1_5[0].player1_id, r1_5[0].player2_id) == (1, None)  # top half bye
    assert (r1_5[2].player1_id, r1_5[2].player2_id) == (2, None)  # bottom half bye
    assert (r1_5[3].player1_id, r1_5[3].player2_id) == (3, None)  # bottom half bye
    assert len(get_format("battle_royale_points", total_rounds=5).generate_matches([1, 2])) == 5

    # 3. AI Evaluator team registration checks
    ok_checks = registration_checks(
        {
            "is_team": True,
            "team_name": "Garuda",
            "leader_email": "cap@mail.com",
            "member_count": 5,
            "team_size": 5,
            "in_game_id": "GRD#01",
        }
    )
    assert all(passed for passed, _ in ok_checks)

    # 4. Dynamic BR total_rounds + BR wins & bye exclusion
    client, _, _ = env
    org = signup(client, "org1", "organizer")
    br_game = make_game(
        client,
        org,
        name="PUBG AB",
        scoring_type="battle_royale_points",
        points_config={"placement": [12, 9, 6], "per_kill": 1},
    )
    assert (
        client.post(
            "/api/tournaments",
            json={
                "name": "Bad BR",
                "game_id": br_game["id"],
                "format": "battle_royale_points",
                "max_participants": 8,
                "total_rounds": 15,
            },
            headers=org["headers"],
        ).status_code
        == 422
    )
    br_t = make_tournament(client, org, br_game, format="battle_royale_points", total_rounds=4)
    tid = br_t["id"]
    p1 = signup(client, "br1")
    p2 = signup(client, "br2")
    p3 = signup(client, "br3")
    client.post(f"/api/tournaments/{tid}/status", json={"status": "open"}, headers=org["headers"])
    for p in (p1, p2, p3):
        client.post(f"/api/tournaments/{tid}/register", headers=p["headers"])
    assert client.post(f"/api/tournaments/{tid}/start", headers=org["headers"]).status_code == 200

    matches = client.get(f"/api/tournaments/{tid}/matches").json()
    assert len(matches) == 4
    regs = client.get(f"/api/tournaments/{tid}/registrations").json()
    active_map = {r["user_id"]: r["is_active"] for r in regs}
    assert active_map[p1["id"]] is True and active_map[p2["id"]] is True
    assert active_map[p3["id"]] is True

    # Record round 1 with all active participants (p1, p2, p3)
    assert (
        client.post(
            f"/api/matches/{matches[0]['id']}/placements",
            json={
                "entries": [
                    {"participant_id": p1["id"], "placement": 1, "kills": 3},
                    {"participant_id": p2["id"], "placement": 2, "kills": 1},
                    {"participant_id": p3["id"], "placement": 3, "kills": 0},
                ]
            },
            headers=org["headers"],
        ).status_code
        == 200
    )
    assert client.get(f"/api/users/{p1['id']}").json()["wins"] == 1
    assert client.get(f"/api/users/{p2['id']}").json()["wins"] == 0

    # Bye win in SE does NOT count toward profile wins
    se_game = make_game(client, org, name="Chess Bye")
    se_t = make_tournament(client, org, se_game, format="single_elimination")
    client.post(f"/api/tournaments/{se_t['id']}/status", json={"status": "open"}, headers=org["headers"])
    for p in (p1, p2, p3):
        client.post(f"/api/tournaments/{se_t['id']}/register", headers=p["headers"])
    client.post(f"/api/tournaments/{se_t['id']}/start", headers=org["headers"])
    assert client.get(f"/api/users/{p1['id']}").json()["wins"] == 1  # bye ignored
