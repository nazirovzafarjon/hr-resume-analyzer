"""Sign in to the CRM from the Telegram Mini App.

Telegram opens the Mini App with *init data*: a query string that describes
the Telegram user and is signed with a key derived from the bot token
(https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app).
Only Telegram and this server know that key, so valid init data proves which
Telegram user opened the app.

The CRM sends the init data here once, right after opening. The API checks
the signature and its age, looks up the account that Telegram user linked
through the bot (``/start <token>``, see ``linking``), and issues the same
session a password sign-in would. Nothing in the init data is read before its
signature checks out, and accounts are never matched on anything but a link
the user created themselves.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.roles import SessionRole
from app.models.telegram_link import TelegramAccountKind
from app.models.user import User
from app.services import auth as auth_service
from app.services import candidate_auth
from app.services.audit import AuditContext
from app.services.telegram import linking

#: Real init data is a few hundred bytes; anything far larger is not Telegram's.
MAX_INIT_DATA_LENGTH = 4096
#: Tolerated clock difference between Telegram and this server.
CLOCK_SKEW_SECONDS = 60
#: Path of the CRM page that receives the Mini App launch.
LAUNCH_PATH = "/tg"


class InitDataError(ValueError):
    """The init data is malformed, forged, or too old (-> 401)."""


class NotLinkedError(LookupError):
    """The Telegram user has no usable link of the requested kind (-> 404)."""


@dataclass(frozen=True)
class WebAppUser:
    telegram_user_id: int
    language_code: str | None


@dataclass(frozen=True)
class WebAppSession:
    kind: TelegramAccountKind
    access_token: str
    refresh_token: str | None


def _secret_key(bot_token: str) -> bytes:
    return hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()


def _signature(fields: dict[str, str], bot_token: str) -> str:
    check_string = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    return hmac.new(_secret_key(bot_token), check_string.encode(), hashlib.sha256).hexdigest()


def sign_init_data(fields: dict[str, str], bot_token: str) -> str:
    """Init data signed the way Telegram signs it (tests and local tooling)."""
    return urlencode({**fields, "hash": _signature(fields, bot_token)})


def verify_init_data(
    init_data: str,
    *,
    bot_token: str,
    max_age_seconds: int,
    now: datetime | None = None,
) -> WebAppUser:
    """Check the signature and age of Mini App init data and return its user.

    Every field except ``hash`` is signed, ``signature`` (Telegram's Ed25519
    proof for third parties) included.

    Raises:
        InitDataError: Malformed, wrongly signed, expired or without a user.
    """
    if not init_data or len(init_data) > MAX_INIT_DATA_LENGTH:
        raise InitDataError("Telegram data is missing or too long.")
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except ValueError as exc:
        raise InitDataError("Telegram data is not a valid query string.") from exc
    fields = dict(pairs)
    if len(fields) != len(pairs):
        # A repeated key could be read differently here and by Telegram.
        raise InitDataError("Telegram data repeats a field.")

    received = fields.pop("hash", "")
    if not received or not hmac.compare_digest(_signature(fields, bot_token), received):
        raise InitDataError("Telegram data signature does not match.")

    try:
        auth_date = int(fields["auth_date"])
    except (KeyError, ValueError) as exc:
        raise InitDataError("Telegram data has no valid auth_date.") from exc
    current = (now or datetime.now(timezone.utc)).timestamp()
    if not -CLOCK_SKEW_SECONDS <= current - auth_date <= max_age_seconds:
        raise InitDataError("Telegram data has expired.")

    try:
        user = json.loads(fields["user"])
        telegram_user_id = int(user["id"])
    except (KeyError, ValueError, TypeError) as exc:
        raise InitDataError("Telegram data has no user.") from exc
    language = user.get("language_code")
    return WebAppUser(telegram_user_id, language if isinstance(language, str) else None)


def open_session(
    db: Session,
    init_data: str,
    kind: TelegramAccountKind | None = None,
    context: AuditContext | None = None,
) -> WebAppSession:
    """Exchange Mini App init data for a CRM session of a linked account.

    ``kind`` picks the HR or the candidate account; without it the HR account
    wins when the Telegram user linked both (the bot's menu button opens the
    app without saying which).

    An HR session always opens the HR workspace, even for a superuser: the
    admin console stays one explicit switch away, as after any sign-in.

    Raises:
        InitDataError: See :func:`verify_init_data`.
        NotLinkedError: No active, verified account of that kind is linked.
    """
    user = verify_init_data(
        init_data,
        bot_token=settings.TELEGRAM_BOT_TOKEN,
        max_age_seconds=settings.TELEGRAM_WEBAPP_AUTH_MAX_AGE_SECONDS,
    )
    links = linking.links_for_telegram_user(db, user.telegram_user_id)
    links = [link for link in links if kind is None or link.kind == kind]
    if not links:
        raise NotLinkedError()
    link = min(links, key=lambda item: item.kind != TelegramAccountKind.HR)
    owner = linking.owner_of(db, link)
    if owner is None:
        # The link outlived its account: treat it as not linked (was a 500).
        raise NotLinkedError()
    if isinstance(owner, User):
        auth_service.record_sign_in(db, owner, "telegram", context)
        token = auth_service.issue_token(owner, SessionRole.USER)
        return WebAppSession(link.kind, token.access_token, token.refresh_token)
    tokens = candidate_auth.begin_session(db, owner)
    return WebAppSession(link.kind, tokens.access_token, tokens.refresh_token)


def launch_url(kind: TelegramAccountKind | str | None = None, next_path: str | None = None) -> str | None:
    """The URL a ``web_app`` button opens, or ``None`` without a public CRM.

    ``kind`` says which account to sign in with, ``next_path`` which CRM page
    to show after signing in (the CRM accepts only same-site paths).
    """
    base = settings.telegram_webapp_base_url
    if base is None:
        return None
    query = {}
    if kind:
        query["as"] = kind.value if isinstance(kind, TelegramAccountKind) else kind
    if next_path:
        query["next"] = next_path
    return f"{base}{LAUNCH_PATH}" + (f"?{urlencode(query)}" if query else "")
