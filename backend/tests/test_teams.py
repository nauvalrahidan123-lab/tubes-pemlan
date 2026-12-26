import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models  # noqa: F401
from ai_evaluator.mock_evaluator import MockAIEvaluator
from database import Base
from main import create_app
from models import Game, Registration, Team, TeamMember, Tournament, User
from realtime.publisher import InMemoryPublisher
from retry_fallback.event_log import InMemoryEventLogger
from retry_fallback.policy import RetryPolicy
from security import hash_password

PASSWORD = "Passw0rdOk"


def make_env():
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
        "name": "Valorant",
        "participant_type": "team",
        "team_size": 2,
        "scoring_type": "win_loss",
        "default_best_of": 1,
    }
    body.update(overrides)
    r = client.post("/api/games", json=body, headers=org["headers"])
    assert r.status_code == 201, r.text
    return r.json()


def make_tournament(client, org, game, fmt="single_elimination", name="Team Cup", slots=8):
    r = client.post(
        "/api/tournaments",
        headers=org["headers"],
        json={"name": name, "game_id": game["id"], "format": fmt, "max_participants": slots},
    )
    assert r.status_code == 201, r.text
    return r.json()


def create_team_with_members(client, game_id, name, tag, leader, extra_members=()):
    r = client.post(
        "/api/teams",
        json={"name": name, "tag": tag, "game_id": game_id, "description": f"Squad {name}"},
        headers=leader["headers"],
    )
    assert r.status_code == 201, r.text
    team = r.json()
    for m in extra_members:
        rm = client.post(
            f"/api/teams/{team['id']}/invitations",
            json={"username": m["username"]},
            headers=leader["headers"],
        )
        assert rm.status_code == 201, rm.text
        acc = client.post(f"/api/teams/{team['id']}/invitation/accept", headers=m["headers"])
        assert acc.status_code == 200, acc.text
    return team


# ---------- DB constraints ----------
def test_registration_xor_constraint(env):
    _, session_factory, _ = env
    db = session_factory()
    try:
        org = User(username="org_db", email="org_db@mail.com", password_hash="x", role="organizer")
        p1 = User(username="p1_db", email="p1_db@mail.com", password_hash="x")
        game = Game(name="MLBB DB", participant_type="team", team_size=2, scoring_type="win_loss")
        db.add_all([org, p1, game])
        db.commit()

        team = Team(name="Alpha", tag="ALP", game_id=game.id, leader_id=p1.id)
        t = Tournament(name="Cup DB", game_id=game.id, organizer_id=org.id, format="single_elimination")
        db.add_all([team, t])
        db.commit()

        # Both set -> rejected
        db.add(Registration(tournament_id=t.id, user_id=p1.id, team_id=team.id))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Both NULL -> rejected
        db.add(Registration(tournament_id=t.id, user_id=None, team_id=None))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Only team_id set -> allowed
        db.add(Registration(tournament_id=t.id, user_id=None, team_id=team.id))
        db.commit()

        # Duplicate team registration -> rejected
        db.add(Registration(tournament_id=t.id, user_id=None, team_id=team.id))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
    finally:
        db.close()


def test_team_and_member_constraints(env):
    _, session_factory, _ = env
    db = session_factory()
    try:
        p1 = User(username="cap1", email="cap1@mail.com", password_hash="x")
        game = Game(name="CS2 DB", participant_type="team", team_size=2, scoring_type="win_loss")
        db.add_all([p1, game])
        db.commit()

        t1 = Team(name="Phoenix", tag="PHX", game_id=game.id, leader_id=p1.id)
        db.add(t1)
        db.commit()

        # Duplicate (game_id, name)
        db.add(Team(name="Phoenix", tag="PX2", game_id=game.id, leader_id=p1.id))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Invalid role on team_members
        db.add(TeamMember(team_id=t1.id, user_id=p1.id, role="captain"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
    finally:
        db.close()


# ---------- Team CRUD & membership ----------
def test_team_crud_and_membership(env):
    client, _, publisher = env
    org = signup(client, "org1", "organizer")
    game = make_game(client, org)
    game2 = make_game(client, org, name="Dota 2")
    leader = signup(client, "leader1")
    m1 = signup(client, "member1")
    other = signup(client, "other1")

    # Validation errors -> 422
    assert client.post(
        "/api/teams",
        json={"name": "ab", "tag": "AB", "game_id": game["id"]},
        headers=leader["headers"],
    ).status_code == 422
    assert client.post(
        "/api/teams",
        json={"name": "Valid Name", "tag": "A", "game_id": game["id"]},
        headers=leader["headers"],
    ).status_code == 422
    assert client.post(
        "/api/teams",
        json={"name": "Valid Name", "tag": "VN", "game_id": 0},
        headers=leader["headers"],
    ).status_code == 422

    # Create team -> 201, creator is leader
    r = client.post(
        "/api/teams",
        json={"name": "Garuda Squad", "tag": "GRD", "game_id": game["id"], "description": "Pro team"},
        headers=leader["headers"],
    )
    assert r.status_code == 201, r.text
    team = r.json()
    assert team["leader_id"] == leader["id"]
    assert team["member_count"] == 1
    assert team["members"][0]["user_id"] == leader["id"]
    assert team["members"][0]["role"] == "leader"

    # Duplicate name in same game -> 409
    assert client.post(
        "/api/teams",
        json={"name": "garuda squad", "tag": "GR2", "game_id": game["id"]},
        headers=other["headers"],
    ).status_code == 409

    # Same name in different game -> 201
    assert client.post(
        "/api/teams",
        json={"name": "Garuda Squad", "tag": "GRD", "game_id": game2["id"]},
        headers=other["headers"],
    ).status_code == 201

    # Public list & filter by game_id & detail
    assert len(client.get("/api/teams").json()) == 2
    assert len(client.get(f"/api/teams?game_id={game['id']}").json()) == 1
    assert client.get(f"/api/teams/{team['id']}").status_code == 200
    assert client.get("/api/teams/999").status_code == 404

    # Add member by username -> non-leader 403, missing user 404, ok 201 + notification, dup 409
    assert client.post(
        f"/api/teams/{team['id']}/invitations",
        json={"username": m1["username"]},
        headers=other["headers"],
    ).status_code == 403
    assert client.post(
        f"/api/teams/{team['id']}/invitations",
        json={"username": "nobody_here"},
        headers=leader["headers"],
    ).status_code == 404
    rm = client.post(
        f"/api/teams/{team['id']}/invitations",
        json={"username": m1["username"]},
        headers=leader["headers"],
    )
    assert rm.status_code == 201, rm.text
    assert rm.json()["user_id"] == m1["id"]
    accept = f"/api/teams/{team['id']}/invitation/accept"
    assert client.post(accept, headers=other["headers"]).status_code == 404
    assert any(
        ev["event"] == "notification" and f"user:{m1['id']}" in ev["rooms"]
        for ev in publisher.events
    )
    assert client.post(accept, headers=m1["headers"]).status_code == 200
    assert client.post(
        f"/api/teams/{team['id']}/invitations",
        json={"username": m1["username"]},
        headers=leader["headers"],
    ).status_code == 409

    # Non-leader cannot kick another member; leader cannot leave or kick self
    assert client.delete(
        f"/api/teams/{team['id']}/members/{leader['id']}",
        headers=m1["headers"],
    ).status_code == 403
    assert client.post(f"/api/teams/{team['id']}/leave", headers=leader["headers"]).status_code == 409
    assert client.delete(
        f"/api/teams/{team['id']}/members/{leader['id']}",
        headers=leader["headers"],
    ).status_code == 409

    # Member leaves voluntarily -> 204
    assert client.post(f"/api/teams/{team['id']}/leave", headers=m1["headers"]).status_code == 204
    assert client.get(f"/api/teams/{team['id']}").json()["member_count"] == 1

    # Re-add and kick by leader -> 204
    assert client.post(
        f"/api/teams/{team['id']}/invitations",
        json={"username": m1["username"]},
        headers=leader["headers"],
    ).status_code == 201
    assert client.post(accept, headers=m1["headers"]).status_code == 200
    assert client.delete(
        f"/api/teams/{team['id']}/members/{m1['id']}",
        headers=leader["headers"],
    ).status_code == 204


def test_roster_guard_during_active_tournament(env):
    client, _, _ = env
    org = signup(client, "org1", "organizer")
    game = make_game(client, org, team_size=2)
    t = make_tournament(client, org, game)
    client.post(f"/api/tournaments/{t['id']}/status", json={"status": "open"}, headers=org["headers"])

    cap = signup(client, "cap1")
    mem = signup(client, "mem1")
    sub = signup(client, "sub1")
    team = create_team_with_members(client, game["id"], "Guard Team", "GRD", cap, [mem, sub])

    assert client.post(
        f"/api/tournaments/{t['id']}/register",
        json={"team_id": team["id"]},
        headers=cap["headers"],
    ).status_code == 201

    # Removing substitute (3 -> 2 == team_size) succeeds while registered in open tournament
    assert client.delete(
        f"/api/teams/{team['id']}/members/{sub['id']}",
        headers=cap["headers"],
    ).status_code == 204

    # Removing core member (2 -> 1 < team_size) blocked for both leave and kick
    assert client.post(f"/api/teams/{team['id']}/leave", headers=mem["headers"]).status_code == 409
    assert client.delete(
        f"/api/teams/{team['id']}/members/{mem['id']}",
        headers=cap["headers"],
    ).status_code == 409


# ---------- Team tournament registration rules ----------
def test_team_registration_rules(env):
    client, session_factory, _ = env
    org = signup(client, "org1", "organizer")
    admin = create_admin(client, session_factory)

    team_game = make_game(client, org, name="MLBB", participant_type="team", team_size=2)
    other_team_game = make_game(client, org, name="Dota", participant_type="team", team_size=2)
    indiv_game = make_game(client, org, name="Tekken", participant_type="individual", team_size=1)

    t_team = make_tournament(client, org, team_game, name="MLBB Cup")
    t_indiv = make_tournament(client, org, indiv_game, name="Tekken Cup")
    client.post(f"/api/tournaments/{t_team['id']}/status", json={"status": "open"}, headers=org["headers"])
    client.post(f"/api/tournaments/{t_indiv['id']}/status", json={"status": "open"}, headers=org["headers"])

    p = [signup(client, f"usr{i}") for i in range(1, 8)]

    # Admin cannot register individually
    assert client.post(
        f"/api/tournaments/{t_indiv['id']}/register", headers=admin["headers"]
    ).status_code == 403

    # Team with admin member cannot register
    admin_team = create_team_with_members(client, team_game["id"], "Admin Squad", "ADM", admin, [p[0]])
    assert client.post(
        f"/api/tournaments/{t_team['id']}/register",
        json={"team_id": admin_team["id"]},
        headers=admin["headers"],
    ).status_code == 403

    # Cross-type rejections
    valid_team = create_team_with_members(client, team_game["id"], "Alpha", "ALP", p[0], [p[1]])
    assert client.post(
        f"/api/tournaments/{t_indiv['id']}/register",
        json={"team_id": valid_team["id"]},
        headers=p[0]["headers"],
    ).status_code == 409
    assert client.post(
        f"/api/tournaments/{t_team['id']}/register",
        headers=p[0]["headers"],
    ).status_code == 409

    # Wrong game
    wrong_game_team = create_team_with_members(client, other_team_game["id"], "Beta", "BET", p[2], [p[3]])
    assert client.post(
        f"/api/tournaments/{t_team['id']}/register",
        json={"team_id": wrong_game_team["id"]},
        headers=p[2]["headers"],
    ).status_code == 409

    # Non-leader cannot register
    assert client.post(
        f"/api/tournaments/{t_team['id']}/register",
        json={"team_id": valid_team["id"]},
        headers=p[1]["headers"],
    ).status_code == 403

    # Too few members (< team_size)
    small_team = create_team_with_members(client, team_game["id"], "Solo", "SOL", p[2])
    assert client.post(
        f"/api/tournaments/{t_team['id']}/register",
        json={"team_id": small_team["id"]},
        headers=p[2]["headers"],
    ).status_code == 409

    # Exactly team_size + 2 (4 members) succeeds
    sub_team = create_team_with_members(client, team_game["id"], "Full Roster", "FLR", p[2], p[3:6])
    r_ok = client.post(
        f"/api/tournaments/{t_team['id']}/register",
        json={"team_id": sub_team["id"], "in_game_id": "FullRoster#1"},
        headers=p[2]["headers"],
    )
    assert r_ok.status_code == 201, r_ok.text
    assert r_ok.json()["team_id"] == sub_team["id"]
    assert r_ok.json()["user_id"] is None

    # Anggota ke-5 (> team_size + 2) ditolak sejak undangan
    extra = client.post(
        f"/api/teams/{sub_team['id']}/invitations",
        json={"username": p[6]["username"]},
        headers=p[2]["headers"],
    )
    assert extra.status_code == 409, extra.text

    # Duplicate team registration -> 409
    assert client.post(
        f"/api/tournaments/{t_team['id']}/register",
        json={"team_id": sub_team["id"]},
        headers=p[2]["headers"],
    ).status_code == 409

    # Conflicting player already in registered team -> 409
    overlap_team = create_team_with_members(client, team_game["id"], "Overlap", "OVL", p[6], [p[3]])
    assert client.post(
        f"/api/tournaments/{t_team['id']}/register",
        json={"team_id": overlap_team["id"]},
        headers=p[6]["headers"],
    ).status_code == 409


# ---------- Full team SE flow, chat, AI eval, leaderboard, history ----------
def test_full_team_single_elimination_and_history(env):
    client, _, _ = env
    org = signup(client, "org1", "organizer")
    game = make_game(client, org, name="Valorant SE", team_size=2)
    t = make_tournament(client, org, game, fmt="single_elimination", name="Valo Cup")
    tid = t["id"]
    client.post(f"/api/tournaments/{tid}/status", json={"status": "open"}, headers=org["headers"])

    p = [signup(client, f"pl{i}") for i in range(1, 8)]
    t1 = create_team_with_members(client, game["id"], "Team One", "T01", p[0], [p[1]])
    t2 = create_team_with_members(client, game["id"], "Team Two", "T02", p[2], [p[3]])
    t3 = create_team_with_members(client, game["id"], "Team Three", "T03", p[4], [p[5]])
    outsider = p[6]

    regs = []
    for team, cap in ((t1, p[0]), (t2, p[2]), (t3, p[4])):
        r = client.post(
            f"/api/tournaments/{tid}/register",
            json={"team_id": team["id"], "in_game_id": f"{team['tag']}#99"},
            headers=cap["headers"],
        )
        assert r.status_code == 201, r.text
        regs.append(r.json())

    # AI Evaluator works for team registration
    ev = client.post(f"/api/registrations/{regs[0]['id']}/evaluate", headers=org["headers"])
    assert ev.status_code == 200, ev.text
    assert ev.json()["grade"] == "A"

    # Start tournament with 3 teams -> 1 bye match auto-verified
    start = client.post(f"/api/tournaments/{tid}/start", headers=org["headers"])
    assert start.status_code == 200, start.text

    matches = client.get(f"/api/tournaments/{tid}/matches").json()
    bye_match = [m for m in matches if m["round_number"] == 1 and m["status"] == "verified"][0]
    play_match = [m for m in matches if m["round_number"] == 1 and m["status"] == "pending"][0]
    final_match = [m for m in matches if m["round_number"] == 2][0]

    assert bye_match["winner_team_id"] == t1["id"]
    assert final_match["team1_id"] == t1["id"]
    assert final_match["status"] == "pending"
    assert play_match["team1_id"] == t2["id"] and play_match["team2_id"] == t3["id"]

    # Match chat works for team member, blocked for outsider
    assert client.post(
        f"/api/matches/{play_match['id']}/chat",
        json={"content": "GLHF!"},
        headers=p[3]["headers"],  # non-leader member of Team Two
    ).status_code == 201
    assert client.get(
        f"/api/matches/{play_match['id']}/chat",
        headers=outsider["headers"],
    ).status_code == 403

    # Outsider cannot report; non-leader member of Team Two can report
    assert client.post(
        f"/api/matches/{play_match['id']}/result",
        json={"score_p1": 1, "score_p2": 0},
        headers=outsider["headers"],
    ).status_code == 403
    rep = client.post(
        f"/api/matches/{play_match['id']}/result",
        json={"score_p1": 1, "score_p2": 0, "evidence_url": "https://example.com/win.png"},
        headers=p[3]["headers"],
    )
    assert rep.status_code == 201, rep.text

    # Verify advances Team Two to final
    ver = client.post(f"/api/matches/{play_match['id']}/verify", headers=org["headers"])
    assert ver.status_code == 200, ver.text
    assert ver.json()["winner_team_id"] == t2["id"]

    updated_final = [m for m in client.get(f"/api/tournaments/{tid}/matches").json() if m["round_number"] == 2][0]
    assert updated_final["team2_id"] == t2["id"]

    # Leaderboard returns team fields
    board = client.get(f"/api/tournaments/{tid}/leaderboard").json()
    assert len(board) == 2
    assert board[0]["team_id"] == t2["id"]
    assert board[0]["participant_id"] == t2["id"]
    assert board[0]["name"] == "Team Two"
    assert board[0]["wins"] == 1 and board[0]["points"] == 1

    # Team history
    h2 = client.get(f"/api/teams/{t2['id']}/history")
    assert h2.status_code == 200, h2.text
    hist = h2.json()
    assert hist["team_id"] == t2["id"]
    assert len(hist["tournaments"]) == 1
    assert any(m["match_id"] == play_match["id"] and m["outcome"] == "win" for m in hist["matches"])

    h3 = client.get(f"/api/teams/{t3['id']}/history").json()
    assert any(m["match_id"] == play_match["id"] and m["outcome"] == "loss" for m in h3["matches"])

    assert client.get("/api/teams/999/history").status_code == 404


def test_team_battle_royale_flow_and_history(env):
    client, _, _ = env
    org = signup(client, "org1", "organizer")
    game = make_game(
        client,
        org,
        name="PUBG Squad",
        participant_type="team",
        team_size=2,
        scoring_type="battle_royale_points",
        points_config={"placement": [12, 9, 6], "per_kill": 1},
    )
    t = make_tournament(client, org, game, fmt="battle_royale_points", name="BR Squad Cup")
    tid = t["id"]
    client.post(f"/api/tournaments/{tid}/status", json={"status": "open"}, headers=org["headers"])

    p = [signup(client, f"br{i}") for i in range(1, 5)]
    t1 = create_team_with_members(client, game["id"], "Squad Alpha", "SQA", p[0], [p[1]])
    t2 = create_team_with_members(client, game["id"], "Squad Bravo", "SQB", p[2], [p[3]])

    client.post(f"/api/tournaments/{tid}/register", json={"team_id": t1["id"]}, headers=p[0]["headers"])
    client.post(f"/api/tournaments/{tid}/register", json={"team_id": t2["id"]}, headers=p[2]["headers"])
    assert client.post(f"/api/tournaments/{tid}/start", headers=org["headers"]).status_code == 200

    matches = client.get(f"/api/tournaments/{tid}/matches").json()
    r = client.post(
        f"/api/matches/{matches[0]['id']}/placements",
        json={
            "entries": [
                {"participant_id": t1["id"], "placement": 1, "kills": 3},
                {"participant_id": t2["id"], "placement": 2, "kills": 1},
            ]
        },
        headers=org["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["standings"][0]["participant_id"] == t1["id"]
    assert r.json()["standings"][0]["points"] == 15

    board = client.get(f"/api/tournaments/{tid}/leaderboard").json()
    assert board[0]["team_id"] == t1["id"] and board[0]["points"] == 15 and board[0]["wins"] == 1

    h1 = client.get(f"/api/teams/{t1['id']}/history").json()
    br_row = [m for m in h1["matches"] if m["match_id"] == matches[0]["id"]][0]
    assert br_row["placement"] == 1 and br_row["kills"] == 3 and br_row["points"] == 15


# ---------- Anggota manual (tanpa akun) ----------
def test_guest_members_count_toward_roster_and_snapshot(env):
    client, _, _ = env
    org = signup(client, "org_g", "organizer")
    game = make_game(client, org, name="Guest Game", participant_type="team", team_size=3)
    cap = signup(client, "cap_g")
    other = signup(client, "other_g")
    mate = signup(client, "mate_g")
    team = create_team_with_members(client, game["id"], "Guest Squad", "GST", cap, [mate])
    url = f"/api/teams/{team['id']}/guests"

    assert client.post(url, json={"name": "Budi"}, headers=other["headers"]).status_code == 403
    added = client.post(url, json={"name": "Budi", "in_game_id": "BUDI#1"}, headers=cap["headers"])
    assert added.status_code == 201, added.text
    assert client.post(url, json={"name": "budi"}, headers=cap["headers"]).status_code == 409
    assert client.post(url, json={"name": " "}, headers=cap["headers"]).status_code == 422

    detail = client.get(f"/api/teams/{team['id']}").json()
    assert detail["member_count"] == 3
    assert [g["name"] for g in detail["guests"]] == ["Budi"]
    assert client.get("/api/teams").json()[0]["member_count"] == 3

    t = make_tournament(client, org, game)
    client.post(f"/api/tournaments/{t['id']}/status", json={"status": "open"}, headers=org["headers"])
    reg = client.post(
        f"/api/tournaments/{t['id']}/register", json={"team_id": team["id"]}, headers=cap["headers"]
    )
    assert reg.status_code == 201, reg.text
    regs = client.get(f"/api/tournaments/{t['id']}/registrations").json()
    assert {m["username"] for m in regs[0]["roster_snapshot"]} == {"cap_g", "mate_g", "Budi"}

    # Tidak boleh turun di bawah ukuran minimum saat turnamen aktif
    guest_url = f"{url}/{added.json()['id']}"
    assert client.delete(guest_url, headers=cap["headers"]).status_code == 409
    # Batas atas team_size + 2 (5 orang) saat turnamen aktif
    for name in ("Sari", "Tono"):
        assert client.post(url, json={"name": name}, headers=cap["headers"]).status_code == 201
    assert client.post(url, json={"name": "Wati"}, headers=cap["headers"]).status_code == 409
    assert client.delete(guest_url, headers=cap["headers"]).status_code == 204


def test_add_member_username_is_case_sensitive(env):
    client, _, _ = env
    org = signup(client, "org_cs", "organizer")
    game = make_game(client, org, name="Case Game", participant_type="team", team_size=2)
    cap = signup(client, "cap_cs")
    signup(client, "Joy")
    team = create_team_with_members(client, game["id"], "Case Squad", "CSQ", cap)
    url = f"/api/teams/{team['id']}/invitations"

    for wrong in ("joy", "JOY"):
        r = client.post(url, json={"username": wrong}, headers=cap["headers"])
        assert r.status_code == 404, r.text
    assert client.post(url, json={"username": "Joy"}, headers=cap["headers"]).status_code == 201


def test_list_teams_split_by_membership(env):
    client, _, _ = env
    org = signup(client, "org_m", "organizer")
    game = make_game(client, org, name="Mine Game", participant_type="team", team_size=2)
    me, other = signup(client, "me_m"), signup(client, "other_m")
    create_team_with_members(client, game["id"], "Punyaku", "PNY", me)
    create_team_with_members(client, game["id"], "Orang Lain", "OLN", other)

    def names(query, headers=None):
        r = client.get(f"/api/teams{query}", headers=headers or {})
        assert r.status_code == 200, r.text
        return sorted(t["name"] for t in r.json())

    assert names("?mine=true", me["headers"]) == ["Punyaku"]
    assert names("?mine=false", me["headers"]) == ["Orang Lain"]
    assert names("", me["headers"]) == ["Orang Lain", "Punyaku"]
    assert names("?mine=true") == []
    assert names("?mine=false") == ["Orang Lain", "Punyaku"]


def test_join_request_approve_reject_flow(env):
    client, _, _ = env
    org = signup(client, "org_r", "organizer")
    game = make_game(client, org, name="Req Game", participant_type="team", team_size=2)
    cap, a, b = signup(client, "cap_r"), signup(client, "a_r"), signup(client, "b_r")
    team = create_team_with_members(client, game["id"], "Req Squad", "REQ", cap)
    base = f"/api/teams/{team['id']}"
    url = f"{base}/join-requests"

    assert client.post(url, headers=cap["headers"]).status_code == 409  # sudah anggota
    assert client.post(url, headers=a["headers"]).status_code == 204
    assert client.post(url, headers=a["headers"]).status_code == 409  # masih pending
    assert client.post(url, headers=b["headers"]).status_code == 204
    assert client.get(base, headers=a["headers"]).json()["my_request_status"] == "pending"
    assert client.get(base, headers=a["headers"]).json()["join_requests"] == []
    pending = client.get(base, headers=cap["headers"]).json()["join_requests"]
    assert {r["username"] for r in pending} == {"a_r", "b_r"}

    # hanya kapten yang boleh memproses
    assert client.post(f"{url}/{a['id']}/approve", headers=b["headers"]).status_code == 403
    assert client.post(f"{url}/{a['id']}/approve", headers=cap["headers"]).status_code == 204
    assert client.delete(f"{url}/{b['id']}", headers=cap["headers"]).status_code == 204
    detail = client.get(base, headers=cap["headers"]).json()
    assert detail["member_count"] == 2 and detail["join_requests"] == []
    # ditolak: tidak bisa langsung minta lagi (anti-spam)
    assert client.post(url, headers=b["headers"]).status_code == 409
    # tim dengan permintaan tersisa tetap bisa dibubarkan
    assert client.delete(base, headers=cap["headers"]).status_code == 204


def test_team_tournament_members_keep_champion_trophy_after_leaving(env):
    client, _, _ = env
    org = signup(client, "org_tr", "organizer")
    game = make_game(client, org, name="MLBB Trophy", participant_type="team", team_size=2)
    t = make_tournament(client, org, game, fmt="single_elimination", name="Trophy Cup")
    tid = t["id"]
    client.post(f"/api/tournaments/{tid}/status", json={"status": "open"}, headers=org["headers"])

    p1 = signup(client, "cap_alpha")
    p2 = signup(client, "mem_alpha")
    p3 = signup(client, "cap_beta")
    p4 = signup(client, "mem_beta")
    t1 = create_team_with_members(client, game["id"], "Alpha Legends", "ALP", p1, [p2])
    t2 = create_team_with_members(client, game["id"], "Beta Rivals", "BET", p3, [p4])

    assert client.post(
        f"/api/tournaments/{tid}/register", json={"team_id": t1["id"]}, headers=p1["headers"]
    ).status_code == 201
    assert client.post(
        f"/api/tournaments/{tid}/register", json={"team_id": t2["id"]}, headers=p3["headers"]
    ).status_code == 201
    assert client.post(f"/api/tournaments/{tid}/start", headers=org["headers"]).status_code == 200

    matches = client.get(f"/api/tournaments/{tid}/matches").json()
    final = matches[0]
    assert final["team1_name"] in ("Alpha Legends", "Beta Rivals")
    assert final["player1_name"] is None and final["player2_name"] is None

    alpha_is_t1 = final["team1_id"] == t1["id"]
    s1, s2 = (2, 0) if alpha_is_t1 else (0, 2)
    assert client.post(
        f"/api/matches/{final['id']}/result",
        json={"score_p1": s1, "score_p2": s2, "evidence_url": "https://example.com/final.png"},
        headers=p1["headers"],
    ).status_code == 201
    assert client.post(f"/api/matches/{final['id']}/verify", headers=org["headers"]).status_code == 200
    assert client.post(
        f"/api/tournaments/{tid}/status", json={"status": "finished"}, headers=org["headers"]
    ).status_code == 200

    # Leaderboard displays team name, not user name
    board = client.get(f"/api/tournaments/{tid}/leaderboard").json()
    assert board[0]["name"] == "Alpha Legends"
    assert board[0]["team_name"] == "Alpha Legends"
    assert board[0]["user_id"] is None and board[0]["username"] is None

    # Both champion team members receive rank 1 trophy
    for member in (p1, p2):
        trophies = client.get(f"/api/users/{member['id']}/trophies").json()
        assert len(trophies) == 1
        assert trophies[0]["rank"] == 1
        assert trophies[0]["participation_type"] == "team"
        assert trophies[0]["team_name"] == "Alpha Legends"

    # Even after leaving the team, the member who participated still keeps the trophy
    assert client.post(f"/api/teams/{t1['id']}/leave", headers=p2["headers"]).status_code == 204
    trophies_after = client.get(f"/api/users/{p2['id']}/trophies").json()
    assert len(trophies_after) == 1
    assert trophies_after[0]["rank"] == 1
    assert trophies_after[0]["team_name"] == "Alpha Legends"
