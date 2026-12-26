from datetime import datetime, timedelta, timezone
import os
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from main import create_app


def _make_memory_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def enable_fk(dbapi_conn, _):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, autoflush=False)


def _create_app_client():
    _, sf = _make_memory_db()
    app = create_app(session_factory=sf)
    return TestClient(app), sf


def _reg_login(client: TestClient, username: str, email: str, role: str = "player"):
    r = client.post(
        "/api/auth/register",
        json={"username": username, "email": email, "password": "Password1", "role": role},
    )
    assert r.status_code == 201, r.text
    tok = client.post("/api/auth/login", json={"email": email, "password": "Password1"}).json()[
        "access_token"
    ]
    client.cookies.clear()
    return {"user": r.json(), "headers": {"Authorization": f"Bearer {tok}"}}


def _create_admin(client: TestClient, sf, username: str = "admin_e", email: str = "admine@test.com"):
    from models import User

    info = _reg_login(client, username, email, role="player")
    with sf() as db:
        u = db.get(User, info["user"]["id"])
        u.role = "admin"
        db.commit()
    tok = client.post("/api/auth/login", json={"email": email, "password": "Password1"}).json()[
        "access_token"
    ]
    client.cookies.clear()
    info["user"]["role"] = "admin"
    info["headers"] = {"Authorization": f"Bearer {tok}"}
    return info


def _create_game(
    client: TestClient,
    headers: dict,
    name: str,
    participant_type="individual",
    team_size=1,
    scoring_type="round_score",
):
    r = client.post(
        "/api/games",
        json={
            "name": name,
            "participant_type": participant_type,
            "team_size": team_size,
            "scoring_type": scoring_type,
            "default_best_of": 3,
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


# ---------- E1: user_game_accounts & roster snapshot ----------
def test_e1_game_accounts_autofill_and_team_roster_snapshot():
    client, _ = _create_app_client()
    org = _reg_login(client, "org_e1", "orge1@test.com", "organizer")
    p1 = _reg_login(client, "p1_e1", "p1e1@test.com")
    p2 = _reg_login(client, "p2_e1", "p2e1@test.com")

    solo_game = _create_game(client, org["headers"], "Chess E1", "individual", 1, "win_loss")
    team_game = _create_game(client, org["headers"], "Valo E1", "team", 2, "round_score")

    r = client.put(
        f"/api/users/me/game-accounts/{solo_game['id']}",
        json={"in_game_id": "GM_P1", "server_id": "APAC"},
        headers=p1["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["in_game_id"] == "GM_P1"
    assert r.json()["server_id"] == "APAC"

    accs = client.get(f"/api/users/{p1['user']['id']}/game-accounts").json()
    assert len(accs) == 1 and accs[0]["game_name"] == "Chess E1"

    t_solo = client.post(
        "/api/tournaments",
        json={
            "name": "Solo E1 Cup",
            "game_id": solo_game["id"],
            "format": "single_elimination",
            "max_participants": 4,
        },
        headers=org["headers"],
    ).json()
    client.post(f"/api/tournaments/{t_solo['id']}/status", json={"status": "open"}, headers=org["headers"])
    reg_solo = client.post(f"/api/tournaments/{t_solo['id']}/register", json={}, headers=p1["headers"])
    assert reg_solo.status_code == 201, reg_solo.text
    assert reg_solo.json()["in_game_id"] == "GM_P1"

    client.put(
        f"/api/users/me/game-accounts/{team_game['id']}",
        json={"in_game_id": "Alpha#1111", "server_id": "SG"},
        headers=p1["headers"],
    )
    client.put(
        f"/api/users/me/game-accounts/{team_game['id']}",
        json={"in_game_id": "Beta#2222", "server_id": "SG"},
        headers=p2["headers"],
    )
    team = client.post(
        "/api/teams",
        json={"name": "Squad E1", "tag": "SE1", "game_id": team_game["id"]},
        headers=p1["headers"],
    ).json()
    client.post(
        f"/api/teams/{team['id']}/invitations",
        json={"username": "p2_e1"},
        headers=p1["headers"],
    )
    client.post(f"/api/teams/{team['id']}/invitation/accept", headers=p2["headers"])
    t_team = client.post(
        "/api/tournaments",
        json={
            "name": "Team E1 Cup",
            "game_id": team_game["id"],
            "format": "single_elimination",
            "max_participants": 4,
        },
        headers=org["headers"],
    ).json()
    client.post(f"/api/tournaments/{t_team['id']}/status", json={"status": "open"}, headers=org["headers"])
    reg_team = client.post(
        f"/api/tournaments/{t_team['id']}/register",
        json={"team_id": team["id"]},
        headers=p1["headers"],
    )
    assert reg_team.status_code == 201, reg_team.text
    snap = reg_team.json()["roster_snapshot"]
    assert snap is not None and len(snap) == 2
    ign_map = {item["username"]: item["in_game_id"] for item in snap}
    assert ign_map == {"p1_e1": "Alpha#1111", "p2_e1": "Beta#2222"}

    ev = client.post(
        f"/api/registrations/{reg_team.json()['id']}/evaluate",
        headers=org["headers"],
    )
    assert ev.status_code == 200, ev.text
    assert ev.json()["grade"] == "A"


# ---------- E2: tournament_staff (co_organizer & referee) ----------
def test_e2_tournament_staff_rbac_chat_and_ai_eval():
    client, _ = _create_app_client()
    org = _reg_login(client, "org_e2", "orge2@test.com", "organizer")
    co = _reg_login(client, "co_e2", "coe2@test.com")
    ref = _reg_login(client, "ref_e2", "refe2@test.com")
    p1 = _reg_login(client, "p1_e2", "p1e2@test.com")
    p2 = _reg_login(client, "p2_e2", "p2e2@test.com")

    game = _create_game(client, org["headers"], "Game E2")
    t = client.post(
        "/api/tournaments",
        json={
            "name": "Staff Cup E2",
            "game_id": game["id"],
            "format": "single_elimination",
            "max_participants": 4,
        },
        headers=org["headers"],
    ).json()

    r_co = client.post(
        f"/api/tournaments/{t['id']}/staff",
        json={"username": "co_e2", "staff_role": "co_organizer"},
        headers=org["headers"],
    )
    assert r_co.status_code == 201, r_co.text
    r_ref = client.post(
        f"/api/tournaments/{t['id']}/staff",
        json={"username": "ref_e2", "staff_role": "referee"},
        headers=org["headers"],
    )
    assert r_ref.status_code == 201, r_ref.text

    assert (
        client.delete(
            f"/api/tournaments/{t['id']}/staff/{ref['user']['id']}",
            headers=co["headers"],
        ).status_code
        == 403
    )
    assert client.delete(f"/api/tournaments/{t['id']}", headers=co["headers"]).status_code == 403

    assert (
        client.post(
            f"/api/tournaments/{t['id']}/status",
            json={"status": "open"},
            headers=ref["headers"],
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/tournaments/{t['id']}/status",
            json={"status": "open"},
            headers=co["headers"],
        ).status_code
        == 200
    )

    assert (
        client.post(f"/api/tournaments/{t['id']}/register", json={}, headers=ref["headers"]).status_code
        == 403
    )
    assert (
        client.post(f"/api/tournaments/{t['id']}/register", json={}, headers=co["headers"]).status_code
        == 403
    )

    client.post(f"/api/tournaments/{t['id']}/register", json={"in_game_id": "P1IGN"}, headers=p1["headers"])
    client.post(f"/api/tournaments/{t['id']}/register", json={"in_game_id": "P2IGN"}, headers=p2["headers"])
    assert client.post(f"/api/tournaments/{t['id']}/start", headers=co["headers"]).status_code == 200

    match = client.get(f"/api/tournaments/{t['id']}/matches").json()[0]

    room_t = client.post(
        "/api/chat/rooms",
        json={"room_type": "tournament", "tournament_id": t["id"]},
        headers=ref["headers"],
    )
    assert room_t.status_code == 200, room_t.text
    room_m = client.post(
        "/api/chat/rooms",
        json={"room_type": "match", "match_id": match["id"]},
        headers=ref["headers"],
    )
    assert room_m.status_code == 200, room_m.text
    assert (
        client.post(
            f"/api/chat/rooms/{room_m.json()['id']}/messages",
            json={"content": "GLHF, wasit siap!"},
            headers=ref["headers"],
        ).status_code
        == 201
    )

    rep = client.post(
        f"/api/matches/{match['id']}/result",
        json={"score_p1": 2, "score_p2": 1, "evidence_url": "https://example.com/proof.png"},
        headers=p1["headers"],
    )
    assert rep.status_code == 201, rep.text
    ev = client.post(f"/api/matches/{match['id']}/evaluate", headers=ref["headers"])
    assert ev.status_code == 200, ev.text
    ver = client.post(f"/api/matches/{match['id']}/verify", headers=ref["headers"])
    assert ver.status_code == 200, ver.text
    assert ver.json()["status"] == "verified"

    det = client.get(f"/api/tournaments/{t['id']}", headers=ref["headers"]).json()
    assert det["my_staff_role"] == "referee"


# ---------- E3: announcements, lobby_info, scheduled_at & ready-up ----------
def test_e3_announcements_match_meta_and_ready_up():
    client, _ = _create_app_client()
    org = _reg_login(client, "org_e3", "orge3@test.com", "organizer")
    p1 = _reg_login(client, "p1_e3", "p1e3@test.com")
    p2 = _reg_login(client, "p2_e3", "p2e3@test.com")
    stranger = _reg_login(client, "str_e3", "stre3@test.com")
    game = _create_game(client, org["headers"], "Game E3")
    t = client.post(
        "/api/tournaments",
        json={
            "name": "Cup E3",
            "game_id": game["id"],
            "format": "single_elimination",
            "max_participants": 4,
        },
        headers=org["headers"],
    ).json()
    client.post(f"/api/tournaments/{t['id']}/status", json={"status": "open"}, headers=org["headers"])
    client.post(f"/api/tournaments/{t['id']}/register", json={}, headers=p1["headers"])
    client.post(f"/api/tournaments/{t['id']}/register", json={}, headers=p2["headers"])
    client.post(f"/api/tournaments/{t['id']}/start", headers=org["headers"])

    assert (
        client.post(
            f"/api/tournaments/{t['id']}/announcements",
            json={"title": "Ilegal", "content": "x"},
            headers=p1["headers"],
        ).status_code
        == 403
    )
    ann = client.post(
        f"/api/tournaments/{t['id']}/announcements",
        json={"title": "Check-in Lobby", "content": "Masuk server SG 10 menit sebelum mulai.", "is_pinned": True},
        headers=org["headers"],
    )
    assert ann.status_code == 201, ann.text
    anns = client.get(f"/api/tournaments/{t['id']}/announcements").json()
    assert len(anns) == 1 and anns[0]["is_pinned"] is True

    match = client.get(f"/api/tournaments/{t['id']}/matches").json()[0]

    meta = client.patch(
        f"/api/matches/{match['id']}/meta",
        json={
            "scheduled_at": "2026-12-25T13:00:00Z",
            "lobby_info": {"room_id": "778899", "password": "arena", "server": "SG"},
        },
        headers=org["headers"],
    )
    assert meta.status_code == 200, meta.text
    assert meta.json()["lobby_info"]["room_id"] == "778899"

    assert client.post(f"/api/matches/{match['id']}/ready", headers=stranger["headers"]).status_code == 403
    r1 = client.post(f"/api/matches/{match['id']}/ready", headers=p1["headers"])
    assert r1.status_code == 200 and r1.json()["p1_ready"] is True and r1.json()["p2_ready"] is False
    assert client.post(f"/api/matches/{match['id']}/ready", headers=p1["headers"]).status_code == 409
    r2 = client.post(f"/api/matches/{match['id']}/ready", headers=p2["headers"])
    assert r2.status_code == 200 and r2.json()["p2_ready"] is True

    assert (
        client.delete(
            f"/api/tournaments/{t['id']}/announcements/{ann.json()['id']}",
            headers=org["headers"],
        ).status_code
        == 204
    )


# ---------- E4: 3rd Place Match & Private Tournament (join_code) ----------
def test_e4_third_place_match_and_private_join_code():
    client, _ = _create_app_client()
    org = _reg_login(client, "org_e4", "orge4@test.com", "organizer")
    players = [_reg_login(client, f"p{i}_e4", f"p{i}e4@test.com") for i in range(1, 5)]
    game = _create_game(client, org["headers"], "Game E4")

    t = client.post(
        "/api/tournaments",
        json={
            "name": "Private 3rd Place Cup",
            "game_id": game["id"],
            "format": "single_elimination",
            "max_participants": 4,
            "has_third_place_match": True,
            "is_private": True,
            "join_code": "SECRET2026",
        },
        headers=org["headers"],
    ).json()
    assert t["join_code"] == "SECRET2026"

    client.post(f"/api/tournaments/{t['id']}/status", json={"status": "open"}, headers=org["headers"])
    guest_det = client.get(f"/api/tournaments/{t['id']}").json()
    assert guest_det["join_code"] is None
    assert client.get("/api/tournaments").json() == []  # privat tidak terdaftar publik
    org_det = client.get(f"/api/tournaments/{t['id']}", headers=org["headers"]).json()
    assert org_det["join_code"] == "SECRET2026"

    client.post(f"/api/tournaments/{t['id']}/status", json={"status": "open"}, headers=org["headers"])
    assert (
        client.post(
            f"/api/tournaments/{t['id']}/register",
            json={"join_code": "WRONG"},
            headers=players[0]["headers"],
        ).status_code
        == 403
    )
    for p in players:
        r = client.post(
            f"/api/tournaments/{t['id']}/register",
            json={"join_code": "SECRET2026"},
            headers=p["headers"],
        )
        assert r.status_code == 201, r.text

    client.post(f"/api/tournaments/{t['id']}/start", headers=org["headers"])
    matches = client.get(f"/api/tournaments/{t['id']}/matches").json()
    assert len(matches) == 4
    third = next(m for m in matches if m["is_third_place"])
    final = next(m for m in matches if m["round_number"] == 2 and not m["is_third_place"])
    semis = [m for m in matches if m["round_number"] == 1]

    user_hdr = {p["user"]["id"]: p["headers"] for p in players}
    for s in semis:
        rep = client.post(
            f"/api/matches/{s['id']}/result",
            json={"score_p1": 2, "score_p2": 0},
            headers=user_hdr[s["player1_id"]],
        )
        assert rep.status_code == 201
        client.post(f"/api/matches/{s['id']}/verify", headers=org["headers"])

    matches_after = client.get(f"/api/tournaments/{t['id']}/matches").json()
    third_after = next(m for m in matches_after if m["id"] == third["id"])
    assert third_after["player1_id"] is not None and third_after["player2_id"] is not None

    final_after = next(m for m in matches_after if m["id"] == final["id"])
    client.post(
        f"/api/matches/{final_after['id']}/result",
        json={"score_p1": 2, "score_p2": 1},
        headers=user_hdr[final_after["player1_id"]],
    )
    client.post(f"/api/matches/{final_after['id']}/verify", headers=org["headers"])

    client.post(
        f"/api/matches/{third_after['id']}/result",
        json={"score_p1": 2, "score_p2": 0},
        headers=user_hdr[third_after["player1_id"]],
    )
    client.post(f"/api/matches/{third_after['id']}/verify", headers=org["headers"])

    lb = client.get(f"/api/tournaments/{t['id']}/leaderboard").json()
    assert lb[0]["user_id"] == final_after["player1_id"]
    assert lb[1]["user_id"] == final_after["player2_id"]
    assert lb[2]["user_id"] == third_after["player1_id"]
    assert lb[3]["user_id"] == third_after["player2_id"]

    assert (
        client.post(
            f"/api/tournaments/{t['id']}/status",
            json={"status": "finished"},
            headers=org["headers"],
        ).status_code
        == 200
    )
    champ_trophies = client.get(f"/api/users/{final_after['player1_id']}/trophies").json()
    assert len(champ_trophies) == 1 and champ_trophies[0]["rank"] == 1
    third_profile = client.get(f"/api/users/{third_after['player1_id']}").json()
    assert len(third_profile["trophies"]) == 1 and third_profile["trophies"][0]["rank"] == 3


# ---------- E5: Global Search & Content Reports Queue ----------
def test_e5_global_search_and_content_reports():
    client, sf = _create_app_client()
    admin = _create_admin(client, sf)
    org = _reg_login(client, "org_alpha", "orgalpha@test.com", "organizer")
    p1 = _reg_login(client, "phoenix_ace", "phoenix@test.com")
    game = _create_game(client, org["headers"], "Valo Search", "team", 2, "round_score")
    client.post(
        "/api/teams",
        json={"name": "Phoenix Rising", "tag": "PHX", "game_id": game["id"]},
        headers=p1["headers"],
    )
    client.post(
        "/api/tournaments",
        json={
            "name": "Phoenix Open Cup",
            "game_id": game["id"],
            "format": "single_elimination",
            "max_participants": 4,
            "is_private": True,
            "join_code": "HIDDEN99",
        },
        headers=org["headers"],
    )
    res = client.get("/api/search?q=phoenix")
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["tournaments"] == []  # draft privat tidak muncul di pencarian
    assert len(data["teams"]) == 1 and data["teams"][0]["tag"] == "PHX"
    assert len(data["users"]) == 1 and data["users"][0]["username"] == "phoenix_ace"

    post = client.post(
        "/api/posts", json={"content": "Posting spam di sini"}, headers=p1["headers"]
    ).json()
    rep = client.post(
        "/api/reports",
        json={"target_type": "post", "target_id": post["id"], "reason": "Konten spam berulang"},
        headers=org["headers"],
    )
    assert rep.status_code == 201, rep.text
    assert client.get("/api/admin/reports", headers=org["headers"]).status_code == 403
    assert (
        client.patch(
            f"/api/admin/reports/{rep.json()['id']}",
            json={"status": "resolved"},
            headers=org["headers"],
        ).status_code
        == 403
    )
    q_list = client.get("/api/admin/reports?status=open", headers=admin["headers"]).json()
    assert len(q_list) == 1
    resolved = client.patch(
        f"/api/admin/reports/{rep.json()['id']}",
        json={"status": "resolved", "resolution_note": "Sudah ditindaklanjuti"},
        headers=admin["headers"],
    )
    assert resolved.status_code == 200 and resolved.json()["status"] == "resolved"


# ---------- E6: Approval, Waitlist Auto-Promote, Custom Fields & Guest Privacy ----------
def test_e6_approval_waitlist_autopromote_and_custom_fields():
    client, _ = _create_app_client()
    org = _reg_login(client, "org_e6", "orge6@test.com", "organizer")
    p1 = _reg_login(client, "p1_e6", "p1e6@test.com")
    p2 = _reg_login(client, "p2_e6", "p2e6@test.com")
    p3 = _reg_login(client, "p3_e6", "p3e6@test.com")
    game = _create_game(client, org["headers"], "Game E6")

    t_app = client.post(
        "/api/tournaments",
        json={
            "name": "Approval Cup",
            "game_id": game["id"],
            "format": "single_elimination",
            "max_participants": 2,
            "require_approval": True,
            "registration_fields": [
                {"key": "discord", "label": "Discord ID", "required": True},
                {"key": "campus", "label": "Kampus", "required": False},
            ],
        },
        headers=org["headers"],
    ).json()
    client.post(f"/api/tournaments/{t_app['id']}/status", json={"status": "open"}, headers=org["headers"])

    assert (
        client.post(f"/api/tournaments/{t_app['id']}/register", json={}, headers=p1["headers"]).status_code
        == 422
    )
    reg1 = client.post(
        f"/api/tournaments/{t_app['id']}/register",
        json={"custom_answers": {"discord": "p1#9999", "campus": "UB"}},
        headers=p1["headers"],
    )
    assert reg1.status_code == 201 and reg1.json()["approval_status"] == "pending"

    guest_regs = client.get(f"/api/tournaments/{t_app['id']}/registrations").json()
    assert guest_regs[0]["custom_answers"] is None and guest_regs[0]["token"] is None
    org_regs = client.get(
        f"/api/tournaments/{t_app['id']}/registrations", headers=org["headers"]
    ).json()
    assert org_regs[0]["custom_answers"] == {"discord": "p1#9999", "campus": "UB"}

    assert (
        client.post(
            "/api/chat/rooms",
            json={"room_type": "tournament", "tournament_id": t_app["id"]},
            headers=p1["headers"],
        ).status_code
        == 403
    )

    app_res = client.post(
        f"/api/registrations/{reg1.json()['id']}/approve", headers=org["headers"]
    )
    assert app_res.status_code == 200 and app_res.json()["approval_status"] == "approved"
    assert (
        client.post(
            "/api/chat/rooms",
            json={"room_type": "tournament", "tournament_id": t_app["id"]},
            headers=p1["headers"],
        ).status_code
        == 200
    )

    t_wl = client.post(
        "/api/tournaments",
        json={
            "name": "Waitlist Cup",
            "game_id": game["id"],
            "format": "single_elimination",
            "max_participants": 2,
            "allow_waitlist": True,
        },
        headers=org["headers"],
    ).json()
    client.post(f"/api/tournaments/{t_wl['id']}/status", json={"status": "open"}, headers=org["headers"])
    assert (
        client.post(f"/api/tournaments/{t_wl['id']}/register", json={}, headers=p1["headers"]).json()[
            "approval_status"
        ]
        == "approved"
    )
    assert (
        client.post(f"/api/tournaments/{t_wl['id']}/register", json={}, headers=p2["headers"]).json()[
            "approval_status"
        ]
        == "approved"
    )
    wl_reg = client.post(f"/api/tournaments/{t_wl['id']}/register", json={}, headers=p3["headers"])
    assert wl_reg.status_code == 201 and wl_reg.json()["approval_status"] == "waitlisted"

    assert (
        client.delete(f"/api/tournaments/{t_wl['id']}/register", headers=p1["headers"]).status_code
        == 204
    )
    regs_wl = client.get(f"/api/tournaments/{t_wl['id']}/registrations").json()
    p3_reg = next(r for r in regs_wl if r["user_id"] == p3["user"]["id"])
    assert p3_reg["approval_status"] == "approved"


# ---------- Alembic Migration Roundtrip Test ----------
def test_alembic_fase_e_upgrade_downgrade_roundtrip(tmp_path: Path):
    backend_dir = Path(__file__).resolve().parent.parent
    db_file = tmp_path / "migration_e.db"
    env = {
        **os.environ,
        "DATABASE_URL": f"sqlite:///{db_file.as_posix()}",
    }
    up = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(backend_dir),
        env=env,
        capture_output=True,
        text=True,
    )
    assert up.returncode == 0, up.stderr + up.stdout
    down = subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "d4b8f6a0e525"],
        cwd=str(backend_dir),
        env=env,
        capture_output=True,
        text=True,
    )
    assert down.returncode == 0, down.stderr + down.stdout
    up2 = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(backend_dir),
        env=env,
        capture_output=True,
        text=True,
    )
    assert up2.returncode == 0, up2.stderr + up2.stdout


# ---------- Targeted Audit Patch Regression Tests ----------
def test_team_invite_code_privacy():
    client, sf = _create_app_client()
    admin = _create_admin(client, sf, username="admin_inv", email="admininv@test.com")
    org = _reg_login(client, "org_inv", "orginv@test.com", "organizer")
    cap = _reg_login(client, "cap_inv", "capinv@test.com", "player")
    mem = _reg_login(client, "mem_inv", "meminv@test.com", "player")
    outsider = _reg_login(client, "out_inv", "outinv@test.com", "player")
    game = _create_game(client, org["headers"], "MLBB Invite Test", participant_type="team", team_size=2)

    created = client.post(
        "/api/teams",
        json={"name": "Invite Guard Squad", "tag": "IGS", "game_id": game["id"]},
        headers=cap["headers"],
    )
    assert created.status_code == 201, created.text
    team = created.json()
    code = team["invite_code"]
    assert code

    join = client.post(
        "/api/teams/join",
        json={"invite_code": code},
        headers=mem["headers"],
    )
    assert join.status_code == 201, join.text
    # Anggota tidak melihat kode; kode berganti setelah dipakai
    assert join.json()["invite_code"] is None
    new_code = client.get(f"/api/teams/{team['id']}", headers=cap["headers"]).json()["invite_code"]
    assert new_code and new_code != code

    # Guest cannot see invite_code on list or detail
    guest_list = client.get("/api/teams").json()
    assert guest_list[0]["invite_code"] is None
    guest_detail = client.get(f"/api/teams/{team['id']}").json()
    assert guest_detail["invite_code"] is None

    # Non-member cannot see invite_code on list or detail
    out_list = client.get("/api/teams", headers=outsider["headers"]).json()
    assert out_list[0]["invite_code"] is None
    out_detail = client.get(f"/api/teams/{team['id']}", headers=outsider["headers"]).json()
    assert out_detail["invite_code"] is None

    mem_det = client.get(f"/api/teams/{team['id']}", headers=mem["headers"]).json()
    assert mem_det["invite_code"] is None

    # Hanya captain dan admin yang melihat invite_code
    for actor in (cap, admin):
        lst = client.get("/api/teams", headers=actor["headers"]).json()
        assert lst[0]["invite_code"] == new_code
        det = client.get(f"/api/teams/{team['id']}", headers=actor["headers"]).json()
        assert det["invite_code"] == new_code


def test_registration_close_at_enforced_utc():
    from models import Tournament

    client, sf = _create_app_client()
    org = _reg_login(client, "org_dl", "orgdl@test.com", "organizer")
    p1 = _reg_login(client, "p1_dl", "p1dl@test.com", "player")
    p2 = _reg_login(client, "p2_dl", "p2dl@test.com", "player")
    game = _create_game(client, org["headers"], "Tekken Deadline Test")

    past_close = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
    future_close = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()

    t_closed = client.post(
        "/api/tournaments",
        json={
            "name": "Deadline Passed Cup",
            "game_id": game["id"],
            "format": "single_elimination",
            "max_participants": 4,
            "registration_close_at": past_close,
        },
        headers=org["headers"],
    ).json()
    assert client.post(
        f"/api/tournaments/{t_closed['id']}/status",
        json={"status": "open"},
        headers=org["headers"],
    ).status_code == 200
    r_closed = client.post(
        f"/api/tournaments/{t_closed['id']}/register",
        json={"in_game_id": "DL#1"},
        headers=p1["headers"],
    )
    assert r_closed.status_code == 409, r_closed.text

    # Naive UTC timestamp stored directly in SQLite also rejected safely
    with sf() as db:
        t_row = db.get(Tournament, t_closed["id"])
        t_row.registration_close_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=5)
        db.commit()
    r_naive = client.post(
        f"/api/tournaments/{t_closed['id']}/register",
        json={"in_game_id": "DL#2"},
        headers=p2["headers"],
    )
    assert r_naive.status_code == 409, r_naive.text

    t_open = client.post(
        "/api/tournaments",
        json={
            "name": "Deadline Open Cup",
            "game_id": game["id"],
            "format": "single_elimination",
            "max_participants": 4,
            "registration_close_at": future_close,
        },
        headers=org["headers"],
    ).json()
    assert client.post(
        f"/api/tournaments/{t_open['id']}/status",
        json={"status": "open"},
        headers=org["headers"],
    ).status_code == 200
    r_open = client.post(
        f"/api/tournaments/{t_open['id']}/register",
        json={"in_game_id": "OPEN#1"},
        headers=p1["headers"],
    )
    assert r_open.status_code == 201, r_open.text


def test_reapply_after_rejected_individual_and_team():
    client, _ = _create_app_client()
    org = _reg_login(client, "org_re", "orgre@test.com", "organizer")
    p1 = _reg_login(client, "p1_re", "p1re@test.com", "player")
    cap = _reg_login(client, "cap_re", "capre@test.com", "player")
    mem_h = _reg_login(client, "mem_re", "memre@test.com", "player")
    sub_h = _reg_login(client, "sub_re", "subre@test.com", "player")
    game_ind = _create_game(client, org["headers"], "Tekken Reapply")
    game_team = _create_game(client, org["headers"], "MLBB Reapply", participant_type="team", team_size=2)

    # Individual flow
    t_ind = client.post(
        "/api/tournaments",
        json={
            "name": "Reapply Ind Cup",
            "game_id": game_ind["id"],
            "format": "single_elimination",
            "max_participants": 4,
            "require_approval": True,
            "registration_fields": [{"key": "discord", "label": "Discord", "required": True}],
        },
        headers=org["headers"],
    ).json()
    assert client.post(
        f"/api/tournaments/{t_ind['id']}/status",
        json={"status": "open"},
        headers=org["headers"],
    ).status_code == 200

    first = client.post(
        f"/api/tournaments/{t_ind['id']}/register",
        json={"in_game_id": "OLD#01", "custom_answers": {"discord": "old#1234"}},
        headers=p1["headers"],
    )
    assert first.status_code == 201, first.text
    first_reg = first.json()
    assert first_reg["approval_status"] == "pending"

    rej = client.post(
        f"/api/registrations/{first_reg['id']}/reject",
        json={"reason": "ID discord belum sesuai aturan"},
        headers=org["headers"],
    )
    assert rej.status_code == 200, rej.text
    assert rej.json()["approval_status"] == "rejected"
    assert rej.json()["is_active"] is False

    reapply = client.post(
        f"/api/tournaments/{t_ind['id']}/register",
        json={"in_game_id": "NEW#99", "custom_answers": {"discord": "new#5678"}},
        headers=p1["headers"],
    )
    assert reapply.status_code == 201, reapply.text
    re_reg = reapply.json()
    assert re_reg["id"] == first_reg["id"]
    assert re_reg["approval_status"] == "pending"
    assert re_reg["is_active"] is True
    assert re_reg["in_game_id"] == "NEW#99"
    assert re_reg["custom_answers"] == {"discord": "new#5678"}

    dup = client.post(
        f"/api/tournaments/{t_ind['id']}/register",
        json={"in_game_id": "DUP#00", "custom_answers": {"discord": "dup#0000"}},
        headers=p1["headers"],
    )
    assert dup.status_code == 409

    # Team flow
    team = client.post(
        "/api/teams",
        json={"name": "Reapply Squad", "tag": "RPL", "game_id": game_team["id"]},
        headers=cap["headers"],
    ).json()
    client.post(f"/api/teams/{team['id']}/invitations", json={"username": "mem_re"}, headers=cap["headers"])
    client.post(f"/api/teams/{team['id']}/invitation/accept", headers=mem_h["headers"])

    t_team = client.post(
        "/api/tournaments",
        json={
            "name": "Reapply Team Cup",
            "game_id": game_team["id"],
            "format": "single_elimination",
            "max_participants": 4,
            "require_approval": True,
        },
        headers=org["headers"],
    ).json()
    assert client.post(
        f"/api/tournaments/{t_team['id']}/status",
        json={"status": "open"},
        headers=org["headers"],
    ).status_code == 200

    t_first = client.post(
        f"/api/tournaments/{t_team['id']}/register",
        json={"team_id": team["id"], "in_game_id": "T-OLD"},
        headers=cap["headers"],
    )
    assert t_first.status_code == 201, t_first.text
    t_first_reg = t_first.json()
    assert client.post(
        f"/api/registrations/{t_first_reg['id']}/reject",
        json={"reason": "Lengkapi anggota cadangan dahulu"},
        headers=org["headers"],
    ).status_code == 200

    client.post(f"/api/teams/{team['id']}/invitations", json={"username": "sub_re"}, headers=cap["headers"])
    client.post(f"/api/teams/{team['id']}/invitation/accept", headers=sub_h["headers"])
    t_reapply = client.post(
        f"/api/tournaments/{t_team['id']}/register",
        json={"team_id": team["id"], "in_game_id": "T-NEW"},
        headers=cap["headers"],
    )
    assert t_reapply.status_code == 201, t_reapply.text
    t_re_reg = t_reapply.json()
    assert t_re_reg["id"] == t_first_reg["id"]
    assert t_re_reg["approval_status"] == "pending"
    assert t_re_reg["is_active"] is True
    assert t_re_reg["in_game_id"] == "T-NEW"
    roster_names = {m["username"] for m in t_re_reg["roster_snapshot"]}
    assert {"cap_re", "mem_re", "sub_re"}.issubset(roster_names)


def test_admin_list_users_rbac_and_search():
    client, sf = _create_app_client()
    admin = _create_admin(client, sf, username="admin_lu", email="adminlu@test.com")
    org = _reg_login(client, "org_lu", "orglu@test.com", "organizer")
    p1 = _reg_login(client, "alpha_user", "alpha@test.com", "player")
    _reg_login(client, "beta_user", "beta@test.com", "player")

    assert client.get("/api/admin/users").status_code == 401
    assert client.get("/api/admin/users", headers=p1["headers"]).status_code == 403
    assert client.get("/api/admin/users", headers=org["headers"]).status_code == 403

    # Suspend alpha_user and ensure it stays visible to admin
    st = client.patch(
        f"/api/admin/users/{p1['user']['id']}/status",
        json={"is_active": False},
        headers=admin["headers"],
    )
    assert st.status_code == 200, st.text

    all_users = client.get("/api/admin/users", headers=admin["headers"])
    assert all_users.status_code == 200, all_users.text
    names = {u["username"] for u in all_users.json()}
    assert {"admin_lu", "org_lu", "alpha_user", "beta_user"}.issubset(names)

    filtered = client.get("/api/admin/users?q=alpha", headers=admin["headers"])
    assert filtered.status_code == 200
    items = filtered.json()
    assert len(items) == 1
    assert items[0]["username"] == "alpha_user"
    assert items[0]["is_active"] is False
