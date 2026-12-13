"""/settings (notification preferences) and /language."""

from __future__ import annotations

from app.bot.actions.common import (
    Buttons,
    Reply,
    _button,
    _role,
    home_row,
)
from app.bot.texts import (
    LANGUAGE_NAMES,
    t,
)
from app.core.database import SessionLocal
from app.models.telegram_link import TelegramAccountKind
from app.services.telegram import linking
from app.services.telegram.linking import TelegramProfile

# ---------------------------------------------------------------------------
# /settings: notification preferences (phase 5)
# ---------------------------------------------------------------------------

#: Switches per account kind, in button order (column ``notify_<key>``).
PREFERENCES: dict[TelegramAccountKind, tuple[str, ...]] = {
    TelegramAccountKind.HR: ("new_applications", "reminders", "analysis"),
    TelegramAccountKind.CANDIDATE: ("status", "reminders"),
}


def settings_page(profile: TelegramProfile, origin: str = "") -> Reply:
    """Every switch of every account linked to this Telegram user.

    ``origin`` is the menu the page was opened from (``hr``/``candidate``, or
    empty for ``/settings``): the switches carry it, so "Main menu" returns
    there however many switches were flipped.
    """
    lang = profile.language_code
    origin = _role(origin)
    suffix_data = f":{origin}" if origin else ""
    with SessionLocal() as db:
        links = linking.links_for_telegram_user(db, profile.telegram_user_id)
        if not links:
            return Reply(t(lang, "settings_none"), [[_language_button(lang, origin)]])
        lines = [t(lang, "settings_header")]
        buttons: Buttons = []
        both = len(links) > 1
        for link in sorted(links, key=lambda item: item.kind != TelegramAccountKind.HR):
            heading = "settings_hr" if link.kind == TelegramAccountKind.HR else "settings_candidate"
            lines += ["", t(lang, heading)]
            for key in PREFERENCES[link.kind]:
                mark = "✅" if getattr(link, f"notify_{key}") else "🔕"
                # The candidate's switch also covers interview changes (phase 7).
                text_key = "pref_interviews" if (link.kind, key) == (TelegramAccountKind.CANDIDATE, "reminders") else f"pref_{key}"
                label = f"{mark} {t(lang, text_key)}"
                lines.append(label)
                # With two accounts linked, say which one the button belongs to.
                suffix = f" · {'HR' if link.kind == TelegramAccountKind.HR else '👤'}" if both else ""
                buttons.append(
                    [{"text": label + suffix, "callback_data": f"cfg:{link.kind.value}:{key}{suffix_data}"}]
                )
        buttons.append([_language_button(lang, origin)])
        buttons.append(home_row(lang, origin))
    return Reply("\n".join(lines), buttons)


def toggle_setting(profile: TelegramProfile, kind: str, key: str, origin: str = "") -> Reply:
    """Flip one switch on this Telegram user's own link, then redraw."""
    lang = profile.language_code
    try:
        account_kind = TelegramAccountKind(kind)
    except ValueError:
        return Reply(t(lang, "error"), [home_row(lang)])
    if key not in PREFERENCES[account_kind]:
        return Reply(t(lang, "error"), [home_row(lang)])
    with SessionLocal() as db:
        for link in linking.links_for_telegram_user(db, profile.telegram_user_id):
            if link.kind == account_kind:
                column = f"notify_{key}"
                setattr(link, column, not getattr(link, column))
                db.commit()
                break
    return settings_page(profile, origin)


# ---------------------------------------------------------------------------
# /language: the bot's language, picked by the user
# ---------------------------------------------------------------------------

#: ``lang:<code>[:<role>]`` picks a language; ``lang:open[:<role>]`` shows the
#: choices. ``<role>`` is the menu the screen was opened from.
LANGUAGE_OPEN = "open"


def _language_button(lang: str | None, origin: str = "") -> dict[str, str]:
    suffix = f":{origin}" if origin else ""
    return _button(lang, "btn_language", f"lang:{LANGUAGE_OPEN}{suffix}")


def language_page(profile: TelegramProfile, origin: str = "") -> Reply:
    """The four languages, the current one ticked."""
    lang = profile.language_code
    current = linking.normalize_language(lang)
    origin = _role(origin)
    suffix = f":{origin}" if origin else ""
    choices = [
        {
            "text": f"{'✅ ' if code == current else ''}{LANGUAGE_NAMES[code]}",
            "callback_data": f"lang:{code}{suffix}",
        }
        for code in linking.SUPPORTED_LANGUAGES
    ]
    rows: Buttons = [choices[i:i + 2] for i in range(0, len(choices), 2)]
    rows.append(home_row(lang, origin))
    return Reply(t(lang, "language_pick"), rows)


def choose_language(profile: TelegramProfile, code: str, origin: str = "") -> tuple[Reply, str | None]:
    """Store the picked language and answer in it.

    Returns the reply and the stored language (``None`` when ``code`` is not
    one of the bot's languages, e.g. forged callback data).
    """
    if code not in linking.SUPPORTED_LANGUAGES:
        return Reply(t(profile.language_code, "error"), [home_row(profile.language_code)]), None
    with SessionLocal() as db:
        linking.choose_language(db, profile.telegram_user_id, code)
    origin = _role(origin)
    text = t(code, "language_saved", language=LANGUAGE_NAMES[code])
    return Reply(text, [[_language_button(code, origin)], home_row(code, origin)]), code
