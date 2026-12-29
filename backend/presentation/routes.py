import base64
import binascii
from pathlib import Path
from typing import Literal
import uuid

from fastapi import APIRouter, Depends, Query, Request, Response

from business_logic.audit_service import AuditService
from business_logic.auth_service import AuthService
from business_logic.dashboard_service import DashboardService
from business_logic.game_service import GameService
from business_logic.media_storage import save_media_file
from business_logic.notification_service import NotificationService
from business_logic.rate_limiter import IRateLimiter
from business_logic.reports import IDataExporter, IReportGenerator
from business_logic.social_service import SocialService
from business_logic.team_service import TeamService
from business_logic.tournament_service import TournamentService
from data_access.user_repository import UserRepository
from models import User
from presentation.dependencies import (
    get_audit_service, get_auth_service, get_current_user, get_dashboard_service,
    get_db, get_exporters, get_game_service, get_notification_service, get_optional_current_user,
    get_rate_limiter, get_report_generator, get_social_service,
    get_tournament_service, require_roles,
    get_evaluation_service, get_chat_service, get_publisher, get_team_service,
)
from business_logic.exceptions import InvalidInputError, NotFoundError
from schemas.api_schemas import (
    AuditLogOut, AuditSummaryOut, BattleRoyaleCorrectionRequest, BattleRoyaleRoundOut,
    BattleRoyaleRoundRequest, ChangePasswordRequest, ChatRoomCreate, ChatRoomOut, CommentCreate,
    CommentOut, ContentReportCreate, ContentReportOut, ContentReportUpdate,
    DashboardOut, EmailVerificationRequestOut, EmailVerifyIn, FollowOut, FollowUserOut,
    GameCreate, GameOut, GlobalSearchOut, LeaderboardRow, LikeOut, LoginRequest, LogoutAllOut,
    MatchEvidenceUploadOut, MatchEvidenceUploadRequest, MatchMetaUpdate,
    MatchOut, MatchRejectRequest, MatchWalkoverRequest, MessageOut, NotificationOut,
    NotificationReadAllOut, PostCreate, PostDetailOut, PostImageUploadRequest, PostOut, PostVisibilityUpdate, ProfileUpdate, RegisterRequest,
    RegistrationOut, RegistrationRejectRequest, ReportOut, ResultCreate, ResultOut,
    ScoreCorrectionRequest, SearchUserOut, StatusChange, TokenResponse,
    TournamentAnnouncementCreate, TournamentAnnouncementOut,
    TournamentCreate, TournamentDetailOut, TournamentOut, TournamentStaffAdd, TournamentStaffOut,
    TournamentUpdate, TrophyOut, UserGameAccountOut, UserGameAccountUpsert, UserHistoryOut,
    UserOut, UserProfileOut, UserSessionOut, UserStatusUpdate,
    RegistrationCreate, ChatCreate, ChatMessageOut, ChatMuteCreate, ChatMuteOut, TeamCreate, TeamDetailOut,
    TeamGuestAdd, TeamGuestOut, TeamHistoryOut, TeamJoinByCodeRequest, TeamMemberAdd, TeamOut, TeamTransferLeaderRequest, TeamUpdate, TeamJoinRequestOut,
)
from security import (
    SESSION_COOKIE_NAME,
    cookie_samesite,
    cookie_secure,
    create_access_token,
    get_client_ip,
    session_expire_days,
)
from ai_evaluator.schemas import EvaluationResult
from ai_evaluator.service import EvaluationService

from business_logic.chat_service import ChatService
from realtime.publisher import IEventPublisher, NullPublisher

router = APIRouter(prefix="/api")


def _label(request: Request, action: str) -> None:
    """Beri nama pada aktivitas penting agar tercatat jelas di audit log."""
    request.state.action = action


def _audit_details(request: Request, details: dict) -> None:
    """Simpan snapshot before/after dan alasan pada audit_logs.details."""
    request.state.audit_details = details
    
def _read_cache(request: Request):
    return getattr(request.app.state, "read_cache", None)


def _client_ip(request: Request) -> str:
    return get_client_ip(request)


async def _read_bounded_body(request: Request, max_bytes: int, label: str) -> bytes:
    raw_len = (request.headers.get("content-length") or "").strip()
    if raw_len:
        try:
            declared = int(raw_len)
        except ValueError:
            declared = -1
        if declared > max_bytes:
            mb = max_bytes // (1024 * 1024)
            raise InvalidInputError(f"Ukuran {label} maksimal {mb} MB")

    chunks = bytearray()
    async for chunk in request.stream():
        if not chunk:
            continue
        if len(chunks) + len(chunk) > max_bytes:
            mb = max_bytes // (1024 * 1024)
            raise InvalidInputError(f"Ukuran {label} maksimal {mb} MB")
        chunks.extend(chunk)
    return bytes(chunks)


def _with_admin_override(details: dict, user: User, organizer_id: int | None) -> dict:
    if user.role == "admin" and (organizer_id is None or organizer_id != user.id):
        details["admin_override"] = True
    return details


def _emit(
    publisher: IEventPublisher,
    tournament_id: int,
    reason: str,
    match_id: int | None = None,
    extra: dict | None = None,
) -> None:
    """Kabari klien yang memantau turnamen ini agar memuat ulang datanya."""
    payload = {"tournament_id": tournament_id, "reason": reason, "match_id": match_id}
    if extra:
        payload.update(extra)
    publisher.publish("tournament_update", payload, rooms=[f"tournament:{tournament_id}"])


# ================= AUTH =================
@router.post("/auth/register", response_model=UserOut, status_code=201, tags=["Auth"])
def register_user(body: RegisterRequest, request: Request,
                  auth: AuthService = Depends(get_auth_service),
                  limiter: IRateLimiter = Depends(get_rate_limiter)):
    limiter.check_and_record(f"register:{_client_ip(request)}", limit=5, window_seconds=60)
    user = auth.register(body.username, body.email, body.password)
    _label(request, f"REGISTER_USER user={user.id}")
    return user


def _set_session_cookie(response: Response, raw_token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        secure=cookie_secure(),
        samesite=cookie_samesite(),
        max_age=session_expire_days() * 86400,
        path="/",
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        samesite=cookie_samesite(),
        secure=cookie_secure(),
    )


@router.post("/auth/login", response_model=TokenResponse, tags=["Auth"])
def login(body: LoginRequest, request: Request, response: Response,
          auth: AuthService = Depends(get_auth_service),
          limiter: IRateLimiter = Depends(get_rate_limiter)):
    limiter.check_and_record(
        f"login:{_client_ip(request)}:{body.email.lower()}", limit=10, window_seconds=60
    )
    user_agent = (request.headers.get("user-agent") or "")[:255] or None
    access_token, raw_session_token, session = auth.login_with_session(
        body.email,
        body.password,
        ip_address=_client_ip(request),
        user_agent=user_agent,
    )
    _set_session_cookie(response, raw_session_token)
    request.state.user_id = session.user_id
    _label(request, f"LOGIN_USER user={session.user_id}")
    return TokenResponse(access_token=access_token)


@router.post("/auth/logout", response_model=MessageOut, tags=["Auth"])
def logout(request: Request, response: Response,
           user: User | None = Depends(get_optional_current_user),
           auth: AuthService = Depends(get_auth_service)):
    auth.logout(
        session_id=getattr(request.state, "session_id", None),
        raw_session_token=request.cookies.get(SESSION_COOKIE_NAME),
    )
    _clear_session_cookie(response)
    if user is not None:
        _label(request, f"LOGOUT_USER user={user.id}")
    return MessageOut(message="Berhasil keluar dari sesi")


@router.get("/auth/sessions", response_model=list[UserSessionOut], tags=["Auth"])
def list_my_sessions(request: Request,
                     user: User = Depends(get_current_user),
                     auth: AuthService = Depends(get_auth_service)):
    current_sid = getattr(request.state, "session_id", None)
    sessions = auth.list_sessions(user.id)
    return [
        UserSessionOut(
            id=s.id,
            ip_address=s.ip_address,
            user_agent=s.user_agent,
            created_at=s.created_at,
            last_seen_at=s.last_seen_at,
            expires_at=s.expires_at,
            is_current=(s.id == current_sid),
        )
        for s in sessions
    ]


@router.delete("/auth/sessions/{session_id}", response_model=MessageOut, tags=["Auth"])
def revoke_my_session(session_id: int, request: Request, response: Response,
                      user: User = Depends(get_current_user),
                      auth: AuthService = Depends(get_auth_service)):
    auth.revoke_session(user.id, session_id)
    if session_id == getattr(request.state, "session_id", None):
        _clear_session_cookie(response)
    _label(request, f"REVOKE_SESSION session={session_id}")
    return MessageOut(message="Sesi berhasil dihentikan")


@router.post("/auth/logout-all", response_model=LogoutAllOut, tags=["Auth"])
def logout_all_sessions(
    request: Request,
    response: Response,
    include_current: bool = Query(default=False),
    user: User = Depends(get_current_user),
    auth: AuthService = Depends(get_auth_service),
):
    current_sid = getattr(request.state, "session_id", None)
    count = auth.logout_all(user.id, except_session_id=None if include_current else current_sid)
    if include_current:
        _clear_session_cookie(response)
    _label(request, f"LOGOUT_ALL user={user.id} count={count}")
    return LogoutAllOut(
        message="Semua sesi berhasil dihentikan" if include_current else "Sesi lain berhasil dihentikan",
        revoked_count=count,
    )


@router.get("/auth/ws-token", response_model=TokenResponse, tags=["Auth"])
def get_ws_token(request: Request, user: User = Depends(get_current_user)):
    token = create_access_token(user.id, session_id=getattr(request.state, "session_id", None))
    return TokenResponse(access_token=token)


@router.get("/auth/session", tags=["Auth"])
def get_session_status(request: Request,
                       user: User | None = Depends(get_optional_current_user),
                       svc: SocialService = Depends(get_social_service)):
    if user is None:
        return {"authenticated": False, "user": None}
    cache = _read_cache(request)
    key = ("auth_session", user.id)
    if cache is not None:
        hit, value = cache.get(key)
        if hit:
            return value
    prof = svc.social_repo.get_profile(user.id)
    data = {
        "authenticated": True,
        "user": {
            "id": user.id,
            "username": user.username,
            "email": user.email,
            "role": user.role,
            "is_active": user.is_active,
            "email_verified": bool(getattr(user, "email_verified", False)),
            "avatar_url": prof.avatar_url if prof is not None else None,
        },
    }
    if cache is not None:
        cache.set(key, data, 10.0)
    return data


@router.get("/auth/me", response_model=UserOut, tags=["Auth"])
def me(request: Request,
       user: User = Depends(get_current_user),
       svc: SocialService = Depends(get_social_service)):
    cache = _read_cache(request)
    key = ("auth_me", user.id)
    if cache is not None:
        hit, value = cache.get(key)
        if hit:
            return value
    prof = svc.social_repo.get_profile(user.id)
    data = {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "role": user.role,
        "is_active": user.is_active,
        "email_verified": bool(getattr(user, "email_verified", False)),
        "avatar_url": prof.avatar_url if prof is not None else None,
    }
    if cache is not None:
        cache.set(key, data, 10.0)
    return data


@router.post("/auth/email/request-verification", response_model=EmailVerificationRequestOut, tags=["Auth"])
def request_email_verification(
    user: User = Depends(get_current_user),
    auth: AuthService = Depends(get_auth_service),
    limiter: IRateLimiter = Depends(get_rate_limiter),
):
    limiter.check_and_record(f"email_verify_req:{user.id}", limit=3, window_seconds=600)
    return auth.request_email_verification(user.id)


@router.post("/auth/email/verify", response_model=MessageOut, tags=["Auth"])
def verify_email_code(
    body: EmailVerifyIn,
    request: Request,
    user: User = Depends(get_current_user),
    auth: AuthService = Depends(get_auth_service),
    limiter: IRateLimiter = Depends(get_rate_limiter),
):
    limiter.check_and_record(f"email_verify:{user.id}", limit=10, window_seconds=600)
    auth.verify_email(user.id, body.code)
    _label(request, f"VERIFY_EMAIL user={user.id}")
    return MessageOut(message="Email berhasil diverifikasi")


@router.post("/auth/change-password", response_model=MessageOut, tags=["Auth"])
def change_password(body: ChangePasswordRequest, request: Request,
                    user: User = Depends(get_current_user),
                    auth: AuthService = Depends(get_auth_service)):
    auth.change_password(
        user.id,
        body.current_password,
        body.new_password,
        current_session_id=getattr(request.state, "session_id", None),
    )
    _label(request, f"CHANGE_PASSWORD user={user.id}")
    return MessageOut(message="Password berhasil diperbarui")


@router.get("/admin/users", response_model=list[UserOut], tags=["Admin"])
def list_admin_users(
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _admin: User = Depends(require_roles("admin")),
    auth: AuthService = Depends(get_auth_service),
):
    return auth.list_users(q=q, limit=limit, offset=offset)


@router.patch("/admin/users/{user_id}/status", response_model=UserOut, tags=["Admin"])
def set_user_status(user_id: int, body: UserStatusUpdate, request: Request,
                    admin: User = Depends(require_roles("admin")),
                    auth: AuthService = Depends(get_auth_service)):
    target, old_active = auth.set_user_active(user_id, admin.id, body.is_active)
    _label(request, f"SET_USER_STATUS user={target.id} active={target.is_active}")
    _audit_details(
        request,
        {
            "old_value": {"is_active": old_active},
            "new_value": {"is_active": target.is_active},
            "admin_override": True,
        },
    )
    return target


# ================= GAMES =================
@router.get("/games", response_model=list[GameOut], tags=["Games"])
def list_games(
    request: Request,
    response: Response,
    svc: GameService = Depends(get_game_service),
):
    response.headers["Cache-Control"] = "public, max-age=300, stale-while-revalidate=600"
    cache = _read_cache(request)
    key = ("games",)
    if cache is not None:
        hit, value = cache.get(key)
        if hit:
            return value
    data = [GameOut.model_validate(g).model_dump() for g in svc.list_games()]
    if cache is not None:
        cache.set(key, data, 300.0)
    return data


@router.get("/games/{game_id}", response_model=GameOut, tags=["Games"])
def get_game(game_id: int, svc: GameService = Depends(get_game_service)):
    return svc.get_game(game_id)


@router.post("/games", response_model=GameOut, status_code=201, tags=["Games"])
def create_game(body: GameCreate, request: Request,
                user: User = Depends(get_current_user),
                svc: GameService = Depends(get_game_service),
                limiter: IRateLimiter = Depends(get_rate_limiter)):
    limiter.check_and_record(f"create_game:{user.id}", limit=10, window_seconds=3600)
    game = svc.create_game(**body.model_dump())
    _label(request, f"CREATE_GAME game={game.id}")
    return game


def _serialize_tournament_public(t) -> TournamentOut:
    data = TournamentOut.model_validate(t).model_dump()
    data["join_code"] = None
    return TournamentOut(**data)


# ================= TOURNAMENTS =================
@router.post("/tournaments/maintenance/auto-cancel", tags=["Tournaments"])
def trigger_auto_cancel_tournaments(
    request: Request,
    _admin: User = Depends(require_roles("admin")),
    svc: TournamentService = Depends(get_tournament_service),
):
    count = svc.auto_cancel_expired_empty_tournaments(force=True)
    _label(request, f"AUTO_CANCEL_TOURNAMENTS count={count}")
    return {"cancelled_count": count}


@router.post("/admin/maintenance/cleanup", tags=["Admin"])
def trigger_retention_cleanup(
    request: Request,
    session_retention_days: int = Query(default=30, ge=1, le=365),
    audit_retention_days: int = Query(default=90, ge=1, le=730),
    orphan_hours: int = Query(default=24, ge=1, le=720),
    _admin: User = Depends(require_roles("admin")),
    db=Depends(get_db),
):
    from business_logic.maintenance_service import run_retention_cleanup

    result = run_retention_cleanup(
        db,
        session_retention_days=session_retention_days,
        audit_retention_days=audit_retention_days,
        orphan_hours=orphan_hours,
        posts_upload_dir=_upload_subdir(request, "posts"),
    )
    _label(request, f"RETENTION_CLEANUP sessions={result['deleted_sessions']} audit={result['deleted_audit_logs']}")
    return result


@router.get("/tournaments", response_model=list[TournamentOut], tags=["Tournaments"])
def list_tournaments(
    request: Request,
    game_id: int | None = Query(default=None, gt=0),
    status: str | None = Query(default=None),
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    viewer: User | None = Depends(get_optional_current_user),
    svc: TournamentService = Depends(get_tournament_service),
):
    cache = _read_cache(request)
    key = (
        "tournaments",
        viewer.id if viewer else None,
        viewer.role if viewer else None,
        game_id,
        status,
        q,
        limit,
        offset,
    )
    if cache is not None:
        hit, value = cache.get(key)
        if hit:
            return value
    rows = svc.list_tournaments(game_id=game_id, status=status, q=q, limit=limit, offset=offset,
                                viewer=viewer)
    data = [_serialize_tournament_public(t).model_dump() for t in rows]
    if cache is not None:
        cache.set(key, data, 20.0)
    return data


@router.get("/tournaments/my-joined-ids", response_model=list[int], tags=["Tournaments"])
def get_my_joined_tournament_ids(
    request: Request,
    user: User = Depends(get_current_user),
    svc: TournamentService = Depends(get_tournament_service),
):
    cache = _read_cache(request)
    key = ("my_joined_ids", user.id)
    if cache is not None:
        hit, value = cache.get(key)
        if hit:
            return value
    data = svc.list_user_joined_tournament_ids(user.id)
    if cache is not None:
        cache.set(key, data, 30.0)
    return data


@router.post("/tournaments", response_model=TournamentOut, status_code=201, tags=["Tournaments"])
def create_tournament(body: TournamentCreate, request: Request,
                      user: User = Depends(get_current_user),
                      svc: TournamentService = Depends(get_tournament_service),
                      limiter: IRateLimiter = Depends(get_rate_limiter)):
    limiter.check_and_record(f"create_tournament:{user.id}", limit=10, window_seconds=3600)
    t = svc.create_tournament(
        user.id,
        body.game_id,
        body.name,
        body.format,
        body.max_participants,
        body.description,
        body.rules,
        start_at=body.start_at,
        registration_close_at=body.registration_close_at,
        total_rounds=body.total_rounds,
        has_third_place_match=body.has_third_place_match,
        is_private=body.is_private,
        join_code=body.join_code,
        require_approval=body.require_approval,
        allow_waitlist=body.allow_waitlist,
        registration_fields=body.registration_fields,
    )
    _label(request, f"CREATE_TOURNAMENT tournament={t.id}")
    return t


@router.get("/tournaments/{tournament_id}", response_model=TournamentDetailOut, tags=["Tournaments"])
def get_tournament(tournament_id: int,
                   request: Request,
                   viewer: User | None = Depends(get_optional_current_user),
                   svc: TournamentService = Depends(get_tournament_service)):
    cache = _read_cache(request)
    key = (
        "tournament_detail",
        tournament_id,
        viewer.id if viewer else None,
        viewer.role if viewer else None,
    )
    if cache is not None:
        hit, value = cache.get(key)
        if hit:
            return value
    t = svc.get_tournament(tournament_id)
    if t.status == "draft" and not svc.is_official(t, viewer):
        raise NotFoundError("Turnamen tidak ditemukan")
    if t.status == "cancelled" and (
        viewer is None or (viewer.role != "admin" and viewer.id != t.organizer_id)
    ):
        raise NotFoundError("Turnamen tidak ditemukan")
    staff_role = svc.get_staff_role(t.id, viewer.id if viewer else None)
    can_see_join_code = viewer is not None and (
        viewer.role == "admin"
        or viewer.id == t.organizer_id
        or staff_role == "co_organizer"
    )
    t_data = TournamentOut.model_validate(t).model_dump()
    if not can_see_join_code:
        t_data["join_code"] = None
    data = TournamentDetailOut(
        **t_data,
        game=GameOut.model_validate(t.game),
        participants=svc.count_participants(t.id),
        my_staff_role=staff_role,
    ).model_dump()
    if cache is not None:
        cache.set(key, data, 15.0)
    return data


@router.patch("/tournaments/{tournament_id}", response_model=TournamentOut, tags=["Tournaments"])
def update_tournament(tournament_id: int, body: TournamentUpdate, request: Request,
                      user: User = Depends(get_current_user),
                      svc: TournamentService = Depends(get_tournament_service),
                      publisher: IEventPublisher = Depends(get_publisher)):
    existing = svc.get_tournament(tournament_id)
    before = {
        "description": existing.description,
        "start_at": existing.start_at.isoformat() if existing.start_at else None,
        "registration_close_at": (
            existing.registration_close_at.isoformat() if existing.registration_close_at else None
        ),
    }
    t = svc.update_tournament(tournament_id, user.id, body.model_dump(exclude_unset=True))
    after = {
        "description": t.description,
        "start_at": t.start_at.isoformat() if t.start_at else None,
        "registration_close_at": (
            t.registration_close_at.isoformat() if t.registration_close_at else None
        ),
    }
    _label(request, f"UPDATE_TOURNAMENT tournament={t.id}")
    _audit_details(
        request,
        _with_admin_override({"old_value": before, "new_value": after}, user, t.organizer_id),
    )
    _emit(publisher, t.id, "tournament_updated")
    return t


@router.delete("/tournaments/{tournament_id}", status_code=204, tags=["Tournaments"])
def delete_tournament(tournament_id: int, request: Request,
                      user: User = Depends(get_current_user),
                      svc: TournamentService = Depends(get_tournament_service)):
    existing = svc.get_tournament(tournament_id)
    svc.delete_tournament(tournament_id, user.id)
    _label(request, f"DELETE_TOURNAMENT tournament={tournament_id}")
    _audit_details(request, _with_admin_override({}, user, existing.organizer_id))
    return Response(status_code=204)


@router.post("/tournaments/{tournament_id}/status", response_model=TournamentOut, tags=["Tournaments"])
def change_status(tournament_id: int, body: StatusChange, request: Request,
                  user: User = Depends(get_current_user),
                  svc: TournamentService = Depends(get_tournament_service),
                  publisher: IEventPublisher = Depends(get_publisher)):
    old_status = svc.get_tournament(tournament_id).status
    t = svc.change_status(tournament_id, user.id, body.status, reason=body.reason)
    _label(request, f"CHANGE_STATUS tournament={t.id} status={t.status}")
    details = {"old_value": {"status": old_status}, "new_value": {"status": t.status}}
    if body.reason:
        details["reason"] = body.reason.strip()
    _audit_details(request, _with_admin_override(details, user, t.organizer_id))
    _emit(publisher, t.id, "status_changed")
    return t


@router.post("/tournaments/{tournament_id}/register", response_model=RegistrationOut,
             status_code=201, tags=["Tournaments"])
def register_to_tournament(tournament_id: int, request: Request,
                           body: RegistrationCreate | None = None,
                           user: User = Depends(get_current_user),
                           svc: TournamentService = Depends(get_tournament_service)):
    reg = svc.register(
        tournament_id,
        user.id,
        body.in_game_id if body else None,
        team_id=body.team_id if body else None,
        join_code=body.join_code if body else None,
        custom_answers=body.custom_answers if body else None,
        starter_user_ids=body.starter_user_ids if body else None,
        substitute_user_ids=body.substitute_user_ids if body else None,
        starter_guest_ids=body.starter_guest_ids if body else None,
        substitute_guest_ids=body.substitute_guest_ids if body else None,
    )
    _label(request, f"REGISTER_TOURNAMENT tournament={tournament_id}")
    return reg


@router.delete("/tournaments/{tournament_id}/register", status_code=204, tags=["Tournaments"])
def cancel_registration(tournament_id: int, request: Request,
                        team_id: int | None = Query(default=None, gt=0),
                        user: User = Depends(get_current_user),
                        svc: TournamentService = Depends(get_tournament_service),
                        publisher: IEventPublisher = Depends(get_publisher)):
    svc.cancel_registration(tournament_id, user.id, team_id=team_id)
    _label(request, f"CANCEL_REGISTRATION tournament={tournament_id}")
    _emit(publisher, tournament_id, "registration_cancelled")
    return Response(status_code=204)


@router.post("/registrations/{registration_id}/approve", response_model=RegistrationOut,
             tags=["Tournaments"])
def approve_registration(registration_id: int, request: Request,
                         user: User = Depends(get_current_user),
                         svc: TournamentService = Depends(get_tournament_service),
                         publisher: IEventPublisher = Depends(get_publisher)):
    reg, details = svc.approve_registration(registration_id, user.id)
    t = svc.get_tournament(reg.tournament_id)
    _label(request, f"APPROVE_REGISTRATION registration={registration_id}")
    _audit_details(request, _with_admin_override(details, user, t.organizer_id))
    _emit(publisher, t.id, "registration_approved")
    return reg


@router.post("/registrations/{registration_id}/reject", response_model=RegistrationOut,
             tags=["Tournaments"])
def reject_registration(registration_id: int, body: RegistrationRejectRequest, request: Request,
                        user: User = Depends(get_current_user),
                        svc: TournamentService = Depends(get_tournament_service),
                        publisher: IEventPublisher = Depends(get_publisher)):
    reg, details = svc.reject_registration(registration_id, user.id, body.reason)
    t = svc.get_tournament(reg.tournament_id)
    _label(request, f"REJECT_REGISTRATION registration={registration_id}")
    _audit_details(request, _with_admin_override(details, user, t.organizer_id))
    _emit(publisher, t.id, "registration_rejected")
    return reg


# ================= STAFF & ANNOUNCEMENTS (E2, E3) =================
@router.get("/tournaments/{tournament_id}/staff", response_model=list[TournamentStaffOut],
            tags=["Tournaments"])
def list_tournament_staff(tournament_id: int,
                          request: Request,
                          svc: TournamentService = Depends(get_tournament_service)):
    cache = _read_cache(request)
    key = ("tournament_staff", tournament_id)
    if cache is not None:
        hit, value = cache.get(key)
        if hit:
            return value
    data = svc.list_staff(tournament_id)
    if cache is not None:
        cache.set(key, data, 30.0)
    return data


@router.post("/tournaments/{tournament_id}/staff", response_model=TournamentStaffOut,
             status_code=201, tags=["Tournaments"])
def add_tournament_staff(tournament_id: int, body: TournamentStaffAdd, request: Request,
                         user: User = Depends(get_current_user),
                         svc: TournamentService = Depends(get_tournament_service)):
    staff = svc.add_staff(tournament_id, user.id, body.username, body.staff_role)
    _label(request, f"ADD_STAFF tournament={tournament_id} user={staff['user_id']} role={staff['staff_role']}")
    return staff


@router.delete("/tournaments/{tournament_id}/staff/{target_user_id}", status_code=204,
               tags=["Tournaments"])
def remove_tournament_staff(tournament_id: int, target_user_id: int, request: Request,
                            user: User = Depends(get_current_user),
                            svc: TournamentService = Depends(get_tournament_service)):
    svc.remove_staff(tournament_id, user.id, target_user_id)
    _label(request, f"REMOVE_STAFF tournament={tournament_id} user={target_user_id}")
    return Response(status_code=204)


@router.get("/tournaments/{tournament_id}/announcements",
            response_model=list[TournamentAnnouncementOut], tags=["Tournaments"])
def list_tournament_announcements(tournament_id: int,
                                  request: Request,
                                  svc: TournamentService = Depends(get_tournament_service)):
    cache = _read_cache(request)
    key = ("tournament_announcements", tournament_id)
    if cache is not None:
        hit, value = cache.get(key)
        if hit:
            return value
    data = svc.list_announcements(tournament_id)
    if cache is not None:
        cache.set(key, data, 20.0)
    return data


@router.post("/tournaments/{tournament_id}/announcements",
             response_model=TournamentAnnouncementOut, status_code=201, tags=["Tournaments"])
def create_tournament_announcement(tournament_id: int, body: TournamentAnnouncementCreate,
                                   request: Request,
                                   user: User = Depends(get_current_user),
                                   svc: TournamentService = Depends(get_tournament_service),
                                   publisher: IEventPublisher = Depends(get_publisher)):
    ann = svc.create_announcement(
        tournament_id, user.id, body.title, body.content, is_pinned=body.is_pinned
    )
    _label(request, f"CREATE_ANNOUNCEMENT tournament={tournament_id} ann={ann['id']}")
    _emit(publisher, tournament_id, "announcement_created")
    return ann


@router.delete("/tournaments/{tournament_id}/announcements/{announcement_id}", status_code=204,
               tags=["Tournaments"])
def delete_tournament_announcement(tournament_id: int, announcement_id: int, request: Request,
                                   user: User = Depends(get_current_user),
                                   svc: TournamentService = Depends(get_tournament_service),
                                   publisher: IEventPublisher = Depends(get_publisher)):
    svc.delete_announcement(tournament_id, announcement_id, user.id)
    _label(request, f"DELETE_ANNOUNCEMENT tournament={tournament_id} ann={announcement_id}")
    _emit(publisher, tournament_id, "announcement_deleted")
    return Response(status_code=204)


@router.get("/tournaments/{tournament_id}/registrations", response_model=list[RegistrationOut],
            tags=["Tournaments"])
def list_registrations(tournament_id: int,
                       request: Request,
                       viewer: User | None = Depends(get_optional_current_user),
                       svc: TournamentService = Depends(get_tournament_service)):
    cache = _read_cache(request)
    key = (
        "tournament_registrations",
        tournament_id,
        viewer.id if viewer else None,
        viewer.role if viewer else None,
    )
    if cache is not None:
        hit, value = cache.get(key)
        if hit:
            return value
    rows = svc.list_registrations_for_viewer(tournament_id, viewer)
    data = [RegistrationOut.model_validate(r).model_dump() for r in rows]
    if cache is not None:
        cache.set(key, data, 15.0)
    return data


@router.post("/tournaments/{tournament_id}/start", response_model=TournamentOut, tags=["Tournaments"])
def start_tournament(tournament_id: int, request: Request,
                     user: User = Depends(get_current_user),
                     svc: TournamentService = Depends(get_tournament_service),
                     publisher: IEventPublisher = Depends(get_publisher)):
    t = svc.start_tournament(tournament_id, user.id)
    _label(request, f"START_TOURNAMENT tournament={t.id}")
    _audit_details(request, _with_admin_override({"new_value": {"status": t.status}}, user, t.organizer_id))
    _emit(publisher, t.id, "started")
    return t

@router.get("/tournaments/{tournament_id}/matches", response_model=list[MatchOut], tags=["Tournaments"])
def list_matches(tournament_id: int,
                 request: Request,
                 viewer: User | None = Depends(get_optional_current_user),
                 svc: TournamentService = Depends(get_tournament_service)):
    cache = _read_cache(request)
    key = (
        "tournament_matches",
        tournament_id,
        viewer.id if viewer else None,
        viewer.role if viewer else None,
    )
    if cache is not None:
        hit, value = cache.get(key)
        if hit:
            return value
    rows = svc.list_matches_enriched(tournament_id, viewer)
    data = [MatchOut.model_validate(m).model_dump() for m in rows]
    if cache is not None:
        cache.set(key, data, 15.0)
    return data


@router.get("/tournaments/{tournament_id}/leaderboard", response_model=list[LeaderboardRow],
            tags=["Tournaments"])
def leaderboard(tournament_id: int,
                request: Request,
                svc: TournamentService = Depends(get_tournament_service)):
    cache = _read_cache(request)
    key = ("tournament_leaderboard", tournament_id)
    if cache is not None:
        hit, value = cache.get(key)
        if hit:
            return value
    data = svc.leaderboard(tournament_id)
    if cache is not None:
        cache.set(key, data, 15.0)
    return data


@router.get("/tournaments/{tournament_id}/leaderboard/export", tags=["Reports"])
def export_leaderboard(tournament_id: int,
                       format: Literal["csv", "json"] = Query(default="json"),
                       svc: TournamentService = Depends(get_tournament_service),
                       exporters: dict[str, IDataExporter] = Depends(get_exporters)):
    rows = svc.leaderboard(tournament_id)
    content = exporters[format].export(rows)
    media_type = "text/csv; charset=utf-8" if format == "csv" else "application/json"
    filename = f"leaderboard_tournament_{tournament_id}.{format}"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/tournaments/{tournament_id}/report", response_model=ReportOut, tags=["Reports"])
def tournament_report(tournament_id: int,
                      svc: TournamentService = Depends(get_tournament_service),
                      generator: IReportGenerator = Depends(get_report_generator)):
    return ReportOut(report=generator.generate(svc.report_data(tournament_id)))


# ================= MATCHES =================
_ALLOWED_IMAGE_EXT = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}
_MAX_EVIDENCE_BYTES = 5 * 1024 * 1024
_DEFAULT_UPLOADS_DIR = Path(__file__).resolve().parent.parent / "uploads"


def _upload_subdir(request: Request, subdir: str) -> Path:
    base = Path(getattr(request.app.state, "uploads_dir", _DEFAULT_UPLOADS_DIR))
    return base / subdir


def _save_upload(
    request: Request,
    subdir: str,
    filename: str,
    content: bytes,
    content_type: str,
) -> str:
    base = Path(getattr(request.app.state, "uploads_dir", _DEFAULT_UPLOADS_DIR))
    force_local = bool(getattr(request.app.state, "custom_uploads_dir", False))
    return save_media_file(subdir, filename, content, content_type, base, force_local=force_local)


def _has_valid_magic_bytes(content: bytes, content_type: str) -> bool:
    if content_type == "image/png":
        return content.startswith(b"\x89PNG\r\n\x1a\n")
    if content_type in ("image/jpeg", "image/jpg"):
        return content.startswith(b"\xff\xd8\xff")
    if content_type == "image/gif":
        return content.startswith((b"GIF87a", b"GIF89a"))
    if content_type == "image/webp":
        return len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP"
    if content_type == "video/webm":
        return content.startswith(b"\x1a\x45\xdf\xa3")
    if content_type in ("video/mp4", "video/quicktime"):
        return len(content) >= 12 and content[4:8] == b"ftyp"
    return False


@router.post("/matches/{match_id}/evidence", response_model=MatchEvidenceUploadOut, status_code=201, tags=["Matches"])
def upload_match_evidence(
    match_id: int,
    body: MatchEvidenceUploadRequest,
    request: Request,
    user: User = Depends(get_current_user),
    svc: TournamentService = Depends(get_tournament_service),
    limiter: IRateLimiter = Depends(get_rate_limiter),
):
    limiter.check_and_record(f"upload_evidence:{user.id}", limit=20, window_seconds=600)
    svc.require_match_evidence_uploader(match_id, user.id)
    saved_urls: list[str] = []
    for img in body.images:
        content_type = img.content_type.strip().lower()
        ext = _ALLOWED_IMAGE_EXT.get(content_type)
        if not ext:
            raise InvalidInputError("Format file bukti harus berupa gambar (PNG, JPG, WEBP, atau GIF)")
        raw_b64 = img.data_base64.strip()
        if "," in raw_b64 and raw_b64.startswith("data:"):
            raw_b64 = raw_b64.split(",", 1)[1]
        try:
            content = base64.b64decode(raw_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise InvalidInputError("Data gambar bukti tidak valid") from exc
        if not content:
            raise InvalidInputError("File gambar bukti kosong")
        if len(content) > _MAX_EVIDENCE_BYTES:
            raise InvalidInputError("Ukuran setiap gambar bukti maksimal 5 MB")
        if not _has_valid_magic_bytes(content, content_type):
            raise InvalidInputError("Isi file gambar bukti tidak valid")
        filename = f"m{match_id}_{uuid.uuid4().hex}{ext}"
        saved_urls.append(_save_upload(request, "evidence", filename, content, content_type))
    _label(request, f"UPLOAD_EVIDENCE match={match_id} count={len(saved_urls)}")
    return MatchEvidenceUploadOut(evidence_urls=saved_urls)


@router.post("/matches/{match_id}/result", response_model=ResultOut, status_code=201, tags=["Matches"])
def report_result(match_id: int, body: ResultCreate, request: Request,
                  user: User = Depends(get_current_user),
                  svc: TournamentService = Depends(get_tournament_service),
                  publisher: IEventPublisher = Depends(get_publisher)):
    result = svc.report_result(
        match_id, user.id, body.score_p1, body.score_p2, body.evidence_url, body.evidence_urls
    )
    _label(request, f"REPORT_RESULT match={match_id}")
    _emit(publisher, result.match.tournament_id, "result_reported", match_id)
    return result


@router.post("/matches/{match_id}/confirm", response_model=ResultOut, tags=["Matches"])
def confirm_result(match_id: int, request: Request,
                   user: User = Depends(get_current_user),
                   svc: TournamentService = Depends(get_tournament_service),
                   publisher: IEventPublisher = Depends(get_publisher)):
    result = svc.confirm_result(match_id, user.id)
    _label(request, f"CONFIRM_RESULT match={match_id}")
    _emit(publisher, result.match.tournament_id, "result_confirmed", match_id)
    return result


@router.post("/matches/{match_id}/verify", response_model=MatchOut, tags=["Matches"])
def verify_result(match_id: int, request: Request,
                  user: User = Depends(get_current_user),
                  svc: TournamentService = Depends(get_tournament_service),
                  publisher: IEventPublisher = Depends(get_publisher)):
    match = svc.verify_result(match_id, user.id)
    t = svc.get_tournament(match.tournament_id)
    _label(request, f"VERIFY_RESULT match={match_id}")
    details = {
        "old_value": {"status": "reported"},
        "new_value": {
            "status": match.status,
            "winner_id": match.winner_id,
            "winner_team_id": match.winner_team_id,
        },
    }
    _audit_details(request, _with_admin_override(details, user, t.organizer_id))
    _emit(publisher, match.tournament_id, "result_verified", match_id)
    return svc.enrich_matches([match], t)[0]


@router.post("/matches/{match_id}/reject", response_model=MatchOut, tags=["Matches"])
def reject_result(match_id: int, body: MatchRejectRequest, request: Request,
                  user: User = Depends(get_current_user),
                  svc: TournamentService = Depends(get_tournament_service),
                  publisher: IEventPublisher = Depends(get_publisher)):
    match, details = svc.reject_result(match_id, user.id, body.reason)
    t = svc.get_tournament(match.tournament_id)
    _label(request, f"REJECT_RESULT match={match_id}")
    _audit_details(request, _with_admin_override(details, user, t.organizer_id))
    _emit(publisher, match.tournament_id, "result_rejected", match_id)
    return svc.enrich_matches([match], t)[0]


@router.post("/matches/{match_id}/walkover", response_model=MatchOut, tags=["Matches"])
def walkover_match(match_id: int, body: MatchWalkoverRequest, request: Request,
                   user: User = Depends(get_current_user),
                   svc: TournamentService = Depends(get_tournament_service),
                   publisher: IEventPublisher = Depends(get_publisher)):
    match, details = svc.walkover_match(
        match_id, user.id, body.winner_id, body.winner_team_id, body.reason
    )
    t = svc.get_tournament(match.tournament_id)
    _label(request, f"WALKOVER_MATCH match={match_id}")
    _audit_details(request, _with_admin_override(details, user, t.organizer_id))
    _emit(publisher, match.tournament_id, "match_walkover", match_id)
    return svc.enrich_matches([match], t)[0]


@router.patch("/matches/{match_id}/score", response_model=MatchOut, tags=["Matches"])
def correct_match_score(match_id: int, body: ScoreCorrectionRequest, request: Request,
                        user: User = Depends(get_current_user),
                        svc: TournamentService = Depends(get_tournament_service),
                        publisher: IEventPublisher = Depends(get_publisher)):
    match, details = svc.correct_match_score(
        match_id,
        user.id,
        body.score_p1,
        body.score_p2,
        body.reason,
        body.evidence_url,
        body.evidence_urls,
    )
    t = svc.get_tournament(match.tournament_id)
    _label(request, f"CORRECT_SCORE match={match_id}")
    _audit_details(request, _with_admin_override(details, user, t.organizer_id))
    extra = None
    if details.get("winner_changed"):
        extra = {
            "winner_changed": True,
            "next_match_id": details.get("next_match_id"),
            "evicted_participant_id": details.get("evicted_participant_id"),
        }
    _emit(publisher, match.tournament_id, "score_corrected", match_id, extra=extra)
    return svc.enrich_matches([match], t)[0]


@router.post("/matches/{match_id}/placements", response_model=BattleRoyaleRoundOut, tags=["Matches"])
def record_battle_royale_round(match_id: int, body: BattleRoyaleRoundRequest, request: Request,
                               user: User = Depends(get_current_user),
                               svc: TournamentService = Depends(get_tournament_service),
                               publisher: IEventPublisher = Depends(get_publisher)):
    standings = svc.record_battle_royale_round(
        match_id, user.id, [e.model_dump() for e in body.entries])
    t = svc.get_tournament(svc.get_match(match_id).tournament_id)
    _label(request, f"RECORD_BR_ROUND match={match_id}")
    _audit_details(request, _with_admin_override({"new_value": {"entries": standings}}, user, t.organizer_id))
    _emit(publisher, t.id, "round_recorded", match_id)
    return BattleRoyaleRoundOut(match_id=match_id, standings=standings)


@router.patch("/matches/{match_id}/placements", response_model=BattleRoyaleRoundOut, tags=["Matches"])
def correct_battle_royale_placements(match_id: int, body: BattleRoyaleCorrectionRequest,
                                     request: Request,
                                     user: User = Depends(get_current_user),
                                     svc: TournamentService = Depends(get_tournament_service),
                                     publisher: IEventPublisher = Depends(get_publisher)):
    standings, details = svc.correct_battle_royale_round(
        match_id, user.id, [e.model_dump() for e in body.entries], body.reason
    )
    t = svc.get_tournament(svc.get_match(match_id).tournament_id)
    _label(request, f"CORRECT_BR_ROUND match={match_id}")
    _audit_details(request, _with_admin_override(details, user, t.organizer_id))
    _emit(publisher, t.id, "round_corrected", match_id)
    return BattleRoyaleRoundOut(match_id=match_id, standings=standings)


@router.patch("/matches/{match_id}/meta", response_model=MatchOut, tags=["Matches"])
def update_match_meta(match_id: int, body: MatchMetaUpdate, request: Request,
                      user: User = Depends(get_current_user),
                      svc: TournamentService = Depends(get_tournament_service),
                      publisher: IEventPublisher = Depends(get_publisher)):
    match = svc.update_match_meta(match_id, user.id, body.model_dump(exclude_unset=True))
    t = svc.get_tournament(match.tournament_id)
    _label(request, f"UPDATE_MATCH_META match={match_id}")
    _emit(publisher, match.tournament_id, "match_meta_updated", match_id)
    return svc.enrich_matches([match], t)[0]


@router.post("/matches/{match_id}/ready", response_model=MatchOut, tags=["Matches"])
def ready_up_match(match_id: int, request: Request,
                   user: User = Depends(get_current_user),
                   svc: TournamentService = Depends(get_tournament_service),
                   publisher: IEventPublisher = Depends(get_publisher)):
    match = svc.ready_up_match(match_id, user.id)
    t = svc.get_tournament(match.tournament_id)
    _label(request, f"MATCH_READY match={match_id}")
    _emit(publisher, match.tournament_id, "match_ready", match_id)
    return svc.enrich_matches([match], t)[0]

# ================= DASHBOARD & AUDIT =================
@router.get("/dashboard", response_model=DashboardOut, tags=["Dashboard"])
def dashboard(user: User = Depends(get_current_user),
              svc: DashboardService = Depends(get_dashboard_service)):
    # Admin melihat seluruh platform; user hanya turnamen buatannya sendiri.
    return svc.summary(organizer_id=None if user.role == "admin" else user.id)


@router.get("/audit/summary", response_model=AuditSummaryOut, tags=["Audit"])
def audit_summary(user: User = Depends(require_roles("admin")),
                  audit: AuditService = Depends(get_audit_service)):
    return audit.summary()


@router.get("/audit/history", response_model=list[AuditLogOut], tags=["Audit"])
def audit_history(limit: int = Query(50, ge=1, le=200),
                  user: User = Depends(get_current_user),
                  audit: AuditService = Depends(get_audit_service)):
    return audit.history(limit, user_id=None if user.role == "admin" else user.id)


# ================= AI EVALUATOR =================
@router.post("/registrations/{registration_id}/evaluate", response_model=EvaluationResult,
             tags=["AI Evaluator"])
def evaluate_registration(registration_id: int, request: Request,
                          user: User = Depends(get_current_user),
                          svc: EvaluationService = Depends(get_evaluation_service)):
    result = svc.evaluate_registration(registration_id, user.id)
    _label(request, f"AI_EVALUATE_REGISTRATION registration={registration_id}")
    return result


@router.post("/matches/{match_id}/evaluate", response_model=EvaluationResult,
             tags=["AI Evaluator"])
def evaluate_match_report(match_id: int, request: Request,
                          user: User = Depends(get_current_user),
                          svc: EvaluationService = Depends(get_evaluation_service)):
    result = svc.evaluate_match_report(match_id, user.id)
    _label(request, f"AI_EVALUATE_MATCH match={match_id}")
    return result


# ================= CHAT =================
@router.get("/matches/{match_id}/chat", response_model=list[ChatMessageOut], tags=["Chat"])
def get_chat(match_id: int, limit: int = Query(50, ge=1, le=200),
             user: User = Depends(get_current_user),
             svc: ChatService = Depends(get_chat_service)):
    return svc.list_messages(match_id, user.id, limit)


@router.post("/matches/{match_id}/chat", response_model=ChatMessageOut, status_code=201, tags=["Chat"])
def send_chat(match_id: int, body: ChatCreate, request: Request, response: Response,
              user: User = Depends(get_current_user),
              svc: ChatService = Depends(get_chat_service),
              publisher: IEventPublisher = Depends(get_publisher)):
    message = svc.send_message(match_id, user.id, body.content)
    if not isinstance(publisher, NullPublisher):
        response.headers["X-Realtime-Published"] = "1"
    _label(request, f"SEND_CHAT match={match_id}")
    return message


@router.get("/chat/rooms", response_model=list[ChatRoomOut], tags=["Chat"])
def list_chat_rooms(request: Request,
                    room_type: Literal["match", "tournament", "team"] | None = Query(default=None),
                    user: User = Depends(get_current_user),
                    svc: ChatService = Depends(get_chat_service)):
    cache = _read_cache(request)
    key = ("chat_rooms", user.id, room_type)
    if cache is not None:
        hit, value = cache.get(key)
        if hit:
            return value
    data = svc.list_rooms(user.id, room_type=room_type)
    if cache is not None:
        cache.set(key, data, 15.0)
    return data


@router.post("/chat/rooms", response_model=ChatRoomOut, tags=["Chat"])
def get_or_create_chat_room(body: ChatRoomCreate,
                            user: User = Depends(get_current_user),
                            svc: ChatService = Depends(get_chat_service)):
    return svc.get_or_create_room(
        user.id,
        body.room_type,
        match_id=body.match_id,
        tournament_id=body.tournament_id,
        team_id=body.team_id,
    )


@router.post("/chat/image", status_code=201, tags=["Chat"])
def upload_chat_image(
    body: PostImageUploadRequest,
    request: Request,
    user: User = Depends(get_current_user),
    limiter: IRateLimiter = Depends(get_rate_limiter),
):
    limiter.check_and_record(f"upload_chat_image:{user.id}", limit=20, window_seconds=600)
    content_type = body.content_type.strip().lower()
    raw_b64 = body.data_base64.strip()
    ext = _ALLOWED_IMAGE_EXT.get(content_type)
    if not ext:
        raise InvalidInputError("Format file harus berupa gambar (PNG, JPG, WEBP, atau GIF)")
    if "," in raw_b64 and raw_b64.startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[1]
    try:
        content = base64.b64decode(raw_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise InvalidInputError("Data gambar tidak valid") from exc
    if not content:
        raise InvalidInputError("File gambar kosong")
    if len(content) > _MAX_EVIDENCE_BYTES:
        raise InvalidInputError("Ukuran gambar maksimal 5 MB")
    if not _has_valid_magic_bytes(content, content_type):
        raise InvalidInputError("Isi file gambar tidak valid")
    filename = f"c{user.id}_{uuid.uuid4().hex}{ext}"
    image_url = _save_upload(request, "chat", filename, content, content_type)
    _label(request, f"UPLOAD_CHAT_IMAGE user={user.id}")
    return {"image_url": image_url}


@router.get("/chat/search", tags=["Chat"])
def search_chat_messages(q: str = Query("", max_length=100),
                         limit: int = Query(20, ge=1, le=50),
                         user: User = Depends(get_current_user),
                         svc: ChatService = Depends(get_chat_service)):
    return svc.search_messages(user.id, q, limit)


@router.get("/chat/rooms/{room_id}/members", tags=["Chat"])
def get_room_members(room_id: int,
                     request: Request,
                     user: User = Depends(get_current_user),
                     svc: ChatService = Depends(get_chat_service)):
    cache = _read_cache(request)
    key = ("chat_room_members", room_id, user.id)
    if cache is not None:
        hit, value = cache.get(key)
        if hit:
            return value
    data = svc.list_room_members(room_id, user.id)
    if cache is not None:
        cache.set(key, data, 30.0)
    return data


@router.get("/chat/rooms/{room_id}/messages", response_model=list[ChatMessageOut], tags=["Chat"])
def get_room_messages(room_id: int,
                      limit: int = Query(50, ge=1, le=200),
                      offset: int = Query(0, ge=0),
                      user: User = Depends(get_current_user),
                      svc: ChatService = Depends(get_chat_service)):
    return svc.list_room_messages(room_id, user.id, limit, offset)


@router.post("/chat/rooms/{room_id}/messages", response_model=ChatMessageOut, status_code=201, tags=["Chat"])
def send_room_message(room_id: int, body: ChatCreate, request: Request, response: Response,
                      user: User = Depends(get_current_user),
                      svc: ChatService = Depends(get_chat_service),
                      publisher: IEventPublisher = Depends(get_publisher)):
    message = svc.send_room_message(room_id, user.id, body.content)
    if not isinstance(publisher, NullPublisher):
        response.headers["X-Realtime-Published"] = "1"
    _label(request, f"SEND_CHAT room={room_id}")
    return message


@router.delete("/chat/rooms/{room_id}/messages/{message_id}", status_code=204, tags=["Chat"])
def delete_room_message(
    room_id: int,
    message_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    svc: ChatService = Depends(get_chat_service),
):
    svc.delete_room_message(room_id, message_id, user.id)
    _label(request, f"DELETE_CHAT_MESSAGE room={room_id} msg={message_id}")


@router.get("/chat/rooms/{room_id}/mutes", response_model=list[ChatMuteOut], tags=["Chat"])
def list_room_mutes(
    room_id: int,
    user: User = Depends(get_current_user),
    svc: ChatService = Depends(get_chat_service),
):
    return svc.list_active_mutes(room_id, user.id)


@router.post("/chat/rooms/{room_id}/mutes", response_model=ChatMuteOut, status_code=201, tags=["Chat"])
def mute_room_user(
    room_id: int,
    body: ChatMuteCreate,
    request: Request,
    user: User = Depends(get_current_user),
    svc: ChatService = Depends(get_chat_service),
):
    res = svc.mute_user(
        room_id, body.user_id, user.id, duration_minutes=body.duration_minutes, reason=body.reason
    )
    _label(request, f"MUTE_CHAT_USER room={room_id} target={body.user_id} mins={body.duration_minutes}")
    return res


@router.delete("/chat/rooms/{room_id}/mutes/{target_user_id}", status_code=204, tags=["Chat"])
def unmute_room_user(
    room_id: int,
    target_user_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    svc: ChatService = Depends(get_chat_service),
):
    svc.unmute_user(room_id, target_user_id, user.id)
    _label(request, f"UNMUTE_CHAT_USER room={room_id} target={target_user_id}")


# ================= NOTIFICATIONS =================
@router.get("/notifications", response_model=list[NotificationOut], tags=["Notifications"])
def list_notifications(request: Request,
                       unread_only: bool = Query(default=False),
                       limit: int = Query(50, ge=1, le=200),
                       user: User = Depends(get_current_user),
                       svc: NotificationService = Depends(get_notification_service)):
    cache = _read_cache(request)
    key = ("notifications", user.id, unread_only, limit)
    if cache is not None:
        hit, value = cache.get(key)
        if hit:
            return value
    rows = svc.list_notifications(user.id, unread_only=unread_only, limit=limit)
    data = [NotificationOut.model_validate(n).model_dump() for n in rows]
    if cache is not None:
        cache.set(key, data, 10.0)
    return data


@router.patch("/notifications/read-all", response_model=NotificationReadAllOut, tags=["Notifications"])
def mark_all_notifications_read(user: User = Depends(get_current_user),
                                svc: NotificationService = Depends(get_notification_service)):
    return NotificationReadAllOut(updated=svc.mark_all_read(user.id))


@router.patch("/notifications/{notification_id}/read", response_model=NotificationOut, tags=["Notifications"])
def mark_notification_read(notification_id: int,
                           user: User = Depends(get_current_user),
                           svc: NotificationService = Depends(get_notification_service)):
    return svc.mark_read(notification_id, user.id)


# ================= TEAMS =================
@router.post("/teams", response_model=TeamDetailOut, status_code=201, tags=["Teams"])
def create_team(body: TeamCreate, request: Request,
                user: User = Depends(get_current_user),
                svc: TeamService = Depends(get_team_service),
                limiter: IRateLimiter = Depends(get_rate_limiter)):
    limiter.check_and_record(f"create_team:{user.id}", limit=3, window_seconds=86400)
    team = svc.create_team(user.id, body.name, body.tag, body.game_id, body.description)
    _label(request, f"CREATE_TEAM team={team['id']}")
    return team


@router.get("/teams", response_model=list[TeamOut], tags=["Teams"])
def list_teams(
    request: Request,
    game_id: int | None = Query(default=None, gt=0),
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    mine: bool | None = Query(default=None),
    viewer: User | None = Depends(get_optional_current_user),
    svc: TeamService = Depends(get_team_service),
):
    cache = _read_cache(request)
    key = (
        "teams",
        viewer.id if viewer else None,
        viewer.role if viewer else None,
        game_id,
        q,
        mine,
        limit,
        offset,
    )
    if cache is not None:
        hit, value = cache.get(key)
        if hit:
            return value
    data = svc.list_teams(
        game_id=game_id,
        q=q,
        limit=limit,
        offset=offset,
        viewer_id=viewer.id if viewer else None,
        viewer_role=viewer.role if viewer else None,
        mine=mine,
    )
    if cache is not None:
        cache.set(key, data, 20.0)
    return data


@router.post("/teams/join", response_model=TeamDetailOut, status_code=201, tags=["Teams"])
def join_team_by_code(body: TeamJoinByCodeRequest, request: Request,
                      user: User = Depends(get_current_user),
                      svc: TeamService = Depends(get_team_service)):
    team = svc.join_by_invite_code(user.id, body.invite_code)
    _label(request, f"JOIN_TEAM_INVITE team={team['id']}")
    return team


@router.get("/teams/invitations/mine", response_model=list[TeamOut], tags=["Teams"])
def my_team_invitations(request: Request,
                        user: User = Depends(get_current_user),
                        svc: TeamService = Depends(get_team_service)):
    cache = _read_cache(request)
    key = ("team_invitations_mine", user.id)
    if cache is not None:
        hit, value = cache.get(key)
        if hit:
            return value
    rows = svc.my_invitations(user.id)
    data = [TeamOut.model_validate(t).model_dump() for t in rows]
    if cache is not None:
        cache.set(key, data, 15.0)
    return data


@router.get("/teams/{team_id}", response_model=TeamDetailOut, tags=["Teams"])
def get_team(
    team_id: int,
    viewer: User | None = Depends(get_optional_current_user),
    svc: TeamService = Depends(get_team_service),
):
    return svc.get_team_detail(
        team_id,
        viewer_id=viewer.id if viewer else None,
        viewer_role=viewer.role if viewer else None,
    )


@router.delete("/teams/{team_id}", status_code=204, tags=["Teams"])
def delete_team(team_id: int, request: Request,
                user: User = Depends(get_current_user),
                svc: TeamService = Depends(get_team_service)):
    is_override = svc.delete_team(team_id, user.id)
    _label(request, f"DELETE_TEAM team={team_id}")
    if is_override:
        _audit_details(request, {"admin_override": True})
    return Response(status_code=204)


@router.post("/teams/{team_id}/transfer-leader", response_model=TeamDetailOut, tags=["Teams"])
def transfer_team_leader(team_id: int, body: TeamTransferLeaderRequest, request: Request,
                         user: User = Depends(get_current_user),
                         svc: TeamService = Depends(get_team_service)):
    team = svc.transfer_leader(team_id, user.id, body.new_leader_id)
    _label(request, f"TRANSFER_TEAM_LEADER team={team_id} new_leader={body.new_leader_id}")
    return team


@router.post("/teams/{team_id}/invitations", response_model=TeamJoinRequestOut, status_code=201, tags=["Teams"])
def invite_team_member(team_id: int, body: TeamMemberAdd, request: Request,
                       user: User = Depends(get_current_user),
                       svc: TeamService = Depends(get_team_service)):
    invited = svc.invite_member(team_id, user.id, body.username)
    _label(request, f"INVITE_TEAM_MEMBER team={team_id} user={invited['user_id']}")
    return invited


@router.post("/teams/{team_id}/invitation/accept", response_model=TeamDetailOut, tags=["Teams"])
def accept_team_invitation(team_id: int, request: Request,
                           user: User = Depends(get_current_user),
                           svc: TeamService = Depends(get_team_service)):
    team = svc.accept_invitation(team_id, user.id)
    _label(request, f"ACCEPT_TEAM_INVITE team={team_id}")
    return team


@router.delete("/teams/{team_id}/invitation", status_code=204, tags=["Teams"])
def decline_team_invitation(team_id: int, request: Request,
                            user: User = Depends(get_current_user),
                            svc: TeamService = Depends(get_team_service)):
    svc.decline_invitation(team_id, user.id)
    _label(request, f"DECLINE_TEAM_INVITE team={team_id}")
    return Response(status_code=204)


@router.delete("/teams/{team_id}/invitations/{target_user_id}", status_code=204, tags=["Teams"])
def cancel_team_invitation(team_id: int, target_user_id: int, request: Request,
                           user: User = Depends(get_current_user),
                           svc: TeamService = Depends(get_team_service)):
    svc.cancel_invitation(team_id, user.id, target_user_id)
    _label(request, f"CANCEL_TEAM_INVITE team={team_id} user={target_user_id}")
    return Response(status_code=204)


@router.get("/teams/{team_id}/user-suggestions", response_model=list[TeamJoinRequestOut], tags=["Teams"])
def suggest_team_users(team_id: int, q: str = Query(max_length=50),
                       user: User = Depends(get_current_user),
                       svc: TeamService = Depends(get_team_service)):
    return svc.suggest_users(team_id, user.id, q)


@router.delete("/teams/{team_id}/join-requests", status_code=204, tags=["Teams"])
def cancel_join_request(team_id: int, request: Request,
                        user: User = Depends(get_current_user),
                        svc: TeamService = Depends(get_team_service)):
    svc.cancel_join_request(team_id, user.id)
    _label(request, f"CANCEL_JOIN_TEAM team={team_id}")
    return Response(status_code=204)


@router.post("/teams/{team_id}/logo", status_code=200, tags=["Teams"])
async def upload_team_logo(
    team_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    svc: TeamService = Depends(get_team_service),
    limiter: IRateLimiter = Depends(get_rate_limiter),
):
    limiter.check_and_record(f"upload_team_logo:{user.id}", limit=10, window_seconds=3600)
    svc.assert_can_manage_logo(team_id, user.id)
    content_type = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    ext = _ALLOWED_IMAGE_EXT.get(content_type)
    if not ext:
        raise InvalidInputError("Format logo harus PNG, JPG, WEBP, atau GIF")
    content = await _read_bounded_body(request, _MAX_EVIDENCE_BYTES, "logo")
    if not content:
        raise InvalidInputError("File gambar kosong")
    if not _has_valid_magic_bytes(content, content_type):
        raise InvalidInputError("Isi file gambar tidak valid")
    filename = f"t{team_id}_{uuid.uuid4().hex}{ext}"
    logo_url = _save_upload(request, "teams", filename, content, content_type)
    svc.update_logo(team_id, user.id, logo_url)
    _label(request, f"UPLOAD_TEAM_LOGO team={team_id}")
    return {"logo_url": logo_url}


@router.patch("/teams/{team_id}", response_model=TeamDetailOut, tags=["Teams"])
def update_team(team_id: int, body: TeamUpdate, request: Request,
                user: User = Depends(get_current_user),
                svc: TeamService = Depends(get_team_service)):
    team = svc.update_team(team_id, user.id, body.name, body.tag, body.description)
    _label(request, f"UPDATE_TEAM team={team_id}")
    return team


@router.delete("/teams/{team_id}/members/{target_user_id}", status_code=204, tags=["Teams"])
def remove_team_member(team_id: int, target_user_id: int, request: Request,
                       user: User = Depends(get_current_user),
                       svc: TeamService = Depends(get_team_service)):
    svc.remove_member(team_id, user.id, target_user_id)
    _label(request, f"REMOVE_TEAM_MEMBER team={team_id} user={target_user_id}")
    return Response(status_code=204)


@router.post("/teams/{team_id}/guests", response_model=TeamGuestOut, status_code=201, tags=["Teams"])
def add_team_guest(team_id: int, body: TeamGuestAdd, request: Request,
                   user: User = Depends(get_current_user),
                   svc: TeamService = Depends(get_team_service)):
    guest = svc.add_guest(team_id, user.id, body.name, body.in_game_id)
    _label(request, f"ADD_TEAM_GUEST team={team_id} guest={guest['id']}")
    return guest


@router.delete("/teams/{team_id}/guests/{guest_id}", status_code=204, tags=["Teams"])
def remove_team_guest(team_id: int, guest_id: int, request: Request,
                      user: User = Depends(get_current_user),
                      svc: TeamService = Depends(get_team_service)):
    svc.remove_guest(team_id, user.id, guest_id)
    _label(request, f"REMOVE_TEAM_GUEST team={team_id} guest={guest_id}")
    return Response(status_code=204)


@router.post("/teams/{team_id}/join-requests", status_code=204, tags=["Teams"])
def request_join_team(team_id: int, request: Request,
                      user: User = Depends(get_current_user),
                      svc: TeamService = Depends(get_team_service)):
    svc.request_join(team_id, user.id)
    _label(request, f"REQUEST_JOIN_TEAM team={team_id}")
    return Response(status_code=204)


@router.post("/teams/{team_id}/join-requests/{target_user_id}/approve", status_code=204, tags=["Teams"])
def approve_join_request(team_id: int, target_user_id: int, request: Request,
                         user: User = Depends(get_current_user),
                         svc: TeamService = Depends(get_team_service)):
    svc.approve_join_request(team_id, user.id, target_user_id)
    _label(request, f"APPROVE_JOIN_TEAM team={team_id} user={target_user_id}")
    return Response(status_code=204)


@router.delete("/teams/{team_id}/join-requests/{target_user_id}", status_code=204, tags=["Teams"])
def reject_join_request(team_id: int, target_user_id: int, request: Request,
                        user: User = Depends(get_current_user),
                        svc: TeamService = Depends(get_team_service)):
    svc.reject_join_request(team_id, user.id, target_user_id)
    _label(request, f"REJECT_JOIN_TEAM team={team_id} user={target_user_id}")
    return Response(status_code=204)


@router.post("/teams/{team_id}/leave", status_code=204, tags=["Teams"])
def leave_team(team_id: int, request: Request,
               user: User = Depends(get_current_user),
               svc: TeamService = Depends(get_team_service)):
    svc.leave_team(team_id, user.id)
    _label(request, f"LEAVE_TEAM team={team_id}")
    return Response(status_code=204)


@router.get("/teams/{team_id}/history", response_model=TeamHistoryOut, tags=["Teams"])
def get_team_history(team_id: int, svc: TeamService = Depends(get_team_service)):
    return svc.get_team_history(team_id)


# ================= USERS =================
@router.patch("/users/me/profile", response_model=UserProfileOut, tags=["Social"])
def update_my_profile(body: ProfileUpdate,
                      user: User = Depends(get_current_user),
                      svc: SocialService = Depends(get_social_service)):
    return svc.update_my_profile(user.id, body.model_dump(exclude_unset=True))


@router.put("/users/me/game-accounts/{game_id}", response_model=UserGameAccountOut, tags=["Social"])
def upsert_my_game_account(game_id: int, body: UserGameAccountUpsert,
                           user: User = Depends(get_current_user),
                           svc: SocialService = Depends(get_social_service)):
    return svc.upsert_game_account(user.id, game_id, body.in_game_id, server_id=body.server_id)


@router.delete("/users/me/game-accounts/{game_id}", status_code=204, tags=["Social"])
def delete_my_game_account(
    game_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    svc: SocialService = Depends(get_social_service),
):
    svc.delete_game_account(user.id, game_id)
    _label(request, f"DELETE_GAME_ACCOUNT user={user.id} game={game_id}")
    return Response(status_code=204)


@router.post("/users/me/avatar", status_code=200, tags=["Social"])
async def upload_my_avatar(
    request: Request,
    user: User = Depends(get_current_user),
    svc: SocialService = Depends(get_social_service),
    limiter: IRateLimiter = Depends(get_rate_limiter),
):
    limiter.check_and_record(f"upload_avatar:{user.id}", limit=10, window_seconds=3600)
    content_type = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    ext = _ALLOWED_IMAGE_EXT.get(content_type)
    if not ext:
        raise InvalidInputError("Format foto harus PNG, JPG, WEBP, atau GIF")
    content = await _read_bounded_body(request, _MAX_EVIDENCE_BYTES, "foto")
    if not content:
        raise InvalidInputError("File gambar kosong")
    if not _has_valid_magic_bytes(content, content_type):
        raise InvalidInputError("Isi file gambar tidak valid")
    filename = f"a{user.id}_{uuid.uuid4().hex}{ext}"
    avatar_url = _save_upload(request, "avatars", filename, content, content_type)
    svc.update_my_profile(user.id, {"avatar_url": avatar_url})
    _label(request, f"UPLOAD_AVATAR user={user.id}")
    return {"avatar_url": avatar_url}


@router.delete("/users/me/avatar", status_code=204, tags=["Social"])
def delete_my_avatar(
    request: Request,
    user: User = Depends(get_current_user),
    svc: SocialService = Depends(get_social_service),
):
    svc.update_my_profile(user.id, {"avatar_url": None})
    _label(request, f"DELETE_AVATAR user={user.id}")
    return Response(status_code=204)


@router.post("/users/me/banner", status_code=200, tags=["Social"])
async def upload_my_banner(
    request: Request,
    user: User = Depends(get_current_user),
    svc: SocialService = Depends(get_social_service),
    limiter: IRateLimiter = Depends(get_rate_limiter),
):
    limiter.check_and_record(f"upload_banner:{user.id}", limit=10, window_seconds=3600)
    content_type = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    ext = _ALLOWED_IMAGE_EXT.get(content_type)
    if not ext:
        raise InvalidInputError("Format banner harus PNG, JPG, WEBP, atau GIF")
    content = await _read_bounded_body(request, _MAX_EVIDENCE_BYTES, "banner")
    if not content:
        raise InvalidInputError("File gambar kosong")
    if not _has_valid_magic_bytes(content, content_type):
        raise InvalidInputError("Isi file gambar tidak valid")
    filename = f"b{user.id}_{uuid.uuid4().hex}{ext}"
    banner_url = _save_upload(request, "banners", filename, content, content_type)
    svc.update_my_profile(user.id, {"banner_url": banner_url})
    _label(request, f"UPLOAD_BANNER user={user.id}")
    return {"banner_url": banner_url}


@router.delete("/users/me/banner", status_code=204, tags=["Social"])
def delete_my_banner(
    request: Request,
    user: User = Depends(get_current_user),
    svc: SocialService = Depends(get_social_service),
):
    svc.update_my_profile(user.id, {"banner_url": None})
    _label(request, f"DELETE_BANNER user={user.id}")
    return Response(status_code=204)


@router.get("/users/{user_id}/game-accounts", response_model=list[UserGameAccountOut],
            tags=["Social"])
def list_user_game_accounts(
    user_id: int,
    request: Request,
    viewer: User | None = Depends(get_optional_current_user),
    svc: SocialService = Depends(get_social_service),
):
    cache = _read_cache(request)
    key = (
        "game_accounts",
        user_id,
        viewer.id if viewer else None,
        viewer.role if viewer else None,
    )
    if cache is not None:
        hit, value = cache.get(key)
        if hit:
            return value
    rows = svc.list_game_accounts(
        user_id,
        viewer_id=viewer.id if viewer else None,
        viewer_role=viewer.role if viewer else None,
    )
    data = [UserGameAccountOut.model_validate(a).model_dump() for a in rows]
    if cache is not None:
        cache.set(key, data, 30.0)
    return data


@router.get("/users/{user_id}/trophies", response_model=list[TrophyOut], tags=["Social"])
def list_user_trophies(
    user_id: int,
    viewer: User | None = Depends(get_optional_current_user),
    svc: TournamentService = Depends(get_tournament_service),
):
    return svc.get_user_trophies(user_id, viewer=viewer, respect_privacy=True)


@router.get("/users/{user_id}", response_model=UserProfileOut, tags=["Social"])
def get_user_profile(
    user_id: int,
    request: Request,
    viewer: User | None = Depends(get_optional_current_user),
    svc: SocialService = Depends(get_social_service),
):
    cache = _read_cache(request)
    key = (
        "profile",
        user_id,
        viewer.id if viewer else None,
        viewer.role if viewer else None,
    )
    if cache is not None:
        hit, value = cache.get(key)
        if hit:
            return value
    data = svc.get_profile(
        user_id,
        viewer_id=viewer.id if viewer else None,
        viewer_role=viewer.role if viewer else None,
    )
    if cache is not None:
        cache.set(key, data, 20.0)
    return data


@router.post("/users/{user_id}/follow", response_model=FollowOut, status_code=201, tags=["Social"])
def follow_user(user_id: int,
                user: User = Depends(get_current_user),
                svc: SocialService = Depends(get_social_service)):
    return svc.follow(user.id, user_id)


@router.delete("/users/{user_id}/follow", status_code=204, tags=["Social"])
def unfollow_user(user_id: int,
                  user: User = Depends(get_current_user),
                  svc: SocialService = Depends(get_social_service)):
    svc.unfollow(user.id, user_id)
    return Response(status_code=204)


@router.get("/users/{user_id}/followers", response_model=list[FollowUserOut], tags=["Social"])
def list_followers(user_id: int,
                   limit: int = Query(20, ge=1, le=100),
                   offset: int = Query(0, ge=0),
                   svc: SocialService = Depends(get_social_service)):
    return svc.list_followers(user_id, limit=limit, offset=offset)


@router.get("/users/{user_id}/following", response_model=list[FollowUserOut], tags=["Social"])
def list_following(user_id: int,
                   limit: int = Query(20, ge=1, le=100),
                   offset: int = Query(0, ge=0),
                   svc: SocialService = Depends(get_social_service)):
    return svc.list_following(user_id, limit=limit, offset=offset)


@router.get("/users/{user_id}/history", response_model=UserHistoryOut, tags=["Users"])
def get_user_history(user_id: int,
                     request: Request,
                     viewer: User | None = Depends(get_optional_current_user),
                     svc: TournamentService = Depends(get_tournament_service)):
    cache = _read_cache(request)
    key = (
        "history",
        user_id,
        viewer.id if viewer else None,
        viewer.role if viewer else None,
    )
    if cache is not None:
        hit, value = cache.get(key)
        if hit:
            return value
    data = svc.get_user_history(user_id, viewer)
    if cache is not None:
        cache.set(key, data, 20.0)
    return data


# ================= SOCIAL FEED =================
@router.get("/posts", response_model=list[PostOut], tags=["Social"])
def list_posts(request: Request,
               game_id: int | None = Query(default=None, gt=0),
               author_id: int | None = Query(default=None, gt=0),
               limit: int = Query(20, ge=1, le=100),
               offset: int = Query(0, ge=0),
               viewer: User | None = Depends(get_optional_current_user),
               svc: SocialService = Depends(get_social_service)):
    cache = _read_cache(request)
    key = (
        "posts",
        viewer.id if viewer else None,
        game_id,
        author_id,
        limit,
        offset,
    )
    if cache is not None:
        hit, value = cache.get(key)
        if hit:
            return value
    data = svc.list_posts(
        game_id=game_id,
        author_id=author_id,
        limit=limit,
        offset=offset,
        viewer_id=viewer.id if viewer else None,
    )
    if cache is not None:
        cache.set(key, data, 15.0)
    return data


@router.post("/posts/image", status_code=201, tags=["Social"])
def upload_post_image(
    body: PostImageUploadRequest,
    request: Request,
    user: User = Depends(get_current_user),
    limiter: IRateLimiter = Depends(get_rate_limiter),
):
    limiter.check_and_record(f"upload_post_image:{user.id}", limit=15, window_seconds=600)
    content_type = body.content_type.strip().lower()
    raw_b64 = body.data_base64.strip()
    ext = _ALLOWED_IMAGE_EXT.get(content_type)
    if not ext:
        raise InvalidInputError("Format file harus berupa gambar (PNG, JPG, WEBP, atau GIF)")
    if "," in raw_b64 and raw_b64.startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[1]
    try:
        content = base64.b64decode(raw_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise InvalidInputError("Data gambar tidak valid") from exc
    if not content:
        raise InvalidInputError("File gambar kosong")
    if len(content) > _MAX_EVIDENCE_BYTES:
        raise InvalidInputError("Ukuran gambar maksimal 5 MB")
    if not _has_valid_magic_bytes(content, content_type):
        raise InvalidInputError("Isi file gambar tidak valid")
    filename = f"p{user.id}_{uuid.uuid4().hex}{ext}"
    image_url = _save_upload(request, "posts", filename, content, content_type)
    _label(request, f"UPLOAD_POST_IMAGE user={user.id}")
    return {"image_url": image_url}


_ALLOWED_VIDEO_EXT: dict[str, str] = {
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
}
_MAX_VIDEO_BYTES = 30 * 1024 * 1024


@router.post("/posts/video", status_code=201, tags=["Social"])
async def upload_post_video(
    request: Request,
    user: User = Depends(get_current_user),
    limiter: IRateLimiter = Depends(get_rate_limiter),
):
    limiter.check_and_record(f"upload_post_video:{user.id}", limit=5, window_seconds=600)
    content_type = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    ext = _ALLOWED_VIDEO_EXT.get(content_type)
    if not ext:
        raise InvalidInputError("Format video harus MP4, WEBM, atau MOV")
    content = await _read_bounded_body(request, _MAX_VIDEO_BYTES, "video")
    if not content:
        raise InvalidInputError("File video kosong")
    if not _has_valid_magic_bytes(content, content_type):
        raise InvalidInputError("Isi file video tidak valid")
    filename = f"v{user.id}_{uuid.uuid4().hex}{ext}"
    image_url = _save_upload(request, "posts", filename, content, content_type)
    _label(request, f"UPLOAD_POST_VIDEO user={user.id}")
    return {"image_url": image_url}


@router.post("/posts", response_model=PostOut, status_code=201, tags=["Social"])
def create_post(body: PostCreate, request: Request,
                user: User = Depends(get_current_user),
                svc: SocialService = Depends(get_social_service),
                limiter: IRateLimiter = Depends(get_rate_limiter)):
    limiter.check_and_record(f"create_post:{user.id}", limit=3, window_seconds=600)
    post = svc.create_post(user.id, body.content, game_id=body.game_id, image_url=body.image_url)
    _label(request, f"CREATE_POST post={post['id']}")
    return post


@router.get("/posts/{post_id}", response_model=PostDetailOut, tags=["Social"])
def get_post_detail(post_id: int,
                    viewer: User | None = Depends(get_optional_current_user),
                    svc: SocialService = Depends(get_social_service)):
    return svc.get_post_detail(post_id, viewer_id=viewer.id if viewer else None)


@router.patch("/posts/{post_id}", response_model=PostOut, tags=["Social"])
def update_post(post_id: int, body: PostCreate, request: Request,
                user: User = Depends(get_current_user),
                svc: SocialService = Depends(get_social_service)):
    result = svc.update_post(
        post_id, user.id, body.content, game_id=body.game_id, image_url=body.image_url
    )
    _label(request, f"UPDATE_POST post={post_id}")
    return result


@router.delete("/posts/{post_id}", status_code=204, tags=["Social"])
def delete_post(post_id: int, request: Request,
                user: User = Depends(get_current_user),
                svc: SocialService = Depends(get_social_service)):
    is_admin_override = svc.delete_post(post_id, user.id)
    if is_admin_override:
        _label(request, f"DELETE_POST_ADMIN post={post_id}")
        _audit_details(request, {"admin_override": True, "post_id": post_id})
    else:
        _label(request, f"DELETE_POST post={post_id}")
    return Response(status_code=204)


@router.post("/posts/{post_id}/comments", response_model=CommentOut, status_code=201, tags=["Social"])
def add_comment(post_id: int, body: CommentCreate,
                user: User = Depends(get_current_user),
                svc: SocialService = Depends(get_social_service),
                limiter: IRateLimiter = Depends(get_rate_limiter)):
    limiter.check_and_record(f"create_comment:{user.id}", limit=10, window_seconds=60)
    return svc.add_comment(post_id, user.id, body.content)


@router.patch("/posts/{post_id}/comments/{comment_id}", response_model=CommentOut, tags=["Social"])
def update_comment(post_id: int, comment_id: int, body: CommentCreate,
                   user: User = Depends(get_current_user),
                   svc: SocialService = Depends(get_social_service)):
    return svc.update_comment(post_id, comment_id, user.id, body.content)


@router.delete("/posts/{post_id}/comments/{comment_id}", status_code=204, tags=["Social"])
def delete_comment(post_id: int, comment_id: int, request: Request,
                   user: User = Depends(get_current_user),
                   svc: SocialService = Depends(get_social_service)):
    is_admin_override = svc.delete_comment(post_id, comment_id, user.id)
    if is_admin_override:
        _label(request, f"DELETE_COMMENT_ADMIN post={post_id} comment={comment_id}")
        _audit_details(request, {"admin_override": True, "post_id": post_id, "comment_id": comment_id})
    else:
        _label(request, f"DELETE_COMMENT post={post_id} comment={comment_id}")
    return Response(status_code=204)


@router.post("/posts/{post_id}/like", response_model=LikeOut, status_code=201, tags=["Social"])
def like_post(post_id: int,
              user: User = Depends(get_current_user),
              svc: SocialService = Depends(get_social_service)):
    return svc.like_post(post_id, user.id)


@router.delete("/posts/{post_id}/like", status_code=204, tags=["Social"])
def unlike_post(post_id: int,
                user: User = Depends(get_current_user),
                svc: SocialService = Depends(get_social_service)):
    svc.unlike_post(post_id, user.id)
    return Response(status_code=204)


# ================= SEARCH & REPORTS (E5) =================
@router.get("/search", response_model=GlobalSearchOut, tags=["Search"])
def global_search(
    q: str = Query(min_length=1, max_length=100),
    t_svc: TournamentService = Depends(get_tournament_service),
    team_svc: TeamService = Depends(get_team_service),
    db=Depends(get_db),
):
    term = q.strip()
    tournaments = [_serialize_tournament_public(t) for t in t_svc.list_tournaments(q=term, limit=10)]
    teams = team_svc.list_teams(q=term, limit=10)
    user_rows = UserRepository(db).search_users(term, limit=10)
    users = [
        SearchUserOut(
            user_id=u.id,
            username=u.username,
            display_name=prof.display_name if prof else None,
            avatar_url=prof.avatar_url if prof else None,
            role=u.role,
        )
        for u, prof in user_rows
    ]
    return GlobalSearchOut(query=term, tournaments=tournaments, teams=teams, users=users)


@router.post("/reports", response_model=ContentReportOut, status_code=201, tags=["Reports"])
def create_content_report(body: ContentReportCreate, request: Request,
                          user: User = Depends(get_current_user),
                          svc: SocialService = Depends(get_social_service),
                          limiter: IRateLimiter = Depends(get_rate_limiter)):
    limiter.check_and_record(f"create_report:{user.id}", limit=5, window_seconds=600)
    report = svc.create_report(user.id, body.target_type, body.target_id, body.reason)
    _label(request, f"CREATE_REPORT report={report['id']} target={body.target_type}:{body.target_id}")
    return report


@router.patch("/admin/posts/{post_id}/visibility", response_model=PostOut, tags=["Admin"])
def set_post_visibility(
    post_id: int,
    body: PostVisibilityUpdate,
    request: Request,
    _admin: User = Depends(require_roles("admin")),
    svc: SocialService = Depends(get_social_service),
):
    post = svc.set_post_visibility(post_id, body.is_hidden, reason=body.reason)
    _label(request, f"SET_POST_VISIBILITY post={post_id} hidden={body.is_hidden}")
    return post


@router.get("/admin/reports", response_model=list[ContentReportOut], tags=["Admin"])
def list_content_reports(
    status: Literal["open", "resolved", "dismissed"] | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _admin: User = Depends(require_roles("admin")),
    svc: SocialService = Depends(get_social_service),
):
    return svc.list_reports(status=status, limit=limit, offset=offset)


@router.patch("/admin/reports/{report_id}", response_model=ContentReportOut, tags=["Admin"])
def resolve_content_report(
    report_id: int,
    body: ContentReportUpdate,
    request: Request,
    admin: User = Depends(require_roles("admin")),
    svc: SocialService = Depends(get_social_service),
):
    report, details = svc.resolve_report(
        report_id, admin.id, body.status, resolution_note=body.resolution_note
    )
    _label(request, f"RESOLVE_REPORT report={report_id} status={body.status}")
    _audit_details(request, details)
    return report