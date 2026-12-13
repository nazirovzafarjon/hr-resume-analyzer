"""Which AI provider, key and model an HR user's AI operations use.

This is the single gateway for AI credentials: every AI feature (vacancy
analysis, manual and background application analysis, Auto Analyze batches)
calls :func:`resolve_for_user` with the owning user's id, and the analyzers
refuse to run without the config it returns.

Resolution rule (the single place it lives):

0. While ``USER_AI_CONFIG_ENABLED`` is false (own providers are "coming
   soon") saved custom configurations are ignored: rule 3 applies to all.
1. The user has an active custom configuration (Settings -> "AI provider")
   -> their provider, their decrypted key and their model. Always, whatever
   ``REQUIRE_USER_AI_CONFIG`` says, and never mixed with platform values.
2. Otherwise, with ``REQUIRE_USER_AI_CONFIG=true`` (the default) and
   ``USER_AI_CONFIG_ENABLED=true`` ->
   :class:`AIConfigurationRequiredError`, pointing the user to Settings.
3. Otherwise (``REQUIRE_USER_AI_CONFIG=false``) -> the platform provider from
   the environment (``settings.ai_provider_config()``).

A broken custom configuration (for example a key that can no longer be
decrypted) raises instead of falling back: users must never silently spend
the platform's quota when they chose their own key.

The configuration is read from the database on every call and the decrypted
key lives only in the returned dict for that call, so a change or removal in
Settings applies to the very next AI request and nothing is cached across
users.

The returned dict has the same shape as ``settings.ai_provider_config()`` plus
``source`` ("custom"/"default"), so the analyzers and their shared
retry/backoff code work unchanged.
"""

import logging
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.config import AI_PROVIDER_BASE_URLS, settings
from app.core.database import release_connection
from app.core.encryption import (
    DecryptionError,
    EncryptionUnavailableError,
    decrypt_secret,
    encrypt_secret,
    encryption_available,
)
from app.core.url_security import UnsafeURLError, validate_base_url
from app.crud import ai_provider_config as config_crud
from app.models.ai_analysis_run import AIAnalysisRun
from app.models.ai_provider_config import UserAIProviderConfig
from app.schemas.ai_provider import (
    AIProviderConfigResponse,
    AIProviderConfigUpdate,
    AIProviderTestRequest,
    AIProviderTestResult,
    AIUsageQuota,
    AIUsageResponse,
)
from app.services.ai.errors import AIProviderAuthError, AIServiceError
from app.services.ai.transport import (
    _build_endpoint_url,
    _build_headers,
    _build_payload,
    _get_client,
    _make_request_with_retry,
)

logger = logging.getLogger(__name__)

#: Shown when a custom key exists but cannot be used.
CUSTOM_KEY_UNREADABLE = (
    "Your saved AI provider key can't be used. Re-enter it in Settings."
)
#: Shown when the user's own provider rejects their key during an analysis.
CUSTOM_KEY_REJECTED = (
    "Your AI provider rejected the API key. Check it in Settings."
)

#: Shown when AI needs the user's own configuration and there is none.
AI_NOT_CONFIGURED = (
    "AI is not set up for your account yet. Add your AI provider, API key and "
    "model in Settings → AI provider."
)

TEST_OK = "Connection successful."
TEST_REJECTED = "The AI provider rejected the credentials."
TEST_MODEL_UNAVAILABLE = "The model ID was not accepted by the provider."
TEST_EMBEDDING_MODEL = (
    "This is an embedding model: it turns text into numbers and cannot write "
    "answers. Choose a chat (text generation) model instead."
)
TEST_UNREACHABLE = "Unable to connect with the provided configuration."
#: Prefix of the provider's own explanation in a failed test.
TEST_PROVIDER_SAID = "Provider's response:"


class AIConfigurationRequiredError(AIServiceError):
    """The user has no AI configuration and the platform fallback is off.

    Raised before any provider call or state change, so nothing is marked as
    failed and nothing is recorded as an AI attempt.
    """

    def __init__(self) -> None:
        super().__init__(AI_NOT_CONFIGURED, status_code=400)


class AIProviderSettingsError(Exception):
    """A Settings request that cannot be fulfilled (safe message)."""

    def __init__(self, message: str, status_code: int = 422) -> None:
        self.message = message
        self.status_code = status_code
        super().__init__(message)


#: Shown when someone tries to connect their own provider while it is off.
OWN_PROVIDER_UNAVAILABLE = (
    "Connecting your own AI provider is not available yet. YolLab's built-in AI "
    "is used for now."
)


def _ensure_user_config_enabled() -> None:
    """Refuse (403) saving or testing own credentials while the feature is off.

    Enforced on the server, not only hidden in the UI, so a direct API call
    cannot connect an own key (and so escape the free-tier limits).
    """
    if not settings.USER_AI_CONFIG_ENABLED:
        raise AIProviderSettingsError(OWN_PROVIDER_UNAVAILABLE, status_code=403)


def _custom_config(
    provider: str, api_key: str, model_id: str, base_url: str | None = None
) -> dict[str, Any]:
    """Provider config for a user's credentials, on top of platform defaults.

    Only provider, key, model and base URL come from the user; retries,
    timeouts, attribution headers and content limits stay platform-controlled.
    """
    cfg = settings.ai_provider_config()
    cfg.update(
        provider=provider,
        api_key=api_key,
        model=model_id,
    )
    if provider == "generic":
        cfg["base_url"] = (base_url or "").rstrip("/")
    else:
        cfg["base_url"] = AI_PROVIDER_BASE_URLS.get(provider, "")
    return cfg


def resolve_for_user(db: Session, user_id: int) -> dict[str, Any]:
    """Return the provider config for AI work on ``user_id``'s data.

    Raises:
        AIConfigurationRequiredError: No configuration and the platform
            fallback is disabled (``REQUIRE_USER_AI_CONFIG``).
        AIServiceError: The user's custom key exists but cannot be decrypted.
    """
    config = config_crud.get_config(db, user_id) if settings.USER_AI_CONFIG_ENABLED else None
    if config is None or not config.is_active:
        if settings.user_ai_config_required:
            logger.info("AI configuration required but missing: user_id=%s", user_id)
            raise AIConfigurationRequiredError()
        cfg = settings.ai_provider_config()
        cfg["source"] = "default"
        return cfg

    try:
        api_key = decrypt_secret(config.api_key_encrypted)
    except (DecryptionError, EncryptionUnavailableError):
        logger.error(
            "Custom AI provider key could not be decrypted: user_id=%s provider=%s",
            user_id,
            config.provider,
        )
        raise AIServiceError(CUSTOM_KEY_UNREADABLE, status_code=502) from None

    if config.provider == "generic":
        if not config.base_url or not config.base_url.strip():
            logger.error("Generic AI provider has no base_url: user_id=%s", user_id)
            raise AIServiceError("Custom AI provider base URL is missing.", status_code=502)
        try:
            validate_base_url(config.base_url, for_save=False)
        except UnsafeURLError as exc:
            logger.error(
                "Custom AI provider base URL failed validation at request time: user_id=%s error=%s",
                user_id,
                exc,
            )
            raise AIServiceError(f"Configured AI provider base URL is unsafe or unreachable: {exc}", status_code=502)

    cfg = _custom_config(config.provider, api_key, config.model_id, config.base_url)
    cfg["source"] = "custom"
    logger.debug(
        "Using custom AI provider: user_id=%s provider=%s model=%s",
        user_id,
        config.provider,
        config.model_id,
    )
    return cfg


# ---------------------------------------------------------------------------
# Monthly limits on the platform provider (free tier)
# ---------------------------------------------------------------------------

#: In-flight vacancy analysis reservation timeout (seconds) so a crashed
#: process never holds a monthly AI job slot permanently.
STALE_VACANCY_ANALYSIS_SECONDS = 180


class AIMonthlyLimitError(AIServiceError):
    """The user used up this month's free AI quota on the platform provider."""

    def __init__(self, limit: int, *, message: str | None = None) -> None:
        super().__init__(
            message
            or (
                f"You've used all {limit} free AI CV checks for this month. They reset "
                "next month."
            ),
            status_code=429,
        )


class AIMonthlyJobLimitError(AIMonthlyLimitError):
    """The user used up this month's free AI job creations on the platform provider."""

    def __init__(self, limit: int) -> None:
        super().__init__(
            limit,
            message=(
                f"You've used all {limit} free AI job creations for this month. They "
                "reset next month."
            ),
        )


# Backwards-compatible alias for callers catching the old name.
AIDailyLimitError = AIMonthlyLimitError


def platform_cv_limit() -> int | None:
    """Monthly CV-analysis limit on the platform key, ``None`` when unlimited."""
    return settings.PLATFORM_AI_MONTHLY_CV_LIMIT or None


def platform_job_limit() -> int | None:
    """Monthly AI job-creation limit on the platform key, ``None`` when unlimited."""
    return settings.PLATFORM_AI_MONTHLY_JOB_LIMIT or None


def _ensure_utc(dt: datetime) -> datetime:
    """Normalize a naive or offset-aware datetime to UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _server_now_utc(db: Session) -> datetime:
    """Authoritative server UTC time (from PostgreSQL when available).

    Client device clocks, browser headers, and local timezones are never used.
    """
    if db.get_bind().dialect.name == "postgresql":
        db_now = db.scalar(select(func.now()))
        if isinstance(db_now, datetime):
            return _ensure_utc(db_now)
    return datetime.now(timezone.utc)


def _effective_now_utc(db: Session, user_id: int) -> datetime:
    """Server UTC time with a per-user monotonic high-watermark against clock rollback.

    If a server/host clock was ever rolled backward past an already-recorded
    platform run for ``user_id``, keep the latest recorded timestamp so rolling
    a clock back can never reopen an earlier month's quota.
    """
    now_utc = _server_now_utc(db)
    latest_run = db.scalar(
        select(func.max(AIAnalysisRun.created_at)).where(
            AIAnalysisRun.owner_id == user_id,
            AIAnalysisRun.source == "default",
        )
    )
    if isinstance(latest_run, datetime):
        latest_utc = _ensure_utc(latest_run)
        if latest_utc > now_utc:
            return latest_utc
    return now_utc


def _month_bounds_utc(db: Session, user_id: int) -> tuple[datetime, datetime]:
    """Start and end (exclusive, UTC) of the current calendar month in server TZ."""
    try:
        tz: tzinfo = ZoneInfo(settings.PLATFORM_AI_LIMIT_TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError):
        tz = timezone.utc
    local_now = _effective_now_utc(db, user_id).astimezone(tz)
    month_start_local = local_now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if month_start_local.month == 12:
        next_month_local = month_start_local.replace(year=month_start_local.year + 1, month=1)
    else:
        next_month_local = month_start_local.replace(month=month_start_local.month + 1)
    return month_start_local.astimezone(timezone.utc), next_month_local.astimezone(timezone.utc)


#: The monthly CV quota is counted in half-units, so an HR CV upload can cost
#: half a check: a full CV check takes 2 units, reading an uploaded CV into a
#: draft takes 1. The settings and messages still speak in checks
#: (``units / 2``, e.g. "19.5 of 20"). Billing only has to change where the
#: limit comes from; these costs stay.
CV_CHECK_UNITS = 2
CV_PARSE_UNITS = 1

#: ``AIAnalysisRun.kind`` of the AI read of an HR-uploaded CV.
KIND_CV_PARSE = "cv_parse"

#: A CV parse "analyzing" for longer than this crashed, so it stops holding
#: quota (one AI request with a short answer; well past the request timeout).
STALE_CV_PARSE_SECONDS = 180


def _completed_cv_runs(db: Session, user_id: int) -> dict[str, int]:
    """This month's successful platform-key runs that use the CV quota, by kind."""
    month_start, _ = _month_bounds_utc(db, user_id)
    rows = db.execute(
        select(AIAnalysisRun.kind, func.count(AIAnalysisRun.id))
        .where(
            AIAnalysisRun.owner_id == user_id,
            AIAnalysisRun.kind.in_(("application", KIND_CV_PARSE)),
            AIAnalysisRun.source == "default",
            AIAnalysisRun.status == "completed",
            AIAnalysisRun.created_at >= month_start,
        )
        .group_by(AIAnalysisRun.kind)
    ).all()
    return {kind: int(count) for kind, count in rows}


def cv_units_used_this_month(db: Session, user_id: int) -> int:
    """Half-units of the CV quota used by successful runs this month.

    Failed attempts are not counted: a provider outage must not eat the quota.
    """
    runs = _completed_cv_runs(db, user_id)
    return runs.get("application", 0) * CV_CHECK_UNITS + runs.get(KIND_CV_PARSE, 0) * CV_PARSE_UNITS


def cv_checks_used_this_month(db: Session, user_id: int) -> float:
    """CV checks used this month with the platform key (0.5 per CV upload read)."""
    return cv_units_used_this_month(db, user_id) / CV_CHECK_UNITS


def cv_checks_in_flight(db: Session, user_id: int, *, exclude_application_id: int | None = None) -> int:
    """Analyses of ``user_id``'s applications that are running right now.

    They have not finished, so they are not in ``ai_analysis_runs`` yet, but
    each will use a check if it succeeds. A run "analyzing" for longer than a
    stuck run may last (``STALE_ANALYSIS_SECONDS``) is ignored, so a crashed
    worker does not hold a slot for the rest of the month.
    """
    # Imported here: application_analysis imports this module.
    from app.models.application import AnalysisStatus, Application
    from app.models.job import Job
    from app.services.application_analysis import STALE_ANALYSIS_SECONDS

    month_start, _ = _month_bounds_utc(db, user_id)
    now_utc = _server_now_utc(db)
    since = max(month_start, now_utc - timedelta(seconds=STALE_ANALYSIS_SECONDS))
    query = (
        select(func.count(Application.id))
        .join(Job, Application.job_id == Job.id)
        .where(
            Job.owner_id == user_id,
            Application.analysis_status == AnalysisStatus.ANALYZING,
            Application.analysis_started_at >= since,
        )
    )
    if exclude_application_id is not None:
        query = query.where(Application.id != exclude_application_id)
    return db.scalar(query) or 0


def cv_parses_in_flight(db: Session, user_id: int) -> int:
    """CV upload reads of ``user_id`` waiting for the AI right now."""
    month_start, _ = _month_bounds_utc(db, user_id)
    since = max(month_start, _server_now_utc(db) - timedelta(seconds=STALE_CV_PARSE_SECONDS))
    return db.scalar(
        select(func.count(AIAnalysisRun.id)).where(
            AIAnalysisRun.owner_id == user_id,
            AIAnalysisRun.kind == KIND_CV_PARSE,
            AIAnalysisRun.source == "default",
            AIAnalysisRun.status == "analyzing",
            AIAnalysisRun.created_at >= since,
        )
    ) or 0


def remaining_cv_units(
    db: Session, user_id: int, cfg: dict[str, Any], *, exclude_application_id: int | None = None
) -> int | None:
    """Half-units of the CV quota still free this month; ``None`` = unlimited.

    Finished runs and the ones still running both count, so parallel runs
    cannot together go past the limit.
    """
    limit = platform_cv_limit()
    if cfg.get("source") != "default" or limit is None:
        return None
    taken = (
        cv_units_used_this_month(db, user_id)
        + cv_checks_in_flight(db, user_id, exclude_application_id=exclude_application_id) * CV_CHECK_UNITS
        + cv_parses_in_flight(db, user_id) * CV_PARSE_UNITS
    )
    return max(limit * CV_CHECK_UNITS - taken, 0)


def remaining_cv_checks(
    db: Session, user_id: int, cfg: dict[str, Any], *, exclude_application_id: int | None = None
) -> int | None:
    """Full CV analyses ``user_id`` may still start this month; ``None`` = unlimited."""
    units = remaining_cv_units(db, user_id, cfg, exclude_application_id=exclude_application_id)
    return None if units is None else units // CV_CHECK_UNITS


def _half_left_message(limit: int) -> str:
    return (
        f"Only half of one of this month's {limit} free AI CV checks is left, and a "
        "full check needs a whole one. They reset next month."
    )


def ensure_cv_quota(
    db: Session, user_id: int, cfg: dict[str, Any], *, exclude_application_id: int | None = None
) -> None:
    """Raise :class:`AIMonthlyLimitError` when a full CV check no longer fits this month."""
    units = remaining_cv_units(db, user_id, cfg, exclude_application_id=exclude_application_id)
    if units is not None and units < CV_CHECK_UNITS:
        logger.info("Monthly platform AI CV limit reached: user_id=%s", user_id)
        limit = platform_cv_limit() or 0
        raise AIMonthlyLimitError(limit, message=_half_left_message(limit) if units else None)


#: Namespace of the per-user advisory lock taken while reserving a CV check.
_CV_QUOTA_LOCK = 4207
#: Namespace of the per-user advisory lock taken while reserving an AI job analysis.
_JOB_QUOTA_LOCK = 4208


def reserve_cv_check(db: Session, user_id: int, cfg: dict[str, Any], application: Any) -> None:
    """Check the monthly CV quota and mark ``application`` as analysing, atomically.

    Batch items run on several workers, and a click can land while
    auto-analysis runs: checking the quota and starting are one step under a
    per-user transaction lock (``pg_advisory_xact_lock``), so two workers can
    never both take the last free check. The commit releases the lock.
    Without a limit (own provider, or limit 0) nothing is locked.

    Raises:
        AIMonthlyLimitError: This month's checks are taken (the caller records
            why and commits, which also releases the lock).
    """
    if cfg.get("source") == "default" and platform_cv_limit() is not None:
        if db.get_bind().dialect.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(:ns, :uid)"), {"ns": _CV_QUOTA_LOCK, "uid": user_id})
        ensure_cv_quota(db, user_id, cfg, exclude_application_id=application.id)
    # Local import: the model module is light, this keeps the import order.
    from app.models.application import AnalysisStatus

    application.analysis_status = AnalysisStatus.ANALYZING
    application.analysis_started_at = _server_now_utc(db)
    application.analysis_error = None
    db.commit()


def reserve_cv_parse(
    db: Session, user_id: int, cfg: dict[str, Any], *, job_id: int | None = None
) -> AIAnalysisRun | None:
    """Reserve half a CV check for reading an uploaded CV, atomically.

    Same lock as :func:`reserve_cv_check` (both draw on one quota). Inserts an
    ``AIAnalysisRun(kind="cv_parse", status="analyzing")`` and commits before
    the AI call, so the lock is never held across it; the caller completes the
    run (charged) or fails / discards it (free). Returns ``None`` when nothing
    is limited (own provider, or no limit): the caller just records the run.

    Raises:
        AIMonthlyLimitError: Not even half a check is left this month.
    """
    limit = platform_cv_limit()
    if cfg.get("source") != "default" or limit is None:
        return None
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:ns, :uid)"), {"ns": _CV_QUOTA_LOCK, "uid": user_id})
    units = remaining_cv_units(db, user_id, cfg)
    if units is not None and units < CV_PARSE_UNITS:
        logger.info("Monthly platform AI CV limit reached (CV upload): user_id=%s", user_id)
        db.rollback()  # releases the lock
        raise AIMonthlyLimitError(limit)
    run = AIAnalysisRun(
        kind=KIND_CV_PARSE,
        status="analyzing",
        owner_id=user_id,
        job_id=job_id,
        provider=(cfg.get("provider") or None),
        model=(str(cfg.get("model") or "")[:200] or None),
        source="default",
        created_at=_server_now_utc(db),
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def job_analyses_used_this_month(db: Session, user_id: int) -> int:
    """Successful AI vacancy analyses run this month with the platform key."""
    month_start, _ = _month_bounds_utc(db, user_id)
    return db.scalar(
        select(func.count(AIAnalysisRun.id)).where(
            AIAnalysisRun.owner_id == user_id,
            AIAnalysisRun.kind == "vacancy",
            AIAnalysisRun.source == "default",
            AIAnalysisRun.status == "completed",
            AIAnalysisRun.created_at >= month_start,
        )
    ) or 0


def job_analyses_in_flight(db: Session, user_id: int, *, exclude_run_id: int | None = None) -> int:
    """In-flight AI vacancy analyses currently holding a monthly slot."""
    month_start, _ = _month_bounds_utc(db, user_id)
    now_utc = _server_now_utc(db)
    since = max(month_start, now_utc - timedelta(seconds=STALE_VACANCY_ANALYSIS_SECONDS))
    query = select(func.count(AIAnalysisRun.id)).where(
        AIAnalysisRun.owner_id == user_id,
        AIAnalysisRun.kind == "vacancy",
        AIAnalysisRun.source == "default",
        AIAnalysisRun.status == "analyzing",
        AIAnalysisRun.created_at >= since,
    )
    if exclude_run_id is not None:
        query = query.where(AIAnalysisRun.id != exclude_run_id)
    return db.scalar(query) or 0


def remaining_job_analyses(
    db: Session, user_id: int, cfg: dict[str, Any], *, exclude_run_id: int | None = None
) -> int | None:
    """AI job analyses ``user_id`` may still start this month; ``None`` = unlimited."""
    limit = platform_job_limit()
    if cfg.get("source") != "default" or limit is None:
        return None
    taken = job_analyses_used_this_month(db, user_id) + job_analyses_in_flight(
        db, user_id, exclude_run_id=exclude_run_id
    )
    return max(limit - taken, 0)


def ensure_job_quota(
    db: Session, user_id: int, cfg: dict[str, Any], *, exclude_run_id: int | None = None
) -> None:
    """Raise :class:`AIMonthlyJobLimitError` when this month's free AI jobs are used up."""
    if remaining_job_analyses(db, user_id, cfg, exclude_run_id=exclude_run_id) == 0:
        logger.info("Monthly platform AI job limit reached: user_id=%s", user_id)
        raise AIMonthlyJobLimitError(platform_job_limit() or 0)


def reserve_job_analysis(db: Session, user_id: int, cfg: dict[str, Any]) -> AIAnalysisRun | None:
    """Check the monthly AI job quota and reserve an in-flight run atomically.

    When on a limited platform tier, inserts an ``AIAnalysisRun(status="analyzing")``
    under a per-user advisory lock and commits right away so parallel requests
    cannot race past the limit and the DB lock is never held across the HTTP call.
    """
    if cfg.get("source") != "default" or platform_job_limit() is None:
        return None
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:ns, :uid)"), {"ns": _JOB_QUOTA_LOCK, "uid": user_id})
    ensure_job_quota(db, user_id, cfg)
    run = AIAnalysisRun(
        kind="vacancy",
        status="analyzing",
        owner_id=user_id,
        provider=(cfg.get("provider") or None),
        model=(str(cfg.get("model") or "")[:200] or None),
        source="default",
        created_at=_server_now_utc(db),
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def safe_error_for(cfg: dict[str, Any], exc: AIServiceError) -> AIServiceError:
    """Point a custom-key auth failure at Settings instead of "contact admin".

    The provider's own reason (expired, revoked or mistyped key, no credit)
    is kept: it is the user's own key, and a key that worked an hour ago and
    is now "rejected" with no reason looks like a bug in the app.
    """
    if cfg.get("source") == "custom" and isinstance(exc, AIProviderAuthError):
        message = _with_provider_reason(
            CUSTOM_KEY_REJECTED, exc.provider_reason, cfg.get("api_key") or ""
        )
        return AIServiceError(message, status_code=502)
    return exc


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


def _masked(config: UserAIProviderConfig) -> str:
    return f"••••••••{config.api_key_last4}"


def get_status(db: Session, user_id: int) -> AIProviderConfigResponse:
    """Settings view of the user's provider (reads no secrets)."""
    config = config_crud.get_config(db, user_id)
    # While own providers are switched off a saved key is ignored everywhere.
    active = settings.USER_AI_CONFIG_ENABLED and config is not None and config.is_active
    # The free tier only applies while the platform provider is in use.
    on_platform = not active and not settings.user_ai_config_required
    cv_limit = platform_cv_limit() if on_platform else None
    job_limit = platform_job_limit() if on_platform else None
    resets_at = _month_bounds_utc(db, user_id)[1] if (cv_limit or job_limit) else None
    return AIProviderConfigResponse(
        monthly_cv_limit=cv_limit,
        cv_checks_used_this_month=cv_checks_used_this_month(db, user_id) if cv_limit else 0,
        monthly_job_limit=job_limit,
        job_analyses_used_this_month=job_analyses_used_this_month(db, user_id) if job_limit else 0,
        quota_resets_at=resets_at,
        configured=config is not None,
        source="custom" if active else "default",
        provider=config.provider if config else None,
        model_id=config.model_id if config else None,
        masked_api_key=_masked(config) if config else None,
        updated_at=config.updated_at if config else None,
        can_save=encryption_available(),
        required=settings.user_ai_config_required,
        user_config_enabled=settings.USER_AI_CONFIG_ENABLED,
        supported_providers=list(AI_PROVIDER_BASE_URLS),
        base_url=config.base_url if config else None,
    )


def get_usage(db: Session, user_id: int) -> AIUsageResponse:
    """What the always-visible AI limit shows (reads no secrets, decrypts nothing).

    ``remaining`` counts finished and running runs, exactly as the quota
    checks before an AI call do, so a button the CRM disables at 0 matches
    what the server would refuse.
    """
    config = config_crud.get_config(db, user_id) if settings.USER_AI_CONFIG_ENABLED else None
    if config is not None and config.is_active:
        return AIUsageResponse(mode="custom")
    if settings.user_ai_config_required:
        return AIUsageResponse(mode="unavailable")

    platform = {"source": "default"}
    cv_limit = platform_cv_limit()
    job_limit = platform_job_limit()
    cv_checks = AIUsageQuota()
    if cv_limit is not None:
        units = remaining_cv_units(db, user_id, platform) or 0
        cv_checks = AIUsageQuota(
            limit=cv_limit,
            used=cv_checks_used_this_month(db, user_id),
            remaining=units / CV_CHECK_UNITS,
        )
    job_analyses = AIUsageQuota()
    if job_limit is not None:
        job_analyses = AIUsageQuota(
            limit=job_limit,
            used=job_analyses_used_this_month(db, user_id),
            remaining=remaining_job_analyses(db, user_id, platform),
        )
    limited = cv_limit is not None or job_limit is not None
    return AIUsageResponse(
        mode="platform",
        cv_checks=cv_checks,
        job_analyses=job_analyses,
        resets_at=_month_bounds_utc(db, user_id)[1] if limited else None,
        cv_check_cost=CV_CHECK_UNITS / CV_CHECK_UNITS,
        cv_upload_cost=CV_PARSE_UNITS / CV_CHECK_UNITS,
    )


def save_config(
    db: Session, user_id: int, payload: AIProviderConfigUpdate
) -> AIProviderConfigResponse:
    """Encrypt and store the user's provider settings.

    Raises:
        AIProviderSettingsError: No key given for a new/changed provider, or
            the server cannot encrypt keys.
    """
    _ensure_user_config_enabled()
    if not encryption_available():
        raise AIProviderSettingsError(
            "Custom AI providers are not enabled on this server.", status_code=503
        )

    existing = config_crud.get_config(db, user_id)
    if payload.provider == "generic":
        base_url_to_save = payload.base_url
        if base_url_to_save is None and existing and existing.provider == "generic":
            base_url_to_save = existing.base_url
        if not base_url_to_save or not base_url_to_save.strip():
            raise AIProviderSettingsError("A base URL is required for the Generic provider.", status_code=422)
        try:
            payload.base_url = validate_base_url(base_url_to_save, for_save=True)
        except UnsafeURLError as exc:
            raise AIProviderSettingsError(str(exc), status_code=422)
    else:
        # Switching/saving a standard provider clears any previous custom base_url.
        payload.base_url = ""

    if payload.api_key is None and (existing is None or existing.provider != payload.provider):
        # A key belongs to one provider: switching provider needs a new key.
        raise AIProviderSettingsError("Enter the API key for this provider.")

    encrypted = last4 = None
    if payload.api_key is not None:
        encrypted = encrypt_secret(payload.api_key)
        last4 = payload.api_key[-4:]

    config_crud.upsert_config(
        db,
        user_id,
        provider=payload.provider,
        model_id=payload.model_id,
        api_key_encrypted=encrypted,
        api_key_last4=last4,
        base_url=payload.base_url,
    )
    logger.info(
        "Custom AI provider saved: user_id=%s provider=%s model=%s key_changed=%s",
        user_id,
        payload.provider,
        payload.model_id,
        encrypted is not None,
    )
    return get_status(db, user_id)


def delete_config(db: Session, user_id: int) -> AIProviderConfigResponse:
    """Remove the user's provider; the platform provider is used again."""
    if config_crud.delete_config(db, user_id):
        logger.info("Custom AI provider removed: user_id=%s", user_id)
    return get_status(db, user_id)


def _rejected_model_message(provider_reason: str | None, api_key: str) -> str:
    """Failed-test message for a 400/404: what it usually means, plus why.

    400/404 almost always mean the model cannot be used (unknown ID, or a
    model of the wrong kind), and the provider's own text says which. The
    user is testing their own key, so they may see it.
    """
    reason = provider_reason or ""
    hint = TEST_EMBEDDING_MODEL if "embedding" in reason.lower() else TEST_MODEL_UNAVAILABLE
    return _with_provider_reason(hint, reason, api_key)


def _with_provider_reason(hint: str, provider_reason: str | None, api_key: str) -> str:
    """``hint`` followed by the provider's own explanation, when it gave one.

    The key itself is masked in case a provider ever echoes it back.
    """
    reason = provider_reason or ""
    if api_key:
        reason = reason.replace(api_key, "••••")
    reason = reason.strip()
    return f"{hint} {TEST_PROVIDER_SAID} {reason}" if reason else hint


async def test_connection(
    db: Session, user_id: int, payload: AIProviderTestRequest
) -> AIProviderTestResult:
    """Send one tiny request with the given credentials; never saves them.

    Without ``api_key`` the saved key is used (same provider only). Provider
    errors are reduced to a safe message; details are logged without secrets.
    Reading the saved settings (and the DNS check of a custom base URL) runs
    in the thread pool, and no pooled connection is held while the provider
    answers.
    """
    _ensure_user_config_enabled()
    prepared = await run_in_threadpool(_connection_test_config, db, user_id, payload)
    if isinstance(prepared, AIProviderTestResult):
        return prepared
    cfg = prepared
    api_key = cfg["api_key"]
    request_payload = _build_payload(
        cfg,
        'Reply with the JSON object {"ok": true}.',
        system_prompt="You are a connectivity check. Reply with JSON only.",
        max_tokens=20,
    )
    try:
        # Any successful (2xx) reply proves the key and model are usable.
        await _make_request_with_retry(
            _get_client(),
            "POST",
            _build_endpoint_url(cfg),
            json=request_payload,
            headers=_build_headers(cfg),
            cfg=cfg,
        )
    except AIProviderAuthError as exc:
        # The provider says why: expired, revoked or mistyped key, and so on.
        message = _with_provider_reason(TEST_REJECTED, exc.provider_reason, api_key)
        result = AIProviderTestResult(ok=False, message=message)
    except AIServiceError as exc:
        if exc.status_code in (400, 404):
            message = _rejected_model_message(exc.provider_reason, api_key)
        else:
            message = TEST_UNREACHABLE
        result = AIProviderTestResult(ok=False, message=message)
    else:
        result = AIProviderTestResult(ok=True, message=TEST_OK)

    logger.info(
        "AI provider connection test: user_id=%s provider=%s model=%s ok=%s",
        user_id,
        payload.provider,
        payload.model_id,
        result.ok,
    )
    return result


def _connection_test_config(
    db: Session, user_id: int, payload: AIProviderTestRequest
) -> dict[str, Any] | AIProviderTestResult:
    """The provider settings to test, or a ready answer (thread pool).

    Releases the connection, so the caller can await the provider without it.
    """
    try:
        return _resolve_connection_test_config(db, user_id, payload)
    finally:
        release_connection(db)


def _resolve_connection_test_config(
    db: Session, user_id: int, payload: AIProviderTestRequest
) -> dict[str, Any] | AIProviderTestResult:
    # Resolve / validate base_url for generic provider.
    base_url = payload.base_url
    if payload.provider == "generic":
        existing = config_crud.get_config(db, user_id)
        if base_url is None and existing and existing.provider == "generic":
            base_url = existing.base_url
        if not base_url or not base_url.strip():
            raise AIProviderSettingsError("Enter a base URL for this provider.", status_code=422)
        try:
            base_url = validate_base_url(base_url, for_save=True)
        except UnsafeURLError as exc:
            raise AIProviderSettingsError(str(exc), status_code=422)
    else:
        base_url = None

    api_key = payload.api_key
    if api_key is None:
        existing = config_crud.get_config(db, user_id)
        if existing is None or existing.provider != payload.provider:
            raise AIProviderSettingsError("Enter the API key to test.")
        try:
            api_key = decrypt_secret(existing.api_key_encrypted)
        except (DecryptionError, EncryptionUnavailableError):
            return AIProviderTestResult(ok=False, message=CUSTOM_KEY_UNREADABLE)

    cfg = _custom_config(payload.provider, api_key, payload.model_id, base_url)
    cfg["max_retries"] = 0  # a test should answer quickly, not back off
    return cfg
