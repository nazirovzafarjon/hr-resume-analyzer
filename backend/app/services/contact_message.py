"""Business logic for the public Contact Us form.

The endpoint needs no account, so the only abuse guard is a per-client limit.
It is kept in Redis (app.core.rate_limit), so every worker and instance shares
one count and a restart does not reset it.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.rate_limit import SlidingWindowLimiter
from app.crud import contact_message as contact_message_crud
from app.models.contact_message import ContactMessage
from app.models.user import User
from app.schemas.contact_message import ContactMessageCreate

logger = logging.getLogger(__name__)

#: At most this many messages per client within ``RATE_LIMIT_WINDOW_SECONDS``.
RATE_LIMIT_MAX_MESSAGES = 5
RATE_LIMIT_WINDOW_SECONDS = 10 * 60

_limiter = SlidingWindowLimiter(
    max_events=RATE_LIMIT_MAX_MESSAGES,
    window_seconds=RATE_LIMIT_WINDOW_SECONDS,
    name="contact-form",
)


#: Alert emails per day over all clients, so a flood of messages from many
#: addresses cannot use up the email quota that sign-up codes depend on.
_alert_limiter = SlidingWindowLimiter(max_events=20, window_seconds=24 * 60 * 60, name="contact-alert")


class ContactRateLimitError(Exception):
    """Raised when a client sends too many messages in a short time."""

    message = "Too many messages. Please try again later."


def _check_rate_limit(client_key: str) -> None:
    """Record a submission for ``client_key`` or raise when over the limit."""
    if not _limiter.check(client_key):
        raise ContactRateLimitError()


def reset_rate_limit() -> None:
    """Forget every recorded submission (used by the test suite)."""
    _limiter.reset()
    _alert_limiter.reset()


def alert_recipients(db: Session) -> list[str]:
    """Addresses to tell about a new message; empty once today's alerts are used up."""
    if not _alert_limiter.check("all"):
        return []
    return list(db.scalars(select(User.email).where(User.is_superuser.is_(True), User.is_active.is_(True))))


def submit_contact_message(
    db: Session, payload: ContactMessageCreate, client_key: str
) -> ContactMessage:
    """Rate-limit, then store a Contact Us message.

    Raises:
        ContactRateLimitError: When ``client_key`` exceeded the limit.
    """
    _check_rate_limit(client_key)
    contact_message = contact_message_crud.create_contact_message(db, payload)
    logger.info("Stored contact message id=%s", contact_message.id)
    return contact_message
