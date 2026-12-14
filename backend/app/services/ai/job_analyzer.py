"""AI analysis of a job vacancy: the prompt, the answer's language and translation.

``analyze_vacancy`` is the public entry point; the request itself goes
through ``app.services.ai.transport``.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx
from pydantic import ValidationError

from app.schemas.application_form import normalise_application_fields
from app.schemas.job import JobAIAnalysisResult
from app.services.ai.errors import (
    AIEmptyResponseError,
    AIInvalidResponseError,
    AIProviderAuthError,
    AIServiceError,
)
from app.services.ai.usage import prompt_version
from app.services.ai.transport import (
    _build_endpoint_url,
    _build_headers,
    _build_payload,
    _get_client,
    _request_and_parse,
    _strip_json_markdown,
)
from app.services.profile_links import with_profile_link_fields

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------

#: Bump when the system prompt or the prompt builder changes, so scores of
#: different prompts are never compared as equals. ``tests/test_ai_cost_tracking.py``
#: pins the prompt text to this version and fails until it is bumped.
PROMPT_VERSION = prompt_version("vacancy", "v2")  # v2: temperature 0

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
    payload = _build_payload(cfg, prompt, system_prompt=_SYSTEM_PROMPT)
    provider = cfg["provider"]

    # Provider-specific chat endpoint.
    url = _build_endpoint_url(cfg)

    client = _get_client()

    result = await _request_and_parse(
        client,
        url,
        payload=payload,
        headers=headers,
        cfg=cfg,
        parse=_parse_job_response,
        prompt_version=PROMPT_VERSION,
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
