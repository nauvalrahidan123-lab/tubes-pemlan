import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from schemas.validators import validate_evidence_url, validate_post_image_url, validate_safe_url


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- auth ----------
class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=30, pattern=r"^[A-Za-z0-9_]+$")
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    # Diabaikan (klien lama); "admin" tetap ditolak. Semua akun baru ber-role "user".
    role: Literal["user", "player", "organizer"] | None = None

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        if not re.search(r"[A-Za-z]", v) or not re.search(r"\d", v):
            raise ValueError("Password harus mengandung huruf dan angka")
        return v


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=72)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserOut(ORMModel):
    id: int
    username: str
    email: str
    role: str
    is_active: bool = True
    email_verified: bool = False
    avatar_url: str | None = None


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=72)
    new_password: str = Field(min_length=8, max_length=72)

    @field_validator("new_password")
    @classmethod
    def new_password_strength(cls, v: str) -> str:
        if (
            not re.search(r"[A-Z]", v)
            or not re.search(r"[a-z]", v)
            or not re.search(r"\d", v)
        ):
            raise ValueError(
                "Password baru harus mengandung huruf besar, huruf kecil, dan angka"
            )
        return v


class UserStatusUpdate(BaseModel):
    is_active: bool


class MessageOut(BaseModel):
    message: str


class UserSessionOut(ORMModel):
    id: int
    ip_address: str | None = None
    user_agent: str | None = None
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    is_current: bool = False


class LogoutAllOut(BaseModel):
    message: str
    revoked_count: int


class EmailVerificationRequestOut(BaseModel):
    message: str
    already_verified: bool = False
    dev_code: str | None = None


class EmailVerifyIn(BaseModel):
    code: str = Field(min_length=4, max_length=12)


# ---------- games ----------
class GameCreate(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    participant_type: Literal["individual", "team"]
    team_size: int = Field(default=1, ge=1, le=10)
    scoring_type: Literal["win_loss", "round_score", "battle_royale_points"]
    default_best_of: int = Field(default=1, ge=1, le=7)
    points_config: dict | None = None
    max_roster: int | None = Field(default=None, ge=1, le=20)

    @field_validator("default_best_of")
    @classmethod
    def best_of_must_be_odd(cls, v: int) -> int:
        if v % 2 == 0:
            raise ValueError("default_best_of harus ganjil")
        return v

    @field_validator("points_config")
    @classmethod
    def check_points_config(cls, v):
        if not v:                      # None atau {} dianggap tidak ada konfigurasi
            return None
        placement = v.get("placement")
        if (not isinstance(placement, list) or not placement
                or not all(isinstance(x, int) and x >= 0 for x in placement)):
            raise ValueError("points_config.placement harus list angka >= 0")
        per_kill = v.get("per_kill", 0)
        if not isinstance(per_kill, int) or per_kill < 0:
            raise ValueError("points_config.per_kill harus angka >= 0")
        return v

    @model_validator(mode="after")
    def check_team_size(self):
        if self.participant_type == "individual" and self.team_size != 1:
            raise ValueError("Game individual harus memiliki team_size 1")
        if self.participant_type == "team" and self.team_size < 2:
            raise ValueError("Game tim harus memiliki team_size minimal 2")
        return self


class GameOut(ORMModel):
    id: int
    name: str
    participant_type: str
    team_size: int
    scoring_type: str
    default_best_of: int
    points_config: dict | None = None
    max_roster: int | None = None


# ---------- tournaments ----------
class RegistrationFieldDef(BaseModel):
    key: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    label: str = Field(min_length=1, max_length=80)
    required: bool = False


class TournamentCreate(BaseModel):
    name: str = Field(min_length=3, max_length=120)
    game_id: int = Field(gt=0)
    # sengaja str, bukan Literal: format baru cukup didaftarkan di FORMAT_REGISTRY (OCP)
    format: str = Field(min_length=1, max_length=40)
    max_participants: int = Field(ge=2, le=128)
    total_rounds: int = Field(default=3, ge=1, le=12)
    description: str | None = Field(default=None, max_length=2000)
    rules: str | None = Field(default=None, max_length=5000)
    start_at: datetime | None = None
    registration_close_at: datetime | None = None
    has_third_place_match: bool = False
    is_private: bool = False
    join_code: str | None = Field(default=None, min_length=4, max_length=32)
    require_approval: bool = False
    allow_waitlist: bool = False
    registration_fields: list[RegistrationFieldDef] | None = None

    @field_validator("registration_fields")
    @classmethod
    def check_registration_fields(cls, v):
        if v is None:
            return None
        if len(v) > 10:
            raise ValueError("Maksimal 10 field registrasi tambahan")
        keys = [f.key for f in v]
        if len(keys) != len(set(keys)):
            raise ValueError("Setiap key registration_fields harus unik")
        return v


class TournamentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=3, max_length=120)
    max_participants: int | None = Field(default=None, ge=2, le=128)
    total_rounds: int | None = Field(default=None, ge=1, le=12)
    description: str | None = Field(default=None, max_length=2000)
    rules: str | None = Field(default=None, max_length=5000)
    start_at: datetime | None = None
    registration_close_at: datetime | None = None
    has_third_place_match: bool | None = None
    is_private: bool | None = None
    join_code: str | None = Field(default=None, min_length=4, max_length=32)
    require_approval: bool | None = None
    allow_waitlist: bool | None = None
    registration_fields: list[RegistrationFieldDef] | None = None

    @field_validator("registration_fields")
    @classmethod
    def check_registration_fields(cls, v):
        if v is None:
            return None
        if len(v) > 10:
            raise ValueError("Maksimal 10 field registrasi tambahan")
        keys = [f.key for f in v]
        if len(keys) != len(set(keys)):
            raise ValueError("Setiap key registration_fields harus unik")
        return v


class StatusChange(BaseModel):
    status: Literal["draft", "open", "ongoing", "finished", "cancelled"]
    reason: str | None = Field(default=None, max_length=300)


class TournamentOut(ORMModel):
    organizer_name: str | None = None
    id: int
    name: str
    description: str | None = None
    rules: str | None = None
    game_id: int
    organizer_id: int
    format: str
    status: str
    max_participants: int
    total_rounds: int = 3
    start_at: datetime | None = None
    registration_close_at: datetime | None = None
    has_third_place_match: bool = False
    is_private: bool = False
    join_code: str | None = None
    require_approval: bool = False
    allow_waitlist: bool = False
    registration_fields: list[dict] | None = None
    created_at: datetime | None = None


class TournamentDetailOut(TournamentOut):
    game: GameOut
    participants: int
    my_staff_role: str | None = None


class RosterSnapshotItem(BaseModel):
    user_id: int | None = None  # None = anggota manual tanpa akun
    guest_id: int | None = None
    username: str
    role: str
    team_role: str | None = None
    in_game_id: str | None = None
    server_id: str | None = None


class RegistrationCreate(BaseModel):
    in_game_id: str | None = Field(default=None, max_length=50)
    team_id: int | None = Field(default=None, gt=0)
    join_code: str | None = Field(default=None, max_length=32)
    custom_answers: dict[str, str] | None = None
    starter_user_ids: list[int] | None = None
    substitute_user_ids: list[int] | None = None
    starter_guest_ids: list[int] | None = None
    substitute_guest_ids: list[int] | None = None


class RegistrationRejectRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=300)


class RegistrationOut(ORMModel):
    id: int
    tournament_id: int
    user_id: int | None = None
    team_id: int | None = None
    token: str | None = None
    is_active: bool = True
    in_game_id: str | None = None
    participant_name: str | None = None
    approval_status: str = "approved"
    custom_answers: dict | None = None
    no_show_warnings: int = 0
    warning_note: str | None = None
    roster_snapshot: list[RosterSnapshotItem] | None = None


class TournamentStaffAdd(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    staff_role: Literal["co_organizer", "referee"]


class TournamentStaffOut(BaseModel):
    tournament_id: int
    user_id: int
    username: str
    staff_role: str
    created_at: datetime | None = None


class TournamentAnnouncementCreate(BaseModel):
    title: str = Field(min_length=3, max_length=120)
    content: str = Field(min_length=1, max_length=2000)
    is_pinned: bool = True


class TournamentAnnouncementOut(BaseModel):
    id: int
    tournament_id: int
    author_id: int
    author_username: str
    title: str
    content: str
    is_pinned: bool = True
    created_at: datetime | None = None


# ---------- teams ----------
class TeamCreate(BaseModel):
    name: str = Field(min_length=3, max_length=80)
    tag: str = Field(min_length=2, max_length=10)
    game_id: int = Field(gt=0)
    description: str | None = Field(default=None, max_length=500)


class TeamMemberAdd(BaseModel):
    username: str = Field(min_length=1, max_length=50)


class TeamMemberOut(BaseModel):
    user_id: int
    username: str
    role: str
    joined_at: datetime | None = None
    in_game_id: str | None = None
    avatar_url: str | None = None


class TeamUpdate(BaseModel):
    name: str = Field(min_length=3, max_length=80)
    tag: str = Field(min_length=2, max_length=10)
    description: str | None = Field(default=None, max_length=500)


class TeamGuestAdd(BaseModel):
    name: str = Field(min_length=2, max_length=50)
    in_game_id: str | None = Field(default=None, max_length=50)


class TeamGuestOut(BaseModel):
    id: int
    name: str
    in_game_id: str | None = None
    joined_at: datetime | None = None


class TeamJoinRequestOut(BaseModel):
    user_id: int
    username: str


class TeamOut(BaseModel):
    id: int
    name: str
    tag: str
    game_id: int
    leader_id: int
    description: str | None = None
    logo_url: str | None = None
    invite_code: str | None = None
    member_count: int = 0
    created_at: datetime | None = None
    max_roster: int = 0
    team_size: int = 0
    min_accounts: int = 0
    pending_count: int = 0


class TeamTransferLeaderRequest(BaseModel):
    new_leader_id: int = Field(gt=0)


class TeamJoinByCodeRequest(BaseModel):
    invite_code: str = Field(min_length=4, max_length=16)


class TeamDetailOut(TeamOut):
    members: list[TeamMemberOut]
    guests: list[TeamGuestOut] = []
    join_requests: list[TeamJoinRequestOut] = []  # hanya diisi untuk kapten
    my_request_status: str | None = None
    invitations: list[TeamJoinRequestOut] = []  # hanya diisi untuk kapten
    my_invitation: bool = False


class TeamHistoryTournament(BaseModel):
    tournament_id: int
    tournament_name: str
    game_id: int
    format: str
    status: str
    registered_at: datetime | None = None


class TeamHistoryMatch(BaseModel):
    match_id: int
    tournament_id: int
    tournament_name: str
    round_number: int
    match_number: int
    status: str
    team1_id: int | None = None
    team2_id: int | None = None
    winner_team_id: int | None = None
    outcome: str
    score_p1: int | None = None
    score_p2: int | None = None
    placement: int | None = None
    kills: int | None = None
    points: int | None = None


class TeamHistoryOut(BaseModel):
    team_id: int
    team_name: str
    tag: str
    game_id: int
    tournaments: list[TeamHistoryTournament]
    matches: list[TeamHistoryMatch]


# ---------- matches ----------
class BattleRoyaleStanding(BaseModel):
    participant_id: int
    participant_name: str | None = None
    placement: int
    kills: int
    points: int


class MatchOut(ORMModel):
    id: int
    tournament_id: int
    round_number: int
    match_number: int
    player1_id: int | None = None
    player2_id: int | None = None
    winner_id: int | None = None
    team1_id: int | None = None
    team2_id: int | None = None
    winner_team_id: int | None = None
    next_match_id: int | None = None
    status: str
    player1_name: str | None = None
    player2_name: str | None = None
    team1_name: str | None = None
    team2_name: str | None = None
    score_p1: int | None = None
    score_p2: int | None = None
    is_walkover: bool = False
    scheduled_at: datetime | None = None
    lobby_info: dict | None = None
    p1_ready: bool = False
    p2_ready: bool = False
    is_third_place: bool = False
    br_standings: list[BattleRoyaleStanding] | None = None
    bracket: str | None = None
    group_no: int | None = None
    next_slot: int | None = None
    loser_next_match_id: int | None = None
    loser_slot: int | None = None
    evidence_url: str | None = None
    evidence_urls: list[str] | None = None


class MatchMetaUpdate(BaseModel):
    scheduled_at: datetime | None = None
    lobby_info: dict[str, str] | None = None

    @field_validator("lobby_info")
    @classmethod
    def check_lobby_info(cls, v: dict[str, str] | None):
        if v is None:
            return None
        if len(v) > 10:
            raise ValueError("lobby_info maksimal 10 entri")
        cleaned: dict[str, str] = {}
        for k, val in v.items():
            ck = str(k).strip()
            cv = str(val).strip()
            if not ck or len(ck) > 40:
                raise ValueError("Key lobby_info wajib 1-40 karakter")
            if len(cv) > 120:
                raise ValueError("Nilai lobby_info maksimal 120 karakter")
            if cv:
                cleaned[ck] = cv
        return cleaned or None


class MatchEvidenceImage(BaseModel):
    filename: str = Field(min_length=1, max_length=120)
    content_type: str = Field(min_length=1, max_length=50)
    data_base64: str = Field(min_length=1)


class MatchEvidenceUploadRequest(BaseModel):
    images: list[MatchEvidenceImage] = Field(min_length=1, max_length=10)


class MatchEvidenceUploadOut(BaseModel):
    evidence_urls: list[str]


class ResultCreate(BaseModel):
    score_p1: int = Field(ge=0, le=999)
    score_p2: int = Field(ge=0, le=999)
    evidence_url: str | None = Field(default=None, max_length=255)
    evidence_urls: list[str] | None = Field(default=None, max_length=10)

    @field_validator("evidence_url")
    @classmethod
    def check_evidence_url(cls, v: str | None) -> str | None:
        return validate_evidence_url(v)

    @field_validator("evidence_urls")
    @classmethod
    def check_evidence_urls(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        cleaned = [validate_evidence_url(item) for item in v]
        return [item for item in cleaned if item is not None] or None


class ScoreCorrectionRequest(BaseModel):
    score_p1: int = Field(ge=0, le=999)
    score_p2: int = Field(ge=0, le=999)
    reason: str = Field(min_length=5, max_length=300)
    evidence_url: str | None = Field(default=None, max_length=255)
    evidence_urls: list[str] | None = Field(default=None, max_length=10)

    @field_validator("evidence_url")
    @classmethod
    def check_evidence_url(cls, v: str | None) -> str | None:
        return validate_evidence_url(v)

    @field_validator("evidence_urls")
    @classmethod
    def check_evidence_urls(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        cleaned = [validate_evidence_url(item) for item in v]
        return [item for item in cleaned if item is not None] or None


class ResultOut(ORMModel):
    id: int
    match_id: int
    reported_by: int
    score_p1: int
    score_p2: int
    details: dict | None = None
    evidence_url: str | None = None
    verified: bool


class MatchRejectRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=300)


class MatchWalkoverRequest(BaseModel):
    winner_id: int | None = Field(default=None, gt=0)
    winner_team_id: int | None = Field(default=None, gt=0)
    reason: str = Field(min_length=5, max_length=300)


class BattleRoyaleEntry(BaseModel):
    participant_id: int = Field(gt=0)
    placement: int = Field(ge=1, le=100)
    kills: int = Field(default=0, ge=0, le=100)


class BattleRoyaleRoundRequest(BaseModel):
    entries: list[BattleRoyaleEntry] = Field(min_length=2)


class BattleRoyaleCorrectionRequest(BaseModel):
    entries: list[BattleRoyaleEntry] = Field(min_length=2)
    reason: str = Field(min_length=5, max_length=300)


class BattleRoyaleRoundOut(BaseModel):
    match_id: int
    standings: list[BattleRoyaleStanding]


# ---------- leaderboard, report, dashboard, audit ----------
class LeaderboardRow(BaseModel):
    rank: int
    participant_id: int
    name: str
    user_id: int | None = None
    username: str | None = None
    team_id: int | None = None
    team_name: str | None = None
    played: int
    wins: int
    draws: int = 0
    losses: int = 0
    points: int
    group_no: int | None = None
    group_rank: int | None = None
    group_points: int | None = None
    buchholz: int | None = None


class UserHistoryTournament(BaseModel):
    tournament_id: int
    tournament_name: str
    game_id: int
    format: str
    status: str
    participation_type: str
    team_id: int | None = None
    team_name: str | None = None
    registered_at: datetime | None = None


class UserHistoryMatch(BaseModel):
    match_id: int
    tournament_id: int
    tournament_name: str
    round_number: int
    match_number: int
    status: str
    participation_type: str
    team_id: int | None = None
    team_name: str | None = None
    outcome: str
    score_p1: int | None = None
    score_p2: int | None = None
    placement: int | None = None
    kills: int | None = None
    points: int | None = None


class HostedTournament(BaseModel):
    tournament_id: int
    tournament_name: str
    game_id: int | None = None
    format: str
    status: str
    participants: int
    start_at: datetime | None = None


class UserHistoryOut(BaseModel):
    hosted_tournaments: list[HostedTournament] = []
    user_id: int
    username: str
    tournaments: list[UserHistoryTournament]
    matches: list[UserHistoryMatch]
    tournaments_hidden: bool = False
    matches_hidden: bool = False


class ReportOut(BaseModel):
    report: str


class DashboardOut(BaseModel):
    users: int | None = None  # hanya untuk admin
    tournaments: int
    tournaments_by_status: dict[str, int]
    registrations: int
    matches_by_status: dict[str, int]


class AuditLogOut(ORMModel):
    id: int
    ip_address: str
    endpoint: str
    status_code: int
    action: str | None = None
    user_id: int | None = None
    details: dict | None = None
    created_at: datetime | None = None


class AuditSummaryOut(BaseModel):
    total_requests: int
    by_status: dict[int, int]
    endpoints_by_status: dict[int, list[str]]
    unique_ips: int
    

# ---------- chat ----------
class ChatCreate(BaseModel):
    content: str = Field(min_length=1, max_length=500)


class ChatRoomCreate(BaseModel):
    room_type: Literal["match", "tournament", "team"]
    match_id: int | None = Field(default=None, gt=0)
    tournament_id: int | None = Field(default=None, gt=0)
    team_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def check_single_target(self):
        targets = {
            "match": self.match_id,
            "tournament": self.tournament_id,
            "team": self.team_id,
        }
        non_null = [k for k, v in targets.items() if v is not None]
        if non_null != [self.room_type]:
            raise ValueError(f"Harus mengisi tepat satu target '{self.room_type}_id' sesuai room_type")
        return self


class ChatRoomOut(BaseModel):
    id: int
    room_type: str
    match_id: int | None = None
    tournament_id: int | None = None
    team_id: int | None = None
    label: str
    avatar_url: str | None = None
    is_read_only: bool = False
    can_moderate: bool = False
    created_at: datetime | None = None


class ChatMuteCreate(BaseModel):
    user_id: int = Field(gt=0)
    duration_minutes: int = Field(default=10, ge=1, le=1440)
    reason: str | None = Field(default=None, max_length=255)


class ChatMuteOut(BaseModel):
    id: int
    room_id: int
    user_id: int
    username: str
    muted_by: int | None = None
    reason: str | None = None
    muted_until: datetime


class ChatMessageOut(BaseModel):
    id: int
    room_id: int
    room_type: str
    match_id: int | None = None
    tournament_id: int | None = None
    team_id: int | None = None
    sender_id: int
    sender_username: str
    sender_avatar_url: str | None = None
    content: str
    created_at: datetime | None = None


# ---------- notifications ----------
class NotificationOut(ORMModel):
    id: int
    user_id: int
    title: str
    message: str
    type: str
    target_url: str | None = None
    is_read: bool
    created_at: datetime | None = None


class NotificationReadAllOut(BaseModel):
    updated: int


# ---------- social (profile, follow, feed) ----------
class ProfileUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=60)
    bio: str | None = Field(default=None, max_length=300)
    avatar_url: str | None = Field(default=None, max_length=255)
    banner_url: str | None = Field(default=None, max_length=255)
    favorite_game_id: int | None = Field(default=None, gt=0)
    hide_match_history: bool | None = None
    hide_game_accounts: bool | None = None
    hide_tournament_history: bool | None = None
    hide_trophies: bool | None = None

    @field_validator("avatar_url", "banner_url")
    @classmethod
    def check_avatar_url(cls, v: str | None) -> str | None:
        return validate_safe_url(v)


class UserGameAccountUpsert(BaseModel):
    in_game_id: str = Field(min_length=2, max_length=60)
    server_id: str | None = Field(default=None, max_length=30)


class UserGameAccountOut(BaseModel):
    id: int
    user_id: int
    game_id: int
    game_name: str | None = None
    in_game_id: str
    server_id: str | None = None
    updated_at: datetime | None = None


class TrophyOut(BaseModel):
    tournament_id: int
    tournament_name: str
    game_id: int
    game_name: str | None = None
    format: str
    rank: int
    participation_type: str
    team_id: int | None = None
    team_name: str | None = None


class UserProfileOut(BaseModel):
    user_id: int
    username: str
    role: str
    email_verified: bool = False
    is_organizer: bool = False
    display_name: str | None = None
    bio: str | None = None
    avatar_url: str | None = None
    banner_url: str | None = None
    favorite_game_id: int | None = None
    favorite_game_name: str | None = None
    followers_count: int = 0
    following_count: int = 0
    posts_count: int = 0
    tournaments_played: int = 0
    wins: int = 0
    is_following: bool = False
    hide_match_history: bool = False
    hide_game_accounts: bool = False
    hide_tournament_history: bool = False
    hide_trophies: bool = False
    trophies: list[TrophyOut] = Field(default_factory=list)
    created_at: datetime | None = None


class SearchUserOut(BaseModel):
    user_id: int
    username: str
    display_name: str | None = None
    avatar_url: str | None = None
    role: str


class GlobalSearchOut(BaseModel):
    query: str
    tournaments: list[TournamentOut]
    teams: list[TeamOut]
    users: list[SearchUserOut]


class ContentReportCreate(BaseModel):
    target_type: Literal["post", "comment", "user", "match"]
    target_id: int = Field(gt=0)
    reason: str = Field(min_length=5, max_length=300)


class ContentReportUpdate(BaseModel):
    status: Literal["resolved", "dismissed"]
    resolution_note: str | None = Field(default=None, max_length=300)


class ContentReportOut(BaseModel):
    id: int
    reporter_id: int
    reporter_username: str
    target_type: str
    target_id: int
    reason: str
    status: str
    resolved_by: int | None = None
    resolver_username: str | None = None
    resolution_note: str | None = None
    created_at: datetime | None = None


class FollowOut(BaseModel):
    follower_id: int
    following_id: int
    created_at: datetime | None = None


class FollowUserOut(BaseModel):
    user_id: int
    username: str
    display_name: str | None = None
    avatar_url: str | None = None
    followed_at: datetime | None = None


class PostImageUploadRequest(BaseModel):
    content_type: str = Field(min_length=1, max_length=60)
    data_base64: str = Field(min_length=1)


class PostCreate(BaseModel):
    content: str = Field(min_length=1, max_length=1000)
    game_id: int | None = Field(default=None, gt=0)
    image_url: str | None = Field(default=None, max_length=255)

    @field_validator("image_url")
    @classmethod
    def check_image_url(cls, v: str | None) -> str | None:
        return validate_post_image_url(v)


class CommentCreate(BaseModel):
    content: str = Field(min_length=1, max_length=500)


class CommentOut(BaseModel):
    id: int
    post_id: int
    author_id: int
    author_username: str
    author_avatar_url: str | None = None
    content: str
    created_at: datetime | None = None


class PostOut(BaseModel):
    id: int
    author_id: int
    author_username: str
    author_avatar_url: str | None = None
    game_id: int | None = None
    game_name: str | None = None
    content: str
    image_url: str | None = None
    is_hidden: bool = False
    hidden_reason: str | None = None
    likes_count: int = 0
    comments_count: int = 0
    liked_by_me: bool = False
    created_at: datetime | None = None


class PostVisibilityUpdate(BaseModel):
    is_hidden: bool
    reason: str | None = Field(default=None, max_length=255)


class PostDetailOut(PostOut):
    comments: list[CommentOut]


class LikeOut(BaseModel):
    post_id: int
    likes_count: int
    liked: bool