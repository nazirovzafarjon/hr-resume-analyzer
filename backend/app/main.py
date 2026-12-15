"""FastAPI application entry point.

Creates the application and wires the routers.
"""
import logging
import re
from collections.abc import AsyncIterator, Iterator, MutableMapping
from typing import Any
from contextlib import asynccontextmanager, contextmanager

from fastapi import FastAPI, Request, Response
from fastapi.exception_handlers import http_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.celery_app import check_celery_broker_health
from app.core.config import settings
from app.core.database import SessionLocal, engine
from app.core.errors import (
    EMAIL_VERIFICATION_REQUIRED,
    PASSWORD_REQUIRED,
    EmailVerificationRequiredError,
    PasswordRequiredError,
)
from app.core.file_storage import Keyring, StorageConfigurationError, get_file_storage
from app.core.refresh_cookie import RefreshCookieMiddleware
from app.core.logging_config import configure_logging
from app.core.metrics import PrometheusMiddleware, mark_metrics_process_dead, metrics_endpoint_response
from app.core.migrations import prepare_schema
from app.core.request_context import REQUEST_ID_HEADER, RequestContextMiddleware, request_id_from_scope
from app.core.sentry import init_sentry
from app.routers import admin, application_batches, application_comparisons, application_cv, applications, auth, candidate, candidate_email, dashboard, exports, interviews, job_drafts, jobs, notifications, public, support, telegram, translations, users
from app.services.admin import errors as error_monitor
from app.services.ai.transport import close_ai_client

# Initialize structured logging
configure_logging()
logger = logging.getLogger(__name__)

# In DEBUG mode make the app's own INFO-level audit trail (Google exchange,
# user lookup/create) visible on the console without touching uvicorn config.
if settings.DEBUG:
    _app_logger = logging.getLogger("app")
    if not _app_logger.handlers:
        _handler = logging.StreamHandler()
        _handler.setFormatter(
            logging.Formatter("%(levelname)s [%(name)s] %(message)s")
        )
        _app_logger.addHandler(_handler)
        _app_logger.setLevel(logging.INFO)
        _app_logger.propagate = False

_DATABASE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _record_error(request: Request, status_code: int, exc: BaseException, message: str) -> str | None:
    """Store a 5xx for the admin System Errors page; returns the request id."""
    request_id = request_id_from_scope(request.scope)
    error_monitor.record_error(
        method=request.method,
        path=request.url.path,
        status_code=status_code,
        error_type=type(exc).__name__,
        message=message,
        request_id=request_id,
        user_id=error_monitor.user_id_from_authorization(request.headers.get("authorization")),
    )
    return request_id


def _handle_db_error(request: Request, exc: Exception) -> JSONResponse:
    """Return a clean 503 for database connectivity / operational failures.

    Database unavailability (missing server, missing database, connection
    refused, credentials, etc.) is an environmental condition, not a bug in
    the request. Logging the full traceback is important for operators, while
    the response must never leak ORM/DB internals.
    """
    logger.error("Database connectivity/operational error on %s", request.url, exc_info=exc)
    # The recorded message is the exception class only: SQLAlchemy messages
    # quote SQL and bound parameters, which may contain user data.
    _record_error(request, 503, exc, "Database error")
    return JSONResponse(
        status_code=503,
        content={"detail": "The service is temporarily unavailable. Try again later."},
    )


async def _handle_http_exception(request: Request, exc: StarletteHTTPException) -> Response:
    """Record deliberate 5xx responses (e.g. AI provider outages), then answer as usual."""
    if exc.status_code >= 500:
        # Sync DB write: keep it off the event loop.
        await run_in_threadpool(_record_error, request, exc.status_code, exc, str(exc.detail))
    return await http_exception_handler(request, exc)


async def _handle_email_verification_required(
    request: Request, exc: EmailVerificationRequiredError
) -> JSONResponse:
    """Answer a panel request from an unverified account with a coded 403.

    The ``code`` lets the frontend show the "verify your email" UI instead of a
    generic Forbidden message.
    """
    return JSONResponse(
        status_code=403,
        content={"detail": str(exc), "code": EMAIL_VERIFICATION_REQUIRED},
    )


async def _handle_password_required(request: Request, exc: PasswordRequiredError) -> JSONResponse:
    """Ask the frontend for a password before an email confirmation (coded 409)."""
    return JSONResponse(status_code=409, content={"detail": str(exc), "code": PASSWORD_REQUIRED})


def _report_unhandled_error(scope: MutableMapping[str, Any], exc: Exception) -> None:
    """Store an unhandled exception (called by RequestContextMiddleware)."""
    _record_error(Request(scope), 500, exc, str(exc))


def _handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    """Last-resort response for unhandled exceptions (non-DEBUG mode).

    The traceback goes to the server log only; the client gets a generic
    message plus the request id to quote when reporting the problem. The error
    itself was already recorded by RequestContextMiddleware. Starlette
    re-raises the exception after this response, so it is still logged by the
    server (and surfaced by the test client).
    """
    request_id = request_id_from_scope(request.scope)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "request_id": request_id},
        headers={REQUEST_ID_HEADER: request_id} if request_id else None,
    )


def _ensure_database() -> None:
    """Create the target database and tables if they do not exist yet.

    MVP bootstrap until the initial Alembic migration is introduced:
    without this a fresh machine gets 'database "resume_analyzer" does
    not exist' and every request fails with a 503.
    """
    from sqlalchemy import text

    database_name = engine.url.database
    if not database_name:
        raise RuntimeError("DATABASE_URL must include a database name")

    if not _DATABASE_NAME_RE.fullmatch(database_name):
        raise RuntimeError(
            "Automatic database creation only supports simple database names "
            "containing letters, numbers, and underscores."
        )

    admin_url = engine.url.set(database="postgres")
    try:
        raw = engine.raw_connection()
        raw.close()
        return  # Database reachable — tables are created below.
    except Exception:  # noqa: BLE001 — raw_connection() raises the raw DBAPI error
        logger.warning("Database %r unreachable, attempting to create it", engine.url.database)

    # Connect to the maintenance database and create the target database.
    try:
        from sqlalchemy import create_engine

        admin_engine = create_engine(admin_url, pool_pre_ping=True)
        try:
            with admin_engine.connect() as conn:
                conn.execution_options(isolation_level="AUTOCOMMIT")
                conn.execute(text(f'CREATE DATABASE "{database_name}"'))
        finally:
            admin_engine.dispose()
        logger.info("Created database %r", database_name)
    except SQLAlchemyError as exc:
        if _is_duplicate_database(exc):
            # Another API worker process (WEB_CONCURRENCY) created it first.
            logger.info("Database %r was created by another process", database_name)
            return
        logger.exception("Could not create database %r", database_name)
        raise RuntimeError(
            f"Database {database_name!r} is unreachable and could not be created. "
            "Check that PostgreSQL is running, credentials are correct, and the "
            "maintenance/template databases are healthy. If PostgreSQL reports a "
            "collation version mismatch, run `ALTER DATABASE postgres REFRESH "
            "COLLATION VERSION;` and `ALTER DATABASE template1 REFRESH COLLATION "
            "VERSION;` as a database superuser."
        ) from exc


def _is_duplicate_database(exc: SQLAlchemyError) -> bool:
    """True for PostgreSQL's "database already exists" (SQLSTATE 42P04)."""
    orig = getattr(exc, "orig", None)
    # psycopg 3 calls it ``sqlstate``, psycopg2 ``pgcode``.
    return "42P04" in (getattr(orig, "sqlstate", None), getattr(orig, "pgcode", None))


#: Serializes the startup steps that write (schema, configured superuser,
#: cleanup) when several API worker processes (``WEB_CONCURRENCY``) start at
#: once. Without it two workers could both create the superuser and one would
#: die on the unique email.
STARTUP_LOCK_KEY = 0x52_41_53_54  # "RAST": Resume Analyzer STartup


@contextmanager
def startup_lock() -> Iterator[None]:
    """Hold a PostgreSQL advisory lock shared by every API process."""
    with engine.connect() as conn:
        conn.execute(text("SELECT pg_advisory_lock(:key)"), {"key": STARTUP_LOCK_KEY})
        conn.commit()
        try:
            yield
        finally:
            try:
                conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": STARTUP_LOCK_KEY})
                conn.commit()
            except SQLAlchemyError:
                # The lock ends with the session: never return it to the pool.
                logger.warning("Could not release the startup lock; dropping the connection", exc_info=True)
                conn.invalidate()


class InsecureConfigurationError(RuntimeError):
    """The process would serve production traffic with an unsafe setting."""


WEAK_SECRET_KEYS = {"", "change-me-in-production", "dev-secret-change-me"}


def _check_insecure_configuration() -> None:
    """Refuse to serve production traffic with a forgeable signing key.

    SECRET_KEY signs every session token: empty, a known default or a short
    key lets anyone mint a valid token for any account. With DEBUG on (local
    development) this is only logged; with DEBUG off the API does not start.
    Only variable *names* are logged, never a secret value.

    Raises:
        InsecureConfigurationError: DEBUG is off and SECRET_KEY is weak.
    """
    if settings.SECRET_KEY in WEAK_SECRET_KEYS or len(settings.SECRET_KEY) < 32:
        if settings.DEBUG:
            logger.info(
                "SECRET_KEY is a development value; set a strong random value for production."
            )
        else:
            raise InsecureConfigurationError(
                "SECRET_KEY is missing, a known default, or shorter than 32 characters "
                "while DEBUG is off. Set a strong random SECRET_KEY, for example "
                "`python -c \"import secrets; print(secrets.token_urlsafe(48))\"`."
            )
    # Stored CVs are personal data: in production they are always encrypted.
    try:
        keyring = Keyring.from_settings()
    except StorageConfigurationError as exc:
        raise InsecureConfigurationError(str(exc)) from None
    if keyring.current is None:
        if settings.DEBUG:
            logger.info("FILE_ENCRYPTION_KEY is not set; uploaded files are stored unencrypted.")
        else:
            raise InsecureConfigurationError(
                "FILE_ENCRYPTION_KEY is missing while DEBUG is off: uploaded CVs would be "
                "stored unencrypted. Set a 32-byte url-safe base64 key, for example "
                "`python -c \"import base64,secrets;print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())\"`."
            )
    if settings.DEBUG:
        logger.info("DEBUG is enabled; disable it in production.")


def _warn_if_sandbox_sender() -> None:
    """Warn when the Resend sandbox sender is still configured.

    ``onboarding@resend.dev`` only delivers to the address that owns the Resend
    account, so any other recipient is rejected with a 403. A verified custom
    domain is required for real users.
    """
    if settings.EMAIL_FROM.strip().lower().endswith("@resend.dev"):
        logger.warning(
            "EMAIL_FROM still uses the Resend sandbox sender (@resend.dev). "
            "It can only deliver to your own Resend account address. Verify a "
            "domain (e.g. yollab.uz) and set EMAIL_FROM to a sender on it."
        )


def _cleanup_expired_pending() -> None:
    """Best-effort purge of old pending registrations at startup.

    Keeps ``pending_registrations`` from growing unbounded. A failure here must
    never stop the API from starting.
    """
    from app.services.auth import cleanup_expired_pending

    db = SessionLocal()
    try:
        removed = cleanup_expired_pending(db)
        if removed:
            logger.info("Purged %s expired/consumed pending registration(s)", removed)
    except Exception:  # noqa: BLE001 — startup must not fail on housekeeping
        logger.warning("Pending-registration cleanup failed", exc_info=True)
    finally:
        db.close()


def _prepare_schema_and_seed_superuser() -> None:
    """Bring the schema to this code's revision, then ensure the configured superuser.

    ``prepare_schema`` creates a fresh database or applies pending Alembic
    migrations (see ``app.core.migrations`` for why a bare ``create_all`` is
    not enough). See ``app.services.admin.users.ensure_configured_superuser``
    for exactly what the ``SUPERUSER_*`` settings do.
    """
    prepare_schema(engine, auto_migrate=settings.DB_AUTO_MIGRATE)

    if not settings.SUPERUSER_EMAIL:
        return

    from app.services.admin.users import ensure_configured_superuser

    db = SessionLocal()
    try:
        ensure_configured_superuser(
            db,
            email=settings.SUPERUSER_EMAIL,
            password=settings.SUPERUSER_PASSWORD,
            full_name=settings.SUPERUSER_FULL_NAME,
        )
    finally:
        db.close()


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        init_sentry()
        _check_insecure_configuration()
        _warn_if_sandbox_sender()
        _ensure_database()
        with startup_lock():
            _prepare_schema_and_seed_superuser()
            _cleanup_expired_pending()
        yield
        await close_ai_client()
        mark_metrics_process_dead()

    app = FastAPI(
        title=settings.APP_NAME,
        debug=settings.DEBUG,
        lifespan=lifespan,
    )

    # The Vite dev server (http://localhost:5173) talks to this API from a
    # different origin, so the browser sends a CORS preflight (OPTIONS) before
    # every JSON POST. Allow that origin so preflight requests succeed and the
    # real request is actually sent. Additional origins can be added via the
    # BACKEND_CORS_ORIGINS environment variable (comma-separated).
    cors_origins = [
        origin.strip()
        for origin in settings.BACKEND_CORS_ORIGINS.split(",")
        if origin.strip()
    ]
    # Inside CORS (added before it), so its Set-Cookie rides on responses
    # that still get the CORS headers. See app.core.refresh_cookie.
    app.add_middleware(RefreshCookieMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        # X-Request-ID: the id the frontend can show next to an error message.
        # Retry-After: how long a rate-limited (429) client should wait, so a
        # batch upload can pause and resume instead of failing.
        expose_headers=["X-Request-ID", "Retry-After"],
    )

    # Turn database connectivity/operational failures into a clean 503
    # (with the exception still logged server-side) instead of a 500 that
    # leaks a stack trace / connection internals.
    app.add_exception_handler(SQLAlchemyError, _handle_db_error)
    # Starlette types handlers as taking any Exception; each one here is
    # registered for (and only called with) its own exception class.
    app.add_exception_handler(
        EmailVerificationRequiredError, _handle_email_verification_required  # type: ignore[arg-type]
    )
    app.add_exception_handler(PasswordRequiredError, _handle_password_required)  # type: ignore[arg-type]
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, _handle_unexpected_error)

    # Added last so it wraps everything above: every response (including
    # CORS preflights and errors) carries an X-Request-ID.
    app.add_middleware(RequestContextMiddleware, on_unhandled_error=_report_unhandled_error)

    # Prometheus metrics middleware to track HTTP requests and latency
    if settings.PROMETHEUS_METRICS_ENABLED:
        app.add_middleware(PrometheusMiddleware)

    app.include_router(auth.router, prefix=f"{settings.API_PREFIX}/auth", tags=["auth"])
    app.include_router(users.router, prefix=f"{settings.API_PREFIX}/users", tags=["users"])
    app.include_router(jobs.router, prefix=f"{settings.API_PREFIX}/jobs", tags=["jobs"])
    app.include_router(
        job_drafts.router, prefix=f"{settings.API_PREFIX}/job-drafts", tags=["jobs"]
    )
    # /api/applications is served by four routers, in the order the routes
    # were declared before the split (see app.routers.applications).
    for applications_router in (
        applications.router,
        application_cv.router,
        application_batches.router,
        application_comparisons.router,
    ):
        app.include_router(
            applications_router, prefix=f"{settings.API_PREFIX}/applications", tags=["applications"]
        )
    app.include_router(
        public.router, prefix=f"{settings.API_PREFIX}", tags=["public"]
    )
    app.include_router(
        dashboard.router,
        prefix=f"{settings.API_PREFIX}/dashboard",
        tags=["dashboard"],
    )
    app.include_router(
        interviews.router,
        prefix=f"{settings.API_PREFIX}/interviews",
        tags=["interviews"],
    )
    app.include_router(
        notifications.router,
        prefix=f"{settings.API_PREFIX}/notifications",
        tags=["notifications"],
    )
    app.include_router(
        exports.router,
        prefix=f"{settings.API_PREFIX}",
        tags=["exports"],
    )
    # Links in candidate notification emails (signed tokens) and the Resend
    # webhook that reports bounces (see routers/candidate_email.py).
    app.include_router(
        candidate_email.router,
        prefix=f"{settings.API_PREFIX}/public/candidate-email",
        tags=["candidate emails"],
    )
    app.include_router(
        candidate_email.webhook_router,
        prefix=f"{settings.API_PREFIX}/webhooks",
        tags=["webhooks"],
    )
    # Candidate Portal: separate identity and tokens (see routers/candidate.py).
    app.include_router(
        candidate.router,
        prefix=f"{settings.API_PREFIX}/candidate",
        tags=["candidate portal"],
    )
    app.include_router(
        admin.router,
        prefix=f"{settings.API_PREFIX}/admin",
        tags=["admin (superuser only)"],
    )
    app.include_router(
        telegram.router,
        prefix=f"{settings.API_PREFIX}/telegram",
        tags=["telegram"],
    )
    app.include_router(
        translations.router,
        prefix=f"{settings.API_PREFIX}/translations",
        tags=["translations"],
    )
    # Help Center support chat: requester sides and the admin inbox.
    app.include_router(
        support.hr_router, prefix=f"{settings.API_PREFIX}/support", tags=["support"]
    )
    app.include_router(
        support.candidate_router,
        prefix=f"{settings.API_PREFIX}/candidate/support",
        tags=["support"],
    )
    app.include_router(
        support.admin_router,
        prefix=f"{settings.API_PREFIX}/admin/support",
        tags=["support", "admin (superuser only)"],
    )
    app.include_router(
        support.admin_stream_router,
        prefix=f"{settings.API_PREFIX}/admin/support",
        tags=["support", "admin (superuser only)"],
    )

    # Profile images (storage folder "profile") are public under their
    # unguessable server-generated names. Only that folder is: candidates' CVs
    # are served exclusively through the authenticated
    # GET /api/applications/{id}/resume.
    @app.get("/uploads/profile/{name}", include_in_schema=False)
    def profile_image(name: str) -> Response:
        from app.services.profile import load_profile_image

        image = load_profile_image(name)
        if image is None:
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        content, media_type = image
        return Response(
            content=content,
            media_type=media_type,
            headers={
                # The name never changes for other content.
                "Cache-Control": "public, max-age=86400, immutable",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get("/health/liveness", tags=["health"])
    @app.get("/health", tags=["health"])
    def liveness_check() -> dict:
        """Liveness probe indicating process is running and responding."""
        return {"status": "ok", "service": "api"}

    @app.get("/health/readiness", tags=["health"])
    def readiness_check() -> JSONResponse:
        """Readiness probe indicating if the instance can safely receive traffic."""
        checks: dict[str, str] = {}
        all_ready = True

        # 1. PostgreSQL connectivity
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1;"))
            checks["database"] = "ok"
        except Exception as exc:  # noqa: BLE001 -- any failure means not ready
            logger.warning("Readiness probe database check failed: %s", exc)
            checks["database"] = "unhealthy"
            all_ready = False

        # 2. Redis & Celery broker connectivity
        try:
            broker_health = check_celery_broker_health()
            if broker_health.get("status") == "ok":
                checks["broker"] = "ok"
            else:
                checks["broker"] = "unhealthy"
                all_ready = False
        except Exception as exc:  # noqa: BLE001 -- any failure means not ready
            logger.warning("Readiness probe broker check failed: %s", exc)
            checks["broker"] = "unhealthy"
            all_ready = False

        # 3. File storage (upload directory writable / bucket reachable)
        try:
            get_file_storage().probe()
            checks["storage"] = "ok"
        except Exception as exc:  # noqa: BLE001 -- any failure means not ready
            logger.warning("Readiness probe storage check failed: %s", exc)
            checks["storage"] = "unhealthy"
            all_ready = False

        status_code = 200 if all_ready else 503
        return JSONResponse(
            status_code=status_code,
            content={
                "status": "ready" if all_ready else "unready",
                "checks": checks,
            },
        )

    if settings.PROMETHEUS_METRICS_ENABLED:
        @app.get("/metrics", tags=["monitoring"], include_in_schema=False)
        def metrics_endpoint() -> Response:
            """Prometheus-compatible operational metrics exposition."""
            return metrics_endpoint_response()

    return app


app = create_app()
