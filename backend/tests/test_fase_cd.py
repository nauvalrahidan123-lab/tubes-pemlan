import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from business_logic.notifier import InMemoryNotifier
from business_logic.social_service import SocialService
from business_logic.tournament_service import TournamentService
from data_access.repository import TournamentRepository
from data_access.social_repository import SocialRepository
from data_access.user_repository import UserRepository
from database import Base
from main import create_app
from models import (
    Follow,
    Game,
    Match,
    MatchResult,
    Post,
    PostComment,
    PostLike,
    Registration,
    Team,
    Tournament,
    User,
    UserProfile,
)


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


class _QueryCounter:
    def __init__(self, engine):
        self.engine = engine
        self.count = 0

    def _inc(self, conn, cursor, statement, parameters, context, executemany):
        self.count += 1

    def __enter__(self):
        self.count = 0
        event.listen(self.engine, "before_cursor_execute", self._inc)
        return self

    def __exit__(self, exc_type, exc, tb):
        event.remove(self.engine, "before_cursor_execute", self._inc)


def _register_and_login(client: TestClient, username: str, email: str, role: str = "player"):
    r = client.post(
        "/api/auth/register",
        json={"username": username, "email": email, "password": "Password1", "role": role},
    )
    assert r.status_code == 201, r.text
    user = r.json()
    tok = client.post("/api/auth/login", json={"email": email, "password": "Password1"}).json()[
        "access_token"
    ]
    client.cookies.clear()
    return {"user": user, "headers": {"Authorization": f"Bearer {tok}"}}


# ---------- D1: requirements.txt encoding & DATABASE_URL guard ----------
def test_requirements_txt_is_utf8_lf_without_colorama():
    req_path = Path(__file__).resolve().parent.parent / "requirements.txt"
    raw = req_path.read_bytes()
    assert not raw.startswith(b"\xff\xfe")
    assert not raw.startswith(b"\xfe\xff")
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert b"\r" not in raw
    decoded = raw.decode("utf-8")
    assert "colorama" not in decoded.lower()
    assert "fastapi==" in decoded


def test_database_url_empty_guard():
    backend_dir = Path(__file__).resolve().parent.parent
    env = os.environ.copy()
    env["DATABASE_URL"] = ""
    proc = subprocess.run(
        [sys.executable, "-c", "import database"],
        cwd=str(backend_dir),
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0
    assert "DATABASE_URL" in (proc.stderr + proc.stdout)


# ---------- D4: /health/ready ----------
def test_health_ready_ok_and_503_on_failure():
    _, sf = _make_memory_db()
    app = create_app(session_factory=sf)
    client = TestClient(app)
    r = client.get("/health/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ready", "database": "ok"}

    class _BrokenSession:
        def execute(self, *_args, **_kwargs):
            raise RuntimeError("DB down")

        def close(self):
            pass

    app_down = create_app(session_factory=_BrokenSession)
    client_down = TestClient(app_down)
    r2 = client_down.get("/health/ready")
    assert r2.status_code == 503
    assert r2.json() == {"status": "not_ready", "database": "error"}


# ---------- D2: Match CheckConstraint ----------
def test_match_check_constraint_rejects_mixed_participants():
    _, sf = _make_memory_db()
    db = sf()
    try:
        u1 = User(username="u1", email="u1@x.com", password_hash="x", role="player")
        u2 = User(username="u2", email="u2@x.com", password_hash="x", role="player")
        g = Game(name="TestGame", participant_type="individual", team_size=1, scoring_type="win_loss")
        db.add_all([u1, u2, g])
        db.flush()
        t = Tournament(name="Cup", game_id=g.id, organizer_id=u1.id, format="single_elimination")
        tm = Team(name="Alpha", tag="ALP", game_id=g.id, leader_id=u1.id)
        db.add_all([t, tm])
        db.flush()

        # Valid individual match
        db.add(
            Match(
                tournament_id=t.id,
                round_number=1,
                match_number=1,
                player1_id=u1.id,
                player2_id=u2.id,
            )
        )
        # Valid BR match (all NULL)
        db.add(Match(tournament_id=t.id, round_number=1, match_number=2))
        db.commit()

        # Invalid mixed player + team
        db.add(
            Match(
                tournament_id=t.id,
                round_number=2,
                match_number=1,
                player1_id=u1.id,
                team2_id=tm.id,
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
    finally:
        db.close()


# ---------- C1 & D2: Enriched MatchOut, is_following, pagination & filters ----------
def test_enriched_matches_filters_and_profile_is_following():
    _, sf = _make_memory_db()
    app = create_app(session_factory=sf)
    client = TestClient(app)

    org = _register_and_login(client, "orgcd", "orgcd@x.com", role="organizer")
    p1 = _register_and_login(client, "alice_cd", "alice_cd@x.com")
    p2 = _register_and_login(client, "bob_cd", "bob_cd@x.com")

    g_solo = client.post(
        "/api/games",
        headers=org["headers"],
        json={
            "name": "Tekken CD",
            "participant_type": "individual",
            "team_size": 1,
            "scoring_type": "win_loss",
            "default_best_of": 1,
        },
    ).json()
    g_br = client.post(
        "/api/games",
        headers=org["headers"],
        json={
            "name": "PUBG CD",
            "participant_type": "individual",
            "team_size": 1,
            "scoring_type": "battle_royale_points",
            "default_best_of": 1,
        },
    ).json()

    t1 = client.post(
        "/api/tournaments",
        headers=org["headers"],
        json={
            "name": "Tekken Arena Alpha",
            "game_id": g_solo["id"],
            "format": "single_elimination",
            "max_participants": 8,
        },
    ).json()
    t2 = client.post(
        "/api/tournaments",
        headers=org["headers"],
        json={
            "name": "PUBG Showdown Beta",
            "game_id": g_br["id"],
            "format": "battle_royale_points",
            "max_participants": 16,
            "total_rounds": 2,
        },
    ).json()

    # Pagination & filtering on GET /api/tournaments
    assert len(client.get(f"/api/tournaments?game_id={g_br['id']}", headers=org["headers"]).json()) == 1
    assert len(client.get("/api/tournaments?q=alpha", headers=org["headers"]).json()) == 1
    assert len(client.get("/api/tournaments?limit=1&offset=0", headers=org["headers"]).json()) == 1
    assert len(client.get("/api/tournaments?limit=1&offset=1", headers=org["headers"]).json()) == 1

    # Open, register, start, report & verify match -> check enriched MatchOut
    client.post(f"/api/tournaments/{t1['id']}/status", headers=org["headers"], json={"status": "open"})
    client.post(f"/api/tournaments/{t1['id']}/register", headers=p1["headers"], json={})
    client.post(f"/api/tournaments/{t1['id']}/register", headers=p2["headers"], json={})
    client.post(f"/api/tournaments/{t1['id']}/start", headers=org["headers"])

    matches = client.get(f"/api/tournaments/{t1['id']}/matches").json()
    assert len(matches) == 1
    m = matches[0]
    assert {m["player1_name"], m["player2_name"]} == {"alice_cd", "bob_cd"}
    assert m["status"] == "pending"

    r_rep = client.post(
        f"/api/matches/{m['id']}/result",
        headers=p1["headers"],
        json={"score_p1": 1, "score_p2": 0},
    )
    assert r_rep.status_code == 201
    r_ver = client.post(f"/api/matches/{m['id']}/verify", headers=org["headers"])
    assert r_ver.status_code == 200
    verified = r_ver.json()
    assert verified["score_p1"] == 1
    assert verified["score_p2"] == 0
    assert verified["is_walkover"] is False

    # BR standings enrichment
    client.post(f"/api/tournaments/{t2['id']}/status", headers=org["headers"], json={"status": "open"})
    client.post(f"/api/tournaments/{t2['id']}/register", headers=p1["headers"], json={})
    client.post(f"/api/tournaments/{t2['id']}/register", headers=p2["headers"], json={})
    client.post(f"/api/tournaments/{t2['id']}/start", headers=org["headers"])
    br_ms = client.get(f"/api/tournaments/{t2['id']}/matches").json()
    assert len(br_ms) == 2
    r_br = client.post(
        f"/api/matches/{br_ms[0]['id']}/placements",
        headers=org["headers"],
        json={
            "entries": [
                {"participant_id": p1["user"]["id"], "placement": 1, "kills": 3},
                {"participant_id": p2["user"]["id"], "placement": 2, "kills": 1},
            ]
        },
    )
    assert r_br.status_code == 200
    br_ms_after = client.get(f"/api/tournaments/{t2['id']}/matches").json()
    standings = br_ms_after[0]["br_standings"]
    assert standings is not None
    assert {s["participant_name"] for s in standings} == {"alice_cd", "bob_cd"}

    # Profile is_following
    assert client.get(f"/api/users/{p2['user']['id']}").json()["is_following"] is False
    assert (
        client.get(f"/api/users/{p2['user']['id']}", headers=p1["headers"]).json()["is_following"]
        is False
    )
    client.post(f"/api/users/{p2['user']['id']}/follow", headers=p1["headers"])
    assert (
        client.get(f"/api/users/{p2['user']['id']}", headers=p1["headers"]).json()["is_following"]
        is True
    )

    # Team pagination & q filter
    g_team = client.post(
        "/api/games",
        headers=org["headers"],
        json={
            "name": "MLBB CD",
            "participant_type": "team",
            "team_size": 5,
            "scoring_type": "round_score",
            "default_best_of": 3,
        },
    ).json()
    client.post(
        "/api/teams",
        headers=p1["headers"],
        json={"name": "Garuda Force", "tag": "GRD", "game_id": g_team["id"]},
    )
    client.post(
        "/api/teams",
        headers=p2["headers"],
        json={"name": "Shadow Wolves", "tag": "SHW", "game_id": g_team["id"]},
    )
    assert len(client.get("/api/teams?q=shw").json()) == 1
    assert len(client.get("/api/teams?limit=1&offset=0").json()) == 1


# ---------- D2: N+1 elimination query-count tests ----------
def test_social_and_leaderboard_queries_do_not_scale_linearly():
    engine, sf = _make_memory_db()
    db = sf()
    try:
        users = [
            User(username=f"user{i}", email=f"u{i}@x.com", password_hash="x", role="player")
            for i in range(10)
        ]
        g = Game(name="GameQ", participant_type="individual", team_size=1, scoring_type="win_loss")
        db.add_all(users + [g])
        db.flush()
        for u in users:
            db.add(UserProfile(user_id=u.id, display_name=f"Display {u.username}"))
        for i in range(1, 10):
            db.add(Follow(follower_id=users[i].id, following_id=users[0].id))
            db.add(Follow(follower_id=users[0].id, following_id=users[i].id))
        posts = [Post(author_id=users[i].id, game_id=g.id, content=f"post {i}") for i in range(10)]
        db.add_all(posts)
        db.flush()
        for p in posts:
            db.add(PostLike(post_id=p.id, user_id=users[0].id))
            db.add(PostComment(post_id=p.id, author_id=users[0].id, content="nice"))

        t = Tournament(
            name="LB Q", game_id=g.id, organizer_id=users[0].id, format="round_robin", status="ongoing"
        )
        db.add(t)
        db.flush()
        for u in users[:6]:
            db.add(Registration(tournament_id=t.id, user_id=u.id))
        for i in range(5):
            m = Match(
                tournament_id=t.id,
                round_number=1,
                match_number=i + 1,
                player1_id=users[0].id,
                player2_id=users[i + 1].id,
                winner_id=users[0].id,
                status="verified",
            )
            db.add(m)
            db.flush()
            db.add(
                MatchResult(
                    match_id=m.id,
                    reported_by=users[0].id,
                    score_p1=2,
                    score_p2=0,
                    verified=True,
                    verified_by=users[0].id,
                )
            )
        db.commit()

        social_svc = SocialService(
            SocialRepository(db), UserRepository(db), TournamentRepository(db), InMemoryNotifier()
        )
        with _QueryCounter(engine) as qc_posts:
            res_posts = social_svc.list_posts(limit=10, viewer_id=users[0].id)
        assert len(res_posts) == 10
        assert qc_posts.count <= 6, f"Expected batched posts query, got {qc_posts.count}"

        with _QueryCounter(engine) as qc_fol:
            res_fol = social_svc.list_followers(users[0].id, limit=10)
        assert len(res_fol) == 9
        assert qc_fol.count <= 5, f"Expected batched followers query, got {qc_fol.count}"

        with _QueryCounter(engine) as qc_fwing:
            res_fwing = social_svc.list_following(users[0].id, limit=10)
        assert len(res_fwing) == 9
        assert qc_fwing.count <= 5, f"Expected batched following query, got {qc_fwing.count}"

        tourn_svc = TournamentService(
            TournamentRepository(db), UserRepository(db), InMemoryNotifier()
        )
        with _QueryCounter(engine) as qc_lb:
            lb = tourn_svc.leaderboard(t.id)
        assert len(lb) == 6
        assert qc_lb.count <= 6, f"Expected batched leaderboard query, got {qc_lb.count}"
    finally:
        db.close()
