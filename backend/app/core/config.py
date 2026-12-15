"""Application configuration loaded from environment variables.

Uses Pydantic Settings. Values can be provided through the `.env` file
or real environment variables.
"""

import os
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


#: Default API base URL of every supported AI provider. Also the list of
#: providers an HR user may pick for their own key in Settings.
#: ``generic`` has no default base URL: the user must supply one (validated
#: for SSRF safety) when configuring that provider.
AI_PROVIDER_BASE_URLS: dict[str, str] = {
    "openrouter": "https://openrouter.ai/api/v1",
    "groq": "https://api.groq.com/openai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/models",
    "openai": "https://api.openai.com/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "anthropic": "https://api.anthropic.com",
    "generic": "",
}


class Settings(BaseSettings):
    """Application settings."""

    # General
    APP_NAME: str = "YolLab API"
    DEBUG: bool = False
    API_PREFIX: str = "/api"

    # Security
    SECRET_KEY: str = "change-me-in-production"
    ALGORITHM: str = "HS256"
    # bcrypt work factor for newly hashed passwords (each +1 doubles the cost).
    # Keep the default of 12 in every real deployment; the test suite lowers it
    # to the bcrypt minimum of 4 purely for speed. Existing hashes keep the cost
    # they were created with, so changing this never invalidates passwords.
    BCRYPT_ROUNDS: int = Field(default=12, ge=4, le=31)
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    # Refresh tokens live longer than access tokens and are only ever exchanged
    # at POST /api/auth/refresh (never accepted as an Authorization bearer).
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    # Short-lived, single-purpose token embedded in the password-reset link.
    PASSWORD_RESET_TOKEN_EXPIRE_MINUTES: int = 30
    # Lifetime of a registered email's 6-digit verification code. A code older
    # than this is rejected and the user must request a new one.
    EMAIL_VERIFICATION_CODE_EXPIRE_MINUTES: int = 10
    # Wrong-code attempts allowed per active code before it is invalidated.
    EMAIL_VERIFICATION_MAX_ATTEMPTS: int = 5
    # Minimum seconds between two verification codes for the same address.
    EMAIL_VERIFICATION_RESEND_COOLDOWN_SECONDS: int = 60
    # Maximum verification codes that may be issued for one address per hour.
    EMAIL_VERIFICATION_MAX_PER_HOUR: int = 5
    # Where rate-limit windows live (app.core.rate_limit): "redis" shares them
    # across every worker and instance (falls back to per-worker counting while
    # Redis is down); "memory" keeps them in process (tests, single process).
    RATE_LIMIT_BACKEND: Literal["redis", "memory"] = "redis"
    # Password sign-in brute-force guard (HR panel and candidate portal; see
    # app.services.login_throttle). Wrong passwords for one email within the
    # window lock that email (known or not, so nothing is enumerated); wrong
    # passwords from one IP across any emails lock that IP. Both answer 429
    # with Retry-After and unlock by themselves once the window passes.
    LOGIN_MAX_FAILURES_PER_ACCOUNT: int = Field(default=5, ge=1)
    LOGIN_MAX_FAILURES_PER_IP: int = Field(default=30, ge=1)
    LOGIN_FAILURE_WINDOW_SECONDS: int = Field(default=15 * 60, ge=1)
    # Base URL of the frontend, used to build the absolute reset link that is
    # emailed to the user (e.g. http://localhost:5173/reset-password?token=...).
    FRONTEND_BASE_URL: str = "http://localhost:5173"

    # Resend (transactional email — password reset delivery)
    # Secret API key from https://resend.com/api-keys. When it is empty the app
    # stays fully usable in development: reset links are written to the server
    # log instead of being emailed.
    RESEND_API_KEY: str = ""
    # Resend send-email endpoint. Only the end-to-end test stack changes it
    # (e2e/docker-compose.yml points it at a local mail catcher); production
    # keeps the default.
    RESEND_API_URL: str = "https://api.resend.com/emails"
    # Verified from-address. The `onboarding@resend.dev` sandbox sender ships
    # with every Resend account but may only deliver to the address the account
    # was registered with; use a verified custom domain for real users.
    EMAIL_FROM: str = "onboarding@resend.dev"
    # Delivery retry policy for the Resend REST API. Only transient failures
    # (HTTP 429/5xx or a network error) are retried; permanent 4xx rejections
    # (e.g. the sandbox 403 or an invalid key) fail immediately, because
    # retrying them can never succeed and only delays the response.
    EMAIL_MAX_RETRIES: int = 2
    # Base delay in seconds for the bounded exponential backoff between retries.
    EMAIL_RETRY_BASE_DELAY: float = 1.0
    # Longest single backoff wait honoured between email retries, in seconds.
    EMAIL_MAX_RETRY_WAIT: float = 10.0
    # Optional friendly sender name, rendered as ``EMAIL_FROM_NAME <EMAIL_FROM>``
    # (ignored when EMAIL_FROM already carries a display name).
    EMAIL_FROM_NAME: str = ""
    # Optional Reply-To address (e.g. support@…); omitted from the payload when
    # empty so Resend falls back to the From address.
    EMAIL_REPLY_TO: str = ""
    # Give the Resend API this long to answer before giving up, in seconds.
    # Kept short because registration sends synchronously inside the request.
    EMAIL_REQUEST_TIMEOUT: int = 10
    # Candidate notification emails (HR uploaded a CV): how many one HR user
    # may send in 24 hours, and how long the links in them work.
    CANDIDATE_EMAILS_PER_HR_PER_DAY: int = Field(default=100, ge=0, le=10000)
    # Emails about news on an application (shortlisted, interview, hired,
    # rejected): how long HR can still take a change back before the email
    # leaves, and how many one HR user's vacancies send in 24 hours (the rest
    # wait for the next day's room).
    CANDIDATE_UPDATE_EMAIL_DELAY_MINUTES: int = Field(default=15, ge=0, le=1440)
    CANDIDATE_UPDATE_EMAILS_PER_HR_PER_DAY: int = Field(default=300, ge=0, le=10000)
    CANDIDATE_TRACK_LINK_DAYS: int = Field(default=180, ge=1, le=730)
    CANDIDATE_OPTOUT_LINK_DAYS: int = Field(default=365, ge=1, le=1825)
    # Signing secret of the Resend webhook (``whsec_...``) that reports bounces
    # and spam complaints. Empty = the webhook endpoint is off (404).
    RESEND_WEBHOOK_SECRET: str = ""

    # Google OAuth 2.0 (Sign in with Google)
    # Client ID/secret from the Google Cloud Console. The redirect URI is the
    # frontend callback route the user lands back on after the consent screen
    # and must also be registered as an authorized redirect URI in the console.
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = "http://localhost:5173/oauth/callback"

    # Superuser seed (created on startup when set and no superuser exists yet)
    SUPERUSER_EMAIL: str = ""
    SUPERUSER_PASSWORD: str = ""
    SUPERUSER_FULL_NAME: str = "Administrator"

    # Database
    DATABASE_URL: str = (
        "postgresql://postgres:postgres@localhost:5432/resume_analyzer"
    )
    # Apply pending Alembic migrations at startup (under an advisory lock, so
    # several API processes cannot race). When False, the API refuses to
    # start on an out-of-date schema and asks for `alembic upgrade head`.
    DB_AUTO_MIGRATE: bool = True
    # Connection pool of each process (the API, every Celery child). The API
    # serves up to ~40 requests at once from its thread pool; SQLAlchemy's
    # default 5 + 10 ran out under the load test (loadtest/). A short
    # DB_POOL_TIMEOUT turns an exhausted pool into a quick 503 instead of a
    # half-minute stall. Keep pool_size + max_overflow, times the processes
    # that can be busy at once, under Postgres max_connections (default 100).
    DB_POOL_SIZE: int = Field(default=10, ge=1, le=100)
    DB_MAX_OVERFLOW: int = Field(default=10, ge=0, le=100)
    DB_POOL_TIMEOUT: float = Field(default=10.0, gt=0, le=60)
    # Recycle connections older than this (seconds), ahead of server or
    # proxy idle timeouts; pool_pre_ping still checks each one on checkout.
    DB_POOL_RECYCLE: int = Field(default=1800, ge=60)

    # CORS - comma-separated list of browser origins allowed to call this API.
    # Both Vite dev servers must be listed: the CRM (http://localhost:5173) and
    # the landing site (http://localhost:5174, for its public Contact form).
    BACKEND_CORS_ORIGINS: str = "http://localhost:5173,http://localhost:5174"

    # OpenRouter (AI provider for job vacancy analysis)
    # Get an API key at https://openrouter.ai/keys
    OPENROUTER_API_KEY: str = ""
    OPENROUTER_MODEL: str = "google/gemma-4-26b-a4b-it:free"
    # Site URL reported to OpenRouter for attribute tracking. Used as the
    # HTTP-Referer header value. Must be an absolute URL.
    OPENROUTER_REFERER: str = "http://localhost:8000"
    # Application title reported to OpenRouter in the X-Title header.
    OPENROUTER_APP_TITLE: str = "YolLab"
    # Maximum accepted length of vacancy_content passed to the AI provider.
    OPENROUTER_MAX_CONTENT_LENGTH: int = 50000
    # Maximum number of resume characters sent to the AI provider when an
    # application is analysed (job requirements + form answers + resume).
    # Longer resumes are truncated so the prompt stays inside the provider's
    # context window instead of failing the whole analysis.
    APPLICATION_RESUME_MAX_CHARS: int = 20000

    # Key that encrypts the AI provider API keys HR users save in Settings
    # ("Connect your provider and API key"). A Fernet key: generate one with
    #   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    # When empty, saving a custom provider is refused (the platform provider
    # keeps working). Changing it makes already-saved keys unreadable.
    AI_CREDENTIAL_ENCRYPTION_KEY: str = ""

    # AI provider configuration (general, provider-agnostic).
    # These take precedence over provider-specific legacy variables.
    # Supported providers: openrouter, groq, gemini
    AI_PROVIDER: str = "openrouter"
    # Model identifier. For OpenRouter use "provider/model:free" format.
    # For Groq use "llama-3.3-70b-versatile" etc. For Gemini use "gemini-2.0-flash".
    AI_MODEL: str = ""
    # API key for the configured AI provider.
    AI_API_KEY: str = ""
    # Base URL for the AI provider's OpenAI-compatible API.
    # Leave empty to use the provider's default.
    AI_BASE_URL: str = ""
    # When True, every HR user must save their own AI provider, key and model in
    # Settings -> AI provider before any AI feature runs for them; the
    # platform credentials above are never used for HR work. When False, users
    # without their own configuration fall back to the platform provider.
    # Users who saved their own configuration always use it, either way.
    REQUIRE_USER_AI_CONFIG: bool = True
    # Whether HR users may connect their own AI provider / API key at all.
    # Off for now ("coming soon"): the save/test endpoints refuse, a key saved
    # earlier is ignored and everyone is on the platform key and its monthly
    # free limits. Because nobody can configure a provider while this is off,
    # REQUIRE_USER_AI_CONFIG has no effect then (see ``user_ai_config_required``).
    USER_AI_CONFIG_ENABLED: bool = False
    # Free tier of the platform provider: how many CV analyses and AI job
    # analyses one HR user may run per calendar month with the platform key
    # (users with their own provider are never limited). 0 = unlimited.
    PLATFORM_AI_MONTHLY_CV_LIMIT: int = Field(default=100, ge=0)
    PLATFORM_AI_MONTHLY_JOB_LIMIT: int = Field(default=3, ge=0)
    # IANA time zone whose 1st-of-month midnight resets the monthly limits above.
    PLATFORM_AI_LIMIT_TIMEZONE: str = "Asia/Tashkent"
    # USD price per 1M tokens for models whose provider does not report the
    # cost itself (OpenRouter does), as JSON keyed by the exact model id:
    #   AI_MODEL_PRICES={"some-model-id": [0.30, 2.50]}  (take the numbers from the provider's price page)
    # [input, output]; Gemini thinking tokens count as output. A model missing
    # here gets tokens but no cost on the admin AI usage page (never a guess).
    AI_MODEL_PRICES: dict[str, tuple[float, float]] = Field(default_factory=dict)
    # Maximum number of retry attempts for transient failures (429, 503, network).
    AI_MAX_RETRIES: int = 3
    # Base delay in seconds for exponential backoff between retries.
    AI_RETRY_BASE_DELAY: int = 2
    # Longest single wait (seconds) honoured when the provider says how long to
    # back off (Retry-After / X-RateLimit-Reset). Longer requests end the retries.
    AI_MAX_RETRY_WAIT: int = 30
    # Total seconds one AI call may spend waiting between retries. When the next
    # wait would exceed it, the call fails at once instead of making requests
    # that are bound to be rejected again.
    AI_RETRY_BUDGET: int = 45
    # Request timeout in seconds.
    AI_REQUEST_TIMEOUT: int = 60
    # HTTP-Referer header value for AI provider attribution.
    AI_HTTP_REFERER: str = ""
    # X-Title header value for AI provider attribution.
    AI_APP_TITLE: str = "YolLab"

    # Redis and Celery background task processing
    # REDIS_URL acts as the default broker and cache connection.
    REDIS_URL: str = "redis://localhost:6379/0"
    # Broker URL override (defaults to REDIS_URL when empty).
    CELERY_BROKER_URL: str = ""
    # Result backend override (defaults to database 1 on REDIS_URL when empty).
    CELERY_RESULT_BACKEND: str = ""
    CELERY_TASK_DEFAULT_QUEUE: str = "default"
    CELERY_WORKER_CONCURRENCY: int = 4
    # Late acknowledgements ensure tasks are only acknowledged after execution.
    CELERY_TASK_ACKS_LATE: bool = True
    # Prefetch multiplier of 1 ensures fair dispatch across worker processes.
    CELERY_WORKER_PREFETCH_MULTIPLIER: int = 1
    # Re-queue tasks when a worker process terminates unexpectedly.
    CELERY_TASK_REJECT_ON_WORKER_LOST: bool = True
    # Soft time limit gives task a chance to clean up before hard SIGKILL.
    CELERY_TASK_SOFT_TIME_LIMIT: int = 300
    # Hard time limit terminates unresponsive tasks.
    CELERY_TASK_TIME_LIMIT: int = 360

    @property
    def celery_broker_url(self) -> str:
        """Return the resolved Celery message broker URL."""
        return self.CELERY_BROKER_URL or self.REDIS_URL

    @property
    def celery_result_backend(self) -> str:
        """Return the resolved Celery task result backend URL."""
        if self.CELERY_RESULT_BACKEND:
            return self.CELERY_RESULT_BACKEND
        if self.REDIS_URL.endswith("/0"):
            return self.REDIS_URL[:-2] + "/1"
        return self.REDIS_URL

    # Telegram bot (account linking + notifications)
    # Off by default: with TELEGRAM_ENABLED false the link endpoints answer
    # 503 and the bot process refuses to start, so nothing else changes.
    TELEGRAM_ENABLED: bool = False
    # Token from @BotFather. Secret: never log it or send it to the frontend.
    TELEGRAM_BOT_TOKEN: str = ""
    # Bot username without "@", used to build https://t.me/<bot>?start=<token>.
    TELEGRAM_BOT_USERNAME: str = ""
    # Lifetime of the single-use token inside the deep link.
    TELEGRAM_LINK_TOKEN_EXPIRE_MINUTES: int = Field(default=10, ge=1, le=60)
    # IANA time zone for dates shown in bot messages (interview times etc.).
    TELEGRAM_TIMEZONE: str = "Asia/Tashkent"
    # Webhook mode (production). Empty URL = long polling (local development).
    # The URL is public HTTPS, e.g. https://hr.example.com/telegram/webhook;
    # the secret is checked on every update (X-Telegram-Bot-Api-Secret-Token).
    TELEGRAM_WEBHOOK_URL: str = ""
    TELEGRAM_WEBHOOK_SECRET: str = ""
    TELEGRAM_WEBHOOK_PORT: int = Field(default=8081, ge=1, le=65535)
    # Telegram Mini App: the CRM opened inside Telegram, signed in through the
    # account linked to the bot. Needs a public https:// FRONTEND_BASE_URL
    # (Telegram refuses anything else), so local http setups simply go without.
    TELEGRAM_WEBAPP_ENABLED: bool = True
    # How old the Mini App's signed launch data may be when it is exchanged
    # for a session. The CRM exchanges it right after opening, so this only
    # bounds how long a leaked copy could be replayed.
    TELEGRAM_WEBAPP_AUTH_MAX_AGE_SECONDS: int = Field(default=3600, ge=60, le=86400)

    @property
    def telegram_configured(self) -> bool:
        """True when the bot is switched on and has its token and username."""
        return bool(
            self.TELEGRAM_ENABLED and self.TELEGRAM_BOT_TOKEN and self.TELEGRAM_BOT_USERNAME
        )

    @property
    def telegram_webapp_base_url(self) -> str | None:
        """The CRM origin the Mini App opens, or ``None`` when it is not available."""
        base = self.FRONTEND_BASE_URL.strip().rstrip("/")
        if not (self.telegram_configured and self.TELEGRAM_WEBAPP_ENABLED):
            return None
        if not base.startswith("https://") or urlparse(base).hostname in {None, "", "localhost", "127.0.0.1"}:
            return None
        return base

    # Uploaded files: CVs, CV drafts, profile images, exports
    # (app.core.file_storage). "local" keeps them under UPLOAD_DIR (relative to
    # the directory the backend is started from); "s3" in an S3-compatible
    # bucket (SeaweedFS, MinIO, a regional provider, AWS).
    STORAGE_BACKEND: Literal["local", "s3"] = "local"
    UPLOAD_DIR: str = "uploads"
    S3_BUCKET: str = ""
    # Empty = AWS S3; set for any other S3-compatible store (path-style URLs).
    S3_ENDPOINT_URL: str = ""
    S3_REGION: str = "us-east-1"
    S3_ACCESS_KEY_ID: str = ""
    S3_SECRET_ACCESS_KEY: str = ""
    # Optional key prefix inside the bucket (several environments, one bucket).
    S3_PREFIX: str = ""
    # Optional provider-side encryption ("AES256" or "aws:kms"); files are
    # already sealed by the app when FILE_ENCRYPTION_KEY is set.
    S3_SERVER_SIDE_ENCRYPTION: str = ""
    # AES-256-GCM key (32 bytes, url-safe base64) sealing every stored file.
    # Required when DEBUG is off: the API does not start without it. Generate:
    # python -c "import base64,secrets;print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
    # Losing it makes every stored file unreadable: back it up apart from the
    # data. To rotate, move the old key to FILE_ENCRYPTION_PREVIOUS_KEYS, set a
    # new one, then run `python -m app.core.storage_cli encrypt`.
    FILE_ENCRYPTION_KEY: str = ""
    # Comma-separated older keys, only for reading files sealed with them.
    FILE_ENCRYPTION_PREVIOUS_KEYS: str = ""
    # Days a candidate's data is kept once nothing happens with it (no status
    # change, no interview); hired candidates are kept. A daily task deletes
    # the application, its answers and its files (app.services.data_retention).
    # 0 turns the deletion off.
    CANDIDATE_DATA_RETENTION_DAYS: int = Field(default=183, ge=0)
    # Maximum accepted size for a profile image upload, in megabytes.
    PROFILE_IMAGE_MAX_SIZE_MB: int = 5

    # Monitoring & Observability
    # Sentry error tracking (optional - empty disables Sentry gracefully)
    SENTRY_DSN: str = ""
    SENTRY_ENVIRONMENT: str = "production"
    SENTRY_TRACES_SAMPLE_RATE: float = 0.1
    SENTRY_RELEASE: str = "0.1.0"

    # Prometheus metrics exposition (/metrics endpoint)
    PROMETHEUS_METRICS_ENABLED: bool = True

    # Logging format ("json" or "text"; defaults to "json" in production, "text" in debug)
    LOG_FORMAT: str = ""

    @field_validator("AI_MODEL_PRICES")
    @classmethod
    def _non_negative_prices(cls, value: dict[str, tuple[float, float]]) -> dict[str, tuple[float, float]]:
        for model, prices in value.items():
            if not model.strip() or any(p < 0 or p != p for p in prices):
                raise ValueError("AI_MODEL_PRICES needs a model id and two non-negative prices")
        return value

    @field_validator("DEBUG", mode="before")
    @classmethod
    def parse_debug(cls, value: Any) -> Any:
        """Accept common environment names in addition to booleans."""
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"debug", "development", "dev"}:
                return True
            if normalized in {"release", "production", "prod"}:
                return False
        return value

    @property
    def user_ai_config_required(self) -> bool:
        """True when every HR must bring their own provider (needs the feature on)."""
        return self.REQUIRE_USER_AI_CONFIG and self.USER_AI_CONFIG_ENABLED

    def ai_provider_config(self) -> dict[str, Any]:
        """Return resolved AI provider configuration with backward compatibility.

        Precedence:
            1. AI_* explicit configuration (AI_PROVIDER, AI_MODEL, etc.)
            2. Provider-specific legacy configuration (OPENROUTER_API_KEY, etc.)
            3. Safe defaults

        Supported providers: openrouter, groq, gemini
        """
        provider = self.AI_PROVIDER

        # Resolve API key: AI_API_KEY takes precedence, then provider-specific
        api_key = self.AI_API_KEY or ""
        if not api_key and provider == "openrouter":
            api_key = self.OPENROUTER_API_KEY

        # Resolve model: AI_MODEL takes precedence, then provider-specific
        model = self.AI_MODEL or ""
        if not model and provider == "openrouter":
            model = self.OPENROUTER_MODEL

        # Resolve base URL: AI_BASE_URL takes precedence, then provider default
        base_url = self.AI_BASE_URL or AI_PROVIDER_BASE_URLS.get(provider, "")

        # Resolve referer and title
        http_referer = self.AI_HTTP_REFERER or self.OPENROUTER_REFERER
        app_title = self.AI_APP_TITLE or self.OPENROUTER_APP_TITLE

        # Resolve max content length
        max_content_length = self.OPENROUTER_MAX_CONTENT_LENGTH

        return {
            "provider": provider,
            "model": model,
            "api_key": api_key,
            "base_url": base_url,
            "max_retries": self.AI_MAX_RETRIES,
            "retry_base_delay": self.AI_RETRY_BASE_DELAY,
            "max_retry_wait": self.AI_MAX_RETRY_WAIT,
            "retry_budget": self.AI_RETRY_BUDGET,
            "request_timeout": self.AI_REQUEST_TIMEOUT,
            "http_referer": http_referer,
            "app_title": app_title,
            "max_content_length": max_content_length,
        }

    model_config = SettingsConfigDict(
        # APP_ENV_FILE picks another dotenv file; empty disables it. The test
        # suite sets it empty so a developer's backend/.env (real AI keys, a
        # different provider, a local broker) can never change its results.
        env_file=os.environ.get("APP_ENV_FILE", ".env") or None,
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
