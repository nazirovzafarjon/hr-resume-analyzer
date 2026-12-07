"""Candidate profile links: GitHub, LinkedIn and portfolio.

Every AI-suggested application form gets two optional questions, a GitHub
profile and a LinkedIn profile (keys ``github_url`` and ``linkedin_url``). HR
can still remove them in the form builder: they are added to the suggestion,
not enforced on save.

The links only help HR look the candidate up. They are never sent to the AI
(see ``build_form_answers``), and HR sees them as "candidate-provided, not
verified" buttons.

Security: a profile link must point at the real site. The text is parsed,
checked part by part (scheme, no credentials, no port, exact host, strict path
pattern) and rebuilt from the checked parts, so what is stored, and later put
behind HR's button, is always ``https://github.com/...`` or
``https://www.linkedin.com/in/...``, whatever the candidate typed. Query
strings and fragments (tracking parameters) are dropped.
"""

import re
from typing import Any
from urllib.parse import urlsplit

from app.schemas.application_form import MAX_FIELDS, normalise_application_fields

GITHUB_KEY = "github_url"
LINKEDIN_KEY = "linkedin_url"
PORTFOLIO_KEY = "portfolio_url"
#: The starter set's old combined question ("Portfolio or LinkedIn URL").
LEGACY_PORTFOLIO_KEY = "portfolio_or_linkedin_url"

#: Answers under these keys are links for HR only, never AI input.
PROFILE_LINK_KEYS: frozenset[str] = frozenset({GITHUB_KEY, LINKEDIN_KEY})

_MAX_LINK_LENGTH = 500

#: Whitespace, backslashes (browsers read ``\\`` as ``/`` while Python's URL
#: parser does not, a classic host-confusion trick), quotes, angle brackets
#: and control characters never appear in a real profile link.
_FORBIDDEN_CHARS = re.compile(r"[\s\\<>\"'`\x00-\x1f\x7f]")

_GITHUB_HOSTS = frozenset({"github.com", "www.github.com"})
#: A GitHub user or organisation (1-39 letters, digits or hyphens, not
#: starting with a hyphen), optionally followed by one repository.
_GITHUB_PATH = re.compile(
    r"^/(?P<owner>[A-Za-z0-9][A-Za-z0-9-]{0,38})(?P<repo>/[A-Za-z0-9._-]{1,100})?/?$"
)

#: linkedin.com, www.linkedin.com or a country site such as uz.linkedin.com.
_LINKEDIN_HOST = re.compile(r"^(?:www\.|[a-z]{2}\.)?linkedin\.com$")
#: A personal profile. Non-Latin profile names arrive percent-encoded or as
#: Unicode letters (``\w`` is Unicode-aware).
_LINKEDIN_PATH = re.compile(r"^/in/(?P<slug>[\w%-]{3,100})/?$")


def _split_link(text: str) -> tuple[str, str] | None:
    """``(host, path)`` of a candidate's link, or ``None`` if it is unusable.

    A link typed without a scheme (``github.com/name``) is read as https.
    """
    text = text.strip()
    if not text or len(text) > _MAX_LINK_LENGTH or _FORBIDDEN_CHARS.search(text):
        return None
    if "://" not in text:
        text = f"https://{text}"
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https"):
        return None
    if parts.username is not None or parts.password is not None or port is not None:
        return None
    return (parts.hostname or "").lower(), parts.path


def normalise_github_url(text: str) -> str | None:
    """The canonical ``https://github.com/<owner>[/<repo>]`` link, or ``None``."""
    split = _split_link(text)
    if split is None or split[0] not in _GITHUB_HOSTS:
        return None
    match = _GITHUB_PATH.match(split[1])
    if match is None or match["repo"] in ("/.", "/.."):
        return None
    return f"https://github.com/{match['owner']}{match['repo'] or ''}"


def normalise_linkedin_url(text: str) -> str | None:
    """The canonical ``https://www.linkedin.com/in/<name>`` link, or ``None``."""
    split = _split_link(text)
    if split is None or not _LINKEDIN_HOST.match(split[0]):
        return None
    match = _LINKEDIN_PATH.match(split[1])
    if match is None:
        return None
    return f"https://www.linkedin.com/in/{match['slug']}"


_NORMALISERS = {
    GITHUB_KEY: normalise_github_url,
    LINKEDIN_KEY: normalise_linkedin_url,
}

_EXAMPLES = {
    GITHUB_KEY: "a GitHub profile link, like https://github.com/username",
    LINKEDIN_KEY: "a LinkedIn profile link, like https://www.linkedin.com/in/username",
}


def is_profile_link_key(key: str) -> bool:
    return key in _NORMALISERS


def normalise_profile_link(key: str, text: str) -> str | None:
    """Canonical link for a ``github_url``/``linkedin_url`` answer, or ``None``."""
    return _NORMALISERS[key](text)


def profile_link_example(key: str) -> str:
    """What a valid answer looks like, for a candidate-facing error message."""
    return _EXAMPLES[key]


# ---------------------------------------------------------------------------
# Form questions
# ---------------------------------------------------------------------------

#: Label and help text of each question, per form language. These are form
#: data in the language HR chose, mirrored by the CRM starter set
#: (``crm/src/utils/applicationFields.ts``).
FIELD_TEXT: dict[str, dict[str, tuple[str, str]]] = {
    "en": {
        GITHUB_KEY: ("GitHub profile", "For example: https://github.com/username"),
        LINKEDIN_KEY: ("LinkedIn profile", "For example: https://www.linkedin.com/in/username"),
        PORTFOLIO_KEY: ("Portfolio link", ""),
    },
    "uz": {
        GITHUB_KEY: ("GitHub profili", "Masalan: https://github.com/username"),
        LINKEDIN_KEY: ("LinkedIn profili", "Masalan: https://www.linkedin.com/in/username"),
        PORTFOLIO_KEY: ("Portfolio havolasi", ""),
    },
    "kiril": {
        GITHUB_KEY: ("GitHub профили", "Масалан: https://github.com/username"),
        LINKEDIN_KEY: ("LinkedIn профили", "Масалан: https://www.linkedin.com/in/username"),
        PORTFOLIO_KEY: ("Портфолио ҳаволаси", ""),
    },
    "ru": {
        GITHUB_KEY: ("Профиль GitHub", "Например: https://github.com/username"),
        LINKEDIN_KEY: ("Профиль LinkedIn", "Например: https://www.linkedin.com/in/username"),
        PORTFOLIO_KEY: ("Ссылка на портфолио", ""),
    },
}


def _question(key: str, language: str | None) -> dict[str, Any]:
    label, description = FIELD_TEXT.get(language or "", FIELD_TEXT["en"])[key]
    return {
        "key": key,
        "label": label,
        "type": "url",
        "required": False,
        "description": description,
    }


def _mentions(field: dict[str, Any], *words: str) -> bool:
    text = f"{field.get('key', '')} {field.get('label', '')}".lower()
    return any(word in text for word in words)


def with_profile_link_fields(
    fields: list[dict[str, Any]], language: str | None
) -> list[dict[str, Any]]:
    """An AI form suggestion with the GitHub and LinkedIn questions added.

    The AI's own LinkedIn or GitHub questions are replaced by ours, so the
    candidate is never asked twice; when such a question also asked for a
    portfolio ("Portfolio or LinkedIn URL"), a separate portfolio question
    takes its place. Everything else stays as the AI suggested it. The result
    goes through the same normaliser as any suggestion (fresh ids, unique
    keys, sequential order).
    """
    kept: list[dict[str, Any]] = []
    wants_portfolio = False
    for field in fields:
        if _mentions(field, "linkedin", "github"):
            wants_portfolio = wants_portfolio or _mentions(field, "portfolio", "портфолио")
            continue
        kept.append(field)

    added = [_question(GITHUB_KEY, language), _question(LINKEDIN_KEY, language)]
    has_portfolio = any(field.get("key") == PORTFOLIO_KEY for field in kept)
    if wants_portfolio and not has_portfolio:
        added.append(_question(PORTFOLIO_KEY, language))

    return normalise_application_fields(kept[: MAX_FIELDS - len(added)] + added)
