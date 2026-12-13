"""/start, the home screen and role picker, /status, /unlink and /help."""

from __future__ import annotations

import html

from app.bot.actions.common import (
    Buttons,
    Reply,
    home_row,
)
from app.bot.texts import (
    t,
)
from app.core.config import settings
from app.core.database import SessionLocal
from app.models.telegram_link import TelegramAccountKind
from app.services.telegram import linking, webapp
from app.services.telegram.linking import TelegramProfile


def _site_line() -> str:
    return html.escape(settings.FRONTEND_BASE_URL)


def start(profile: TelegramProfile, payload: str | None) -> str:
    """``/start`` with a link token links the account; without one it shows the home screen."""
    lang = profile.language_code
    if payload:
        with SessionLocal() as db:
            try:
                result = linking.consume_link_token(db, payload.strip(), profile)
            except linking.LinkTokenError as exc:
                return t(lang, f"token_{exc.code}")
            owner = linking.owner_of(db, result.link)
            key = "linked_hr" if result.link.kind == TelegramAccountKind.HR else "linked_candidate"
            text = t(lang, key, email=html.escape(owner.email if owner else ""))
            if result.replaced_email:
                # The same Telegram held another account of this kind: say it is gone.
                text += "\n\n" + t(lang, "linked_replaced", email=html.escape(result.replaced_email))
            return text
    return home(profile).text


# ---------------------------------------------------------------------------
# Home screen and role picker
# ---------------------------------------------------------------------------
#
# One person may hold an HR account and a candidate account with the same
# email, and one Telegram user may link both. The bot keeps no "active role":
# notifications of both accounts always arrive, and every command already
# knows which account it serves. Only the home screen differs: with both
# linked, /start asks which menu to show and each menu offers a switch to the
# other one (``home:<kind>`` buttons, nothing stored).

#: Menu order: HR first, like ``/settings``.
ROLE_ORDER = (TelegramAccountKind.HR, TelegramAccountKind.CANDIDATE)

#: Quick actions per account kind: rows of ``(text key, callback data)``.
HOME_MENUS: dict[TelegramAccountKind, tuple[tuple[tuple[str, str], ...], ...]] = {
    TelegramAccountKind.HR: (
        (("btn_home_hr_apps", "hr:ls:all:0:0"), ("btn_home_new", "hr:new:0")),
        (("btn_home_jobs", "hr:jl:0"), ("btn_home_interviews", "hr:ivl:today:0")),
        (("btn_home_stats", "hr:st:7d"),),
    ),
    TelegramAccountKind.CANDIDATE: ((("btn_home_my_apps", "apps:0"),),),
}


def _linked_emails(db, profile: TelegramProfile) -> dict[TelegramAccountKind, str]:
    """``{kind: email}`` of the accounts this Telegram user may use, HR first."""
    emails = {}
    for link in linking.links_for_telegram_user(db, profile.telegram_user_id):
        owner = linking.owner_of(db, link)
        if owner is not None:
            emails[link.kind] = owner.email
    return {kind: emails[kind] for kind in ROLE_ORDER if kind in emails}


def _menu_role(kinds, role: str | None) -> TelegramAccountKind | None:
    """The menu to show: the one asked for if linked, else the only linked one.

    ``None`` means both accounts are linked and none was picked yet, so the
    home screen asks which one to work with.
    """
    if role:
        try:
            kind = TelegramAccountKind(role)
        except ValueError:
            kind = None
        if kind in kinds:
            return kind
    if len(kinds) == 1:
        return next(iter(kinds))
    return None


def _home_rows(lang: str | None, kinds, role: TelegramAccountKind | None) -> Buttons:
    if not kinds:
        return []
    if role is None:
        rows: Buttons = [
            [{"text": t(lang, f"btn_role_{kind.value}"), "callback_data": f"home:{kind.value}"} for kind in kinds]
        ]
    else:
        rows = [[{"text": t(lang, key), "callback_data": data} for key, data in row] for row in HOME_MENUS[role]]
        # The full CRM inside Telegram, signed in as this account (Mini App).
        launch = webapp.launch_url(role)
        if launch:
            rows.append([{"text": t(lang, f"btn_webapp_{role.value}"), "web_app": {"url": launch}}])
    # Settings remember the menu they were opened from, for their "Main menu" button.
    settings_data = f"cfg:open:{role.value}" if role is not None else "cfg:open"
    rows.append([{"text": t(lang, "btn_home_settings"), "callback_data": settings_data}])
    if role is not None and len(kinds) > 1:
        other = next(kind for kind in kinds if kind != role)
        rows.append([{"text": t(lang, f"btn_switch_{other.value}"), "callback_data": f"home:{other.value}"}])
    return rows


def home_buttons(profile: TelegramProfile, role: str | None = None) -> Buttons:
    """Quick actions under ``/start``: one account's menu, or the role picker."""
    with SessionLocal() as db:
        kinds = list(_linked_emails(db, profile))
    return _home_rows(profile.language_code, kinds, _menu_role(kinds, role))


def home(profile: TelegramProfile, role: str | None = None) -> Reply:
    """The home screen (``/start`` and the ``home:<kind>`` buttons)."""
    lang = profile.language_code
    with SessionLocal() as db:
        # Each visit records activity and the user's current language, which
        # notifications are sent in.
        linking.touch(db, profile.telegram_user_id, profile.chat_id, profile.language_code)
        emails = _linked_emails(db, profile)
    if not emails:
        return Reply(t(lang, "welcome", site=_site_line()))
    kinds = list(emails)
    chosen = _menu_role(kinds, role)
    name = html.escape((profile.first_name or "").strip() or "👤")
    lines = [t(lang, "home_greeting", name=name), ""]
    if chosen is None:
        lines.append(t(lang, "status_header"))
        lines += [t(lang, f"status_{kind.value}", email=html.escape(email)) for kind, email in emails.items()]
        lines += ["", t(lang, "home_pick_role")]
    else:
        lines += [t(lang, f"home_menu_{chosen.value}", email=html.escape(emails[chosen])), "", t(lang, "home_hint")]
    return Reply("\n".join(lines), _home_rows(lang, kinds, chosen))


def status(profile: TelegramProfile) -> str:
    """``/status``: which accounts this Telegram user is linked to."""
    lang = profile.language_code
    with SessionLocal() as db:
        links = linking.links_for_telegram_user(db, profile.telegram_user_id)
        if not links:
            return t(lang, "status_none")
        lines = [t(lang, "status_header")]
        for link in links:
            owner = linking.owner_of(db, link)
            key = "status_hr" if link.kind == TelegramAccountKind.HR else "status_candidate"
            lines.append(t(lang, key, email=html.escape(owner.email if owner else "")))
        return "\n".join(lines)


def unlink(profile: TelegramProfile) -> Reply:
    """``/unlink``: a single linked account is dropped at once; with both, ask which."""
    lang = profile.language_code
    with SessionLocal() as db:
        emails = _linked_emails(db, profile)
        if len(emails) < 2:
            removed = linking.unlink_telegram_user(db, profile.telegram_user_id)
            return Reply(t(lang, "unlinked" if removed else "unlink_none"))
    lines = [t(lang, "unlink_pick"), ""]
    lines += [t(lang, f"status_{kind.value}", email=html.escape(email)) for kind, email in emails.items()]
    buttons: Buttons = [
        [{"text": t(lang, f"btn_role_{kind.value}"), "callback_data": f"unl:{kind.value}"} for kind in emails],
        [{"text": t(lang, "btn_unlink_all"), "callback_data": "unl:all"}],
        [{"text": t(lang, "btn_cancel"), "callback_data": "unl:keep"}],
    ]
    return Reply("\n".join(lines), buttons)


def unlink_choice(profile: TelegramProfile, choice: str) -> Reply:
    """A button under ``/unlink``: ``hr``, ``candidate``, ``all`` or ``keep`` (cancel)."""
    lang = profile.language_code
    if choice == "keep":
        return Reply(t(lang, "cancelled"), [home_row(lang)])
    kind = None
    if choice != "all":
        try:
            kind = TelegramAccountKind(choice)
        except ValueError:
            return Reply(t(lang, "error"), [home_row(lang)])
    with SessionLocal() as db:
        removed = linking.unlink_telegram_user(db, profile.telegram_user_id, kind)
    if not removed:
        return Reply(t(lang, "unlink_none"), [home_row(lang)])
    if kind is None:
        return Reply(t(lang, "unlinked"))
    # Say which account is still linked (if any) rather than assume it, and
    # offer its menu.
    return Reply(t(lang, f"unlinked_{kind.value}") + "\n\n" + status(profile), [home_row(lang)])


def help_text(profile: TelegramProfile) -> str:
    return t(profile.language_code, "help")
