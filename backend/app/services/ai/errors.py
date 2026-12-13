"""Errors every AI feature raises, and the messages shown for them.

The routers translate them into controlled HTTP responses (see ``app.routers.jobs``).
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class AIServiceError(Exception):
    """Base exception for AI service errors.

    Carries an HTTP status_code so the FastAPI router can return the right
    response without knowing routing-level details.
    """

    def __init__(
        self, message: str, status_code: int = 502, *, provider_reason: str | None = None
    ) -> None:
        self.message = message
        self.status_code = status_code
        #: The provider's own short error text (see :func:`_error_reason`),
        #: when there is one. Shown only to the owner of the key, in the
        #: Settings connection test; everywhere else ``message`` is used.
        self.provider_reason = provider_reason
        super().__init__(message)


class AIProviderUnavailableError(AIServiceError):
    """The AI provider is (temporarily) unavailable."""

    def __init__(self, message: str = "AI service is temporarily unavailable. Please try again.") -> None:
        super().__init__(message, status_code=503)


class AIProviderAuthError(AIServiceError):
    """The AI provider rejected our credentials."""

    def __init__(
        self, message: str = "AI service authentication failed.", *, provider_reason: str | None = None
    ) -> None:
        super().__init__(message, status_code=502, provider_reason=provider_reason)


class AIInvalidResponseError(AIServiceError):
    """The AI provider returned a response we could not parse/validate."""

    def __init__(self, message: str = "AI service returned an invalid response.") -> None:
        super().__init__(message, status_code=502)


class AIEmptyResponseError(AIInvalidResponseError):
    """The model answered with nothing usable: empty text or an empty ``{}``.

    Usually a one-off from an overloaded (often free) model, so
    :func:`_request_and_parse` retries it once before giving up.
    """

    def __init__(self, model: str | None = None) -> None:
        self.model = model
        super().__init__(empty_response_message(model))


def empty_response_message(model: str | None) -> str:
    """User-facing explanation of an empty model answer."""
    who = f'The AI model "{model}"' if model else "The AI model"
    return (
        f"{who} returned an empty answer. Try again, or choose another model "
        "in Settings → AI provider."
    )


class AIRateLimitError(AIServiceError):
    """Raised when the provider keeps returning 429.

    ``retry_after`` is how long the provider asked us to wait (seconds), when
    it said so; ``model`` is the model that was rate limited. Both feed the
    user-facing message and the HTTP ``Retry-After`` header.
    """

    def __init__(
        self,
        message: str | None = None,
        *,
        retry_after: float | None = None,
        model: str | None = None,
    ) -> None:
        self.retry_after = retry_after
        self.model = model
        super().__init__(message or rate_limit_message(model, retry_after), status_code=429)


def _describe_wait(seconds: float | None) -> str:
    """Human wording for a wait, rounded up so users do not retry too early."""
    if seconds is None:
        return "about a minute"
    if seconds < 60:
        return f"about {max(5, int(-(-seconds // 5) * 5))} seconds"
    minutes = int(-(-seconds // 60))
    return "about a minute" if minutes == 1 else f"about {minutes} minutes"


def rate_limit_message(model: str | None, retry_after: float | None = None) -> str:
    """User-facing explanation of a provider rate limit.

    Free OpenRouter models (``...:free``) share one rate limit across every
    user of the model, so the useful advice there is to switch models.
    """
    wait = _describe_wait(retry_after)
    if model and model.endswith(":free"):
        return (
            f'The free AI model "{model}" is busy right now: free models share one '
            f"rate limit with everyone using them. Try again in {wait}, or choose a "
            "paid model in Settings → AI provider."
        )
    return f"The AI provider's rate limit was reached. Try again in {wait}."
