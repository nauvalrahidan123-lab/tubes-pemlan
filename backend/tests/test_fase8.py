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
from models import Follow, Post, PostLike, User
from realtime.publisher import InMemoryPublisher
from retry_fallback.event_log import InMemoryEventLogger
from retry_fallback.policy import RetryPolicy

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


def make_game(client, org, name="Valorant"):
    r = client.post(
        "/api/games",
        json={"name": name, "participant_type": "individual", "team_size": 1, "scoring_type": "win_loss"},
        headers=org["headers"],
    )
    assert r.status_code == 201, r.text
    return r.json()


# ---------- 1. DB Constraints ----------
def test_social_db_constraints(env):
    _, session_factory, _ = env
    db = session_factory()
    try:
        u1 = User(username="soc1", email="soc1@mail.com", password_hash="x")
        u2 = User(username="soc2", email="soc2@mail.com", password_hash="x")
        db.add_all([u1, u2])
        db.commit()

        # Self-follow rejected
        db.add(Follow(follower_id=u1.id, following_id=u1.id))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Duplicate follow rejected
        db.add(Follow(follower_id=u1.id, following_id=u2.id))
        db.commit()
        db.add(Follow(follower_id=u1.id, following_id=u2.id))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Duplicate post like rejected
        post = Post(author_id=u1.id, content="Hello gaming world")
        db.add(post)
        db.commit()
        db.add(PostLike(post_id=post.id, user_id=u2.id))
        db.commit()
        db.add(PostLike(post_id=post.id, user_id=u2.id))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
    finally:
        db.close()


# ---------- 2. Profile GET & PATCH ----------
def test_profile_get_and_update(env):
    client, _, _ = env
    org = signup(client, "org1", "organizer")
    game = make_game(client, org, name="Street Fighter 6")
    p1 = signup(client, "gamer1")

    # Public profile works & unknown returns 404
    assert client.get("/api/users/9999").status_code == 404
    prof = client.get(f"/api/users/{p1['id']}")
    assert prof.status_code == 200
    assert prof.json()["username"] == "gamer1"
    assert prof.json()["followers_count"] == 0

    # Unsafe avatar_url rejected -> 422
    assert client.patch(
        "/api/users/me/profile",
        json={"avatar_url": "javascript:alert(1)"},
        headers=p1["headers"],
    ).status_code == 422
    assert client.patch(
        "/api/users/me/profile",
        json={"avatar_url": "data:image/png;base64,xx"},
        headers=p1["headers"],
    ).status_code == 422

    # Missing favorite_game_id -> 404
    assert client.patch(
        "/api/users/me/profile",
        json={"favorite_game_id": 999},
        headers=p1["headers"],
    ).status_code == 404

    # Valid update -> 200
    upd = client.patch(
        "/api/users/me/profile",
        json={
            "display_name": "Pro Gamer",
            "bio": "Competitive fighting game player",
            "avatar_url": "https://example.com/avatar.png",
            "favorite_game_id": game["id"],
        },
        headers=p1["headers"],
    )
    assert upd.status_code == 200, upd.text
    data = upd.json()
    assert data["display_name"] == "Pro Gamer"
    assert data["favorite_game_name"] == "Street Fighter 6"
    assert data["avatar_url"] == "https://example.com/avatar.png"


# ---------- 3. Follow / unfollow, pagination & notification ----------
def test_follow_unfollow_pagination_and_notification(env):
    client, _, publisher = env
    u1 = signup(client, "user1")
    u2 = signup(client, "user2")
    u3 = signup(client, "user3")

    # Self-follow rejected -> 422
    assert client.post(f"/api/users/{u1['id']}/follow", headers=u1["headers"]).status_code == 422

    # Follow -> 201 + notification + dup 409
    f1 = client.post(f"/api/users/{u1['id']}/follow", headers=u2["headers"])
    assert f1.status_code == 201, f1.text
    assert client.post(f"/api/users/{u1['id']}/follow", headers=u3["headers"]).status_code == 201
    assert client.post(f"/api/users/{u1['id']}/follow", headers=u2["headers"]).status_code == 409
    assert any(
        ev["event"] == "notification" and f"user:{u1['id']}" in ev["rooms"]
        for ev in publisher.events
    )
    assert len(client.get("/api/notifications", headers=u1["headers"]).json()) >= 2

    # Pagination
    flw1 = client.get(f"/api/users/{u1['id']}/followers?limit=1&offset=0").json()
    flw2 = client.get(f"/api/users/{u1['id']}/followers?limit=1&offset=1").json()
    assert len(flw1) == 1 and len(flw2) == 1 and flw1[0]["user_id"] != flw2[0]["user_id"]

    assert len(client.get(f"/api/users/{u2['id']}/following").json()) == 1
    assert client.get(f"/api/users/{u1['id']}").json()["followers_count"] == 2

    # Unfollow -> 204, repeated -> 404
    assert client.delete(f"/api/users/{u1['id']}/follow", headers=u2["headers"]).status_code == 204
    assert client.delete(f"/api/users/{u1['id']}/follow", headers=u2["headers"]).status_code == 404
    assert client.get(f"/api/users/{u1['id']}").json()["followers_count"] == 1


# ---------- 4. Feed posts, comments, likes & ownership ----------
def test_feed_posts_comments_likes_and_ownership(env):
    client, _, _ = env
    org = signup(client, "org1", "organizer")
    g1 = make_game(client, org, name="Game A")
    g2 = make_game(client, org, name="Game B")
    author = signup(client, "author1")
    reader = signup(client, "reader1")

    # Validation -> 422
    assert client.post("/api/posts", json={"content": ""}, headers=author["headers"]).status_code == 422
    assert client.post("/api/posts", json={"content": "x" * 1001}, headers=author["headers"]).status_code == 422
    assert client.post(
        "/api/posts",
        json={"content": "bad img", "image_url": "javascript:alert(1)"},
        headers=author["headers"],
    ).status_code == 422

    # Create posts
    p1 = client.post(
        "/api/posts",
        json={"content": "Highlight Game A", "game_id": g1["id"], "image_url": "https://example.com/a.png"},
        headers=author["headers"],
    )
    assert p1.status_code == 201, p1.text
    p1_id = p1.json()["id"]

    p2 = client.post(
        "/api/posts",
        json={"content": "Highlight Game B", "game_id": g2["id"]},
        headers=author["headers"],
    )
    assert p2.status_code == 201

    # Public feed list: newest first, filter by game_id, pagination
    all_posts = client.get("/api/posts").json()
    assert len(all_posts) == 2 and all_posts[0]["id"] == p2.json()["id"]
    filtered = client.get(f"/api/posts?game_id={g1['id']}").json()
    assert len(filtered) == 1 and filtered[0]["id"] == p1_id
    paged = client.get("/api/posts?limit=1&offset=1").json()
    assert len(paged) == 1 and paged[0]["id"] == p1_id

    # Comments: validation, create + notification, ownership delete
    assert client.post(
        f"/api/posts/{p1_id}/comments", json={"content": ""}, headers=reader["headers"]
    ).status_code == 422
    c = client.post(
        f"/api/posts/{p1_id}/comments", json={"content": "Keren banget!"}, headers=reader["headers"]
    )
    assert c.status_code == 201, c.text
    cid = c.json()["id"]
    assert client.delete(
        f"/api/posts/{p1_id}/comments/{cid}", headers=author["headers"]
    ).status_code == 403

    # Likes: create + duplicate 409 + liked_by_me + unlike
    lk = client.post(f"/api/posts/{p1_id}/like", headers=reader["headers"])
    assert lk.status_code == 201 and lk.json()["likes_count"] == 1
    assert client.post(f"/api/posts/{p1_id}/like", headers=reader["headers"]).status_code == 409

    detail_reader = client.get(f"/api/posts/{p1_id}", headers=reader["headers"]).json()
    detail_guest = client.get(f"/api/posts/{p1_id}").json()
    assert detail_reader["liked_by_me"] is True and detail_reader["likes_count"] == 1
    assert detail_guest["liked_by_me"] is False and detail_guest["comments_count"] == 1

    assert client.delete(f"/api/posts/{p1_id}/like", headers=reader["headers"]).status_code == 204
    assert client.get(f"/api/posts/{p1_id}").json()["likes_count"] == 0

    # Delete own comment & post ownership
    assert client.delete(
        f"/api/posts/{p1_id}/comments/{cid}", headers=reader["headers"]
    ).status_code == 204
    assert client.delete(f"/api/posts/{p1_id}", headers=reader["headers"]).status_code == 403
    assert client.delete(f"/api/posts/{p1_id}", headers=author["headers"]).status_code == 204
    assert client.get(f"/api/posts/{p1_id}").status_code == 404
