from pathlib import Path

import httpx

from business_logic.media_storage import delete_media_file, save_media_file
from realtime.factory import build_publisher
from realtime.publisher import HttpEventPublisher, ResilientPublisher


def _clear_supabase_env(monkeypatch) -> None:
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    monkeypatch.delenv("SUPABASE_SECRET_KEY", raising=False)
    monkeypatch.delenv("SUPABASE_STORAGE_BUCKET", raising=False)


def test_local_fallback_save_and_delete(tmp_path: Path, monkeypatch):
    _clear_supabase_env(monkeypatch)

    url = save_media_file(
        subdir="posts",
        filename="demo.png",
        content=b"\x89PNG\r\n\x1a\nabc",
        content_type="image/png",
        local_base_dir=tmp_path,
    )
    assert url == "/uploads/posts/demo.png"
    target = tmp_path / "posts" / "demo.png"
    assert target.exists()

    delete_media_file(url, "posts", tmp_path / "posts")
    assert not target.exists()


def test_supabase_storage_upload_and_delete_mocked(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co/")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "srv-secret-key")
    monkeypatch.setenv("SUPABASE_STORAGE_BUCKET", "battlehub-uploads")

    captured: list[tuple[str, str, dict, bytes]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append((request.method, str(request.url), dict(request.headers), request.content))
        return httpx.Response(200, json={"Key": "battlehub-uploads/posts/demo.png"})

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as client:
        public_url = save_media_file(
            subdir="posts",
            filename="demo.png",
            content=b"img-bytes",
            content_type="image/png",
            local_base_dir=tmp_path,
            client=client,
        )
        assert (
            public_url
            == "https://example.supabase.co/storage/v1/object/public/battlehub-uploads/posts/demo.png"
        )
        assert not (tmp_path / "posts" / "demo.png").exists()

        delete_media_file(public_url, "posts", tmp_path / "posts", client=client)

    assert len(captured) == 2
    post_method, post_url, post_headers, post_body = captured[0]
    assert post_method == "POST"
    assert post_url == "https://example.supabase.co/storage/v1/object/battlehub-uploads/posts/demo.png"
    assert post_headers["authorization"] == "Bearer srv-secret-key"
    assert post_headers["apikey"] == "srv-secret-key"
    assert post_headers["x-upsert"] == "true"
    assert post_headers["content-type"] == "image/png"
    assert post_body == b"img-bytes"

    del_method, del_url, del_headers, _ = captured[1]
    assert del_method == "DELETE"
    assert del_url == "https://example.supabase.co/storage/v1/object/battlehub-uploads/posts/demo.png"
    assert del_headers["authorization"] == "Bearer srv-secret-key"
    assert del_headers["apikey"] == "srv-secret-key"


def test_force_local_ignores_supabase_env(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "srv-secret-key")

    url = save_media_file(
        subdir="avatars",
        filename="local.png",
        content=b"local-bytes",
        content_type="image/png",
        local_base_dir=tmp_path,
        force_local=True,
    )
    assert url == "/uploads/avatars/local.png"
    assert (tmp_path / "avatars" / "local.png").read_bytes() == b"local-bytes"


def test_build_publisher_normalizes_bare_hostname(monkeypatch):
    monkeypatch.setenv("WS_SERVER_URL", "battlehub-ws.onrender.com")
    monkeypatch.setenv("INTERNAL_API_KEY", "internal-test-key")
    monkeypatch.setenv("WS_PUBLISH_TIMEOUT", "4.5")

    publisher = build_publisher(event_logger=object())
    assert isinstance(publisher, ResilientPublisher)
    assert isinstance(publisher.inner, HttpEventPublisher)
    assert publisher.inner.base_url == "https://battlehub-ws.onrender.com"
