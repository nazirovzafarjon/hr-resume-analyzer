"""The bot's clock: a module of its own so tests can move time in one place."""

from __future__ import annotations

from datetime import datetime, timezone

from app.services.telegram import notifier


def now() -> datetime:
    """Current UTC time (a function so tests can move the clock)."""
    return datetime.now(timezone.utc)


def local_now() -> datetime:
    return now().astimezone(notifier.local_timezone())


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
