from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from models import AuditLog, Post, UserSession

_POSTS_UPLOAD_DIR = Path(__file__).resolve().parent.parent / "uploads" / "posts"


def run_retention_cleanup(
    db: Session,
    *,
    session_retention_days: int = 30,
    audit_retention_days: int = 90,
    orphan_hours: int = 24,
    posts_upload_dir: Path | None = None,
) -> dict[str, int]:
    now = datetime.now(timezone.utc)
    session_cutoff = now - timedelta(days=max(1, session_retention_days))
    audit_cutoff = now - timedelta(days=max(1, audit_retention_days))
    orphan_cutoff_ts = (now - timedelta(hours=max(1, orphan_hours))).timestamp()

    deleted_sessions = (
        db.execute(
            delete(UserSession).where(
                or_(
                    UserSession.expires_at < session_cutoff,
                    UserSession.revoked_at < session_cutoff,
                )
            )
        ).rowcount
        or 0
    )

    deleted_audit_logs = (
        db.execute(delete(AuditLog).where(AuditLog.created_at < audit_cutoff)).rowcount or 0
    )

    db.commit()

    deleted_orphan_files = 0
    target_posts_dir = posts_upload_dir if posts_upload_dir is not None else _POSTS_UPLOAD_DIR
    if target_posts_dir.exists():
        referenced: set[str] = set()
        for url in db.scalars(select(Post.image_url).where(Post.image_url.is_not(None))).all():
            if url and url.startswith("/uploads/posts/"):
                clean = url.split("#", 1)[0].split("?", 1)[0]
                referenced.add(clean.removeprefix("/uploads/posts/"))

        for path in target_posts_dir.iterdir():
            if not path.is_file() or path.name in referenced:
                continue
            try:
                if path.stat().st_mtime < orphan_cutoff_ts:
                    path.unlink(missing_ok=True)
                    deleted_orphan_files += 1
            except OSError:
                continue

    return {
        "deleted_sessions": deleted_sessions,
        "deleted_audit_logs": deleted_audit_logs,
        "deleted_orphan_files": deleted_orphan_files,
    }
