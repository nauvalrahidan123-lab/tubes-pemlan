import hmac
import logging
import os
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, Header, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.background import BackgroundTask, BackgroundTasks
from starlette.concurrency import run_in_threadpool
from starlette.middleware.gzip import GZipMiddleware

from ai_evaluator.factory import build_primary_evaluator
from ai_evaluator.fallback_evaluator import LocalRuleFallbackEvaluator
from audit_log.log_entry import LogEntry
from audit_log.memory_tracker import MemoryLogTracker
from business_logic.anti_abuse import AntiAbusePolicy, ChatSpamStrikeTracker, default_strict_guards
from business_logic.audit_service import AuditService
from business_logic.dashboard_service import DashboardService
from business_logic.rate_limiter import IRateLimiter, NullRateLimiter, SlidingWindowRateLimiter
from business_logic.read_cache import TTLCache
from data_access.audit_repository import AuditLogRepository
from data_access.stats_repository import StatsRepository
from database import SessionLocal
from presentation.handlers import register_exception_handlers
from presentation.routes import router
from realtime.factory import build_publisher
from retry_fallback.event_log import JsonFileLogger, default_log_path, utc_now_iso
from retry_fallback.policy import RetryPolicy
from security import SESSION_COOKIE_NAME, get_client_ip

logger = logging.getLogger("battlehub")

_WEAK_SECRETS = {"change-me", "change-me-in-production", "change-me-internal-key", "secret"}
_MUTATION_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _record_audit(
    app: FastAPI,
    ip: str,
    path: str,
    status_code: int,
    action: str,
    user_id: int | None,
    details: dict | None = None,
    persist_db: bool = True,
) -> None:
    if not persist_db:
        app.state.tracker.record_log(LogEntry(ip, path, status_code))
        return
    db = app.state.session_factory()
    try:
        AuditService(app.state.tracker, AuditLogRepository(db)).record(
            ip, path, status_code, action=action, user_id=user_id, details=details
        )
    except Exception:
        logger.exception("Gagal mencatat audit log")   # audit gagal tidak boleh merusak request
    finally:
        db.close()


def _extract_request_origin(request: Request) -> str | None:
    origin = (request.headers.get("origin") or "").strip().rstrip("/")
    if origin:
        return origin
    referer = (request.headers.get("referer") or "").strip()
    if referer:
        parsed = urlparse(referer)
        if parsed.scheme and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
    return None


def _validate_production_secrets(internal_key: str) -> None:
    jwt_secret = (os.getenv("JWT_SECRET") or "").strip()
    if not jwt_secret or len(jwt_secret) < 24 or jwt_secret.lower() in _WEAK_SECRETS:
        raise RuntimeError(
            "APP_ENV=production membutuhkan JWT_SECRET kuat (minimal 24 karakter, bukan nilai default)."
        )
    if internal_key and internal_key.lower() in _WEAK_SECRETS:
        raise RuntimeError(
            "APP_ENV=production menolak INTERNAL_API_KEY default yang lemah."
        )


def create_app(session_factory=SessionLocal, evaluator=None, fallback_evaluator=None,
               retry_policy=None, event_logger=None, publisher=None,
               internal_api_key: str | None = None,
               rate_limiter: IRateLimiter | None = None,
               strict_guards: bool | None = None,
               app_env: str | None = None,
               uploads_dir: Path | None = None,
               read_cache_enabled: bool | None = None) -> FastAPI:
    env_name = (app_env or os.getenv("APP_ENV", "development")).strip().lower()
    is_prod = env_name in ("prod", "production")

    resolved_internal_key = (
        os.getenv("INTERNAL_API_KEY", "").strip()
        if internal_api_key is None
        else internal_api_key.strip()
    )
    if is_prod:
        _validate_production_secrets(resolved_internal_key)

    enable_docs = (not is_prod) or os.getenv("ENABLE_API_DOCS", "false").lower() in (
        "1",
        "true",
        "yes",
    )

    app = FastAPI(
        title="BattleHub API",
        version="1.0.0",
        docs_url=None,
        redoc_url="/redoc" if enable_docs else None,
        openapi_url="/openapi.json" if enable_docs else None,
    )
    app.state.is_prod = is_prod
    app.state.session_factory = session_factory
    app.state.tracker = MemoryLogTracker()              # struktur data di memori (bounded)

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
    app.state.internal_api_key = resolved_internal_key
    app.state.anti_abuse = AntiAbusePolicy(
        strict_guards=default_strict_guards() if strict_guards is None else strict_guards
    )
    app.state.chat_strikes = ChatSpamStrikeTracker()
    cache_enabled = (
        os.getenv("READ_CACHE_ENABLED", "true").lower() not in ("0", "false", "no")
        if read_cache_enabled is None
        else read_cache_enabled
    )
    app.state.read_cache = TTLCache(max_entries=512, enabled=cache_enabled)
    app.state.auth_cache = TTLCache(max_entries=1024, enabled=cache_enabled)

    origins = [
        o.strip().rstrip("/")
        for o in os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",")
        if o.strip()
    ]
    allowed_origin_set = set(origins)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        max_age=3600,
    )
    app.add_middleware(GZipMiddleware, minimum_size=500)

    audit_all_gets = os.getenv("AUDIT_LOG_ALL_GETS", "false").lower() in ("1", "true", "yes")

    @app.middleware("http")
    async def security_and_csrf_middleware(request: Request, call_next):
        path = request.url.path
        if (
            request.method in _MUTATION_METHODS
            and path.startswith("/api")
            and request.cookies.get(SESSION_COOKIE_NAME)
            and not request.headers.get("authorization")
        ):
            req_origin = _extract_request_origin(request)
            expected_key = app.state.internal_api_key
            supplied_key = request.headers.get("x-internal-key") or ""
            is_trusted_internal = bool(
                expected_key and supplied_key and hmac.compare_digest(supplied_key, expected_key)
            )
            if req_origin is not None and req_origin not in allowed_origin_set:
                response = JSONResponse(
                    status_code=403,
                    content={
                        "error": {
                            "type": "forbidden",
                            "message": "Permintaan lintas-origin tidak diizinkan (CSRF)",
                        }
                    },
                )
            elif (
                is_prod
                and req_origin is None
                and not is_trusted_internal
                and path != "/api/auth/logout"
            ):
                response = JSONResponse(
                    status_code=403,
                    content={
                        "error": {
                            "type": "forbidden",
                            "message": "Origin permintaan wajib disertakan untuk autentikasi cookie",
                        }
                    },
                )
            else:
                response = await call_next(request)
        else:
            response = await call_next(request)

        if (
            request.method in _MUTATION_METHODS
            and path.startswith("/api")
            and response.status_code < 400
        ):
            app.state.read_cache.clear()
            if path.startswith("/api/auth/") or path.startswith("/api/admin/users"):
                app.state.auth_cache.clear()

        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(self), microphone=(), geolocation=()"
        )
        if (
            is_prod
            or request.url.scheme == "https"
            or (request.headers.get("x-forwarded-proto") or "").lower() == "https"
        ):
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response

    @app.middleware("http")
    async def audit_middleware(request: Request, call_next):
        path = request.url.path
        if request.method == "OPTIONS" or not path.startswith("/api"):
            return await call_next(request)

        ip = get_client_ip(request)

        def action() -> str:
            return getattr(request.state, "action", f"{request.method} {path}")

        try:
            response = await call_next(request)
        except Exception:
            await run_in_threadpool(
                _record_audit,
                app,
                ip,
                path,
                500,
                action(),
                getattr(request.state, "user_id", None),
                getattr(request.state, "audit_details", None),
                True,
            )
            raise

        should_persist = (
            audit_all_gets
            or request.method in _MUTATION_METHODS
            or response.status_code >= 400
            or hasattr(request.state, "action")
        )
        if not should_persist:
            app.state.tracker.record_log(LogEntry(ip, path, response.status_code))
            return response

        audit_task = BackgroundTask(
            _record_audit,
            app,
            ip,
            path,
            response.status_code,
            action(),
            getattr(request.state, "user_id", None),
            getattr(request.state, "audit_details", None),
            True,
        )
        if response.background is None:
            response.background = audit_task
        elif isinstance(response.background, BackgroundTasks):
            response.background.tasks.append(audit_task)
        else:
            tasks = BackgroundTasks()
            tasks.tasks.append(response.background)
            tasks.tasks.append(audit_task)
            response.background = tasks
        return response

    register_exception_handlers(app)
    app.include_router(router)
    resolved_uploads_dir = (
        Path(uploads_dir)
        if uploads_dir is not None
        else (Path(__file__).resolve().parent / "uploads")
    )
    app.state.uploads_dir = resolved_uploads_dir
    app.state.custom_uploads_dir = uploads_dir is not None
    (resolved_uploads_dir / "evidence").mkdir(parents=True, exist_ok=True)
    app.mount("/uploads", StaticFiles(directory=str(resolved_uploads_dir)), name="uploads")

    @app.get("/", include_in_schema=False)
    def root():
        return {
            "service": "BattleHub API",
            "status": "ok",
            "docs": "/docs" if enable_docs else None,
            "health": "/health",
        }

    if enable_docs:
        @app.get("/docs", include_in_schema=False)
        def swagger_ui_docs():
            html = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>BattleHub API - Swagger UI</title>
  <link rel="icon" type="image/png" href="https://fastapi.tiangolo.com/img/favicon.png" />
  <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/swagger-ui/5.18.2/swagger-ui.min.css"
        onerror="this.onerror=null;this.href='https://unpkg.com/swagger-ui-dist@5.18.2/swagger-ui.css';" />
</head>
<body>
  <div id="swagger-ui"></div>
  <script>
    function initSwagger() {
      window.ui = SwaggerUIBundle({
        url: "/openapi.json",
        dom_id: "#swagger-ui",
        layout: "BaseLayout",
        deepLinking: true,
        showExtensions: true,
        showCommonExtensions: true,
        presets: [
          SwaggerUIBundle.presets.apis,
          SwaggerUIBundle.SwaggerUIStandalonePreset,
        ],
      });
    }
    function loadFallbackSwagger() {
      var s = document.createElement("script");
      s.src = "https://unpkg.com/swagger-ui-dist@5.18.2/swagger-ui-bundle.js";
      s.onload = initSwagger;
      document.body.appendChild(s);
    }
  </script>
  <script src="https://cdnjs.cloudflare.com/ajax/libs/swagger-ui/5.18.2/swagger-ui-bundle.min.js"
          onload="if (typeof SwaggerUIBundle !== 'undefined') { initSwagger(); } else { loadFallbackSwagger(); }"
          onerror="loadFallbackSwagger();"></script>
</body>
</html>"""
            return HTMLResponse(content=html)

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
