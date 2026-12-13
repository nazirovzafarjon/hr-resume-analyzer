"""AI-powered job vacancy analysis with multi-provider support.

Supports OpenRouter, Groq, and Google Gemini providers.
Handles rate limits (429/503), transient failures, timeout resilience,
and strict JSON parsing.

The module exposes a single public async function ``analyze_vacancy`` and
a small set of domain-specific exceptions that the FastAPI router translates
into controlled HTTP responses (see ``app.routers.jobs``).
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
from pydantic import ValidationError

from app.core.config import settings
from app.schemas.application_form import normalise_application_fields
from app.schemas.job import JobAIAnalysisResult
from app.services.profile_links import with_profile_link_fields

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

# A single shared AsyncClient keeps connections alive across calls.
_client: httpx.AsyncClient | None = None


def _get_client() -> httpx.AsyncClient:
    """Return the shared AI HTTP client, creating it once."""
    global _client
    if _client is None:
        cfg = settings.ai_provider_config()
        timeout = cfg["request_timeout"]
        _client = httpx.AsyncClient(timeout=timeout)
    return _client


async def close_ai_client() -> None:
    """Close the shared client and release connections.

    Call during application shutdown (registered in ``app/main.py``).
    Safe to call even when the client was never created.
    """
    global _client
    client = _client
    _client = None
    if client is not None:
        try:
            await client.aclose()
        except RuntimeError:
            pass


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


# ---------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = (
    "You are a job vacancy extraction assistant.\n\n"
    "Analyze the provided vacancy/job requirements.\n"
    "Return ONLY one valid JSON object.\n"
    "Do not use Markdown.\n"
    "Do not use ```json.\n"
    "Do not add explanations before or after the JSON.\n\n"
    "The JSON object MUST contain exactly these fields:\n"
    "{\n"
    '  "company_name": "string",\n'
    '  "position": "string",\n'
    '  "description": "string",\n'
    '  "required_skills": "string",\n'
    '  "required_experience": "string",\n'
    '  "application_fields": [\n'
    '    {"key": "string", "label": "string", "type": "string", "required": boolean,\n'
    '     "description": "string", "options": ["string"]}\n'
    "  ]\n"
    "}\n\n"
    "If information is missing, use an empty string.\n"
    "All fields must be strings.\n"
    "Field types must be one of: text, textarea, email, phone, number, "
    "date, url, select, multi_select, checkbox, file.\n"
    "application_fields is optional: omit it only if you cannot suggest "
    "meaningful questions."
)

_PROMPT_TEMPLATE = """\
Analyze the following job vacancy requirements and extract structured job
information.

Return ONLY a valid JSON object with exactly these fields:
- company_name: string (the hiring company name, or "" if not mentioned)
- position: string (the job title/position, or "" if not mentioned)
- description: string (the job description/responsibilities, or "" if not mentioned)
- required_skills: string (comma-separated list of required skills, or "" if none)
- required_experience: string (experience requirement like "3+ years", or "" if not mentioned)
- application_fields: array of 4-8 questions candidates should answer when
  applying (optional). Each item is an object with:
  - key: string (a short English snake_case identifier that is never
    translated, e.g. full_name, email, phone, resume, years_of_experience)
  - label: string (the question shown to candidates)
  - type: one of text, textarea, email, phone, number, date, url, select,
    multi_select, checkbox, file
  - required: boolean
  - description: string (short help text, or "")
  - options: array of strings, ONLY for select/multi_select

Rules:
1. Use ONLY information explicitly present in the vacancy text.
2. Do not invent or hallucinate company names, skills, or experience requirements.
3. If information is not present, use an empty string "".
4. Normalize skills into a comma-separated list with no bullet points.
5. Always include the full name (type text, key "full_name"), email (type
   email, key "email") and resume (type file, key "resume") questions in
   application_fields.
6. {language_rule}
7. Return ONLY the JSON object -- no markdown fences, no commentary, no extra text.

Vacancy content:
{vacancy_content}{language_reminder}"""

#: How the prompt names each form language (codes of ``FormLanguage``). The
#: script is spelled out because "Uzbek" alone is often answered in the
#: other script.
FORM_LANGUAGE_NAMES: dict[str, str] = {
    "uz": "Uzbek in the Latin script (O'zbek tili, lotin yozuvi)",
    "kiril": "Uzbek in the Cyrillic script (Ўзбек тили, кирилл ёзуви)",
    "ru": "Russian (Русский язык)",
    "en": "English",
}


def _language_rule(form_language: str | None) -> str:
    """The prompt rule that sets the language of the answer.

    Candidates see the position, description and requirements on the public
    form next to the questions, so with a form language all of them are
    written in it, not only the questions.
    """
    name = FORM_LANGUAGE_NAMES.get(form_language or "")
    if name is None:
        return (
            "Write every application_fields label, description and option in "
            "the language the vacancy is written in. Keys stay in English."
        )
    return (
        "Write position, description, required_skills, required_experience and "
        f"every application_fields label, description and option in {name}, "
        "whatever language the vacancy itself is written in: translate them when "
        "it is written in another language. Keep company_name, product, brand and "
        "tool names (for example Google Ads, Telegram) and URLs as they are. "
        "Keys stay in English."
    )


def _language_reminder(form_language: str | None) -> str:
    """A closing line that repeats the answer's language.

    Small models tend to answer in the language of the long vacancy text they
    have just read, so the rule is repeated after it.
    """
    name = FORM_LANGUAGE_NAMES.get(form_language or "")
    if name is None:
        return ""
    return (
        f"\n\nWrite the JSON values in {name}, even if the vacancy above is "
        "written in another language."
    )


def _build_prompt(vacancy_content: str, form_language: str | None = None) -> str:
    """Build the prompt for the AI provider to analyse the vacancy."""
    return _PROMPT_TEMPLATE.format(
        vacancy_content=vacancy_content,
        language_rule=_language_rule(form_language),
        language_reminder=_language_reminder(form_language),
    )


# ---------------------------------------------------------------------------
# Checking the answer's language
# ---------------------------------------------------------------------------

#: Letters Uzbek Cyrillic has and Russian does not.
_UZBEK_CYRILLIC_LETTERS = frozenset("ЎўҚқҒғҲҳ")

#: Texts with fewer letters than this are too short to judge.
_MIN_LETTERS_TO_JUDGE = 20

#: Cyrillic letters needed to tell Russian from Uzbek Cyrillic: in a text this
#: long Uzbek Cyrillic always has some of ў қ ғ ҳ (қ alone is ~2% of letters).
_MIN_CYRILLIC_TO_TELL_RU_FROM_UZ = 100


def is_in_other_language(text: str, form_language: str) -> bool:
    """True when ``text`` is clearly not written in ``form_language``.

    Judged by the alphabet only: Latin against Cyrillic (with room for Latin
    brand names in a Russian text), and Russian against Uzbek Cyrillic by the
    letters ў қ ғ ҳ. Uzbek (Latin) and English share an alphabet and are not
    told apart. Short texts are never judged.
    """
    letters = cyrillic = uzbek = 0
    for char in text:
        if not char.isalpha():
            continue
        letters += 1
        if "Ѐ" <= char <= "ӿ":
            cyrillic += 1
            uzbek += char in _UZBEK_CYRILLIC_LETTERS
    if letters < _MIN_LETTERS_TO_JUDGE:
        return False

    cyrillic_share = cyrillic / letters
    if form_language in ("uz", "en"):
        return cyrillic_share > 0.7
    if cyrillic_share < 0.3:
        return True
    if cyrillic < _MIN_CYRILLIC_TO_TELL_RU_FROM_UZ:
        return False
    if form_language == "ru":
        # A place name such as Ўзбекистон in a Russian text stays under this.
        return uzbek / cyrillic > 0.015
    return uzbek == 0  # kiril


def _texts_shown_to_candidates(result: JobAIAnalysisResult) -> list[str]:
    """The job text and the form text, judged separately.

    A model may translate the short questions yet copy the long description
    (or the other way round), so one mixed text could hide either. Company
    name and skills are left out: they are mostly names that stay as written.
    """
    job_text = " ".join((result.position, result.description, result.required_experience))
    form_parts: list[str] = []
    for field in result.application_fields or []:
        form_parts.append(str(field.get("label") or ""))
        form_parts.append(str(field.get("description") or ""))
        form_parts.extend(str(option) for option in field.get("options") or [])
    return [job_text, " ".join(form_parts)]


def needs_translation(result: JobAIAnalysisResult, form_language: str | None) -> bool:
    """True when the AI answered in another language than the form's."""
    if form_language not in FORM_LANGUAGE_NAMES:
        return False
    return any(
        is_in_other_language(text, form_language)
        for text in _texts_shown_to_candidates(result)
    )


_TRANSLATION_SYSTEM_PROMPT = (
    "You translate job vacancies.\n"
    "Return ONLY one valid JSON object.\n"
    "Do not use Markdown.\n"
    "Do not add explanations before or after the JSON."
)

_TRANSLATION_PROMPT_TEMPLATE = """\
Translate every string value of the JSON object below into {language_name}.

Rules:
1. Keep the JSON structure and the keys exactly as they are, and keep every
   list the same length and in the same order.
2. Keep company, product, brand and tool names (for example Google Ads,
   Telegram, GA4) and URLs as they are.
3. Translate only: do not add, drop or change any information.
4. Return ONLY the JSON object.

JSON:
{payload}"""


def _translation_source(result: JobAIAnalysisResult) -> dict[str, Any]:
    """The candidate-facing texts of an analysis, for the translation request."""
    return {
        "position": result.position,
        "description": result.description,
        "required_skills": result.required_skills,
        "required_experience": result.required_experience,
        "application_fields": [
            {
                "label": field.get("label", ""),
                "description": field.get("description", ""),
                "options": field.get("options") or [],
            }
            for field in result.application_fields or []
        ],
    }


def _parse_json_object(text: str, model: str | None = None) -> dict[str, Any]:
    """Parse a reply that must be one JSON object."""
    try:
        parsed = json.loads(_strip_json_markdown(text))
    except json.JSONDecodeError:
        raise AIInvalidResponseError(
            "AI service returned a response that is not valid JSON."
        ) from None
    if parsed == {}:
        raise AIEmptyResponseError(model)
    if not isinstance(parsed, dict):
        raise AIInvalidResponseError("AI service returned data that is not a JSON object.")
    return parsed


def _translated_text(original: str, translated: Any) -> str:
    """The translation of one text, or the original when there is none."""
    if original.strip() and isinstance(translated, str) and translated.strip():
        return translated.strip()
    return original


def _apply_translation(
    result: JobAIAnalysisResult, translated: dict[str, Any]
) -> JobAIAnalysisResult:
    """Put the translated texts into ``result``, keeping everything else.

    Only texts are taken from the reply: keys, types and required flags stay
    as the analysis set them, and the fields go through the same normaliser
    again. Any part the reply leaves out or reshapes keeps its original text.
    """
    updates: dict[str, Any] = {
        name: _translated_text(getattr(result, name), translated.get(name))
        for name in ("position", "description", "required_skills", "required_experience")
    }

    fields = result.application_fields or []
    items = translated.get("application_fields")
    if fields and isinstance(items, list) and len(items) == len(fields):
        merged: list[dict[str, Any]] = []
        for field, item in zip(fields, items):
            field = dict(field)
            if isinstance(item, dict):
                field["label"] = _translated_text(field.get("label", ""), item.get("label"))
                field["description"] = _translated_text(
                    field.get("description", ""), item.get("description")
                )
                options = field.get("options") or []
                new_options = item.get("options")
                if (
                    isinstance(new_options, list)
                    and len(new_options) == len(options)
                    and all(isinstance(o, str) and o.strip() for o in new_options)
                ):
                    field["options"] = [o.strip() for o in new_options]
            merged.append(field)
        renormalised = normalise_application_fields(merged)
        if len(renormalised) == len(fields):
            updates["application_fields"] = renormalised

    return result.model_copy(update=updates)


async def _translate_analysis(
    result: JobAIAnalysisResult,
    form_language: str,
    *,
    client: httpx.AsyncClient,
    url: str,
    headers: dict[str, str],
    cfg: dict[str, Any],
) -> JobAIAnalysisResult:
    """Translate the candidate-facing texts of ``result`` into the form language."""
    prompt = _TRANSLATION_PROMPT_TEMPLATE.format(
        language_name=FORM_LANGUAGE_NAMES[form_language],
        payload=json.dumps(_translation_source(result), ensure_ascii=False, indent=2),
    )
    payload = _build_payload(cfg, prompt, system_prompt=_TRANSLATION_SYSTEM_PROMPT)
    translated = await _request_and_parse(
        client, url, payload=payload, headers=headers, cfg=cfg, parse=_parse_json_object
    )
    return _apply_translation(result, translated)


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
    system_prompt: str = _SYSTEM_PROMPT,
    max_tokens: int = _DEFAULT_MAX_TOKENS,
) -> dict[str, Any]:
    """Build the request payload for the AI provider.

    ``system_prompt``/``max_tokens`` default to the vacancy-analysis values so
    every other AI feature (e.g. application analysis) reuses this single
    provider payload builder instead of duplicating provider knowledge.
    """
    provider = cfg["provider"]
    model = cfg["model"]

    if provider == "gemini":
        generation_config: dict[str, Any] = {
            "temperature": 0.1,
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
            "temperature": 0.1,
        }

    # OpenAI-compatible providers (OpenRouter, Groq, OpenAI, DeepSeek, Generic)
    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.1,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
    }
    if provider == "openrouter":
        payload["reasoning"] = {"enabled": False}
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


def _parse_job_response(text: str, model: str | None = None) -> JobAIAnalysisResult:
    """Parse and validate the AI response text into a JobAIAnalysisResult.

    Strips Markdown fences, parses JSON, and validates through Pydantic.
    Suggested ``application_fields`` are normalised against the fixed
    field-type registry: unknown types/malformed entries are dropped here so
    AI output can never inject anything unexpected into the public form.
    Raises AIInvalidResponseError on any failure.
    """
    raw_json = _strip_json_markdown(text)

    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError:
        snippet = raw_json[:200]
        logger.exception(
            "AI provider response content is not valid JSON (first 200 chars): %r",
            snippet,
        )
        raise AIInvalidResponseError(
            "AI service returned a response that is not valid JSON."
        )

    if parsed == {}:
        raise AIEmptyResponseError(model)

    try:
        result = JobAIAnalysisResult.model_validate(parsed)
    except ValidationError as exc:
        logger.exception("AI response failed Pydantic validation: model=%s %s", model, exc)
        raise AIInvalidResponseError(
            "AI service returned data that does not match the expected format."
        )

    # Normalise the AI's application-field suggestions against the fixed
    # registry (lenient: invalid entries are dropped, never raise). The
    # public form's UI is unaffected by whatever a model returns here.
    if parsed and isinstance(parsed.get("application_fields"), list):
        normalised = normalise_application_fields(parsed["application_fields"])
        # Only expose suggestions when at least one usable field survived.
        result.application_fields = normalised or None

    return result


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
        except Exception:
            logger.exception("Unexpected error calling AI provider (provider=%s)", provider)
            if attempt >= max_retries:
                raise AIProviderUnavailableError() from None
            continue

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
) -> T:
    """Send one AI request and parse its reply with ``parse(text, model)``.

    Shared by every AI feature. An empty answer (no text, or ``{}``) is
    retried once, since overloaded models return one now and then; every other
    failure is raised at once. Transport retries (429/503/network) happen
    inside :func:`_make_request_with_retry` as before.
    """
    model = cfg.get("model")
    for attempt in range(_EMPTY_ANSWER_RETRIES + 1):
        response = await _make_request_with_retry(
            client, "POST", url, json=payload, headers=headers, cfg=cfg
        )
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


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def analyze_vacancy(
    vacancy_content: str,
    *,
    cfg: dict[str, Any],
    form_language: str | None = None,
) -> JobAIAnalysisResult:
    """Analyse a vacancy using the configured AI provider and return structured job information.

    Args:
        vacancy_content: The full vacancy / job-requirement text to analyse.
        cfg: The requesting user's provider config from
            ``app.services.ai.provider.resolve_for_user``. Required, so no AI
            call can bypass the per-user credential resolution.
        form_language: Language HR chose for the application form (``uz``,
            ``kiril``, ``ru`` or ``en``). Everything candidates see (position,
            description, requirements and the suggested questions) is written
            in it; an answer in the wrong alphabet is translated with one more
            call. ``None`` lets the questions follow the vacancy text.

    Returns:
        JobAIAnalysisResult with the extracted company_name, position,
        description, required_skills and required_experience.

    Raises:
        AIServiceError: On failure modes (timeout, auth, rate limit, invalid
            response, etc.)  The FastAPI router catches this and renders an
            ``HTTPException`` with the matching status code and detail.
    """
    if not vacancy_content or not vacancy_content.strip():
        raise AIServiceError("Vacancy content cannot be empty.", status_code=422)

    max_content_length = cfg["max_content_length"]
    if len(vacancy_content) > max_content_length:
        raise AIServiceError(
            "Vacancy content exceeds the maximum length of "
            f"{max_content_length} characters.",
            status_code=422,
        )

    api_key = cfg["api_key"]
    if not api_key:
        logger.error(
            "AI API key not configured -- refusing to call the AI provider"
        )
        raise AIProviderAuthError(
            "AI service is not configured. Please contact the administrator."
        )

    prompt = _build_prompt(vacancy_content, form_language)
    headers = _build_headers(cfg)
    payload = _build_payload(cfg, prompt)
    provider = cfg["provider"]

    # Provider-specific chat endpoint.
    url = _build_endpoint_url(cfg)

    client = _get_client()

    result = await _request_and_parse(
        client, url, payload=payload, headers=headers, cfg=cfg, parse=_parse_job_response
    )

    logger.info(
        "AI request succeeded: provider=%s model=%s",
        provider,
        cfg["model"],
    )

    # Some models still answer in the vacancy's language. Then one more call
    # translates the answer; if that fails, HR gets the untranslated draft to
    # edit rather than an error.
    if form_language and needs_translation(result, form_language):
        logger.warning(
            "AI answer is not in the form language, translating it: "
            "provider=%s model=%s form_language=%s",
            provider,
            cfg["model"],
            form_language,
        )
        try:
            result = await _translate_analysis(
                result, form_language, client=client, url=url, headers=headers, cfg=cfg
            )
        except AIServiceError as exc:
            logger.warning(
                "Translating the AI answer failed, keeping it as written: "
                "provider=%s model=%s reason=%s",
                provider,
                cfg["model"],
                exc.message,
            )
        else:
            if needs_translation(result, form_language):
                logger.warning(
                    "AI answer is still not in the form language after translating: "
                    "provider=%s model=%s form_language=%s",
                    provider,
                    cfg["model"],
                    form_language,
                )

    # The GitHub and LinkedIn questions come from us, not from the prompt:
    # added after any translation (they are already in the form language),
    # and only to a usable suggestion, since without one the CRM's own
    # starter set (which has them too) is used.
    if result.application_fields:
        result.application_fields = with_profile_link_fields(
            result.application_fields, form_language
        )

    return result
