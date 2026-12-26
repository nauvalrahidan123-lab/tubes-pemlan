import csv
import io

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models  # noqa: F401
from ai_evaluator.checks import match_report_checks
from ai_evaluator.mock_evaluator import MockAIEvaluator
from database import Base
from main import create_app
from models import User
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


def make_game(client, org, **overrides):
    body = {
        "name": "Tekken 8",
        "participant_type": "individual",
        "team_size": 1,
        "scoring_type": "win_loss",
        "default_best_of": 1,
    }
    body.update(overrides)
    r = client.post("/api/games", json=body, headers=org["headers"])
    assert r.status_code == 201, r.text
    return r.json()


def make_tournament(client, org, game, fmt="single_elimination", name="Cup Five", slots=8):
    r = client.post(
        "/api/tournaments",
        headers=org["headers"],
        json={"name": name, "game_id": game["id"], "format": fmt, "max_participants": slots},
    )
    return r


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


# ---------- 1. Format vs scoring_type compatibility ----------
def test_format_scoring_compatibility(env):
    client, _, _ = env
    org = signup(client, "org1", "organizer")
    g_wl = make_game(client, org, name="WL Game", scoring_type="win_loss")
    g_rs = make_game(client, org, name="RS Game", scoring_type="round_score", default_best_of=3)
    g_br = make_game(
        client,
        org,
        name="BR Game",
        scoring_type="battle_royale_points",
        points_config={"placement": [12, 9, 6], "per_kill": 1},
    )

    assert make_tournament(client, org, g_wl, fmt="battle_royale_points").status_code == 422
    assert make_tournament(client, org, g_rs, fmt="battle_royale_points").status_code == 422
    assert make_tournament(client, org, g_br, fmt="single_elimination").status_code == 422
    assert make_tournament(client, org, g_br, fmt="round_robin").status_code == 422

    assert make_tournament(client, org, g_wl, fmt="single_elimination").status_code == 201
    assert make_tournament(client, org, g_wl, fmt="round_robin").status_code == 201
    assert make_tournament(client, org, g_rs, fmt="round_robin").status_code == 201
    assert make_tournament(client, org, g_br, fmt="battle_royale_points").status_code == 201


# ---------- 2. Safe URL validation ----------
@pytest.mark.parametrize(
    "bad_url",
    ["javascript:alert(1)", "data:text/html,<h1>hi</h1>", "ftp://example.com/a.png", "not-a-url"],
)
def test_evidence_url_rejects_unsafe_schemes(env, bad_url):
    client, _, _ = env
    org = signup(client, "org1", "organizer")
    game = make_game(client, org)
    t = make_tournament(client, org, game).json()
    tid = t["id"]
    client.post(f"/api/tournaments/{tid}/status", json={"status": "open"}, headers=org["headers"])
    p1 = signup(client, "player1")
    p2 = signup(client, "player2")
    client.post(f"/api/tournaments/{tid}/register", headers=p1["headers"])
    client.post(f"/api/tournaments/{tid}/register", headers=p2["headers"])
    client.post(f"/api/tournaments/{tid}/start", headers=org["headers"])
    m = client.get(f"/api/tournaments/{tid}/matches").json()[0]

    r = client.post(
        f"/api/matches/{m['id']}/result",
        json={"score_p1": 1, "score_p2": 0, "evidence_url": bad_url},
        headers=p1["headers"],
    )
    assert r.status_code == 422, r.text


# ---------- 3. Organizer conflict of interest & cancel registration ----------
def test_organizer_conflict_and_cancel_registration(env):
    client, _, _ = env
    org1 = signup(client, "org1", "organizer")
    org2 = signup(client, "org2", "organizer")
    p1 = signup(client, "player1")
    p2 = signup(client, "player2")

    g_ind = make_game(client, org1, name="Chess")
    g_team = make_game(client, org1, name="Valorant", participant_type="team", team_size=2)

    t1 = make_tournament(client, org1, g_ind, name="Org1 Cup", slots=2).json()
    t2 = make_tournament(client, org2, g_ind, name="Org2 Cup", slots=2).json()
    tt = make_tournament(client, org1, g_team, name="Org1 Team Cup", slots=2).json()
    for tid, owner in ((t1["id"], org1), (t2["id"], org2), (tt["id"], org1)):
        client.post(f"/api/tournaments/{tid}/status", json={"status": "open"}, headers=owner["headers"])

    # Organizer cannot join own individual tournament
    assert client.post(f"/api/tournaments/{t1['id']}/register", headers=org1["headers"]).status_code == 403
    # Organizer CAN join another organizer's tournament
    assert client.post(f"/api/tournaments/{t2['id']}/register", headers=org1["headers"]).status_code == 201

    # Organizer cannot join own team tournament via team membership
    org_team = create_team(client, g_team["id"], "Org Squad", "ORG", p1, [org1])
    assert client.post(
        f"/api/tournaments/{tt['id']}/register",
        json={"team_id": org_team["id"]},
        headers=p1["headers"],
    ).status_code == 403

    # Cancel registration frees slot when open (individual)
    assert client.post(f"/api/tournaments/{t1['id']}/register", headers=p1["headers"]).status_code == 201
    assert client.post(f"/api/tournaments/{t1['id']}/register", headers=p2["headers"]).status_code == 201
    assert client.delete(f"/api/tournaments/{t1['id']}/register", headers=p1["headers"]).status_code == 204
    p3 = signup(client, "player3")
    assert client.post(f"/api/tournaments/{t1['id']}/register", headers=p3["headers"]).status_code == 201

    # Team cancel registration: non-leader 403, leader 204
    good_team = create_team(client, g_team["id"], "Good Squad", "GDS", p1, [p2])
    assert client.post(
        f"/api/tournaments/{tt['id']}/register",
        json={"team_id": good_team["id"]},
        headers=p1["headers"],
    ).status_code == 201
    assert client.delete(
        f"/api/tournaments/{tt['id']}/register",
        headers=p2["headers"],
    ).status_code == 403
    assert client.delete(
        f"/api/tournaments/{tt['id']}/register?team_id={good_team['id']}",
        headers=p1["headers"],
    ).status_code == 204

    # Cannot cancel after leaving open
    client.post(f"/api/tournaments/{t1['id']}/start", headers=org1["headers"])
    assert client.delete(f"/api/tournaments/{t1['id']}/register", headers=p2["headers"]).status_code == 409


# ---------- 5. Round Robin draw, AI allow_draw & leaderboard 3/1/0 ----------
def test_round_robin_draw_ai_and_finished_guard(env):
    client, _, _ = env

    # Unit check on match_report_checks allow_draw
    tie_data = {"score_p1": 1, "score_p2": 1, "evidence_url": "https://example.com/tie.png"}
    assert match_report_checks(tie_data)[1][0] is False
    assert match_report_checks({**tie_data, "allow_draw": True})[1][0] is True

    org = signup(client, "org1", "organizer")
    game = make_game(client, org, name="Chess RR", scoring_type="win_loss")
    t = make_tournament(client, org, game, fmt="round_robin", name="RR Cup").json()
    tid = t["id"]
    client.post(f"/api/tournaments/{tid}/status", json={"status": "open"}, headers=org["headers"])
    p1 = signup(client, "player1")
    p2 = signup(client, "player2")
    p3 = signup(client, "player3")
    for p in (p1, p2, p3):
        client.post(f"/api/tournaments/{tid}/register", headers=p["headers"])
    client.post(f"/api/tournaments/{tid}/start", headers=org["headers"])

    matches = client.get(f"/api/tournaments/{tid}/matches").json()
    assert len(matches) == 3

    # Cannot finish while matches are not all verified
    assert client.post(
        f"/api/tournaments/{tid}/status", json={"status": "finished"}, headers=org["headers"]
    ).status_code == 409

    # Match 0: DRAW (1-1) -> AI Evaluator Grade A (no tie penalty!)
    m0 = matches[0]
    assert client.post(
        f"/api/matches/{m0['id']}/result",
        json={"score_p1": 1, "score_p2": 1, "evidence_url": "https://example.com/draw.png"},
        headers=org["headers"] if False else (p1["headers"] if m0["player1_id"] == p1["id"] else p2["headers"]),
    ).status_code == 201
    ev = client.post(f"/api/matches/{m0['id']}/evaluate", headers=org["headers"])
    assert ev.status_code == 200 and ev.json()["grade"] == "A" and ev.json()["similarity_score"] == 1.0

    v0 = client.post(f"/api/matches/{m0['id']}/verify", headers=org["headers"])
    assert v0.status_code == 200 and v0.json()["winner_id"] is None

    # Verify remaining 2 matches with wins
    user_hdr = {p1["id"]: p1["headers"], p2["id"]: p2["headers"], p3["id"]: p3["headers"]}
    for m in matches[1:]:
        client.post(
            f"/api/matches/{m['id']}/result",
            json={"score_p1": 2, "score_p2": 0, "evidence_url": "https://example.com/win.png"},
            headers=user_hdr[m["player1_id"]],
        )
        client.post(f"/api/matches/{m['id']}/verify", headers=org["headers"])

    # Leaderboard: draws/losses populated & RR points (win=3, draw=1, loss=0)
    board = client.get(f"/api/tournaments/{tid}/leaderboard").json()
    total_draws = sum(r["draws"] for r in board)
    total_wins = sum(r["wins"] for r in board)
    total_losses = sum(r["losses"] for r in board)
    assert total_draws == 2 and total_wins == 2 and total_losses == 2
    for row in board:
        assert row["points"] == row["wins"] * 3 + row["draws"]

    # Export CSV & JSON & invalid 422
    exp_csv = client.get(f"/api/tournaments/{tid}/leaderboard/export?format=csv")
    assert exp_csv.status_code == 200
    assert "text/csv" in exp_csv.headers["content-type"]
    parsed = list(csv.DictReader(io.StringIO(exp_csv.text)))
    assert len(parsed) == 3 and "draws" in parsed[0] and "losses" in parsed[0]

    exp_json = client.get(f"/api/tournaments/{tid}/leaderboard/export?format=json")
    assert exp_json.status_code == 200 and len(exp_json.json()) == 3
    assert client.get(f"/api/tournaments/{tid}/leaderboard/export?format=xml").status_code == 422

    # Now all matches verified -> ongoing -> finished succeeds
    fin = client.post(
        f"/api/tournaments/{tid}/status", json={"status": "finished"}, headers=org["headers"]
    )
    assert fin.status_code == 200 and fin.json()["status"] == "finished"

    # Audit log contains old_value/new_value for status change
    logs = client.get("/api/audit/history?limit=50", headers=org["headers"]).json()
    status_logs = [lg for lg in logs if (lg.get("action") or "").startswith(f"CHANGE_STATUS tournament={tid} status=finished")]
    assert status_logs and status_logs[0]["details"]["old_value"] == {"status": "ongoing"}
    assert status_logs[0]["details"]["new_value"] == {"status": "finished"}


# ---------- 6. Score correction, SE next_match guard, Admin override & User history ----------
def test_score_correction_admin_override_and_user_history(env):
    client, session_factory, _ = env
    org = signup(client, "org1", "organizer")
    admin = create_admin(client, session_factory)
    game = make_game(client, org, name="SF6 SE", scoring_type="win_loss")
    t = make_tournament(client, org, game, fmt="single_elimination", name="SE Cup").json()
    tid = t["id"]

    # Admin supervisory override on update & status
    assert client.patch(
        f"/api/tournaments/{tid}", json={"name": "SE Cup Edited"}, headers=admin["headers"]
    ).status_code == 200
    assert client.post(
        f"/api/tournaments/{tid}/status", json={"status": "open"}, headers=admin["headers"]
    ).status_code == 200

    p = [signup(client, f"pl{i}") for i in range(1, 5)]
    for u in p:
        client.post(f"/api/tournaments/{tid}/register", headers=u["headers"])
    assert client.post(f"/api/tournaments/{tid}/start", headers=org["headers"]).status_code == 200

    matches = client.get(f"/api/tournaments/{tid}/matches").json()
    m1 = [m for m in matches if m["round_number"] == 1 and m["match_number"] == 1][0]
    m2 = [m for m in matches if m["round_number"] == 1 and m["match_number"] == 2][0]
    final = [m for m in matches if m["round_number"] == 2][0]

    # Verify m1 & m2 (player1 wins each match)
    hdr_by_id = {u["id"]: u["headers"] for u in p}
    for m in (m1, m2):
        client.post(
            f"/api/matches/{m['id']}/result",
            json={"score_p1": 2, "score_p2": 0},
            headers=hdr_by_id[m["player1_id"]],
        )
        client.post(f"/api/matches/{m['id']}/verify", headers=org["headers"])

    # Validation & auth on PATCH /api/matches/{id}/score
    assert client.patch(
        f"/api/matches/{m1['id']}/score",
        json={"score_p1": 0, "score_p2": 2, "reason": "bad"},
        headers=org["headers"],
    ).status_code == 422
    assert client.patch(
        f"/api/matches/{m1['id']}/score",
        json={"score_p1": 0, "score_p2": 2, "reason": "Salah input skor"},
        headers=p[0]["headers"],
    ).status_code == 403

    # Admin corrects m1 winner while final is still pending -> allowed & updates final.player1_id
    corr = client.patch(
        f"/api/matches/{m1['id']}/score",
        json={"score_p1": 0, "score_p2": 2, "reason": "Koreksi admin berdasarkan bukti video"},
        headers=admin["headers"],
    )
    assert corr.status_code == 200 and corr.json()["winner_id"] == m1["player2_id"]
    refreshed_final = client.get(f"/api/tournaments/{tid}/matches").json()[-1]
    assert refreshed_final["player1_id"] == m1["player2_id"]

    # Audit log recorded details (old_value, new_value, reason) with admin user_id
    logs = client.get("/api/audit/history?limit=20", headers=admin["headers"]).json()
    corr_log = [lg for lg in logs if (lg.get("action") or "").startswith(f"CORRECT_SCORE match={m1['id']}")][0]
    assert corr_log["user_id"] == admin["id"]
    assert corr_log["details"]["reason"] == "Koreksi admin berdasarkan bukti video"
    assert corr_log["details"]["old_value"]["winner_id"] == m1["player1_id"]
    assert corr_log["details"]["new_value"]["winner_id"] == m1["player2_id"]

    # Report final -> changing m1 winner is now blocked (409), same-winner score tweak succeeds (200)
    client.post(
        f"/api/matches/{final['id']}/result",
        json={"score_p1": 2, "score_p2": 1},
        headers=hdr_by_id[m1["player2_id"]],
    )
    assert client.patch(
        f"/api/matches/{m1['id']}/score",
        json={"score_p1": 2, "score_p2": 0, "reason": "Coba balikkan pemenang"},
        headers=org["headers"],
    ).status_code == 409
    assert client.patch(
        f"/api/matches/{m1['id']}/score",
        json={"score_p1": 1, "score_p2": 2, "reason": "Perbaikan skor tanpa ubah pemenang"},
        headers=org["headers"],
    ).status_code == 200

    # Verify final -> finish tournament -> correction blocked after finished
    client.post(f"/api/matches/{final['id']}/verify", headers=org["headers"])
    assert client.post(
        f"/api/tournaments/{tid}/status", json={"status": "finished"}, headers=org["headers"]
    ).status_code == 200
    assert client.patch(
        f"/api/matches/{m1['id']}/score",
        json={"score_p1": 0, "score_p2": 3, "reason": "Koreksi setelah turnamen selesai"},
        headers=org["headers"],
    ).status_code == 409

    # User history includes individual match
    uh = client.get(f"/api/users/{p[1]['id']}/history")
    assert uh.status_code == 200
    assert len(uh.json()["tournaments"]) == 1
    assert len(uh.json()["matches"]) >= 2
    assert client.get("/api/users/999/history").status_code == 404


def test_battle_royale_correction(env):
    client, _, _ = env
    org = signup(client, "org1", "organizer")
    game = make_game(
        client,
        org,
        name="Apex BR",
        scoring_type="battle_royale_points",
        points_config={"placement": [12, 9, 6], "per_kill": 1},
    )
    t = make_tournament(client, org, game, fmt="battle_royale_points", name="Apex Cup").json()
    tid = t["id"]
    client.post(f"/api/tournaments/{tid}/status", json={"status": "open"}, headers=org["headers"])
    p1 = signup(client, "br1")
    p2 = signup(client, "br2")
    client.post(f"/api/tournaments/{tid}/register", headers=p1["headers"])
    client.post(f"/api/tournaments/{tid}/register", headers=p2["headers"])
    client.post(f"/api/tournaments/{tid}/start", headers=org["headers"])
    m = client.get(f"/api/tournaments/{tid}/matches").json()[0]

    assert client.post(
        f"/api/matches/{m['id']}/placements",
        json={"entries": [{"participant_id": p1["id"], "placement": 1, "kills": 2}, {"participant_id": p2["id"], "placement": 2, "kills": 0}]},
        headers=org["headers"],
    ).status_code == 200

    # Correction swaps placements during ongoing
    corr = client.patch(
        f"/api/matches/{m['id']}/placements",
        json={
            "entries": [
                {"participant_id": p1["id"], "placement": 2, "kills": 1},
                {"participant_id": p2["id"], "placement": 1, "kills": 4},
            ],
            "reason": "Koreksi kill count setelah tinjauan replay",
        },
        headers=org["headers"],
    )
    assert corr.status_code == 200
    board = client.get(f"/api/tournaments/{tid}/leaderboard").json()
    assert board[0]["user_id"] == p2["id"] and board[0]["points"] == 16
