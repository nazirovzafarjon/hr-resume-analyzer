"""Shared building blocks: the Reply type, buttons and role helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.bot.texts import (
    t,
)
from app.models.telegram_link import TelegramAccountKind

# ---------------------------------------------------------------------------
# Candidate: /applications (phase 2)
# ---------------------------------------------------------------------------

PAGE_SIZE = 5

Buttons = list[list[dict[str, Any]]]


@dataclass(frozen=True)
class Reply:
    """A message to send or edit: HTML text plus inline keyboard rows.

    ``awaiting_input`` asks the handler to treat the user's next plain text
    message as the answer (the meeting link, phase 6; a search, phase 8).
    """

    text: str
    buttons: Buttons = field(default_factory=list)
    awaiting_input: bool = False
    #: ``(content, filename)`` of a file to send, with ``text`` as its caption (phase 8).
    document: tuple[bytes, str] | None = None


# ---------------------------------------------------------------------------
# Navigation: no screen is a dead end
# ---------------------------------------------------------------------------
#
# A screen opened from the home menu ends with a "Main menu" button; a screen
# further down ends with one row holding "back" (one step up) and "Main menu".
# A question waiting for a typed answer carries a cancel button, so /cancel is
# never the only way out. ``home:<role>`` reopens that account's menu; an
# empty role means the only linked account's menu, or the role picker.

HR_ROLE = TelegramAccountKind.HR.value
CANDIDATE_ROLE = TelegramAccountKind.CANDIDATE.value
#: Callback of the cancel button under a question (``Reply.awaiting_input``).
CANCEL_INPUT = "nav:cancel"


def _role(value: str | None) -> str:
    """A ``home:<role>`` value from callback data: a known role or ``""``."""
    return value if value in (HR_ROLE, CANDIDATE_ROLE) else ""


def _button(lang: str | None, key: str, data: str) -> dict[str, str]:
    return {"text": t(lang, key), "callback_data": data}


def home_row(lang: str | None, role: str = "", back: dict[str, str] | None = None) -> list[dict[str, str]]:
    """A screen's last row: one step back (when there is one) and the main menu."""
    home = _button(lang, "btn_home", f"home:{role}")
    return [back, home] if back else [home]


def _cancel_input(lang: str | None) -> Buttons:
    """Under a question: cancel with a tap instead of typing /cancel."""
    return [[_button(lang, "btn_cancel", CANCEL_INPUT)]]


def _not_hr(lang: str | None) -> Reply:
    """An HR button pressed without a usable HR link: say why, offer the menu."""
    return Reply(t(lang, "hr_not_hr"), [home_row(lang)])


def _not_candidate(lang: str | None) -> Reply:
    return Reply(t(lang, "apps_not_candidate"), [home_row(lang)])
