import os
import time

from dotenv import load_dotenv
from sqlalchemy import create_engine, event
from sqlalchemy.exc import DisconnectionError
from sqlalchemy.orm import DeclarativeBase, sessionmaker

load_dotenv()

DATABASE_URL = (os.getenv("DATABASE_URL") or "").strip()
if not DATABASE_URL:
    raise RuntimeError(
        "DATABASE_URL belum dikonfigurasi. Set environment variable DATABASE_URL "
        "(mis. di file .env) sebelum menjalankan aplikasi."
    )
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql+psycopg2://" + DATABASE_URL.removeprefix("postgres://")
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = "postgresql+psycopg2://" + DATABASE_URL.removeprefix("postgresql://")

_pre_ping_mode = os.getenv("DB_POOL_PRE_PING", "idle").strip().lower()
_pre_ping_idle_seconds = max(5.0, float(os.getenv("DB_PRE_PING_IDLE_SECONDS", "45")))
_always_pre_ping = _pre_ping_mode in ("always", "true", "1", "yes")
_idle_pre_ping = _pre_ping_mode == "idle"


def attach_idle_pre_ping(target_engine, idle_seconds: float = 45.0) -> None:
    """Ping pooled DB connections only after they have been idle >= idle_seconds."""

    @event.listens_for(target_engine, "checkin")
    def _record_last_used(_dbapi_connection, connection_record) -> None:
        connection_record.info["last_used"] = time.monotonic()

    @event.listens_for(target_engine, "checkout")
    def _ping_if_idle(dbapi_connection, connection_record, _connection_proxy) -> None:
        last_used = connection_record.info.get("last_used")
        if last_used is None or (time.monotonic() - last_used) < idle_seconds:
            return
        try:
            alive = target_engine.dialect.do_ping(dbapi_connection)
        except Exception as exc:
            raise DisconnectionError() from exc
        if alive is False:
            raise DisconnectionError()


_is_sqlite = DATABASE_URL.startswith("sqlite")
_engine_kwargs: dict = {"pool_pre_ping": _always_pre_ping}
if not _is_sqlite:
    _engine_kwargs.update(
        {
            "pool_size": max(1, int(os.getenv("DB_POOL_SIZE", "10"))),
            "max_overflow": max(0, int(os.getenv("DB_MAX_OVERFLOW", "20"))),
            "pool_recycle": max(60, int(os.getenv("DB_POOL_RECYCLE", "240"))),
            "pool_timeout": max(5, int(os.getenv("DB_POOL_TIMEOUT", "30"))),
            "connect_args": {
                "keepalives": 1,
                "keepalives_idle": 30,
                "keepalives_interval": 10,
                "keepalives_count": 5,
            },
        }
    )

engine = create_engine(DATABASE_URL, **_engine_kwargs)
if not _is_sqlite and _idle_pre_ping:
    attach_idle_pre_ping(engine, idle_seconds=_pre_ping_idle_seconds)

SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
