import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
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

_pool_pre_ping = os.getenv("DB_POOL_PRE_PING", "true").lower() not in ("0", "false", "no")
_engine_kwargs: dict = {"pool_pre_ping": _pool_pre_ping}
if not DATABASE_URL.startswith("sqlite"):
    _engine_kwargs.update(
        {
            "pool_size": max(1, int(os.getenv("DB_POOL_SIZE", "10"))),
            "max_overflow": max(0, int(os.getenv("DB_MAX_OVERFLOW", "20"))),
            "pool_recycle": max(60, int(os.getenv("DB_POOL_RECYCLE", "1800"))),
            "pool_timeout": max(5, int(os.getenv("DB_POOL_TIMEOUT", "30"))),
        }
    )

engine = create_engine(DATABASE_URL, **_engine_kwargs)
SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
