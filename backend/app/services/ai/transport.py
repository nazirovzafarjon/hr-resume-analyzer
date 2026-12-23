"""One request to the configured AI provider, shared by every AI feature.

OpenAI-compatible providers (OpenRouter, Groq, OpenAI, DeepSeek, Anthropic,
Generic) and Google Gemini: headers, payload, endpoint, one shared HTTP
client, retries on 429/503 and transient failures (honouring Retry-After),
and strict JSON extraction from the answer.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from email.utils import parsedate_to_datetime
from typing import Any, Callable, TypeVar

import httpx

from app.core.config import settings
from app.services.ai.errors import (
    AIEmptyResponseError,
    AIInvalidResponseError,
    AIProviderAuthError,
    AIProviderUnavailableError,
    AIRateLimitError,
    AIServiceError,
)
from app.services.ai import usage as ai_usage

logger = logging.getLogger(__name__)


T = TypeVar("T")

# Transient status codes that warrant a retry.
_RETRYABLE_STATUS_CODES = {429, 502, 503, 504}

# Permanent status codes that should fail immediately.
_PERMANENT_STATUS_CODES = {400, 401, 403, 404}

# Provider-specific base URLs (default; Generic provider uses user-supplied URL).
from app.core.config import AI_PROVIDER_BASE_URLS

_PROVIDER_BASE_URLS = AI_PROVIDER_BASE_URLS

# OpenAI-compatible chat endpoint suffix.
_OPENAI_CHAT_ENDPOINT = "/chat/completions"

# Gemini native API endpoint suffix.
_GEMINI_CHAT_ENDPOINT = ":generateContent"

# Default completion budget for the vacancy-analysis prompt (other AI features
# pass their own, larger budget through ``_build_payload``). With a form
# language the whole description comes back translated, and Cyrillic costs
# more tokens per word than Latin, so 1000 was too tight for long vacancies.
_DEFAULT_MAX_TOKENS = 2000

# Gemini models think before they answer, and the thinking tokens count against
# ``maxOutputTokens``: with a 1000-token budget gemini-3.5-flash spent ~950 on
# thinking and the JSON answer was cut off after ~40 tokens. Gemini requests
# therefore get this much room for thinking on top of the answer budget. Only
# tokens actually generated are billed, so the larger cap costs nothing extra.
_GEMINI_THINKING_HEADROOM = 8192

# Gemini 3.x models accept ``thinkingLevel: "low"`` ("minimal" is not available
# on every 3.x model), which keeps extraction-style prompts fast. Gemma models on
# the same API reject any ``thinkingConfig`` with a 400, and older Gemini models
# reject ``thinkingLevel``, so it is only sent to this family; the others rely
# on the headroom above.
_GEMINI_LOW_THINKING_MODEL_RE = re.compile(r"^(?:models/)?gemini-3(?:\.\d+)?-")

# Sampling temperature for every AI feature. 0 (greedy) so the same resume
# and job give the same score as far as the provider allows: a screening
# score that moves between two identical runs is not fair to candidates.
# Part of each feature's PROMPT_VERSION fingerprint (tests/test_ai_cost_tracking.py).
TEMPERATURE = 0.0

# A single shared AsyncClient keeps connections alive across calls.
_client: httpx.AsyncClient | None = None
# The loop _client was made on: its pooled connections die with that loop.
_client_loop: asyncio.AbstractEventLoop | None = None


def _get_client() -> httpx.AsyncClient:
    """Return the shared AI HTTP client for the running event loop.

    Celery tasks run each coroutine in its own ``asyncio.run`` loop, which is
    closed afterwards; reusing a client from a closed loop fails with
    "Event loop is closed", so a new loop gets a new client.
    """
    global _client, _client_loop
    try:
        loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if _client is None or _client_loop is not loop:
        cfg = settings.ai_provider_config()
        timeout = cfg["request_timeout"]
        # The old client is dropped, not closed: closing needs its own loop, which is gone.
        _client = httpx.AsyncClient(timeout=timeout)
        _client_loop = loop
    return _client


async def close_ai_client() -> None:
    """Close the shared client and release connections.

    Call during application shutdown (registered in ``app/main.py``).
    Safe to call even when the client was never created.
    """
    global _client, _client_loop
    client = _client
    _client = None
    _client_loop = None
    if client is not None:
        try:
            await client.aclose()
        except RuntimeError:
            pass


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_MARKDOWN_JSON_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


def _extract_json_text(content: str) -> str:
    """Try to pull a JSON string out of an LLM response that may be wrapped.

    Handles:
    - Plain JSON:                    {"company_name": "..."}
    - Markdown-wrapped JSON:         ```json {"company_name": "..."} ```
    - Markdown-wrapped JSON (brief): ``` {...} ```
    """
    stripped = content.strip()
    m = _MARKDOWN_JSON_RE.search(stripped)
    if m:
        return m.group(1).strip()
    return stripped


def _strip_json_markdown(text: str) -> str:
    """Return the JSON object text from an LLM reply.

    Handles a Markdown fenced block, and replies where a reasoning model wrote
    its thinking *before* the JSON (some OpenRouter upstreams put it in
    ``content`` instead of a separate field): then the last ``{...}`` object
    that runs to the end of the reply is used. Anything else is returned
    as-is, so the caller's JSON error still reports the real content.
    """
    stripped = text.strip()
    m = _MARKDOWN_JSON_RE.search(stripped)
    if m:
        return m.group(1).strip()
    if stripped.startswith("{"):
        return stripped

    decoder = json.JSONDecoder()
    start = stripped.rfind("{")
    while start != -1:
        try:
            obj, end = decoder.raw_decode(stripped, start)
        except json.JSONDecodeError:
            obj, end = None, -1
        if isinstance(obj, dict) and not stripped[end:].strip():
            return stripped[start:end]
        start = stripped.rfind("{", 0, start)
    return stripped


def _parse_retry_after(response: httpx.Response) -> float | None:
    """Seconds the provider asked us to wait, or None when it did not say.

    Reads, in order:

    * ``Retry-After`` as seconds or as an HTTP date (RFC 9110);
    * ``X-RateLimit-Reset``, which OpenRouter sends for account-level limits,
      as a Unix timestamp in milliseconds or seconds (or a plain delay).
    """
    raw = (response.headers.get("retry-after") or "").strip()
    if raw:
        try:
            return max(0.0, float(raw))
        except ValueError:
            try:
                return max(0.0, parsedate_to_datetime(raw).timestamp() - time.time())
            except (TypeError, ValueError):
                pass

    reset = (response.headers.get("x-ratelimit-reset") or "").strip()
    if reset:
        try:
            value = float(reset)
        except ValueError:
            return None
        if value > 1e11:  # Unix time in milliseconds (as seconds this is year 5138)
            return max(0.0, value / 1000 - time.time())
        if value > 1e9:  # Unix time in seconds
            return max(0.0, value - time.time())
        return max(0.0, value)
    return None


def _error_reason(response: httpx.Response, limit: int = 300) -> str:
    """Extract a short, sanitized provider error message from the response body.

    Used for server-side logging only, so operators can tell an upstream
    rate limit apart from a bad request, auth failure, or model problem.
    Reads the response body only -- never headers or credentials -- and is
    collapsed to one line and truncated to ``limit`` characters.
    """
    try:
        data = response.json()
    except (json.JSONDecodeError, ValueError):
        data = None

    reason = ""
    if isinstance(data, dict):
        error = data.get("error")
        if isinstance(error, dict):
            # OpenAI-compatible shape, plus OpenRouter's metadata.raw which
            # carries the upstream provider's own message.
            candidates = [error.get("message")]
            metadata = error.get("metadata")
            if isinstance(metadata, dict):
                candidates.append(metadata.get("raw"))
            parts = [p for p in candidates if isinstance(p, str) and p.strip()]
            if parts:
                reason = " | ".join(parts)
        elif isinstance(error, str):
            reason = error
    if not reason:
        reason = (response.text or "").strip()

    reason = " ".join(reason.split())
    if len(reason) > limit:
        reason = reason[:limit] + "..."
    return reason


def _get_retry_delay(attempt: int, retry_base_delay: float, retry_after: float | None) -> float:
    """Delay before the next attempt.

    The provider's own instruction (``retry_after``) wins: retrying sooner is
    guaranteed to be rejected again. Without one, exponential backoff:
    ``retry_base_delay * 2 ** attempt``. Whether the wait is acceptable at all
    (per-wait cap, total budget) is decided by the caller.
    """
    if retry_after is not None:
        return retry_after
    return retry_base_delay * (2 ** attempt)


def _is_retryable_status(status_code: int) -> bool:
    """Return True if the HTTP status code warrants a retry."""
    return status_code in _RETRYABLE_STATUS_CODES


def _is_permanent_status(status_code: int) -> bool:
    """Return True if the HTTP status code should fail immediately."""
    return status_code in _PERMANENT_STATUS_CODES


def _build_headers(cfg: dict[str, Any]) -> dict[str, str]:
    """Build HTTP headers for the AI provider request."""
    provider = cfg["provider"]
    if provider == "anthropic":
        return {
            "x-api-key": cfg["api_key"],
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
    if provider == "gemini":
        # Gemini's native API takes AI Studio keys in x-goog-api-key; a Bearer
        # header is only for OAuth access tokens and rejects API keys.
        return {
            "x-goog-api-key": cfg["api_key"],
            "Content-Type": "application/json",
        }
    headers: dict[str, str] = {
        "Authorization": f"Bearer {cfg['api_key']}",
        "Content-Type": "application/json",
    }
    if provider in ("openrouter", "groq"):
        headers["HTTP-Referer"] = cfg["http_referer"]
        headers["X-Title"] = cfg["app_title"]
    return headers


def _build_payload(
    cfg: dict[str, Any],
    prompt: str,
    *,
    system_prompt: str,
    max_tokens: int = _DEFAULT_MAX_TOKENS,
) -> dict[str, Any]:
    """Build the request payload for the AI provider.

    Every AI feature passes its own ``system_prompt`` (and, when it needs
    another budget, ``max_tokens``) and reuses this single provider payload
    builder instead of duplicating provider knowledge.
    """
    provider = cfg["provider"]
    model = cfg["model"]

    if provider == "gemini":
        generation_config: dict[str, Any] = {
            "temperature": TEMPERATURE,
            # Thinking tokens count against this cap (see the headroom note).
            "maxOutputTokens": max_tokens + _GEMINI_THINKING_HEADROOM,
            # JSON mode, like ``response_format`` for OpenAI-compatible APIs.
            "responseMimeType": "application/json",
        }
        if _GEMINI_LOW_THINKING_MODEL_RE.match(model or ""):
            generation_config["thinkingConfig"] = {"thinkingLevel": "low"}
        return {
            "contents": [
                {
                    "parts": [
                        {"text": f"{system_prompt}\n\n{prompt}"}
                    ]
                }
            ],
            "generationConfig": generation_config,
        }

    if provider == "anthropic":
        # Anthropic Messages API: system is top-level; messages have user/assistant.
        return {
            "model": model,
            "max_tokens": max_tokens,
            "system": system_prompt,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": TEMPERATURE,
        }

    # OpenAI-compatible providers (OpenRouter, Groq, OpenAI, DeepSeek, Generic)
    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
        "temperature": TEMPERATURE,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
    }
    if provider == "openrouter":
        payload["reasoning"] = {"enabled": False}
        # CVs are personal data: only route to upstreams that do not store or
        # train on prompts. With none available OpenRouter answers 404.
        payload["provider"] = {"data_collection": "deny"}
    return payload


def _build_endpoint_url(cfg: dict[str, Any]) -> str:
    """Return the provider-specific endpoint URL."""
    provider = cfg["provider"]
    if provider == "gemini":
        # Gemini native API: base_url/model:generateContent
        base_url = cfg["base_url"].rstrip("/")
        return f"{base_url}/{cfg['model']}{_GEMINI_CHAT_ENDPOINT}"
    if provider == "anthropic":
        # Anthropic native Messages API: base_url/v1/messages
        base_url = cfg["base_url"].rstrip("/")
        return f"{base_url}/v1/messages"
    # OpenAI-compatible providers (OpenRouter, Groq, OpenAI, DeepSeek, Generic).
    base_url = cfg["base_url"].rstrip("/")
    if base_url.endswith(_OPENAI_CHAT_ENDPOINT):
        return base_url
    if not (base_url.endswith("/v1") or "/v1/" in base_url):
        return f"{base_url}/v1{_OPENAI_CHAT_ENDPOINT}"
    return f"{base_url}{_OPENAI_CHAT_ENDPOINT}"


def _parse_gemini_response(response_data: Any, model: str | None) -> str:
    """Return the answer text of a Gemini ``generateContent`` reply.

    The answer is every non-thought text part joined: some models (Gemma) send
    their thinking first as a ``"thought": true`` part, so ``parts[0]`` is not
    always the answer. ``finishReason`` is checked so a reply cut off at
    ``maxOutputTokens`` is logged as such instead of only as invalid JSON later.
    """
    try:
        candidates = response_data.get("candidates")
        if not candidates or not isinstance(candidates, list):
            logger.error("Gemini response missing candidates: %s", json.dumps(response_data, ensure_ascii=False)[:300])
            raise AIInvalidResponseError()
        candidate = candidates[0]
        finish_reason = candidate.get("finishReason")
        parts = (candidate.get("content") or {}).get("parts") or []
        text = "".join(
            part["text"]
            for part in parts
            if not part.get("thought") and isinstance(part.get("text"), str)
        )
    except (AttributeError, KeyError, IndexError, TypeError) as exc:
        logger.error("Gemini response missing expected shape: %s", json.dumps(response_data, ensure_ascii=False)[:300])
        raise AIInvalidResponseError() from exc

    if finish_reason == "MAX_TOKENS":
        usage = response_data.get("usageMetadata")
        usage = usage if isinstance(usage, dict) else {}
        logger.warning(
            "Gemini reply cut off at maxOutputTokens (finishReason=MAX_TOKENS): "
            "model=%s thoughts_tokens=%s answer_tokens=%s answer_chars=%d",
            model,
            usage.get("thoughtsTokenCount"),
            usage.get("candidatesTokenCount"),
            len(text),
        )
    elif finish_reason not in (None, "STOP"):
        logger.warning(
            "Gemini stopped before finishing its answer: model=%s finishReason=%s",
            model,
            finish_reason,
        )

    if not parts:
        logger.error("Gemini response has no text parts: model=%s finishReason=%s", model, finish_reason)
        raise AIInvalidResponseError()
    if not text.strip():
        if finish_reason == "MAX_TOKENS":
            # Thinking used the whole budget; asking again would end the same way.
            raise AIInvalidResponseError()
        logger.warning("Gemini returned empty message content: model=%s", model)
        raise AIEmptyResponseError(model)
    return text


def _parse_response(response: httpx.Response, cfg: dict[str, Any]) -> str:
    """Extract the AI response text from the provider response.

    Returns the raw text content for JSON parsing.
    Raises AIInvalidResponseError if the response shape is unexpected.
    """
    provider = cfg["provider"]

    try:
        response_data = response.json()
    except (json.JSONDecodeError, ValueError):
        snippet = (response.text or "")[:200]
        logger.exception(
            "AI provider returned non-JSON body (first 200 chars): %r", snippet
        )
        raise AIInvalidResponseError()

    if provider == "gemini":
        return _parse_gemini_response(response_data, cfg.get("model"))

    if provider == "anthropic":
        try:
            content_blocks = response_data.get("content")
            if not content_blocks or not isinstance(content_blocks, list):
                raise AIInvalidResponseError()
            text = ""
            for block in content_blocks:
                if isinstance(block, dict) and block.get("type") == "text":
                    text += block.get("text", "")
            if not isinstance(text, str) or not text.strip():
                logger.warning("Anthropic returned empty message content: model=%s", cfg.get("model"))
                raise AIEmptyResponseError(cfg.get("model"))
        except (KeyError, IndexError, TypeError) as exc:
            logger.error("Anthropic response missing expected shape: %s", json.dumps(response_data, ensure_ascii=False)[:300])
            raise AIInvalidResponseError() from exc
        return text

    # OpenAI-compatible providers (OpenRouter, Groq, OpenAI, DeepSeek, Generic)
    try:
        content = response_data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        logger.error(
            "AI provider response missing expected shape: %s",
            json.dumps(response_data, ensure_ascii=False)[:300],
        )
        raise AIInvalidResponseError()

    if not isinstance(content, str) or not content.strip():
        logger.warning(
            "AI provider returned empty message content: provider=%s model=%s",
            provider,
            cfg.get("model"),
        )
        raise AIEmptyResponseError(cfg.get("model"))
    if response_data["choices"][0].get("finish_reason") == "length":
        # Not fatal by itself (the JSON may still be complete), but it is the
        # usual reason for a "not valid JSON" error that follows.
        logger.warning(
            "AI provider stopped at max_tokens (model=%s); the reply may be truncated",
            cfg.get("model"),
        )
    return content


# ---------------------------------------------------------------------------
# Retry wrapper
# ---------------------------------------------------------------------------

async def _make_request_with_retry(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    json: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    cfg: dict[str, Any],
) -> httpx.Response:
    """Make an HTTP request with retry logic for transient failures.

    Retries on 429, 502, 503, 504 and network errors.
    Honors Retry-After headers when present.
    Does NOT retry on 400, 401, 403, 404.
    """
    max_retries = cfg["max_retries"]
    retry_base_delay = cfg["retry_base_delay"]
    # Always present in configs built by Settings.ai_provider_config().
    max_retry_wait = cfg.get("max_retry_wait", 30)
    retry_budget = cfg.get("retry_budget", 45)
    provider = cfg["provider"]
    model = cfg.get("model")
    waited = 0.0

    for attempt in range(max_retries + 1):
        try:
            response = await client.post(
                url,
                json=json,
                headers=headers,
                follow_redirects=False,
            )
        except httpx.TimeoutException:
            logger.warning("AI provider request timed out (provider=%s)", provider)
            if attempt >= max_retries:
                raise AIProviderUnavailableError(
                    "AI service did not respond in time. Please try again later."
                ) from None
            continue
        except httpx.NetworkError:
            logger.warning("AI provider network error (provider=%s)", provider)
            if attempt >= max_retries:
                raise AIProviderUnavailableError() from None
            continue
        except httpx.RequestError:
            logger.exception("Unexpected HTTP client error calling AI provider (provider=%s)", provider)
            if attempt >= max_retries:
                raise AIProviderUnavailableError() from None
            continue
        except Exception:  # noqa: BLE001 -- not a network problem: never retried
            logger.exception("Unexpected error calling AI provider (provider=%s)", provider)
            raise AIProviderUnavailableError() from None

        status_code = response.status_code

        # Permanent errors: fail immediately, no retry.
        if _is_permanent_status(status_code):
            reason = _error_reason(response)
            if status_code == 401:
                logger.error(
                    "AI provider authentication failed (provider=%s, status=%s, reason=%s)",
                    provider,
                    status_code,
                    reason,
                )
                raise AIProviderAuthError(provider_reason=reason)
            elif status_code == 403:
                logger.error(
                    "AI provider forbidden (provider=%s, status=%s, reason=%s)",
                    provider,
                    status_code,
                    reason,
                )
                raise AIProviderAuthError("AI provider access forbidden.", provider_reason=reason)
            elif status_code == 400:
                logger.error(
                    "AI provider returned bad request (provider=%s, status=%s, reason=%s)",
                    provider,
                    status_code,
                    reason,
                )
                raise AIServiceError(
                    "AI provider rejected the request. Please check your configuration.",
                    status_code=400,
                    provider_reason=reason,
                )
            elif status_code == 404:
                logger.error(
                    "AI provider endpoint not found (provider=%s, status=%s, reason=%s)",
                    provider,
                    status_code,
                    reason,
                )
                raise AIServiceError(
                    "AI provider endpoint not found.",
                    status_code=404,
                    provider_reason=reason,
                )

        # Retryable errors.
        if _is_retryable_status(status_code):
            retry_after = _parse_retry_after(response)
            delay = _get_retry_delay(attempt, retry_base_delay, retry_after)

            log_parts = [
                f"provider={provider}",
                f"status={status_code}",
                f"attempt={attempt}/{max_retries}",
            ]
            if retry_after is not None:
                log_parts.append(f"retry_after={retry_after}")
            log_parts.append(f"reason={_error_reason(response)}")
            logger.warning("AI provider request failed; %s", " ".join(log_parts))

            # Retry only while the wait is one we are willing to make: not
            # longer than the per-wait cap when the provider set it, and
            # within the call's total waiting budget.
            too_long = retry_after is not None and retry_after > max_retry_wait
            over_budget = waited + delay > retry_budget
            if attempt < max_retries and not too_long and not over_budget:
                await asyncio.sleep(delay)
                waited += delay
                continue

            # Giving up.
            if status_code == 429:
                logger.warning(
                    "AI provider rate limit, giving up: provider=%s model=%s status=%s "
                    "attempts=%d waited=%.0fs retry_after=%s reason=%s",
                    provider,
                    model,
                    status_code,
                    attempt + 1,
                    waited,
                    retry_after,
                    _error_reason(response),
                )
                raise AIRateLimitError(retry_after=retry_after, model=model)
            else:
                logger.warning(
                    "AI provider unavailable: provider=%s status=%s attempts=%d",
                    provider,
                    status_code,
                    max_retries + 1,
                )
                raise AIProviderUnavailableError()

        # Successful response.
        if 200 <= status_code < 300:
            return response

        # Unexpected status code.
        logger.error(
            "AI provider returned unexpected status %s (provider=%s, reason=%s)",
            status_code,
            provider,
            _error_reason(response),
        )
        raise AIProviderUnavailableError(
            f"AI service returned an unexpected error (status {status_code})."
        )

    # Should not reach here, but satisfy type checker.
    raise AIProviderUnavailableError()


def _json_or_none(response: httpx.Response) -> Any:
    try:
        return response.json()
    except (json.JSONDecodeError, ValueError):
        return None


#: Extra attempts after an empty answer (see :class:`AIEmptyResponseError`).
_EMPTY_ANSWER_RETRIES = 1


async def _request_and_parse(
    client: httpx.AsyncClient,
    url: str,
    *,
    payload: dict[str, Any],
    headers: dict[str, str],
    cfg: dict[str, Any],
    parse: Callable[[str, str | None], T],
    prompt_version: str | None = None,
) -> T:
    """Send one AI request and parse its reply with ``parse(text, model)``.

    Shared by every AI feature. An empty answer (no text, or ``{}``) is
    retried once, since overloaded models return one now and then; every other
    failure is raised at once. Transport retries (429/503/network) happen
    inside :func:`_make_request_with_retry` as before.

    Every reply received is billed, so each one is added to the active
    :func:`app.services.ai.usage.measure_usage` block (tokens, cost and
    ``prompt_version``) before it is parsed.
    """
    model = cfg.get("model")
    for attempt in range(_EMPTY_ANSWER_RETRIES + 1):
        response = await _make_request_with_retry(
            client, "POST", url, json=payload, headers=headers, cfg=cfg
        )
        ai_usage.record_reply(cfg, _json_or_none(response), version=prompt_version)
        try:
            return parse(_parse_response(response, cfg), model)
        except AIEmptyResponseError:
            logger.warning(
                "AI model returned an empty answer: provider=%s model=%s attempt=%d/%d",
                cfg["provider"],
                model,
                attempt + 1,
                _EMPTY_ANSWER_RETRIES + 1,
            )
            if attempt == _EMPTY_ANSWER_RETRIES:
                raise AIEmptyResponseError(model) from None
    raise AssertionError("unreachable")
