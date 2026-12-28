from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from models import ChatMessage, ChatRoom, ChatRoomMute


class ChatRepository:
    def __init__(self, db: Session):
        self.db = db

    def get_room(self, room_id: int) -> ChatRoom | None:
        return self.db.get(ChatRoom, room_id)

    def get_message(self, message_id: int) -> ChatMessage | None:
        return self.db.get(ChatMessage, message_id)

    def find_room_by_match(self, match_id: int) -> ChatRoom | None:
        stmt = select(ChatRoom).where(ChatRoom.match_id == match_id)
        return self.db.scalars(stmt).first()

    def find_room_by_tournament(self, tournament_id: int) -> ChatRoom | None:
        stmt = select(ChatRoom).where(ChatRoom.tournament_id == tournament_id)
        return self.db.scalars(stmt).first()

    def find_room_by_team(self, team_id: int) -> ChatRoom | None:
        stmt = select(ChatRoom).where(ChatRoom.team_id == team_id)
        return self.db.scalars(stmt).first()

    def create_room(self, room: ChatRoom) -> ChatRoom:
        self.db.add(room)
        self.db.flush()
        return room

    def add(self, message: ChatMessage) -> ChatMessage:
        self.db.add(message)
        self.db.flush()
        return message

    def delete(self, obj) -> None:
        self.db.delete(obj)
        self.db.flush()

    def commit(self) -> None:
        self.db.commit()

    def list_for_room(self, room_id: int, limit: int, offset: int = 0) -> list[ChatMessage]:
        stmt = (
            select(ChatMessage)
            .options(joinedload(ChatMessage.sender))
            .where(ChatMessage.room_id == room_id)
            .order_by(ChatMessage.id.desc())
            .offset(offset)
            .limit(limit)
        )
        rows = list(self.db.scalars(stmt).all())
        rows.reverse()  # urut lama ke baru
        return rows

    def search_in_rooms(self, room_ids: list[int], query: str, limit: int = 20) -> list[ChatMessage]:
        if not room_ids:
            return []
        pattern = f"%{query}%"
        stmt = (
            select(ChatMessage)
            .options(joinedload(ChatMessage.sender))
            .where(ChatMessage.room_id.in_(room_ids), ChatMessage.content.ilike(pattern))
            .order_by(ChatMessage.id.desc())
            .limit(limit)
        )
        return list(self.db.scalars(stmt).all())

    def count_recent_by_sender(self, sender_id: int, seconds: int) -> int:
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=seconds)
        stmt = select(func.count()).select_from(ChatMessage).where(
            ChatMessage.sender_id == sender_id, ChatMessage.created_at >= cutoff)
        return self.db.scalar(stmt) or 0

    def list_recent_by_sender_in_room(
        self, room_id: int, sender_id: int, seconds: int
    ) -> list[ChatMessage]:
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=seconds)
        stmt = (
            select(ChatMessage)
            .where(
                ChatMessage.room_id == room_id,
                ChatMessage.sender_id == sender_id,
                ChatMessage.created_at >= cutoff,
            )
            .order_by(ChatMessage.id.desc())
            .limit(10)
        )
        return list(self.db.scalars(stmt).all())

    def get_active_mute(self, room_id: int, user_id: int, now: datetime) -> ChatRoomMute | None:
        stmt = select(ChatRoomMute).where(
            ChatRoomMute.room_id == room_id,
            ChatRoomMute.user_id == user_id,
            ChatRoomMute.muted_until > now,
        )
        return self.db.scalars(stmt).first()

    def upsert_mute(
        self,
        room_id: int,
        user_id: int,
        muted_until: datetime,
        muted_by: int | None,
        reason: str | None,
    ) -> ChatRoomMute:
        existing = self.db.scalars(
            select(ChatRoomMute).where(
                ChatRoomMute.room_id == room_id,
                ChatRoomMute.user_id == user_id,
            )
        ).first()
        if existing is not None:
            existing.muted_until = muted_until
            existing.muted_by = muted_by
            existing.reason = reason
            self.db.flush()
            return existing
        mute = ChatRoomMute(
            room_id=room_id,
            user_id=user_id,
            muted_until=muted_until,
            muted_by=muted_by,
            reason=reason,
        )
        self.db.add(mute)
        self.db.flush()
        return mute

    def remove_mute(self, room_id: int, user_id: int) -> bool:
        existing = self.db.scalars(
            select(ChatRoomMute).where(
                ChatRoomMute.room_id == room_id,
                ChatRoomMute.user_id == user_id,
            )
        ).first()
        if existing is None:
            return False
        self.db.delete(existing)
        self.db.flush()
        return True

    def list_active_mutes(self, room_id: int, now: datetime) -> list[ChatRoomMute]:
        stmt = (
            select(ChatRoomMute)
            .where(
                ChatRoomMute.room_id == room_id,
                ChatRoomMute.muted_until > now,
            )
            .order_by(ChatRoomMute.muted_until.desc())
        )
        return list(self.db.scalars(stmt).all())
