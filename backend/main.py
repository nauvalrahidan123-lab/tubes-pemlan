import hmac
import logging
import os
from pathlib import Path

from fastapi import FastAPI, Header, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from ai_evaluator.factory import build_primary_evaluator
from ai_evaluator.fallback_evaluator import LocalRuleFallbackEvaluator
from audit_log.memory_tracker import MemoryLogTracker
from business_logic.anti_abuse import AntiAbusePolicy, ChatSpamStrikeTracker, default_strict_guards
from business_logic.audit_service import AuditService
from business_logic.dashboard_service import DashboardService
from business_logic.rate_limiter import IRateLimiter, NullRateLimiter, SlidingWindowRateLimiter
from data_access.audit_repository import AuditLogRepository
from data_access.stats_repository import StatsRepository
from database import SessionLocal
from presentation.handlers import register_exception_handlers
from presentation.routes import router
from retry_fallback.event_log import JsonFileLogger, default_log_path, utc_now_iso
from retry_fallback.policy import RetryPolicy
from realtime.factory import build_publisher

logger = logging.getLogger("battlehub")


def _record_audit(app: FastAPI, ip: str, path: str, status_code: int,
                  action: str, user_id: int | None, details: dict | None = None) -> None:
    db = app.state.session_factory()
    try:
        AuditService(app.state.tracker, AuditLogRepository(db)).record(
            ip, path, status_code, action=action, user_id=user_id, details=details)
    except Exception:
        logger.exception("Gagal mencatat audit log")   # audit gagal tidak boleh merusak request
    finally:
        db.close()


def create_app(session_factory=SessionLocal, evaluator=None, fallback_evaluator=None,
               retry_policy=None, event_logger=None, publisher=None,
               internal_api_key: str | None = None,
               rate_limiter: IRateLimiter | None = None,
               strict_guards: bool | None = None) -> FastAPI:
    app = FastAPI(title="BattleHub API", version="1.0.0")
    app.state.session_factory = session_factory
    app.state.tracker = MemoryLogTracker()              # struktur data di memori (Materi 1)

    # dependensi Materi 7 dan 8, bisa diganti dari luar (dipakai tes)
    app.state.evaluator = evaluator or build_primary_evaluator()
    app.state.fallback_evaluator = fallback_evaluator or LocalRuleFallbackEvaluator()
    app.state.retry_policy = retry_policy or RetryPolicy()
    app.state.event_logger = event_logger or JsonFileLogger(default_log_path())
    app.state.publisher = publisher or build_publisher(app.state.event_logger)
    if rate_limiter is not None:
        app.state.rate_limiter = rate_limiter
    elif os.getenv("AUTH_RATE_LIMIT_ENABLED", "true").lower() in ("0", "false", "no"):
        app.state.rate_limiter = NullRateLimiter()
    else:
        app.state.rate_limiter = SlidingWindowRateLimiter()
    app.state.internal_api_key = (
        os.getenv("INTERNAL_API_KEY", "").strip()
        if internal_api_key is None
        else internal_api_key.strip()
    )
    app.state.anti_abuse = AntiAbusePolicy(
        strict_guards=default_strict_guards() if strict_guards is None else strict_guards
    )
    app.state.chat_strikes = ChatSpamStrikeTracker()

    origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",")]
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True,
                       allow_methods=["*"], allow_headers=["*"])

    @app.middleware("http")
    async def audit_middleware(request: Request, call_next):
        path = request.url.path
        if request.method == "OPTIONS" or not path.startswith("/api"):
            return await call_next(request)

        ip = request.client.host if request.client else "unknown"

        def action() -> str:
            return getattr(request.state, "action", f"{request.method} {path}")

        try:
            response = await call_next(request)
        except Exception:
            await run_in_threadpool(_record_audit, app, ip, path, 500, action(),
                                    getattr(request.state, "user_id", None),
                                    getattr(request.state, "audit_details", None))
            raise
        await run_in_threadpool(_record_audit, app, ip, path, response.status_code, action(),
                                getattr(request.state, "user_id", None),
                                getattr(request.state, "audit_details", None))
        return response

    register_exception_handlers(app)
    app.include_router(router)
    uploads_dir = Path(__file__).resolve().parent / "uploads"
    (uploads_dir / "evidence").mkdir(parents=True, exist_ok=True)
    app.mount("/uploads", StaticFiles(directory=str(uploads_dir)), name="uploads")

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/health/ready")
    def health_ready():
        db = app.state.session_factory()
        try:
            db.execute(text("SELECT 1"))
            return {"status": "ready", "database": "ok"}
        except Exception:
            logger.exception("Database readiness check gagal")
            return JSONResponse(
                status_code=503,
                content={"status": "not_ready", "database": "error"},
            )
        finally:
            db.close()

    @app.get("/internal/live-stats")
    def internal_live_stats(x_internal_key: str | None = Header(default=None, alias="X-Internal-Key")):
        expected = app.state.internal_api_key
        if not expected:
            return JSONResponse(
                status_code=503,
                content={
                    "error": {
                        "type": "service_unavailable",
                        "message": "Internal endpoint disabled",
                    }
                },
            )
        if not x_internal_key or not hmac.compare_digest(x_internal_key, expected):
            return JSONResponse(
                status_code=401,
                content={
                    "error": {
                        "type": "authentication_error",
                        "message": "Invalid internal API key",
                    }
                },
            )
        db = app.state.session_factory()
        try:
            summary = DashboardService(StatsRepository(db)).summary()
        finally:
            db.close()
        t_status = summary["tournaments_by_status"]
        m_status = summary["matches_by_status"]
        return {
            "timestamp": utc_now_iso(),
            "users": summary["users"],
            "tournaments": summary["tournaments"],
            "active_tournaments": t_status.get("ongoing", 0),
            "registrations": summary["registrations"],
            "live_matches": (
                m_status.get("pending", 0)
                + m_status.get("reported", 0)
                + m_status.get("disputed", 0)
            ),
            "tournaments_by_status": t_status,
            "matches_by_status": m_status,
        }

    return app


app = create_app()