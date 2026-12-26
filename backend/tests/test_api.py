import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models  # noqa: F401
from database import Base
from main import create_app
from ai_evaluator.interfaces import IAIEvaluator
from ai_evaluator.mock_evaluator import MockAIEvaluator
from ai_evaluator.simulated import SimulatedFailureEvaluator
from retry_fallback.event_log import InMemoryEventLogger
from retry_fallback.policy import RetryPolicy
from realtime.publisher import InMemoryPublisher, ResilientPublisher
from retry_fallback.caller import ResilientCaller
from retry_fallback.errors import TransientServiceError

PASSWORD = "Passw0rdOk"

def build_client(evaluator=None, fallback_evaluator=None, publisher=None):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def enable_fk(dbapi_conn, _):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    app = create_app(
        sessionmaker(bind=engine, autoflush=False),
        evaluator=evaluator or MockAIEvaluator(),
        fallback_evaluator=fallback_evaluator,
        retry_policy=RetryPolicy(base_delay=0),          # tes tidak perlu menunggu
        event_logger=InMemoryEventLogger(),              # tes tidak menulis ke file log asli
        publisher=publisher or InMemoryPublisher()
    )
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def client():
    with build_client() as c:
        yield c

# ---------- helpers ----------
def signup(client, username, role="player"):
    email = f"{username}@mail.com"
    r = client.post("/api/auth/register",
                    json={"username": username, "email": email, "password": PASSWORD, "role": role})
    assert r.status_code == 201, r.text
    token = client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).json()["access_token"]
    client.cookies.clear()
    return {"id": r.json()["id"], "headers": {"Authorization": f"Bearer {token}"}}


def make_game(client, org, **overrides):
    body = {"name": "Street Fighter", "participant_type": "individual", "team_size": 1,
            "scoring_type": "win_loss", "default_best_of": 1}
    body.update(overrides)
    r = client.post("/api/games", json=body, headers=org["headers"])
    assert r.status_code == 201, r.text
    return r.json()


def make_tournament(client, org, game, fmt="single_elimination", name="Cup One", slots=8):
    r = client.post("/api/tournaments", headers=org["headers"], json={
        "name": name, "game_id": game["id"], "format": fmt, "max_participants": slots})
    assert r.status_code == 201, r.text
    return r.json()


def open_with_players(client, org, tournament, n):
    tid = tournament["id"]
    r = client.post(f"/api/tournaments/{tid}/status", json={"status": "open"}, headers=org["headers"])
    assert r.status_code == 200, r.text
    players = [signup(client, f"player{i}") for i in range(1, n + 1)]
    for p in players:
        assert client.post(f"/api/tournaments/{tid}/register", headers=p["headers"]).status_code == 201
    return players


# ---------- auth ----------
def test_register_returns_201_and_hides_password(client):
    r = client.post("/api/auth/register",
                    json={"username": "budi_01", "email": "budi@mail.com", "password": PASSWORD})
    assert r.status_code == 201
    assert r.json()["role"] == "user"
    assert "password" not in r.text


def test_register_duplicate_email_409(client):
    signup(client, "budi")
    r = client.post("/api/auth/register",
                    json={"username": "budi2", "email": "budi@mail.com", "password": PASSWORD})
    assert r.status_code == 409


@pytest.mark.parametrize("payload", [
    {},                                                                                   # field kosong
    {"username": "ab", "email": "a@mail.com", "password": PASSWORD},                      # terlalu pendek
    {"username": "budi", "email": "bukan-email", "password": PASSWORD},                   # format salah
    {"username": "budi", "email": "a@mail.com", "password": "pendek1"},                   # password pendek
    {"username": "budi", "email": "a@mail.com", "password": "hanyahuruf"},                # tanpa angka
    {"username": "bu di", "email": "a@mail.com", "password": PASSWORD},                   # karakter ilegal
    {"username": "budi", "email": "a@mail.com", "password": PASSWORD, "role": "admin"},   # role tidak boleh
])
def test_register_invalid_payload_422(client, payload):
    r = client.post("/api/auth/register", json=payload)
    assert r.status_code == 422
    assert PASSWORD not in r.text           # input tidak dikembalikan


def test_login_success_and_wrong_password_401(client):
    signup(client, "budi")
    assert client.post("/api/auth/login", json={"email": "budi@mail.com", "password": "Salah123"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "tidak@ada.com", "password": PASSWORD}).status_code == 401


def test_protected_endpoints_require_token(client):
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/tournaments", json={}).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer rusak"}).status_code == 401


def test_me_returns_current_user(client):
    p = signup(client, "budi")
    assert client.get("/api/auth/me", headers=p["headers"]).json()["username"] == "budi"


# ---------- games & tournaments ----------
def test_guest_cannot_create_game_401(client):
    r = client.post("/api/games", json={
        "name": "X Game", "participant_type": "individual", "scoring_type": "win_loss"})
    assert r.status_code == 401


def test_create_game_validation_and_duplicate(client):
    org = signup(client, "org1", "organizer")
    make_game(client, org)
    dup = client.post("/api/games", headers=org["headers"], json={
        "name": "street fighter", "participant_type": "individual", "scoring_type": "win_loss"})
    assert dup.status_code == 409
    bad = client.post("/api/games", headers=org["headers"], json={
        "name": "Game Tim", "participant_type": "team", "team_size": 1, "scoring_type": "win_loss"})
    assert bad.status_code == 422


def test_create_tournament_201_and_invalid_422(client):
    org = signup(client, "org1", "organizer")
    game = make_game(client, org)
    t = make_tournament(client, org, game)
    assert t["status"] == "draft"

    base = {"name": "Cup Two", "game_id": game["id"], "format": "single_elimination", "max_participants": 8}
    for override in ({"name": ""}, {"max_participants": 1}, {"max_participants": "abc"},
                     {"format": "swiss"}, {"game_id": 0}):
        r = client.post("/api/tournaments", headers=org["headers"], json={**base, **override})
        assert r.status_code == 422, override
    unknown_game = client.post("/api/tournaments", headers=org["headers"], json={**base, "game_id": 999})
    assert unknown_game.status_code == 404


def test_list_and_detail_and_not_found(client):
    org = signup(client, "org1", "organizer")
    t = make_tournament(client, org, make_game(client, org))
    assert len(client.get("/api/tournaments", headers=org["headers"]).json()) == 1
    detail = client.get(f"/api/tournaments/{t['id']}", headers=org["headers"]).json()
    assert detail["game"]["name"] == "Street Fighter" and detail["participants"] == 0
    assert client.get("/api/tournaments/999").status_code == 404


def test_patch_and_delete_rules(client):
    org = signup(client, "org1", "organizer")
    other = signup(client, "org2", "organizer")
    t = make_tournament(client, org, make_game(client, org))
    url = f"/api/tournaments/{t['id']}"

    assert client.patch(url, json={"name": "Nama Baru"}, headers=org["headers"]).json()["name"] == "Nama Baru"
    assert client.patch(url, json={"name": "ab"}, headers=org["headers"]).status_code == 422
    assert client.patch(url, json={"name": "Hack"}, headers=other["headers"]).status_code == 403
    assert client.delete(url, headers=other["headers"]).status_code == 403
    assert client.delete(url, headers=org["headers"]).status_code == 204
    assert client.get(url).status_code == 404

    t2 = make_tournament(client, org, make_game(client, org, name="Tekken"), name="Cup Tiga")
    client.post(f"/api/tournaments/{t2['id']}/status", json={"status": "open"}, headers=org["headers"])
    assert client.delete(f"/api/tournaments/{t2['id']}", headers=org["headers"]).status_code == 409


def test_organizer_edit_schedule_and_description_rules(client):
    org = signup(client, "org_sched", "organizer")
    other = signup(client, "user_other")
    t = make_tournament(client, org, make_game(client, org, name="Sched Game"), name="Cup Jadwal")
    tid = t["id"]
    url = f"/api/tournaments/{tid}"

    # Buka pendaftaran: jadwal dan deskripsi bisa diedit
    client.post(f"{url}/status", json={"status": "open"}, headers=org["headers"])
    r_open = client.patch(
        url,
        json={
            "description": "Deskripsi awal open",
            "start_at": "2030-06-10T10:00:00Z",
            "registration_close_at": "2030-06-09T10:00:00Z",
        },
        headers=org["headers"],
    )
    assert r_open.status_code == 200
    body = r_open.json()
    assert body["description"] == "Deskripsi awal open"
    assert body["start_at"] is not None
    assert body["registration_close_at"] is not None

    # Tutup pendaftaran > jadwal mulai ditolak
    r_bad_dates = client.patch(
        url,
        json={
            "start_at": "2030-06-09T10:00:00Z",
            "registration_close_at": "2030-06-10T10:00:00Z",
        },
        headers=org["headers"],
    )
    assert r_bad_dates.status_code == 422

    # Daftarkan 2 peserta lalu mulai turnamen (ongoing / Live)
    players = [signup(client, "sp1"), signup(client, "sp2")]
    for p in players:
        assert client.post(f"{url}/register", headers=p["headers"]).status_code == 201
    assert client.post(f"{url}/start", headers=org["headers"]).status_code == 200

    # Saat Live: deskripsi tetap bisa diedit
    r_desc = client.patch(url, json={"description": "Deskripsi saat live"}, headers=org["headers"])
    assert r_desc.status_code == 200
    assert r_desc.json()["description"] == "Deskripsi saat live"

    # Saat Live: jadwal mulai, tutup pendaftaran, dan field lain terkunci
    assert (
        client.patch(url, json={"start_at": "2030-06-12T10:00:00Z"}, headers=org["headers"]).status_code
        == 409
    )
    assert (
        client.patch(
            url,
            json={"registration_close_at": "2030-06-11T10:00:00Z"},
            headers=org["headers"],
        ).status_code
        == 409
    )
    assert client.patch(url, json={"name": "Nama Diubah"}, headers=org["headers"]).status_code == 409

    # Non-organizer ditolak
    assert client.patch(url, json={"description": "Hack"}, headers=other["headers"]).status_code == 403

    # Selesaikan turnamen -> deskripsi juga terkunci
    matches = client.get(f"{url}/matches").json()
    m_id = matches[0]["id"]
    client.post(
        f"/api/matches/{m_id}/result",
        json={"score_p1": 2, "score_p2": 0},
        headers=org["headers"],
    )
    assert client.post(f"{url}/status", json={"status": "finished"}, headers=org["headers"]).status_code == 200
    assert (
        client.patch(url, json={"description": "Setelah selesai"}, headers=org["headers"]).status_code
        == 409
    )


def test_register_rules(client):
    org = signup(client, "org1", "organizer")
    t = make_tournament(client, org, make_game(client, org), slots=2)
    tid = t["id"]
    player = signup(client, "player1")

    assert client.post(f"/api/tournaments/{tid}/register", headers=player["headers"]).status_code == 409  # belum open
    client.post(f"/api/tournaments/{tid}/status", json={"status": "open"}, headers=org["headers"])
    assert client.post(f"/api/tournaments/{tid}/register", headers=player["headers"]).status_code == 201
    assert client.post(f"/api/tournaments/{tid}/register", headers=player["headers"]).status_code == 409  # duplikat
    client.post(f"/api/tournaments/{tid}/register", headers=signup(client, "player2")["headers"])
    assert client.post(f"/api/tournaments/{tid}/register", headers=signup(client, "player3")["headers"]).status_code == 409  # penuh


# ---------- alur lengkap ----------
def test_full_single_elimination_flow(client):
    org = signup(client, "org1", "organizer")
    t = make_tournament(client, org, make_game(client, org))
    players = open_with_players(client, org, t, 4)
    tid = t["id"]

    assert client.post(f"/api/tournaments/{tid}/start", headers=org["headers"]).status_code == 200
    matches = client.get(f"/api/tournaments/{tid}/matches").json()
    assert len(matches) == 3
    m1 = matches[0]
    assert m1["player1_id"] == players[0]["id"]

    # skor seri ditolak, peserta lain tidak boleh lapor
    outsider = next(p for p in players if p["id"] not in (m1["player1_id"], m1["player2_id"]))
    assert client.post(f"/api/matches/{m1['id']}/result", json={"score_p1": 2, "score_p2": 2},
                       headers=players[0]["headers"]).status_code == 422
    assert client.post(f"/api/matches/{m1['id']}/result", json={"score_p1": 3, "score_p2": 1},
                       headers=outsider["headers"]).status_code == 403

    r = client.post(f"/api/matches/{m1['id']}/result", json={"score_p1": 3, "score_p2": 1},
                    headers=players[0]["headers"])
    assert r.status_code == 201 and r.json()["verified"] is False

    assert client.post(f"/api/matches/{m1['id']}/verify", headers=players[0]["headers"]).status_code == 403
    verified = client.post(f"/api/matches/{m1['id']}/verify", headers=org["headers"])
    assert verified.status_code == 200 and verified.json()["winner_id"] == players[0]["id"]

    # hasil terverifikasi tidak bisa diubah lagi
    assert client.post(f"/api/matches/{m1['id']}/result", json={"score_p1": 0, "score_p2": 5},
                       headers=players[0]["headers"]).status_code == 409

    final = [m for m in client.get(f"/api/tournaments/{tid}/matches").json() if m["round_number"] == 2][0]
    assert final["player1_id"] == players[0]["id"]

    board = client.get(f"/api/tournaments/{tid}/leaderboard").json()
    assert board[0]["user_id"] == players[0]["id"] and board[0]["wins"] == 1 and board[0]["rank"] == 1

    report = client.get(f"/api/tournaments/{tid}/report").json()["report"]
    assert "Cup One" in report and "1/3" in report

    dash = client.get("/api/dashboard", headers=org["headers"]).json()
    assert dash["tournaments"] == 1 and dash["registrations"] == 4


def test_battle_royale_flow(client):
    org = signup(client, "org1", "organizer")
    game = make_game(client, org, name="Free Fire", scoring_type="battle_royale_points",
                     points_config={"placement": [12, 9, 8, 7], "per_kill": 1})
    t = make_tournament(client, org, game, fmt="battle_royale_points", name="BR Cup")
    players = open_with_players(client, org, t, 4)
    tid = t["id"]
    client.post(f"/api/tournaments/{tid}/start", headers=org["headers"])

    matches = client.get(f"/api/tournaments/{tid}/matches").json()
    assert len(matches) == 3
    url = f"/api/matches/{matches[0]['id']}/placements"
    ids = [p["id"] for p in players]

    def entries(order):
        return [{"participant_id": pid, "placement": pl, "kills": k} for pid, pl, k in order]

    full = entries([(ids[0], 1, 2), (ids[1], 2, 0), (ids[2], 3, 1), (ids[3], 4, 5)])

    assert client.post(url, json={"entries": full}, headers=players[0]["headers"]).status_code == 403
    assert client.post(url, json={"entries": full[:3]}, headers=org["headers"]).status_code == 422   # peserta kurang
    dup_place = entries([(ids[0], 1, 0), (ids[1], 1, 0), (ids[2], 3, 0), (ids[3], 4, 0)])
    assert client.post(url, json={"entries": dup_place}, headers=org["headers"]).status_code == 422

    r = client.post(url, json={"entries": full}, headers=org["headers"])
    assert r.status_code == 200
    standings = r.json()["standings"]
    assert standings[0]["participant_id"] == ids[0] and standings[0]["points"] == 14
    assert standings[1]["participant_id"] == ids[3] and standings[1]["points"] == 12

    assert client.post(url, json={"entries": full}, headers=org["headers"]).status_code == 409    # sudah tercatat

    board = client.get(f"/api/tournaments/{tid}/leaderboard").json()
    assert board[0]["user_id"] == ids[0] and board[0]["points"] == 14 and board[0]["wins"] == 1


# ---------- audit & dokumentasi ----------
def test_audit_log_records_requests(client):
    org = signup(client, "org1")
    player = signup(client, "player1")
    client.get("/api/tournaments/999")                      # 404

    assert client.get("/api/audit/summary", headers=player["headers"]).status_code == 403

    # Riwayat user biasa hanya berisi aktivitasnya sendiri
    client.post("/api/games", headers=org["headers"], json={
        "name": "Audit Game", "participant_type": "individual", "scoring_type": "win_loss"})
    mine = client.get("/api/audit/history", headers=org["headers"]).json()
    assert mine and all(h["user_id"] == org["id"] for h in mine)
    theirs = client.get("/api/audit/history", headers=player["headers"]).json()
    assert all(h["user_id"] == player["id"] for h in theirs)


def test_swagger_docs_available(client):
    assert client.get("/docs").status_code == 200
    assert "/api/tournaments" in client.get("/openapi.json").json()["paths"]


# ---------- AI evaluator ----------
def test_ai_evaluator_endpoints(client):
    org = signup(client, "org1", "organizer")
    t = make_tournament(client, org, make_game(client, org))
    tid = t["id"]
    client.post(f"/api/tournaments/{tid}/status", json={"status": "open"}, headers=org["headers"])
    p1, p2 = signup(client, "player1"), signup(client, "player2")

    r1 = client.post(f"/api/tournaments/{tid}/register", json={"in_game_id": "Player#1234"},
                     headers=p1["headers"])
    r2 = client.post(f"/api/tournaments/{tid}/register", headers=p2["headers"])
    assert r1.status_code == 201 and r1.json()["in_game_id"] == "Player#1234"
    assert r2.status_code == 201 and r2.json()["in_game_id"] is None

    ok = client.post(f"/api/registrations/{r1.json()['id']}/evaluate", headers=org["headers"])
    assert ok.status_code == 200
    assert ok.json()["grade"] == "A" and ok.json()["source"] == "ai"
    weak = client.post(f"/api/registrations/{r2.json()['id']}/evaluate", headers=org["headers"]).json()
    assert weak["grade"] == "C"

    assert client.post(f"/api/registrations/{r1.json()['id']}/evaluate", headers=p1["headers"]).status_code == 403
    assert client.post("/api/registrations/999/evaluate", headers=org["headers"]).status_code == 404

    client.post(f"/api/tournaments/{tid}/start", headers=org["headers"])
    match = client.get(f"/api/tournaments/{tid}/matches").json()[0]
    assert client.post(f"/api/matches/{match['id']}/evaluate", headers=org["headers"]).status_code == 409

    client.post(f"/api/matches/{match['id']}/result", headers=p1["headers"], json={
        "score_p1": 2, "score_p2": 0, "evidence_url": "https://img.example.com/win.png"})
    ev = client.post(f"/api/matches/{match['id']}/evaluate", headers=org["headers"]).json()
    assert ev["kind"] == "match_report" and ev["grade"] == "A"


# ---------- retry & fallback ----------
class BrokenFallback(IAIEvaluator):
    def evaluate(self, request):
        raise RuntimeError("fallback rusak")


def registered_player(c):
    org = signup(c, "org1", "organizer")
    t = make_tournament(c, org, make_game(c, org))
    tid = t["id"]
    c.post(f"/api/tournaments/{tid}/status", json={"status": "open"}, headers=org["headers"])
    player = signup(c, "player1")
    reg = c.post(f"/api/tournaments/{tid}/register", json={"in_game_id": "Player#1234"},
                 headers=player["headers"]).json()
    return org, reg


def test_api_flaky_evaluator_recovers_with_retry():
    flaky = SimulatedFailureEvaluator(MockAIEvaluator(), fail_times=2)
    with build_client(evaluator=flaky) as c:
        org, reg = registered_player(c)
        r = c.post(f"/api/registrations/{reg['id']}/evaluate", headers=org["headers"])
        assert r.status_code == 200
        body = r.json()
        assert body["source"] == "ai" and body["attempts"] == 3 and body["grade"] == "A"
        records = c.app.state.event_logger.records
        statuses = [x["status"] for x in records if x["service"] == "ai_evaluator"]
        assert statuses == ["failed", "failed", "success"]


def test_api_down_evaluator_uses_marked_fallback():
    down = SimulatedFailureEvaluator(MockAIEvaluator(), always_fail=True)
    with build_client(evaluator=down) as c:
        org, reg = registered_player(c)
        r = c.post(f"/api/registrations/{reg['id']}/evaluate", headers=org["headers"])
        assert r.status_code == 200                       # aplikasi tetap berjalan
        body = r.json()
        assert body["source"] == "fallback" and body["attempts"] == 4
        assert body["grade"] == "B" and "Fallback lokal" in body["notes"]
        records = c.app.state.event_logger.records
        assert records[-1]["fallback_activated"] is True
        assert sum(1 for x in records if x["status"] == "failed") == 4


def test_api_returns_503_when_service_and_fallback_both_fail():
    down = SimulatedFailureEvaluator(MockAIEvaluator(), always_fail=True)
    with build_client(evaluator=down, fallback_evaluator=BrokenFallback()) as c:
        org, reg = registered_player(c)
        r = c.post(f"/api/registrations/{reg['id']}/evaluate", headers=org["headers"])
        assert r.status_code == 503
        assert r.json()["error"]["type"] == "service_unavailable"
        assert "fallback rusak" not in r.text             # detail internal tidak bocor


# ---------- chat & real-time ----------
def chat_setup(c, n_players=2):
    org = signup(c, "org1", "organizer")
    t = make_tournament(c, org, make_game(c, org))
    players = open_with_players(c, org, t, n_players)
    c.post(f"/api/tournaments/{t['id']}/start", headers=org["headers"])
    match = c.get(f"/api/tournaments/{t['id']}/matches").json()[0]
    return org, players, t, match


def test_chat_access_and_flow(client):
    org, players, _, match = chat_setup(client)
    outsider = signup(client, "outsider")
    url = f"/api/matches/{match['id']}/chat"

    assert client.get(url).status_code == 401
    assert client.get(url, headers=outsider["headers"]).status_code == 403
    assert client.post(url, json={"content": "halo"}, headers=outsider["headers"]).status_code == 403

    r = client.post(url, json={"content": "  siap bertanding  "}, headers=players[0]["headers"])
    assert r.status_code == 201
    assert r.json()["content"] == "siap bertanding" and r.json()["sender_username"] == "player1"
    assert client.post(url, json={"content": "ayo"}, headers=org["headers"]).status_code == 201

    history = client.get(url, headers=players[1]["headers"]).json()
    assert [m["content"] for m in history] == ["siap bertanding", "ayo"]
    assert client.get("/api/matches/999/chat", headers=org["headers"]).status_code == 404


@pytest.mark.parametrize("content", ["", "   ", "x" * 501])
def test_chat_rejects_invalid_content(client, content):
    _, players, _, match = chat_setup(client)
    r = client.post(f"/api/matches/{match['id']}/chat", json={"content": content},
                    headers=players[0]["headers"])
    assert r.status_code == 422


def test_chat_rate_limit(client):
    _, players, _, match = chat_setup(client)
    url = f"/api/matches/{match['id']}/chat"
    for i in range(5):
        assert client.post(url, json={"content": f"pesan {i}"}, headers=players[0]["headers"]).status_code == 201
    r = client.post(url, json={"content": "pesan ke-6"}, headers=players[0]["headers"])
    assert r.status_code == 429 and r.json()["error"]["type"] == "rate_limited"


def test_chat_closed_after_result_verified(client):
    org, players, _, match = chat_setup(client)
    url = f"/api/matches/{match['id']}/chat"
    client.post(f"/api/matches/{match['id']}/result", json={"score_p1": 3, "score_p2": 1},
                headers=players[0]["headers"])
    client.post(f"/api/matches/{match['id']}/verify", headers=org["headers"])
    assert client.post(url, json={"content": "gg"}, headers=players[0]["headers"]).status_code == 409
    assert client.get(url, headers=players[0]["headers"]).status_code == 200      # riwayat tetap terbaca


def test_realtime_events_are_published(client):
    org = signup(client, "org1", "organizer")
    t = make_tournament(client, org, make_game(client, org))
    players = open_with_players(client, org, t, 2)
    client.post(f"/api/tournaments/{t['id']}/start", headers=org["headers"])

    events = client.app.state.publisher.events
    updates = [e for e in events if e["event"] == "tournament_update"]
    assert {"status_changed", "started"} <= {e["payload"]["reason"] for e in updates}
    assert all(e["rooms"] == [f"tournament:{t['id']}"] for e in updates)

    notified = {room for e in events if e["event"] == "notification" for room in e["rooms"]}
    assert {f"user:{p['id']}" for p in players} <= notified


class DownPublisher:
    def publish(self, event, payload, rooms=None):
        raise TransientServiceError("server real-time mati")


def test_api_keeps_working_when_realtime_server_is_down():
    caller = ResilientCaller("realtime_publisher", InMemoryEventLogger(),
                             RetryPolicy(max_retries=2, base_delay=0), sleep=lambda s: None)
    with build_client(publisher=ResilientPublisher(DownPublisher(), caller)) as c:
        org = signup(c, "org1", "organizer")
        t = make_tournament(c, org, make_game(c, org))
        r = c.post(f"/api/tournaments/{t['id']}/status", json={"status": "open"}, headers=org["headers"])
        assert r.status_code == 200

def test_every_user_can_host_and_sees_only_own_dashboard(client):
    a, b = signup(client, "host_a"), signup(client, "host_b")
    game = client.post("/api/games", headers=a["headers"], json={
        "name": "Satu Role", "participant_type": "individual", "team_size": 1,
        "scoring_type": "win_loss", "default_best_of": 1,
    })
    assert game.status_code == 201, game.text
    t = client.post("/api/tournaments", headers=a["headers"], json={
        "game_id": game.json()["id"], "name": "Cup Saya", "format": "single_elimination",
        "max_participants": 4,
    })
    assert t.status_code == 201, t.text
    assert client.get("/api/auth/me", headers=a["headers"]).json()["role"] == "user"
    assert client.get("/api/dashboard", headers=a["headers"]).json()["tournaments"] == 1
    mine = client.get("/api/dashboard", headers=b["headers"]).json()
    assert mine["tournaments"] == 0 and mine["users"] is None
    history = client.get("/api/audit/history", headers=b["headers"]).json()
    me_b = client.get("/api/auth/me", headers=b["headers"]).json()["id"]
    assert all(row["user_id"] == me_b for row in history)
    assert client.get("/api/audit/summary", headers=b["headers"]).status_code == 403
    assert client.get(f"/api/users/{me_b}").json()["is_organizer"] is False


def test_tournament_shows_organizer_name(client):
    host = signup(client, "panitia_01")
    t = make_tournament(client, host, make_game(client, host))
    assert t["organizer_name"] == "panitia_01"
    assert client.post(f"/api/tournaments/{t['id']}/status", json={"status": "open"},
                       headers=host["headers"]).status_code == 200
    assert client.get("/api/tournaments").json()[0]["organizer_name"] == "panitia_01"
    assert client.get(f"/api/tournaments/{t['id']}").json()["organizer_name"] == "panitia_01"


def test_api_match_double_elimination_mengirim_alur_bracket(client):
    org = signup(client, "host_de")
    t = make_tournament(client, org, make_game(client, org), fmt="double_elimination")
    open_with_players(client, org, t, 4)
    assert client.post(f"/api/tournaments/{t['id']}/start", headers=org["headers"]).status_code == 200
    matches = client.get(f"/api/tournaments/{t['id']}/matches").json()
    feeds = [(m["next_match_id"], m["next_slot"]) for m in matches if m["next_match_id"]]
    feeds += [(m["loser_next_match_id"], m["loser_slot"]) for m in matches if m["loser_next_match_id"]]
    assert all(slot in (1, 2) for _, slot in feeds)
    assert len(feeds) == len(set(feeds)) == 2 * len(matches) - 4
