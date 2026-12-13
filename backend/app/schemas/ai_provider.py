"""Pydantic schemas for Settings -> "Connect your provider and API key".

Responses never contain the API key: only whether one is saved and a masked
hint built from its last four characters.
"""

from datetime import datetime
from typing import Annotated, Literal, get_args

from pydantic import BaseModel, StringConstraints

from app.core.config import AI_PROVIDER_BASE_URLS

#: Providers a user may configure (same set the platform supports).
AIProviderName = Literal[
    "openrouter", "groq", "gemini", "openai", "deepseek", "anthropic", "generic"
]
assert set(get_args(AIProviderName)) == set(AI_PROVIDER_BASE_URLS)  # keep in sync

ApiKeyStr = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=8, max_length=500, pattern=r"^\S+$")
]
ModelIdStr = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=r"^\S+$")
]


class AIProviderConfigUpdate(BaseModel):
    """Save or update the user's provider.

    ``api_key`` may be omitted when a key is already saved (e.g. to change only
    the model); it is required the first time.
    ``base_url`` is required only for ``generic`` and validated for SSRF.
    """

    provider: AIProviderName
    model_id: ModelIdStr
    api_key: ApiKeyStr | None = None
    base_url: str | None = None


class AIProviderTestRequest(BaseModel):
    """Try a configuration without saving it.

    Without ``api_key`` the saved key is used, provided the provider matches.
    ``base_url`` is validated for SSRF when ``provider`` is ``generic``.
    """

    provider: AIProviderName
    model_id: ModelIdStr
    api_key: ApiKeyStr | None = None
    base_url: str | None = None


class AIProviderTestResult(BaseModel):
    """Outcome of a connection test (message is always safe to show)."""

    ok: bool
    message: str


class AIProviderConfigResponse(BaseModel):
    """The user's provider settings as shown in Settings (no secrets)."""

    configured: bool
    #: "custom" when the user's own provider is used, "default" otherwise.
    source: Literal["custom", "default"]
    provider: str | None = None
    model_id: str | None = None
    masked_api_key: str | None = None
    updated_at: datetime | None = None
    #: False when the server has no encryption key, so keys cannot be saved.
    can_save: bool
    #: True when AI features need the user's own configuration (no platform
    #: fallback; ``REQUIRE_USER_AI_CONFIG``).
    required: bool = False
    #: False while connecting an own provider is switched off ("coming soon").
    user_config_enabled: bool = True
    supported_providers: list[str]
    base_url: str | None = None
    #: Free CV analyses per calendar month on the platform provider; ``None``
    #: when the user is not limited (own provider, or no limit configured).
    monthly_cv_limit: int | None = None
    #: Free CV analyses already used this month (0 when not limited). Steps of
    #: 0.5: reading an HR-uploaded CV into a draft costs half a check.
    cv_checks_used_this_month: float = 0
    #: Free AI job analyses/creations per calendar month on the platform
    #: provider; ``None`` when the user is not limited.
    monthly_job_limit: int | None = None
    #: Free AI job analyses/creations already used this month (0 when not limited).
    job_analyses_used_this_month: int = 0
    #: UTC timestamp when the current monthly platform quota resets; ``None``
    #: when the user is not on a limited platform tier.
    quota_resets_at: datetime | None = None


class AIUsageQuota(BaseModel):
    """One monthly free-tier allowance (CV checks or AI job creations)."""

    #: Per calendar month; ``None`` when unlimited.
    limit: int | None = None
    #: Used by successful runs this month (CV checks in steps of 0.5).
    used: float = 0
    #: What may still start now: finished and running runs both count, so
    #: this is what the server will accept. ``None`` when unlimited.
    remaining: float | None = None


class AIUsageResponse(BaseModel):
    """GET /api/auth/me/ai-usage: the AI limit shown on every HR page.

    ``mode`` says whose key pays for the AI: ``custom`` (the user's own key,
    no limits from us), ``platform`` (our key, the free-tier limits below) or
    ``unavailable`` (AI needs the user's own key and none is set up).
    """

    mode: Literal["custom", "platform", "unavailable"]
    cv_checks: AIUsageQuota | None = None
    job_analyses: AIUsageQuota | None = None
    #: UTC time the monthly limits start again; ``None`` when not limited.
    resets_at: datetime | None = None
    #: CV checks one action costs: a full AI check, and the AI read of an
    #: HR-uploaded CV.
    cv_check_cost: float = 1
    cv_upload_cost: float = 0.5
