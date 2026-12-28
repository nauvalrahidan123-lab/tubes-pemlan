import logging
import os
from pathlib import Path

import httpx

from business_logic.exceptions import BusinessRuleError

logger = logging.getLogger("battlehub")

DEFAULT_STORAGE_BUCKET = "battlehub-uploads"


def supabase_storage_config() -> tuple[str, str, str] | None:
    """Kembalikan (url, key, bucket) jika Supabase Storage dikonfigurasi, else None."""
    url = (os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
    key = (
        os.getenv("SUPABASE_SERVICE_ROLE_KEY")
        or os.getenv("SUPABASE_SECRET_KEY")
        or ""
    ).strip()
    bucket = (os.getenv("SUPABASE_STORAGE_BUCKET") or DEFAULT_STORAGE_BUCKET).strip()
    if not url or not key:
        return None
    return url, key, bucket or DEFAULT_STORAGE_BUCKET


def save_media_file(
    subdir: str,
    filename: str,
    content: bytes,
    content_type: str,
    local_base_dir: Path,
    force_local: bool = False,
    client: httpx.Client | None = None,
) -> str:
    """Simpan file media ke Supabase Storage (jika aktif) atau fallback ke folder lokal."""
    cfg = None if force_local else supabase_storage_config()
    if cfg is not None:
        url, key, bucket = cfg
        object_path = f"{subdir.strip('/')}/{filename}"
        upload_url = f"{url}/storage/v1/object/{bucket}/{object_path}"
        headers = {
            "Authorization": f"Bearer {key}",
            "apikey": key,
            "Content-Type": content_type,
            "x-upsert": "true",
        }
        try:
            if client is not None:
                resp = client.post(upload_url, content=content, headers=headers, timeout=30.0)
            else:
                with httpx.Client(timeout=30.0) as http_client:
                    resp = http_client.post(upload_url, content=content, headers=headers)
        except httpx.HTTPError as exc:
            logger.exception("Gagal mengunggah %s ke Supabase Storage", object_path)
            raise BusinessRuleError("Gagal mengunggah file ke storage") from exc
        if resp.status_code >= 400:
            logger.error(
                "Supabase Storage menolak upload %s (HTTP %s): %s",
                object_path,
                resp.status_code,
                resp.text[:300],
            )
            raise BusinessRuleError(
                f"Gagal mengunggah file ke storage (HTTP {resp.status_code})"
            )
        return f"{url}/storage/v1/object/public/{bucket}/{object_path}"

    target_dir = local_base_dir / subdir
    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / filename).write_bytes(content)
    return f"/uploads/{subdir}/{filename}"


def delete_media_file(
    url: str | None,
    subdir: str,
    local_folder: Path,
    client: httpx.Client | None = None,
) -> None:
    """Hapus file media lokal atau dari Supabase Storage (best-effort)."""
    if not url or ".." in url:
        return
    clean_url = url.split("#", 1)[0].split("?", 1)[0]
    clean_subdir = subdir.strip("/")
    local_prefix = f"/uploads/{clean_subdir}/"
    if clean_url.startswith(local_prefix):
        filename = clean_url.removeprefix(local_prefix)
        if not filename or "/" in filename or "\\" in filename:
            return
        (local_folder / filename).unlink(missing_ok=True)
        return

    cfg = supabase_storage_config()
    if cfg is None:
        return
    sb_url, sb_key, bucket = cfg
    public_prefix = f"{sb_url}/storage/v1/object/public/{bucket}/{clean_subdir}/"
    if not clean_url.startswith(public_prefix):
        return
    filename = clean_url.removeprefix(public_prefix)
    if not filename or "/" in filename or "\\" in filename:
        return
    delete_url = f"{sb_url}/storage/v1/object/{bucket}/{clean_subdir}/{filename}"
    headers = {
        "Authorization": f"Bearer {sb_key}",
        "apikey": sb_key,
    }
    try:
        if client is not None:
            client.delete(delete_url, headers=headers, timeout=10.0)
        else:
            with httpx.Client(timeout=10.0) as http_client:
                http_client.delete(delete_url, headers=headers)
    except httpx.HTTPError:
        logger.warning("Gagal menghapus objek Supabase Storage: %s", delete_url, exc_info=True)
