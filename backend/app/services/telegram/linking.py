"""Link and unlink Telegram accounts (see ``models.telegram_link`` for the flow).

Both the API (issuing tokens, showing and removing a link) and the bot
process (consuming a token from ``/start <token>``) go through this module, so
every rule lives in one place:

* tokens are random, single use, short-lived and stored only as a digest;
* issuing a new token supersedes the account's older unused tokens;
* only an active account with a verified email can be linked;
* one account has at most one Telegram chat, and one Telegram account has at
  most one link per kind (re-linking moves the link instead of failing).
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import or_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.config import settings
from app.crud import candidate_account as candidate_crud
from app.crud import user as user_crud
from app.models.candidate_account import CandidateAccount
from app.models.telegram_link import (
    TelegramAccountKind,
    TelegramLink,
    TelegramLinkToken,
    TelegramUserPreference,
)
from app.models.user import User
from app.services import audit
from app.services.audit import AuditAction, AuditContext, AuditResource

#: Languages the bot speaks, in the order ``/language`` offers them; anything
#: else falls back to Uzbek. ``kiril`` is Uzbek in Cyrillic script, the code
#: the CRM and the landing page use: Telegram has no such app language, so
#: only ``/language`` (or a ``uz-Cyrl`` tag) selects it.
SUPPORTED_LANGUAGES = ("uz", "kiril", "ru", "en")

Owner = User | CandidateAccount


class TelegramNotConfiguredError(RuntimeError):
    """The bot is switched off or has no token/username configured."""


class LinkTokenError(Exception):
    """A ``/start`` token could not be used. ``code`` picks the bot's reply."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class IssuedLinkToken:
    deep_link: str
    expires_at: datetime


@dataclass(frozen=True)
class LinkResult:
    """A new link, and the email of the account of the same kind it pushed out.

    ``replaced_email`` is set when this Telegram user was linked to another
    account of the same kind before (one HR and one candidate link at most).
    """

    link: TelegramLink
    replaced_email: str | None = None


@dataclass(frozen=True)
class TelegramProfile:
    """What the bot knows about the Telegram user who sent ``/start``."""

    telegram_user_id: int
    chat_id: int
    username: str | None = None
    first_name: str | None = None
    language_code: str | None = None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def normalize_language(language_code: str | None) -> str:
    """Reduce Telegram's ``language_code`` (e.g. ``ru-RU``) to a bot language."""
    tag = (language_code or "").replace("_", "-").lower()
    if tag.startswith("uz-cyrl"):
        return "kiril"
    code = tag.split("-")[0]
    return code if code in SUPPORTED_LANGUAGES else "uz"


def _owner_kind(owner: Owner) -> TelegramAccountKind:
    return TelegramAccountKind.HR if isinstance(owner, User) else TelegramAccountKind.CANDIDATE


def _owner_filter(model, owner: Owner):
    if isinstance(owner, User):
        return model.user_id == owner.id
    return model.candidate_account_id == owner.id


def _owner_columns(owner: Owner) -> dict[str, int | None]:
    if isinstance(owner, User):
        return {"user_id": owner.id, "candidate_account_id": None}
    return {"user_id": None, "candidate_account_id": owner.id}


def _owner_can_link(owner: Owner | None) -> bool:
    return owner is not None and owner.is_active and owner.is_email_verified


def _audit(db: Session, owner: Owner, action: str, link: TelegramLink | None) -> None:
    audit.record(
        db,
        action,
        resource_type=AuditResource.TELEGRAM,
        resource_id=link.id if link is not None else None,
        actor=owner if isinstance(owner, User) else None,
        details={
            "kind": _owner_kind(owner).value,
            "candidate_account_id": owner.id if isinstance(owner, CandidateAccount) else None,
        },
        context=AuditContext(),
    )


# ---------------------------------------------------------------------------
# API side
# ---------------------------------------------------------------------------


def get_link(db: Session, owner: Owner) -> TelegramLink | None:
    return db.query(TelegramLink).filter(_owner_filter(TelegramLink, owner)).one_or_none()


def issue_link_token(db: Session, owner: Owner) -> IssuedLinkToken:
    """Create a fresh deep link for ``owner`` and supersede older tokens."""
    if not settings.telegram_configured:
        raise TelegramNotConfiguredError
    now = _utcnow()
    db.query(TelegramLinkToken).filter(
        _owner_filter(TelegramLinkToken, owner), TelegramLinkToken.used_at.is_(None)
    ).update({TelegramLinkToken.used_at: now}, synchronize_session=False)

    raw_token = secrets.token_urlsafe(24)  # 32 chars of [A-Za-z0-9_-], within /start's 64
    expires_at = now + timedelta(minutes=settings.TELEGRAM_LINK_TOKEN_EXPIRE_MINUTES)
    db.add(
        TelegramLinkToken(
            kind=_owner_kind(owner),
            token_hash=hash_token(raw_token),
            expires_at=expires_at,
            **_owner_columns(owner),
        )
    )
    db.commit()
    return IssuedLinkToken(
        deep_link=f"https://t.me/{settings.TELEGRAM_BOT_USERNAME}?start={raw_token}",
        expires_at=expires_at,
    )


def unlink(db: Session, owner: Owner) -> bool:
    """Remove ``owner``'s link. Returns False when there was none."""
    link = get_link(db, owner)
    if link is None:
        return False
    db.delete(link)
    db.commit()
    _audit(db, owner, AuditAction.TELEGRAM_UNLINKED, None)
    return True


# ---------------------------------------------------------------------------
# Bot side
# ---------------------------------------------------------------------------


def _resolve_owner(db: Session, token: TelegramLinkToken) -> Owner | None:
    return _account(db, token.kind, token.user_id, token.candidate_account_id)


def _account(
    db: Session, kind: TelegramAccountKind, user_id: int | None, candidate_account_id: int | None
) -> Owner | None:
    if kind == TelegramAccountKind.HR:
        return user_crud.get_user_by_id(db, user_id) if user_id is not None else None
    if candidate_account_id is None:
        return None
    return candidate_crud.get_by_id(db, candidate_account_id)


def _replaced_email(db: Session, owner: Owner, kind: TelegramAccountKind, telegram_user_id: int) -> str | None:
    """Email of another account of ``kind`` this Telegram user is linked to now."""
    previous = (
        db.query(TelegramLink)
        .filter(TelegramLink.telegram_user_id == telegram_user_id, TelegramLink.kind == kind)
        .one_or_none()
    )
    if previous is None:
        return None
    previous_id = previous.user_id if kind == TelegramAccountKind.HR else previous.candidate_account_id
    if previous_id == owner.id:
        return None
    previous_owner = owner_of(db, previous)
    return previous_owner.email if previous_owner is not None else None


def consume_link_token(db: Session, raw_token: str, profile: TelegramProfile) -> LinkResult:
    """Link the Telegram user behind ``profile`` to the token's account.

    Raises ``LinkTokenError`` with code ``invalid`` (unknown or already used),
    ``expired`` or ``inactive`` (account deactivated or email unverified).
    """
    token = (
        db.query(TelegramLinkToken)
        .filter(TelegramLinkToken.token_hash == hash_token(raw_token))
        .with_for_update()
        .one_or_none()
    )
    if token is None or token.used_at is not None:
        db.rollback()
        raise LinkTokenError("invalid")
    now = _utcnow()
    if token.expires_at <= now:
        db.rollback()
        raise LinkTokenError("expired")
    owner = _resolve_owner(db, token)
    if owner is None or not _owner_can_link(owner):
        db.rollback()
        raise LinkTokenError("inactive")

    token.used_at = now
    replaced_email = _replaced_email(db, owner, token.kind, profile.telegram_user_id)
    # Re-linking replaces: drop this account's old chat and any other account
    # of the same kind that this Telegram user was linked to before.
    db.query(TelegramLink).filter(
        or_(
            _owner_filter(TelegramLink, owner),
            (TelegramLink.telegram_user_id == profile.telegram_user_id)
            & (TelegramLink.kind == token.kind),
        )
    ).delete(synchronize_session=False)
    link = TelegramLink(
        kind=token.kind,
        telegram_user_id=profile.telegram_user_id,
        chat_id=profile.chat_id,
        username=profile.username[:64] if profile.username else None,
        first_name=profile.first_name[:255] if profile.first_name else None,
        language=normalize_language(profile.language_code),
        is_active=True,
        last_seen_at=now,
        **_owner_columns(owner),
    )
    db.add(link)
    db.commit()
    db.refresh(link)
    _audit(db, owner, AuditAction.TELEGRAM_LINKED, link)
    return LinkResult(link=link, replaced_email=replaced_email)


def links_for_telegram_user(db: Session, telegram_user_id: int) -> list[TelegramLink]:
    """Links of one Telegram user whose accounts are still allowed to use the bot."""
    links = (
        db.query(TelegramLink)
        .filter(TelegramLink.telegram_user_id == telegram_user_id)
        .order_by(TelegramLink.kind)
        .all()
    )
    usable = []
    for link in links:
        owner = owner_of(db, link)
        if _owner_can_link(owner):
            usable.append(link)
    return usable


def owner_of(db: Session, link: TelegramLink) -> Owner | None:
    return _account(db, link.kind, link.user_id, link.candidate_account_id)


def chosen_language(db: Session, telegram_user_id: int) -> str | None:
    """The language this Telegram user picked with ``/language``, if any."""
    language = (
        db.query(TelegramUserPreference.language)
        .filter(TelegramUserPreference.telegram_user_id == telegram_user_id)
        .scalar()
    )
    return language if language in SUPPORTED_LANGUAGES else None


def choose_language(db: Session, telegram_user_id: int, language: str) -> str:
    """Store the bot language a Telegram user picked; it wins over the app's.

    The user's links follow at once, so notifications switch language too
    (``touch`` keeps them in step afterwards). Raises ``ValueError`` for a
    language the bot does not speak.
    """
    if language not in SUPPORTED_LANGUAGES:
        raise ValueError(f"unsupported bot language: {language!r}")
    statement = pg_insert(TelegramUserPreference).values(
        telegram_user_id=telegram_user_id, language=language
    )
    db.execute(
        statement.on_conflict_do_update(
            index_elements=[TelegramUserPreference.telegram_user_id],
            set_={"language": language, "updated_at": _utcnow()},
        )
    )
    db.query(TelegramLink).filter(TelegramLink.telegram_user_id == telegram_user_id).update(
        {TelegramLink.language: language}, synchronize_session=False
    )
    db.commit()
    return language


def touch(db: Session, telegram_user_id: int, chat_id: int, language_code: str | None = None) -> None:
    """Record activity and re-enable a chat that had blocked and unblocked the bot.

    Also keeps the notification language in step with the bot's: the bot
    passes the language picked with ``/language`` here, or Telegram's
    current app language when none was picked, so a language changed after
    linking does not leave replies and notifications speaking different
    languages. Telegram does not always send a language; then the stored
    one stays.
    """
    values: dict[Any, Any] = {
        TelegramLink.last_seen_at: _utcnow(),
        TelegramLink.chat_id: chat_id,
        TelegramLink.is_active: True,
    }
    if language_code:
        values[TelegramLink.language] = normalize_language(language_code)
    db.query(TelegramLink).filter(TelegramLink.telegram_user_id == telegram_user_id).update(
        values, synchronize_session=False
    )
    db.commit()


def unlink_telegram_user(
    db: Session, telegram_user_id: int, kind: TelegramAccountKind | None = None
) -> int:
    """Remove a Telegram user's links (the bot's ``/unlink``). Returns the count.

    ``kind`` limits it to the HR or the candidate link; ``None`` removes both.
    """
    query = db.query(TelegramLink).filter(TelegramLink.telegram_user_id == telegram_user_id)
    if kind is not None:
        query = query.filter(TelegramLink.kind == kind)
    links = query.all()
    owners = [owner_of(db, link) for link in links]
    for link in links:
        db.delete(link)
    db.commit()
    for owner in owners:
        if owner is not None:
            _audit(db, owner, AuditAction.TELEGRAM_UNLINKED, None)
    return len(links)
