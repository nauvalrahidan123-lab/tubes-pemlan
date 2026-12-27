import hashlib
import ipaddress
import os
import secrets
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from jose import JWTError, jwt
from passlib.context import CryptContext

from business_logic.exceptions import AuthenticationError

load_dotenv()

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
ALGORITHM = "HS256"
SESSION_COOKIE_NAME = os.getenv("SESSION_COOKIE_NAME", "battlehub_session")


def _secret() -> str:
    secret = os.getenv("JWT_SECRET")
    if not secret:
        raise RuntimeError("JWT_SECRET belum diset di environment")
    return secret


def session_expire_days() -> int:
    return max(1, int(os.getenv("SESSION_EXPIRE_DAYS", "7")))


def cookie_secure() -> bool:
    return os.getenv("COOKIE_SECURE", "false").lower() in ("1", "true", "yes")


def cookie_samesite() -> str:
    val = os.getenv("COOKIE_SAMESITE", "lax").lower()
    return val if val in ("lax", "strict", "none") else "lax"


def generate_session_token() -> str:
    return secrets.token_urlsafe(32)


def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return pwd_context.verify(password, password_hash)


def create_access_token(user_id: int, session_id: int | None = None) -> str:
    minutes = int(os.getenv("ACCESS_TOKEN_MINUTES", "60"))
    payload: dict[str, object] = {
        "sub": str(user_id),  # jose mewajibkan sub bertipe string
        "exp": datetime.now(timezone.utc) + timedelta(minutes=minutes),
    }
    if session_id is not None:
        payload["sid"] = session_id
    return jwt.encode(payload, _secret(), algorithm=ALGORITHM)


def decode_access_token_payload(token: str) -> tuple[int, int | None]:
    try:
        payload = jwt.decode(token, _secret(), algorithms=[ALGORITHM])
        user_id = int(payload["sub"])
        raw_sid = payload.get("sid")
        session_id = int(raw_sid) if raw_sid is not None else None
        return user_id, session_id
    except (JWTError, KeyError, ValueError):
        raise AuthenticationError("Token tidak valid atau sudah kedaluwarsa")


def decode_access_token(token: str) -> int:
    return decode_access_token_payload(token)[0]


def trust_proxy_headers() -> bool:
    raw = os.getenv("TRUST_PROXY_HEADERS")
    if raw is not None:
        return raw.lower() in ("1", "true", "yes")
    if (os.getenv("FORWARDED_ALLOW_IPS") or "").strip():
        return True
    return os.getenv("APP_ENV", "development").lower() in ("prod", "production")


def get_client_ip(request) -> str:
    if trust_proxy_headers():
        candidates = [
            request.headers.get("cf-connecting-ip"),
            (request.headers.get("x-forwarded-for") or "").split(",", 1)[0],
            request.headers.get("x-real-ip"),
        ]
        for raw in candidates:
            candidate = (raw or "").strip()
            if not candidate:
                continue
            try:
                return str(ipaddress.ip_address(candidate))[:45]
            except ValueError:
                continue
    return (request.client.host if request.client else "unknown")[:45]
