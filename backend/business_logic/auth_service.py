import hmac
import logging
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

from business_logic.exceptions import (
    AuthenticationError,
    BusinessRuleError,
    DuplicateUserError,
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError,
)
from business_logic.mailer import is_smtp_configured, send_otp_email
from models import User, UserSession
from security import (
    as_utc,
    create_access_token,
    generate_session_token,
    hash_password,
    hash_session_token,
    session_expire_days,
    verify_password,
)

logger = logging.getLogger("battlehub.auth")


class AuthService:
    def __init__(self, users, sessions=None):
        self.users = users
        self.sessions = sessions

    def register(self, username: str, email: str, password: str) -> User:
        email = email.lower()
        if self.users.get_by_email(email):
            raise DuplicateUserError("Email sudah terdaftar")
        if self.users.get_by_username(username):
            raise DuplicateUserError("Username sudah dipakai")

        user = User(username=username, email=email,
                    password_hash=hash_password(password), role="user")
        self.users.add(user)
        self.users.commit()
        return user

    def login_with_session(
        self,
        email: str,
        password: str,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> tuple[str, str, UserSession]:
        user = self.users.get_by_email(email.lower())
        # pesan sama untuk email salah dan password salah (tidak membocorkan akun mana yang ada)
        if user is None or not verify_password(password, user.password_hash):
            raise AuthenticationError("Email atau password salah")
        if not user.is_active:
            raise PermissionDeniedError("Akun kamu sedang dinonaktifkan")
        if self.sessions is None:
            raise RuntimeError("SessionRepository belum dikonfigurasi pada AuthService")

        raw_token = generate_session_token()
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(days=session_expire_days())
        session = self.sessions.create(
            user_id=user.id,
            token_hash=hash_session_token(raw_token),
            expires_at=expires_at,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        self.sessions.commit()
        access_token = create_access_token(user.id, session_id=session.id)
        return access_token, raw_token, session

    def login(self, email: str, password: str) -> str:
        if self.sessions is not None:
            token, _raw, _session = self.login_with_session(email, password)
            return token
        user = self.users.get_by_email(email.lower())
        if user is None or not verify_password(password, user.password_hash):
            raise AuthenticationError("Email atau password salah")
        if not user.is_active:
            raise PermissionDeniedError("Akun kamu sedang dinonaktifkan")
        return create_access_token(user.id)

    def logout(
        self,
        session_id: int | None = None,
        raw_session_token: str | None = None,
    ) -> bool:
        if self.sessions is None:
            return False
        now = datetime.now(timezone.utc)
        revoked = False
        if session_id is not None:
            session = self.sessions.get_by_id(session_id)
            if session is not None and session.revoked_at is None:
                self.sessions.revoke(session, now)
                revoked = True
        if raw_session_token:
            session = self.sessions.get_by_token_hash(hash_session_token(raw_session_token))
            if session is not None and session.revoked_at is None:
                self.sessions.revoke(session, now)
                revoked = True
        if revoked:
            self.sessions.commit()
        return revoked

    def list_sessions(self, user_id: int) -> list[UserSession]:
        if self.sessions is None:
            return []
        return self.sessions.list_active_for_user(user_id, datetime.now(timezone.utc))

    def revoke_session(self, user_id: int, session_id: int) -> UserSession:
        if self.sessions is None:
            raise NotFoundError("Sesi tidak ditemukan")
        session = self.sessions.get_by_id(session_id)
        if session is None or session.user_id != user_id or session.revoked_at is not None:
            raise NotFoundError("Sesi tidak ditemukan")
        self.sessions.revoke(session, datetime.now(timezone.utc))
        self.sessions.commit()
        return session

    def logout_all(self, user_id: int, except_session_id: int | None = None) -> int:
        if self.sessions is None:
            return 0
        count = self.sessions.revoke_all_for_user(
            user_id, datetime.now(timezone.utc), except_session_id=except_session_id
        )
        self.sessions.commit()
        return count

    def change_password(
        self,
        user_id: int,
        current_password: str,
        new_password: str,
        current_session_id: int | None = None,
    ) -> None:
        user = self.users.get_by_id(user_id)
        if user is None:
            raise NotFoundError("Pengguna tidak ditemukan")
        if not verify_password(current_password, user.password_hash):
            raise AuthenticationError("Password saat ini salah")
        if current_password == new_password:
            raise InvalidInputError("Password baru tidak boleh sama dengan password lama")
        if (
            len(new_password) < 8
            or not re.search(r"[A-Z]", new_password)
            or not re.search(r"[a-z]", new_password)
            or not re.search(r"\d", new_password)
        ):
            raise InvalidInputError(
                "Password baru minimal 8 karakter dan harus mengandung huruf besar, huruf kecil, dan angka"
            )
        user.password_hash = hash_password(new_password)
        if self.sessions is not None:
            self.sessions.revoke_all_for_user(
                user_id, datetime.now(timezone.utc), except_session_id=current_session_id
            )
        self.users.commit()

    def list_users(
        self, q: str | None = None, limit: int = 100, offset: int = 0
    ) -> list[User]:
        return self.users.list_users(q=q, limit=limit, offset=offset)

    def set_user_active(self, target_user_id: int, actor_id: int, is_active: bool) -> tuple[User, bool]:
        if target_user_id == actor_id and not is_active:
            raise BusinessRuleError("Admin tidak dapat menonaktifkan akunnya sendiri")
        target = self.users.get_by_id(target_user_id)
        if target is None:
            raise NotFoundError(f"Pengguna {target_user_id} tidak ditemukan")
        old_active = target.is_active
        target.is_active = is_active
        if not is_active and self.sessions is not None:
            self.sessions.revoke_all_for_user(target_user_id, datetime.now(timezone.utc))
        self.users.commit()
        return target, old_active

    def request_email_verification(self, user_id: int) -> dict:
        user = self.users.get_by_id(user_id)
        if user is None:
            raise NotFoundError("Pengguna tidak ditemukan")
        if user.email_verified:
            return {
                "message": "Email sudah terverifikasi",
                "already_verified": True,
                "dev_code": None,
            }

        code = f"{secrets.randbelow(900000) + 100000}"
        now = datetime.now(timezone.utc)
        user.email_verification_code_hash = hash_session_token(code)
        user.email_verification_expires_at = now + timedelta(minutes=15)
        self.users.commit()

        if is_smtp_configured():
            send_otp_email(user.email, user.username, code, expire_minutes=15)
            return {
                "message": f"Kode verifikasi 6 digit telah dikirim ke {user.email}. Cek Inbox atau folder Spam.",
                "already_verified": False,
                "dev_code": None,
            }

        return_dev = os.getenv("EMAIL_VERIFICATION_RETURN_DEV_CODE", "true").lower() not in (
            "0",
            "false",
            "no",
        )
        logger.info("Kode verifikasi email (mode lokal) untuk %s: %s", user.email, code)
        return {
            "message": "Kode verifikasi 6 digit berhasil dibuat (mode lokal/dev).",
            "already_verified": False,
            "dev_code": code if return_dev else None,
        }

    def verify_email(self, user_id: int, code: str) -> User:
        user = self.users.get_by_id(user_id)
        if user is None:
            raise NotFoundError("Pengguna tidak ditemukan")
        if user.email_verified:
            return user
        cleaned = (code or "").strip()
        if not cleaned or not user.email_verification_code_hash or not user.email_verification_expires_at:
            raise InvalidInputError("Belum ada kode verifikasi aktif. Kirim ulang kode terlebih dahulu")
        now = datetime.now(timezone.utc)
        if as_utc(user.email_verification_expires_at) <= now:
            raise InvalidInputError("Kode verifikasi sudah kedaluwarsa. Kirim kode baru")
        expected_hash = user.email_verification_code_hash
        if not hmac.compare_digest(hash_session_token(cleaned), expected_hash):
            raise InvalidInputError("Kode verifikasi tidak sesuai")
        user.email_verified = True
        user.email_verified_at = now
        user.email_verification_code_hash = None
        user.email_verification_expires_at = None
        self.users.commit()
        return user
