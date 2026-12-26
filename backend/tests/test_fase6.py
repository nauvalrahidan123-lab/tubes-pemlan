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
from models import ChatRoom, Game, Match, Team, Tournament, User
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
    return TestClient(app, raise_server_exceptions=False), session_factory, publisher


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


def make_team_game(client, org, name="MLBB"):
    r = client.post(
        "/api/games",
        json={"name": name, "participant_type": "team", "team_size": 2, "scoring_type": "win_loss"},
        headers=org["headers"],
    )
    assert r.status_code == 201, r.text
    return r.json()


def create_team(client, game_id, name, tag, leader, extra=()):
    r = client.post(
        "/api/teams",
        json={"name": name, "tag": tag, "game_id": game_id},
        headers=leader["headers"],
    )
    assert r.status_code == 201, r.text
    team = r.json()
    for m in extra:
        rm = client.post(
            f"/api/teams/{team['id']}/invitations",
            json={"username": m["username"]},
            headers=leader["headers"],
        )
        assert rm.status_code == 201, rm.text
        acc = client.post(f"/api/teams/{team['id']}/invitation/accept", headers=m["headers"])
        assert acc.status_code == 200, acc.text
    return team


# ---------- 1. ChatRoom DB constraints ----------
def test_chat_room_db_constraints(env):
    _, session_factory, _ = env
    db = session_factory()
    try:
        org = User(username="org_cr", email="org_cr@mail.com", password_hash="x", role="organizer")
        p1 = User(username="p1_cr", email="p1_cr@mail.com", password_hash="x")
        game = Game(name="Game CR", participant_type="team", team_size=2, scoring_type="win_loss")
        db.add_all([org, p1, game])
        db.commit()

        team = Team(name="Room Team", tag="RMT", game_id=game.id, leader_id=p1.id)
        t = Tournament(name="Room Cup", game_id=game.id, organizer_id=org.id, format="single_elimination")
        db.add_all([team, t])
        db.commit()

        match = Match(tournament_id=t.id, round_number=1, match_number=1)
        db.add(match)
        db.commit()

        # Valid 3 room types
        db.add_all([
            ChatRoom(room_type="match", match_id=match.id),
            ChatRoom(room_type="tournament", tournament_id=t.id),
            ChatRoom(room_type="team", team_id=team.id),
        ])
        db.commit()

        # Duplicate match_id rejected
        db.add(ChatRoom(room_type="match", match_id=match.id))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # All NULL rejected
        db.add(ChatRoom(room_type="match"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Two FKs populated rejected
        db.add(ChatRoom(room_type="match", match_id=match.id, tournament_id=t.id))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Mismatched room_type vs FK rejected
        db.add(ChatRoom(room_type="team", match_id=match.id))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
    finally:
        db.close()


# ---------- 2. Persistent Notifications ----------
def test_persistent_notifications_and_read_endpoints(env):
    client, _, publisher = env
    org = signup(client, "org1", "organizer")
    game = make_team_game(client, org)
    cap = signup(client, "cap1")
    mem = signup(client, "mem1")
    other = signup(client, "other1")

    # Adding member to team creates BOTH persistent DB notification and WS event
    team = create_team(client, game["id"], "Notif Squad", "NTF", cap, [mem])
    assert team["id"] > 0
    assert any(
        ev["event"] == "notification" and f"user:{mem['id']}" in ev["rooms"]
        for ev in publisher.events
    )

    # Also register & start a tournament so mem gets multiple notifications
    cap2 = signup(client, "cap2")
    mem2 = signup(client, "mem2")
    team2 = create_team(client, game["id"], "Notif Rival", "NTR", cap2, [mem2])
    t = client.post(
        "/api/tournaments",
        json={"name": "Notif Cup", "game_id": game["id"], "format": "single_elimination", "max_participants": 4},
        headers=org["headers"],
    ).json()
    client.post(f"/api/tournaments/{t['id']}/status", json={"status": "open"}, headers=org["headers"])
    client.post(f"/api/tournaments/{t['id']}/register", json={"team_id": team["id"]}, headers=cap["headers"])
    client.post(f"/api/tournaments/{t['id']}/register", json={"team_id": team2["id"]}, headers=cap2["headers"])
    client.post(f"/api/tournaments/{t['id']}/start", headers=org["headers"])

    # GET /api/notifications
    notifs = client.get("/api/notifications", headers=mem["headers"])
    assert notifs.status_code == 200
    items = notifs.json()
    assert len(items) >= 2
    assert all(n["is_read"] is False for n in items)

    # Mark one read: other user gets 403, missing gets 404, owner gets 200
    nid = items[0]["id"]
    assert client.patch(f"/api/notifications/{nid}/read", headers=other["headers"]).status_code == 403
    assert client.patch("/api/notifications/9999/read", headers=mem["headers"]).status_code == 404
    mr = client.patch(f"/api/notifications/{nid}/read", headers=mem["headers"])
    assert mr.status_code == 200 and mr.json()["is_read"] is True

    # Unread filter reflects updated state
    unread = client.get("/api/notifications?unread_only=true", headers=mem["headers"]).json()
    assert len(unread) == len(items) - 1

    # Read-all marks remaining unread notifications
    ra = client.patch("/api/notifications/read-all", headers=mem["headers"])
    assert ra.status_code == 200 and ra.json()["updated"] == len(unread)
    assert client.get("/api/notifications?unread_only=true", headers=mem["headers"]).json() == []


# ---------- 3. Multi-room Chat (team, tournament, match) ----------
def test_multi_room_chat_tournament_team_and_match(env):
    client, session_factory, publisher = env
    org = signup(client, "org1", "organizer")
    admin = create_admin(client, session_factory)
    game = make_team_game(client, org, name="Valorant Chat")

    p1 = signup(client, "pl1")
    p2 = signup(client, "pl2")
    p3 = signup(client, "pl3")
    p4 = signup(client, "pl4")
    outsider = signup(client, "outsider")

    t1 = create_team(client, game["id"], "Chat Team A", "CTA", p1, [p2])
    t2 = create_team(client, game["id"], "Chat Team B", "CTB", p3, [p4])

    t = client.post(
        "/api/tournaments",
        json={"name": "Chat Cup", "game_id": game["id"], "format": "single_elimination", "max_participants": 4},
        headers=org["headers"],
    ).json()
    tid = t["id"]
    client.post(f"/api/tournaments/{tid}/status", json={"status": "open"}, headers=org["headers"])
    client.post(f"/api/tournaments/{tid}/register", json={"team_id": t1["id"]}, headers=p1["headers"])
    client.post(f"/api/tournaments/{tid}/register", json={"team_id": t2["id"]}, headers=p3["headers"])
    client.post(f"/api/tournaments/{tid}/start", headers=org["headers"])
    match = client.get(f"/api/tournaments/{tid}/matches").json()[0]

    # List rooms for p1 (should include team A and tournament; match rooms are excluded from listing)
    rooms = client.get("/api/chat/rooms", headers=p1["headers"]).json()
    types = {r["room_type"] for r in rooms}
    assert {"team", "tournament"} <= types
    assert "match" not in types

    team_room = [r for r in rooms if r["room_type"] == "team" and r["team_id"] == t1["id"]][0]
    tourn_room = [r for r in rooms if r["room_type"] == "tournament" and r["tournament_id"] == tid][0]
    match_room = client.post(
        "/api/chat/rooms",
        json={"room_type": "match", "match_id": match["id"]},
        headers=p1["headers"],
    ).json()

    # Filter by room_type
    assert all(
        r["room_type"] == "team"
        for r in client.get("/api/chat/rooms?room_type=team", headers=p1["headers"]).json()
    )

    # Team room: member allowed, non-member (p3, outsider) 403, publishes to team:{id}
    assert client.post(
        f"/api/chat/rooms/{team_room['id']}/messages",
        json={"content": "Strategi A"},
        headers=p2["headers"],
    ).status_code == 201
    assert client.get(
        f"/api/chat/rooms/{team_room['id']}/messages", headers=p3["headers"]
    ).status_code == 403
    assert any(
        ev["event"] == "chat_message" and ev["rooms"] == [f"team:{t1['id']}"]
        for ev in publisher.events
    )

    # Tournament room: participants & organizer allowed, outsider 403, publishes to chat_tournament:{id}
    assert client.post(
        f"/api/chat/rooms/{tourn_room['id']}/messages",
        json={"content": "Selamat bertanding semua!"},
        headers=org["headers"],
    ).status_code == 201
    assert client.get(
        f"/api/chat/rooms/{tourn_room['id']}/messages", headers=outsider["headers"]
    ).status_code == 403
    assert any(
        ev["event"] == "chat_message" and ev["rooms"] == [f"chat_tournament:{tid}"]
        for ev in publisher.events
    )

    # Match room: participant & admin allowed, outsider 403, read-only after verify
    assert client.post(
        f"/api/chat/rooms/{match_room['id']}/messages",
        json={"content": "GLHF!"},
        headers=p1["headers"],
    ).status_code == 201
    assert client.get(
        f"/api/chat/rooms/{match_room['id']}/messages", headers=admin["headers"]
    ).status_code == 200
    assert client.get(
        f"/api/chat/rooms/{match_room['id']}/messages", headers=outsider["headers"]
    ).status_code == 403
    assert client.post(
        f"/api/chat/rooms/{match_room['id']}/messages",
        json={"content": "   "},
        headers=p1["headers"],
    ).status_code == 422

    # Verify match -> POST rejected 409, GET still 200
    client.post(
        f"/api/matches/{match['id']}/result",
        json={"score_p1": 2, "score_p2": 0},
        headers=p1["headers"],
    )
    client.post(f"/api/matches/{match['id']}/verify", headers=org["headers"])
    assert client.post(
        f"/api/chat/rooms/{match_room['id']}/messages",
        json={"content": "GG"},
        headers=p1["headers"],
    ).status_code == 409
    assert client.get(
        f"/api/chat/rooms/{match_room['id']}/messages", headers=p1["headers"]
    ).status_code == 200


# ---------- 4. Rate limit on multi-room chat ----------
def test_multi_room_chat_rate_limit(env):
    client, _, _ = env
    org = signup(client, "org1", "organizer")
    game = make_team_game(client, org, name="Rate Game")
    cap = signup(client, "rcap")
    team = create_team(client, game["id"], "Rate Squad", "RTS", cap)

    room = client.post(
        "/api/chat/rooms",
        json={"room_type": "team", "team_id": team["id"]},
        headers=cap["headers"],
    )
    assert room.status_code == 200
    rid = room.json()["id"]

    for i in range(5):
        assert client.post(
            f"/api/chat/rooms/{rid}/messages",
            json={"content": f"msg {i}"},
            headers=cap["headers"],
        ).status_code == 201
    r6 = client.post(
        f"/api/chat/rooms/{rid}/messages",
        json={"content": "msg 6"},
        headers=cap["headers"],
    )
    assert r6.status_code == 429 and r6.json()["error"]["type"] == "rate_limited"
