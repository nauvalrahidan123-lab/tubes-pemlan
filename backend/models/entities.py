import secrets
import uuid

from sqlalchemy import (
    JSON, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text,
    UniqueConstraint, func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base

_INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _generate_invite_code(length: int = 8) -> str:
    return "".join(secrets.choice(_INVITE_ALPHABET) for _ in range(length))


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    email: Mapped[str] = mapped_column(String(120), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="user")  # user/admin
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    email_verified_at = mapped_column(DateTime(timezone=True), nullable=True)
    email_verification_code_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    email_verification_expires_at = mapped_column(DateTime(timezone=True), nullable=True)
    late_cancel_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tournament_register_blocked_until = mapped_column(DateTime(timezone=True), nullable=True)
    created_at = mapped_column(DateTime(timezone=True), server_default=func.now())


class UserSession(Base):
    __tablename__ = "user_sessions"
    __table_args__ = (
        Index("idx_user_sessions_user_id", "user_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_seen_at = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at = mapped_column(DateTime(timezone=True), nullable=True)

    user = relationship("User")


class Game(Base):
    __tablename__ = "games"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    participant_type: Mapped[str] = mapped_column(String(20))   # individual/team
    team_size: Mapped[int] = mapped_column(Integer, default=1)
    scoring_type: Mapped[str] = mapped_column(String(30))       # win_loss/round_score/battle_royale_points
    default_best_of: Mapped[int] = mapped_column(Integer, default=1)
    points_config = mapped_column(JSON, nullable=True)
    max_roster: Mapped[int | None] = mapped_column(Integer, nullable=True)

    @property
    def roster_limit(self) -> int:
        return self.max_roster or self.team_size + 2

    @property
    def min_accounts(self) -> int:
        """Pemain inti berakun minimal (mayoritas); sisanya boleh tamu."""
        return self.team_size // 2 + 1

    tournaments = relationship("Tournament", back_populates="game")


class Team(Base):
    __tablename__ = "teams"
    __table_args__ = (
        UniqueConstraint("game_id", "name", name="uq_teams_game_name"),
        Index("idx_teams_game_id", "game_id"),
        Index("idx_teams_leader_id", "leader_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    tag: Mapped[str] = mapped_column(String(10))
    game_id: Mapped[int] = mapped_column(ForeignKey("games.id"))
    leader_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    logo_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    invite_code: Mapped[str] = mapped_column(
        String(16), unique=True, nullable=False, default=_generate_invite_code
    )
    created_at = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    game = relationship("Game")
    leader = relationship("User")
    members = relationship("TeamMember", back_populates="team", cascade="all, delete-orphan")
    guests = relationship("TeamGuestMember", cascade="all, delete-orphan")
    join_requests = relationship("TeamJoinRequest", cascade="all, delete-orphan")
    chat_room = relationship("ChatRoom", back_populates="team", cascade="all, delete-orphan", uselist=False)


class TeamMember(Base):
    __tablename__ = "team_members"
    __table_args__ = (
        CheckConstraint("role IN ('leader', 'member')", name="ck_team_members_role"),
        Index("idx_team_members_user_id", "user_id"),
    )

    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role: Mapped[str] = mapped_column(String(20), default="member")
    joined_at = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    team = relationship("Team", back_populates="members")
    user = relationship("User")


class TeamGuestMember(Base):
    """Anggota roster tanpa akun, ditambahkan manual oleh kapten."""

    __tablename__ = "team_guest_members"
    __table_args__ = (Index("idx_team_guest_members_team_id", "team_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(50))
    in_game_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    joined_at = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class TeamJoinRequest(Base):
    """Permintaan gabung tim yang menunggu keputusan kapten."""

    __tablename__ = "team_join_requests"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'rejected')", name="ck_team_join_requests_status"),
    )

    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    updated_at = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    user = relationship("User")


class TeamInvitation(Base):
    """Undangan kapten yang menunggu persetujuan pemain."""

    __tablename__ = "team_invitations"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'rejected')", name="ck_team_invitations_status"),
    )

    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    updated_at = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    team = relationship("Team")
    user = relationship("User")


class Tournament(Base):
    __tablename__ = "tournaments"
    __table_args__ = (
        Index("idx_tournaments_status_game", "status", "game_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    rules: Mapped[str | None] = mapped_column(Text, nullable=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("games.id"))
    organizer_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    format: Mapped[str] = mapped_column(String(40))             # single_elimination/battle_royale_points
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft/open/ongoing/finished/cancelled
    max_participants: Mapped[int] = mapped_column(Integer, default=8)
    total_rounds: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    start_at = mapped_column(DateTime(timezone=True), nullable=True)
    registration_close_at = mapped_column(DateTime(timezone=True), nullable=True)
    has_third_place_match: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_private: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    join_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    require_approval: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    allow_waitlist: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    registration_fields = mapped_column(JSON, nullable=True)
    created_at = mapped_column(DateTime(timezone=True), server_default=func.now())

    game = relationship("Game", back_populates="tournaments")
    organizer = relationship("User", lazy="selectin")

    @property
    def organizer_name(self) -> str | None:
        return self.organizer.username if self.organizer else None

    registrations = relationship("Registration", back_populates="tournament", cascade="all, delete-orphan")
    matches = relationship("Match", back_populates="tournament", cascade="all, delete-orphan")
    staff = relationship("TournamentStaff", back_populates="tournament", cascade="all, delete-orphan")
    announcements = relationship(
        "TournamentAnnouncement", back_populates="tournament", cascade="all, delete-orphan"
    )
    chat_room = relationship("ChatRoom", back_populates="tournament", cascade="all, delete-orphan", uselist=False)


class Registration(Base):
    __tablename__ = "registrations"
    __table_args__ = (
        UniqueConstraint("tournament_id", "user_id", name="uq_registration"),
        UniqueConstraint("tournament_id", "team_id", name="uq_registration_team"),
        CheckConstraint(
            "(user_id IS NOT NULL AND team_id IS NULL) OR (user_id IS NULL AND team_id IS NOT NULL)",
            name="ck_registration_participant_xor",
        ),
        CheckConstraint(
            "approval_status IN ('approved', 'pending', 'waitlisted', 'rejected')",
            name="ck_registrations_approval_status",
        ),
        Index("idx_registrations_user_id", "user_id"),
        Index("idx_registrations_team_id", "team_id"),
        Index("idx_registrations_tournament_approval", "tournament_id", "approval_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tournament_id: Mapped[int] = mapped_column(ForeignKey("tournaments.id"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"), nullable=True)
    token: Mapped[str] = mapped_column(String(36), unique=True, default=lambda: str(uuid.uuid4()))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    approval_status: Mapped[str] = mapped_column(String(20), default="approved", nullable=False)
    in_game_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    custom_answers = mapped_column(JSON, nullable=True)
    roster_snapshot = mapped_column(JSON, nullable=True)
    created_at = mapped_column(DateTime(timezone=True), server_default=func.now())

    tournament = relationship("Tournament", back_populates="registrations")
    user = relationship("User")
    team = relationship("Team")


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (
        CheckConstraint(
            "NOT ((player1_id IS NOT NULL OR player2_id IS NOT NULL OR winner_id IS NOT NULL) "
            "AND (team1_id IS NOT NULL OR team2_id IS NOT NULL OR winner_team_id IS NOT NULL))",
            name="ck_matches_no_mixed_participants",
        ),
        Index("idx_matches_tournament_round", "tournament_id", "round_number", "match_number"),
        Index("idx_matches_team1_id", "team1_id"),
        Index("idx_matches_team2_id", "team2_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tournament_id: Mapped[int] = mapped_column(ForeignKey("tournaments.id"))
    round_number: Mapped[int] = mapped_column(Integer)
    match_number: Mapped[int] = mapped_column(Integer)
    player1_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    player2_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    winner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    team1_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"), nullable=True)
    team2_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"), nullable=True)
    winner_team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"), nullable=True)
    next_match_id: Mapped[int | None] = mapped_column(ForeignKey("matches.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending/reported/disputed/verified
    scheduled_at = mapped_column(DateTime(timezone=True), nullable=True)
    lobby_info = mapped_column(JSON, nullable=True)
    p1_ready: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    p2_ready: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_third_place: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    bracket: Mapped[str | None] = mapped_column(String(20), nullable=True)
    group_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    next_slot: Mapped[int | None] = mapped_column(Integer, nullable=True)
    loser_next_match_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    loser_slot: Mapped[int | None] = mapped_column(Integer, nullable=True)

    tournament = relationship("Tournament", back_populates="matches")
    results = relationship("MatchResult", back_populates="match", cascade="all, delete-orphan")
    chat_room = relationship("ChatRoom", back_populates="match", cascade="all, delete-orphan", uselist=False)


class MatchResult(Base):
    __tablename__ = "match_results"
    __table_args__ = (
        Index("idx_match_results_match_id", "match_id", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"))
    reported_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    score_p1: Mapped[int] = mapped_column(Integer, default=0)
    score_p2: Mapped[int] = mapped_column(Integer, default=0)
    details = mapped_column(JSON, nullable=True)               # placement/kill untuk battle royale
    evidence_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    verified_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at = mapped_column(DateTime(timezone=True), server_default=func.now())

    match = relationship("Match", back_populates="results")


class ChatRoom(Base):
    __tablename__ = "chat_rooms"
    __table_args__ = (
        UniqueConstraint("match_id", name="uq_chat_rooms_match_id"),
        UniqueConstraint("tournament_id", name="uq_chat_rooms_tournament_id"),
        UniqueConstraint("team_id", name="uq_chat_rooms_team_id"),
        CheckConstraint(
            "(room_type = 'match' AND match_id IS NOT NULL AND tournament_id IS NULL AND team_id IS NULL) OR "
            "(room_type = 'tournament' AND match_id IS NULL AND tournament_id IS NOT NULL AND team_id IS NULL) OR "
            "(room_type = 'team' AND match_id IS NULL AND tournament_id IS NULL AND team_id IS NOT NULL)",
            name="ck_chat_rooms_single_target",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    room_type: Mapped[str] = mapped_column(String(20))
    match_id: Mapped[int | None] = mapped_column(ForeignKey("matches.id", ondelete="CASCADE"), nullable=True)
    tournament_id: Mapped[int | None] = mapped_column(ForeignKey("tournaments.id", ondelete="CASCADE"), nullable=True)
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), nullable=True)
    created_at = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    match = relationship("Match", back_populates="chat_room")
    tournament = relationship("Tournament", back_populates="chat_room")
    team = relationship("Team", back_populates="chat_room")
    messages = relationship("ChatMessage", back_populates="room", cascade="all, delete-orphan")


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        Index("idx_chat_messages_room_created", "room_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("chat_rooms.id", ondelete="CASCADE"))
    sender_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    content: Mapped[str] = mapped_column(String(500))
    created_at = mapped_column(DateTime(timezone=True), server_default=func.now())

    room = relationship("ChatRoom", back_populates="messages")
    sender = relationship("User")


class ChatRoomMute(Base):
    __tablename__ = "chat_room_mutes"
    __table_args__ = (
        UniqueConstraint("room_id", "user_id", name="uq_chat_room_mutes_room_user"),
        Index("idx_chat_room_mutes_room_user", "room_id", "user_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("chat_rooms.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    muted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    muted_until = mapped_column(DateTime(timezone=True), nullable=False)
    created_at = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    user = relationship("User", foreign_keys=[user_id])
    moderator = relationship("User", foreign_keys=[muted_by])


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        Index("idx_notifications_user_unread_created", "user_id", "is_read", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(120), default="Notifikasi")
    message: Mapped[str] = mapped_column(Text)
    type: Mapped[str] = mapped_column(String(40), default="general")
    target_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    user = relationship("User")


class UserProfile(Base):
    __tablename__ = "user_profiles"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    display_name: Mapped[str | None] = mapped_column(String(60), nullable=True)
    bio: Mapped[str | None] = mapped_column(String(300), nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    banner_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    favorite_game_id: Mapped[int | None] = mapped_column(
        ForeignKey("games.id", ondelete="SET NULL"), nullable=True
    )
    hide_match_history: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    hide_game_accounts: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    hide_tournament_history: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    hide_trophies: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    user = relationship("User")
    favorite_game = relationship("Game")


class Follow(Base):
    __tablename__ = "follows"
    __table_args__ = (
        CheckConstraint("follower_id <> following_id", name="ck_follows_no_self_follow"),
        Index("idx_follows_following_id", "following_id"),
    )

    follower_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    following_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    created_at = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    follower = relationship("User", foreign_keys=[follower_id])
    following = relationship("User", foreign_keys=[following_id])


class Post(Base):
    __tablename__ = "posts"
    __table_args__ = (
        Index("idx_posts_game_created", "game_id", "created_at"),
        Index("idx_posts_created_at", "created_at"),
        Index("idx_posts_author_id", "author_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    game_id: Mapped[int | None] = mapped_column(ForeignKey("games.id", ondelete="SET NULL"), nullable=True)
    content: Mapped[str] = mapped_column(String(1000))
    image_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    hidden_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    author = relationship("User")
    game = relationship("Game")
    comments = relationship("PostComment", back_populates="post", cascade="all, delete-orphan")
    likes = relationship("PostLike", back_populates="post", cascade="all, delete-orphan")


class PostComment(Base):
    __tablename__ = "post_comments"
    __table_args__ = (
        Index("idx_post_comments_post_created", "post_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"))
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    content: Mapped[str] = mapped_column(String(500))
    created_at = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    post = relationship("Post", back_populates="comments")
    author = relationship("User")


class PostLike(Base):
    __tablename__ = "post_likes"
    __table_args__ = (
        Index("idx_post_likes_user_id", "user_id"),
    )

    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    created_at = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    post = relationship("Post", back_populates="likes")
    user = relationship("User")


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("idx_audit_logs_user_id", "user_id"),
        Index("idx_audit_logs_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ip_address: Mapped[str] = mapped_column(String(45))
    endpoint: Mapped[str] = mapped_column(String(255))
    status_code: Mapped[int] = mapped_column(Integer)
    action: Mapped[str | None] = mapped_column(String(100), nullable=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    details = mapped_column(JSON, nullable=True)
    created_at = mapped_column(DateTime(timezone=True), server_default=func.now())


class UserGameAccount(Base):
    __tablename__ = "user_game_accounts"
    __table_args__ = (
        UniqueConstraint("user_id", "game_id", name="uq_user_game_accounts_user_game"),
        Index("idx_user_game_accounts_user_id", "user_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    game_id: Mapped[int] = mapped_column(ForeignKey("games.id", ondelete="CASCADE"), nullable=False)
    in_game_id: Mapped[str] = mapped_column(String(60), nullable=False)
    server_id: Mapped[str | None] = mapped_column(String(30), nullable=True)
    created_at = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    user = relationship("User")
    game = relationship("Game")


class TournamentStaff(Base):
    __tablename__ = "tournament_staff"
    __table_args__ = (
        CheckConstraint(
            "staff_role IN ('co_organizer', 'referee')",
            name="ck_tournament_staff_role",
        ),
        Index("idx_tournament_staff_user_id", "user_id"),
    )

    tournament_id: Mapped[int] = mapped_column(
        ForeignKey("tournaments.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    staff_role: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    tournament = relationship("Tournament", back_populates="staff")
    user = relationship("User")


class TournamentAnnouncement(Base):
    __tablename__ = "tournament_announcements"
    __table_args__ = (
        Index(
            "idx_tournament_announcements_tourn_pin_created",
            "tournament_id",
            "is_pinned",
            "created_at",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tournament_id: Mapped[int] = mapped_column(
        ForeignKey("tournaments.id", ondelete="CASCADE"), nullable=False
    )
    author_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    is_pinned: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    tournament = relationship("Tournament", back_populates="announcements")
    author = relationship("User")


class ContentReport(Base):
    __tablename__ = "content_reports"
    __table_args__ = (
        CheckConstraint(
            "target_type IN ('post', 'comment', 'user', 'match')",
            name="ck_content_reports_target_type",
        ),
        CheckConstraint(
            "status IN ('open', 'resolved', 'dismissed')",
            name="ck_content_reports_status",
        ),
        Index("idx_content_reports_status_created", "status", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    reporter_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    target_type: Mapped[str] = mapped_column(String(20), nullable=False)
    target_id: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(300), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="open", nullable=False)
    resolved_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    resolution_note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    reporter = relationship("User", foreign_keys=[reporter_id])
    resolver = relationship("User", foreign_keys=[resolved_by])