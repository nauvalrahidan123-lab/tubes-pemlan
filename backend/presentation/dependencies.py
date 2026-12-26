from datetime import datetime, timezone

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from business_logic.anti_abuse import AntiAbusePolicy, ChatSpamStrikeTracker
from business_logic.audit_service import AuditService
from business_logic.auth_service import AuthService
from business_logic.dashboard_service import DashboardService
from business_logic.exceptions import AuthenticationError, PermissionDeniedError
from business_logic.game_service import GameService
from business_logic.notifier import CompositeNotifier, DatabaseNotifier, INotifier
from business_logic.notification_service import NotificationService
from business_logic.rate_limiter import IRateLimiter
from business_logic.reports import CsvExporter, IDataExporter, IReportGenerator, JsonExporter, TournamentSummaryReport
from business_logic.tournament_service import TournamentService
from business_logic.chat_service import ChatService
from business_logic.social_service import SocialService
from business_logic.team_service import TeamService
from data_access.chat_repository import ChatRepository
from data_access.notification_repository import NotificationRepository
from data_access.social_repository import SocialRepository
from data_access.team_repository import TeamRepository
from realtime.publisher import IEventPublisher, RealtimeNotifier
from data_access.audit_repository import AuditLogRepository
from data_access.repository import TournamentRepository
from data_access.session_repository import SessionRepository
from data_access.stats_repository import StatsRepository
from data_access.user_repository import UserRepository
from models import User
from security import (
    SESSION_COOKIE_NAME,
    as_utc,
    decode_access_token_payload,
    hash_session_token,
)

from ai_evaluator.service import EvaluationService
from retry_fallback.caller import ResilientCaller

bearer_scheme = HTTPBearer(auto_error=False)


def get_db(request: Request):
    db: Session = request.app.state.session_factory()
    try:
        yield db
    finally:
        db.close()


def get_publisher(request: Request) -> IEventPublisher:
    return request.app.state.publisher


def get_rate_limiter(request: Request) -> IRateLimiter:
    return request.app.state.rate_limiter


def get_anti_abuse_policy(request: Request) -> AntiAbusePolicy:
    return request.app.state.anti_abuse


def get_chat_strikes(request: Request) -> ChatSpamStrikeTracker:
    return request.app.state.chat_strikes


def get_notifier(db: Session = Depends(get_db),
                 publisher: IEventPublisher = Depends(get_publisher)) -> INotifier:
    return CompositeNotifier([
        DatabaseNotifier(NotificationRepository(db)),
        RealtimeNotifier(publisher),
    ])


def get_notification_service(db: Session = Depends(get_db)) -> NotificationService:
    return NotificationService(NotificationRepository(db))


def get_report_generator() -> IReportGenerator:
    return TournamentSummaryReport()


def get_exporters() -> dict[str, IDataExporter]:
    return {"csv": CsvExporter(), "json": JsonExporter()}


def get_tournament_service(db: Session = Depends(get_db),
                           notifier: INotifier = Depends(get_notifier),
                           policy: AntiAbusePolicy = Depends(get_anti_abuse_policy)) -> TournamentService:
    return TournamentService(TournamentRepository(db), notifier, policy=policy)


def get_game_service(db: Session = Depends(get_db)) -> GameService:
    return GameService(TournamentRepository(db))


def get_auth_service(db: Session = Depends(get_db)) -> AuthService:
    return AuthService(UserRepository(db), SessionRepository(db))


def get_dashboard_service(db: Session = Depends(get_db)) -> DashboardService:
    return DashboardService(StatsRepository(db))


def get_audit_service(request: Request, db: Session = Depends(get_db)) -> AuditService:
    return AuditService(request.app.state.tracker, AuditLogRepository(db))


def _authenticate_request(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None,
    db: Session,
) -> User:
    now = datetime.now(timezone.utc)
    sessions = SessionRepository(db)

    # Prioritas 1: Bearer JWT header
    if credentials is not None:
        user_id, sid = decode_access_token_payload(credentials.credentials)
        if sid is not None:
            session = sessions.get_by_id(sid)
            if (
                session is None
                or session.user_id != user_id
                or session.revoked_at is not None
                or as_utc(session.expires_at) <= now
            ):
                raise AuthenticationError("Sesi tidak valid atau sudah berakhir. Silakan login kembali")
            sessions.touch(session, now)
        user = UserRepository(db).get_by_id(user_id)
        if user is None:
            raise AuthenticationError("Pengguna tidak valid")
        if not user.is_active:
            raise PermissionDeniedError("Akun kamu sedang dinonaktifkan")
        request.state.user_id = user.id            # dipakai audit log
        request.state.session_id = sid
        return user

    # Prioritas 2: HttpOnly session cookie
    raw_cookie = request.cookies.get(SESSION_COOKIE_NAME)
    if raw_cookie:
        session = sessions.get_by_token_hash(hash_session_token(raw_cookie))
        if (
            session is None
            or session.revoked_at is not None
            or as_utc(session.expires_at) <= now
        ):
            raise AuthenticationError("Sesi tidak valid atau sudah berakhir. Silakan login kembali")
        user = UserRepository(db).get_by_id(session.user_id)
        if user is None:
            raise AuthenticationError("Pengguna tidak valid")
        if not user.is_active:
            raise PermissionDeniedError("Akun kamu sedang dinonaktifkan")
        sessions.touch(session, now)
        request.state.user_id = user.id
        request.state.session_id = session.id
        return user

    raise AuthenticationError("Token atau sesi tidak ditemukan. Silakan login")


def get_current_user(request: Request,
                     credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
                     db: Session = Depends(get_db)) -> User:
    return _authenticate_request(request, credentials, db)


def require_roles(*roles: str):
    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise PermissionDeniedError("Peran kamu tidak memiliki akses ke fitur ini")
        return user
    return checker

def get_evaluation_service(request: Request, db: Session = Depends(get_db)) -> EvaluationService:
    state = request.app.state
    caller = ResilientCaller("ai_evaluator", state.event_logger, state.retry_policy)
    return EvaluationService(state.evaluator, TournamentRepository(db),
                             fallback=state.fallback_evaluator, caller=caller)
    
def get_chat_service(db: Session = Depends(get_db),
                     publisher: IEventPublisher = Depends(get_publisher),
                     policy: AntiAbusePolicy = Depends(get_anti_abuse_policy),
                     strikes: ChatSpamStrikeTracker = Depends(get_chat_strikes)) -> ChatService:
    return ChatService(
        TournamentRepository(db),
        ChatRepository(db),
        publisher=publisher,
        policy=policy,
        strikes=strikes,
    )


def get_optional_current_user(request: Request,
                              credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
                              db: Session = Depends(get_db)) -> User | None:
    if credentials is None and not request.cookies.get(SESSION_COOKIE_NAME):
        return None
    try:
        return _authenticate_request(request, credentials, db)
    except (AuthenticationError, PermissionDeniedError):
        return None


def get_team_service(db: Session = Depends(get_db),
                     notifier: INotifier = Depends(get_notifier),
                     policy: AntiAbusePolicy = Depends(get_anti_abuse_policy)) -> TeamService:
    return TeamService(TeamRepository(db), UserRepository(db), TournamentRepository(db), notifier, policy=policy)


def get_social_service(db: Session = Depends(get_db),
                       notifier: INotifier = Depends(get_notifier),
                       policy: AntiAbusePolicy = Depends(get_anti_abuse_policy)) -> SocialService:
    return SocialService(SocialRepository(db), UserRepository(db), TournamentRepository(db), notifier, policy=policy)