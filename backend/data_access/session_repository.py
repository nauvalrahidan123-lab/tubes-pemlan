from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from models import User, UserSession
from security import as_utc


class SessionRepository:
    def __init__(self, db: Session):
        self.db = db

    def create(
        self,
        user_id: int,
        token_hash: str,
        expires_at: datetime,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> UserSession:
        session = UserSession(
            user_id=user_id,
            token_hash=token_hash,
            expires_at=expires_at,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        self.db.add(session)
        self.db.flush()
        return session

    def get_by_id(self, session_id: int) -> UserSession | None:
        return self.db.get(UserSession, session_id)

    def get_by_token_hash(self, token_hash: str) -> UserSession | None:
        stmt = select(UserSession).where(UserSession.token_hash == token_hash)
        return self.db.scalars(stmt).first()

    def get_with_user_by_id(self, session_id: int) -> tuple[UserSession, User] | None:
        stmt = (
            select(UserSession, User)
            .join(User, User.id == UserSession.user_id)
            .where(UserSession.id == session_id)
        )
        row = self.db.execute(stmt).first()
        return (row[0], row[1]) if row is not None else None

    def get_with_user_by_token_hash(self, token_hash: str) -> tuple[UserSession, User] | None:
        stmt = (
            select(UserSession, User)
            .join(User, User.id == UserSession.user_id)
            .where(UserSession.token_hash == token_hash)
        )
        row = self.db.execute(stmt).first()
        return (row[0], row[1]) if row is not None else None

    def list_active_for_user(self, user_id: int, now: datetime) -> list[UserSession]:
        stmt = (
            select(UserSession)
            .where(
                UserSession.user_id == user_id,
                UserSession.revoked_at.is_(None),
                UserSession.expires_at > now,
            )
            .order_by(UserSession.last_seen_at.desc(), UserSession.id.desc())
        )
        return list(self.db.scalars(stmt).all())

    def revoke(self, session: UserSession, now: datetime) -> None:
        if session.revoked_at is None:
            session.revoked_at = now

    def revoke_all_for_user(
        self, user_id: int, now: datetime, except_session_id: int | None = None
    ) -> int:
        stmt = select(UserSession).where(
            UserSession.user_id == user_id,
            UserSession.revoked_at.is_(None),
        )
        if except_session_id is not None:
            stmt = stmt.where(UserSession.id != except_session_id)
        sessions = list(self.db.scalars(stmt).all())
        for session in sessions:
            session.revoked_at = now
        return len(sessions)

    def touch(
        self, session: UserSession, now: datetime, min_interval_seconds: int = 300
    ) -> bool:
        if (
            session.last_seen_at is None
            or (as_utc(now) - as_utc(session.last_seen_at)).total_seconds() >= min_interval_seconds
        ):
            session.last_seen_at = now
            self.db.commit()
            return True
        return False

    def commit(self) -> None:
        self.db.commit()
