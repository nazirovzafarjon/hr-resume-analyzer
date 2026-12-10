"""Schemas for the Telegram account-linking endpoints."""

from datetime import datetime

from pydantic import BaseModel, Field

from app.models.telegram_link import TelegramAccountKind


class TelegramLinkStatus(BaseModel):
    """Whether the bot is available and, if linked, which Telegram account."""

    #: False when the server has no bot configured (the UI hides the card).
    enabled: bool
    linked: bool
    bot_username: str | None = None
    username: str | None = None
    first_name: str | None = None
    linked_at: datetime | None = None
    #: False after Telegram reported that the user blocked the bot.
    is_active: bool | None = None


class TelegramLinkToken(BaseModel):
    """A single-use deep link that opens the bot and links this account."""

    deep_link: str
    expires_at: datetime


class TelegramWebAppSessionRequest(BaseModel):
    """The Mini App's signed launch data (``Telegram.WebApp.initData``)."""

    init_data: str = Field(min_length=1, max_length=4096)
    #: Which linked account to sign in with; omitted = HR first, then candidate.
    kind: TelegramAccountKind | None = None


class TelegramWebAppSession(BaseModel):
    """A session for the linked account; ``kind`` says which CRM side it opens."""

    kind: TelegramAccountKind
    access_token: str
    # null when it was delivered as an HttpOnly cookie (app.core.refresh_cookie).
    refresh_token: str | None = None
    token_type: str = "bearer"
