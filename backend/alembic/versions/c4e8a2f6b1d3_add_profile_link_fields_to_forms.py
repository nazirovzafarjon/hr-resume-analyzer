"""add GitHub and LinkedIn questions to existing application forms

New forms get two optional questions, a GitHub profile and a LinkedIn profile
(keys ``github_url`` and ``linkedin_url``), from the AI suggestion or the CRM
starter set. This gives the forms that already exist the same two questions,
at the end, in the form's language.

The starter set's old combined question "Portfolio or LinkedIn URL" (key
``portfolio_or_linkedin_url``) becomes "Portfolio link" (key
``portfolio_url``), since LinkedIn now has its own question. Only a question
HR left exactly as the starter set wrote it is renamed; one HR reworded stays
as it is.

Data only, no schema change. Idempotent: a form that already has a question
with the key is left alone, so running it again (or on a form HR already
gave the questions) changes nothing. Answers already submitted are separate
snapshots and are not touched. Downgrade keeps the questions: once a form
is live, candidates may have answered them, and HR can remove them in the
builder.

The texts are copied here on purpose (not imported from the app), so this
revision keeps doing the same thing when the app's texts change later.

Revision ID: c4e8a2f6b1d3
Revises: b7e2c9d4f1a6
Create Date: 2026-12-07
"""

import secrets
from typing import Any, Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c4e8a2f6b1d3"
down_revision: Union[str, None] = "b7e2c9d4f1a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_MAX_FIELDS = 50

_TEXT: dict[str, dict[str, tuple[str, str]]] = {
    "en": {
        "github_url": ("GitHub profile", "For example: https://github.com/username"),
        "linkedin_url": ("LinkedIn profile", "For example: https://www.linkedin.com/in/username"),
        "portfolio_url": ("Portfolio link", ""),
    },
    "uz": {
        "github_url": ("GitHub profili", "Masalan: https://github.com/username"),
        "linkedin_url": ("LinkedIn profili", "Masalan: https://www.linkedin.com/in/username"),
        "portfolio_url": ("Portfolio havolasi", ""),
    },
    "kiril": {
        "github_url": ("GitHub профили", "Масалан: https://github.com/username"),
        "linkedin_url": ("LinkedIn профили", "Масалан: https://www.linkedin.com/in/username"),
        "portfolio_url": ("Портфолио ҳаволаси", ""),
    },
    "ru": {
        "github_url": ("Профиль GitHub", "Например: https://github.com/username"),
        "linkedin_url": ("Профиль LinkedIn", "Например: https://www.linkedin.com/in/username"),
        "portfolio_url": ("Ссылка на портфолио", ""),
    },
}

#: The old combined question exactly as the starter set wrote it, per language.
_LEGACY_PORTFOLIO_LABELS: dict[str, str] = {
    "Portfolio or LinkedIn URL": "en",
    "Portfolio yoki LinkedIn havolasi": "uz",
    "Портфолио ёки LinkedIn ҳаволаси": "kiril",
    "Портфолио или ссылка на LinkedIn": "ru",
}

#: Starter-set labels that reveal the language of a form saved before the
#: form language was stored.
_STARTER_LABELS: dict[str, str] = {
    "Full name": "en",
    "To'liq ism": "uz",
    "Тўлиқ исм": "kiril",
    "Полное имя": "ru",
    "Elektron pochta": "uz",
    "Электрон почта": "kiril",
    "Электронная почта": "ru",
    **_LEGACY_PORTFOLIO_LABELS,
}

_UZBEK_CYRILLIC = set("ўқғҳЎҚҒҲ")


def _form_language(fields: list[dict[str, Any]], stored: str | None) -> str:
    """The form's language: as stored, else guessed from its labels."""
    if stored in _TEXT:
        return stored
    labels = [str(field.get("label", "")).strip() for field in fields]
    for label in labels:
        if label in _STARTER_LABELS:
            return _STARTER_LABELS[label]
    text = " ".join(labels)
    if any("а" <= char.lower() <= "я" or char in _UZBEK_CYRILLIC for char in text):
        return "kiril" if any(char in _UZBEK_CYRILLIC for char in text) else "ru"
    return "en"


def upgrade_form_fields(fields: Any, language: str | None) -> list[dict[str, Any]] | None:
    """The form's questions with the profile links added, or ``None`` if unchanged."""
    if not isinstance(fields, list):
        return None
    questions = [field for field in fields if isinstance(field, dict)]
    if len(questions) != len(fields):
        return None  # Not a form this code wrote; leave it to HR.

    lang = _form_language(questions, language)
    keys = {field.get("key") for field in questions}
    changed = False

    result: list[dict[str, Any]] = []
    for field in questions:
        label = str(field.get("label", "")).strip()
        if (
            field.get("key") == "portfolio_or_linkedin_url"
            and field.get("type") == "url"
            and label in _LEGACY_PORTFOLIO_LABELS
            and "portfolio_url" not in keys
        ):
            field = {
                **field,
                "key": "portfolio_url",
                "label": _TEXT[_LEGACY_PORTFOLIO_LABELS[label]]["portfolio_url"][0],
            }
            changed = True
        result.append(field)

    for key in ("github_url", "linkedin_url"):
        if key in keys or len(result) >= _MAX_FIELDS:
            continue
        label, description = _TEXT[lang][key]
        result.append(
            {
                "id": f"fld_{secrets.token_hex(4)}",
                "key": key,
                "label": label,
                "type": "url",
                "required": False,
                "description": description,
                "options": [],
                "order": len(result),
            }
        )
        changed = True

    return result if changed else None


def upgrade() -> None:
    forms = sa.table(
        "application_forms",
        sa.column("id", sa.Integer()),
        sa.column("fields", sa.JSON()),
        sa.column("language", sa.String()),
    )
    bind = op.get_bind()
    rows = bind.execute(sa.select(forms.c.id, forms.c.fields, forms.c.language)).all()
    for form_id, fields, language in rows:
        new_fields = upgrade_form_fields(fields, language)
        if new_fields is not None:
            bind.execute(
                sa.update(forms).where(forms.c.id == form_id).values(fields=new_fields)
            )


def downgrade() -> None:
    # Kept on purpose, see the module docstring.
    pass
