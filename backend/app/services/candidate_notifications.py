"""Emails to candidates about their application: queue, send, follow up.

This module decides about the "review started" email of an HR-uploaded CV and
delivers every candidate email; ``candidate_updates`` decides about the ones
that bring news on an application.

Flow:

1. HR saves an uploaded CV (``POST /applications/from-cv``) with "notify the
   candidate" on, or presses "Notify" later. ``queue_review_started`` decides
   under a per-HR lock whether the email may go out and records the decision
   in ``candidate_notifications`` (+ an outbox event carrying only the row id).
2. The Celery task calls ``deliver``: it claims the row (``queued`` ->
   ``sending``, so a re-delivered event never sends twice), renders the email
   in the vacancy form's language with two signed links, and records the
   provider's answer. A sent email sets ``applications.candidate_notified_at``.
3. The candidate may follow the application (``track_info``), link it to
   their account once their verified email matches (``claim``), say "not me"
   or stop the emails (``opt_out`` / one-click unsubscribe).
4. Resend reports bounces and spam complaints (``handle_provider_event``);
   such addresses go on the suppression list.

Never sent: without an address, to a suppressed address, to a domain that
takes no mail, twice to one address about one vacancy, or past HR's daily
limit. The candidate is never emailed because AI read a CV: only HR's save.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote, urlencode

from jwt import InvalidTokenError
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.crud.query_utils import affected_rows

from app.core.config import settings
from app.core.security import (
    TOKEN_PURPOSE_CANDIDATE_OPTOUT,
    TOKEN_PURPOSE_CANDIDATE_TRACK,
    create_candidate_email_token,
    decode_token_for_purpose,
)
from app.models.application import SOURCE_HR_UPLOAD, Application
from app.models.candidate_account import CandidateAccount
from app.models.candidate_notification import (
    ATTEMPTED_STATUSES,
    KIND_REVIEW_STARTED,
    KIND_STATUS_UPDATE,
    NOTIFIED_STATUSES,
    CandidateEmailOptOut,
    CandidateNotification,
    NotificationStatus,
    OptOutReason,
    SkipReason,
)
from app.schemas.candidate_notification import CandidateTrackInterview
from app.services import candidate_emails
from app.services import email as email_service

logger = logging.getLogger(__name__)

#: Outbox event type; the payload is ``{"notification_id": <id>}`` only, so
#: no address or token ever sits in the broker.
EVENT_TYPE = "candidate_notification"
#: Namespace of the per-HR advisory lock (daily limit and dedupe are exact).
_NOTIFY_LOCK = 4209

#: Statuses after which nothing more is sent for this application.
_FINAL_STATUSES = {
    *NOTIFIED_STATUSES,
    NotificationStatus.BOUNCED.value,
    NotificationStatus.COMPLAINED.value,
    NotificationStatus.NOT_ME.value,
    NotificationStatus.OPTED_OUT.value,
}
#: What a webhook may overwrite: it never revives an email the candidate refused.
_PROVIDER_UPDATABLE = {NotificationStatus.SENT.value, NotificationStatus.DELIVERED.value}

_TRACK_PATH = "/candidate/track"
_OPTOUT_PATH = "/candidate/email-settings"
_UNSUBSCRIBE_API_PATH = "/public/candidate-email/unsubscribe"


class CandidateLinkError(Exception):
    """A track/opt-out link that is forged, expired or no longer valid."""

    message = "This link is no longer valid."


class ClaimError(Exception):
    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def normalize_email(email: str | None) -> str:
    return (email or "").strip().lower()


def email_hash(email: str) -> str:
    return hashlib.sha256(normalize_email(email).encode("utf-8")).hexdigest()[:32]


def is_suppressed(db: Session, email: str) -> bool:
    return (
        db.scalar(select(CandidateEmailOptOut.id).where(CandidateEmailOptOut.email == normalize_email(email)))
        is not None
    )


def suppress(db: Session, email: str, reason: OptOutReason) -> None:
    """Add ``email`` to the suppression list (first reason wins). Caller commits."""
    address = normalize_email(email)
    if not address or is_suppressed(db, address):
        return
    try:
        with db.begin_nested():
            db.add(CandidateEmailOptOut(email=address, reason=reason.value))
    except IntegrityError:  # A concurrent opt-out added it first.
        pass


def _form_language(application: Application) -> str:
    form = application.job.application_form if application.job else None
    return candidate_emails.normalize_language(form.language if form else None)


def notification_for(application: Application) -> CandidateNotification | None:
    return next(
        (n for n in application.candidate_notifications or [] if n.kind == KIND_REVIEW_STARTED),
        None,
    )


def can_notify(application: Application) -> bool:
    """True when HR may (re)send the email for this application now."""
    if application.source != SOURCE_HR_UPLOAD or not normalize_email(application.email):
        return False
    notification = notification_for(application)
    return notification is None or notification.status not in _FINAL_STATUSES


def sent_in_last_day(db: Session, owner_id: int, now: datetime | None = None) -> int:
    since = (now or _utcnow()) - timedelta(days=1)
    return db.scalar(
        select(func.count(CandidateNotification.id)).where(
            CandidateNotification.owner_id == owner_id,
            CandidateNotification.kind == KIND_REVIEW_STARTED,
            CandidateNotification.queued_at >= since,
            CandidateNotification.status.in_(ATTEMPTED_STATUSES),
        )
    ) or 0


# ---------------------------------------------------------------------------
# Queueing (HR saved the CV, or pressed "Notify")
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class QueueResult:
    notification: CandidateNotification
    event: Any | None  # OutboxEvent to publish after commit, when queued


def queue_review_started(
    db: Session, application: Application, *, owner_id: int, domain_status: str
) -> QueueResult | None:
    """Decide whether the "review started" email goes out, and record it.

    ``domain_status`` is ``cv_upload.check_email_domain`` of the address,
    checked by the caller before this transaction (DNS must not hold the
    lock). Returns ``None`` when the application has no address. Commits;
    the caller publishes ``result.event``.
    """
    address = normalize_email(application.email)
    if application.source != SOURCE_HR_UPLOAD or not address:
        return None

    db.execute(text("SELECT pg_advisory_xact_lock(:ns, :uid)"), {"ns": _NOTIFY_LOCK, "uid": owner_id})
    notification = db.scalar(
        select(CandidateNotification).where(
            CandidateNotification.application_id == application.id,
            CandidateNotification.kind == KIND_REVIEW_STARTED,
        )
    )
    if notification is not None and notification.status in _FINAL_STATUSES:
        db.commit()
        return QueueResult(notification, None)
    if notification is None:
        notification = CandidateNotification(
            application_id=application.id,
            job_id=application.job_id,
            owner_id=owner_id,
            kind=KIND_REVIEW_STARTED,
        )
        db.add(notification)
    notification.email = address
    notification.language = _form_language(application)
    notification.provider_message_id = None
    notification.reason = None

    skip: SkipReason | None = None
    if is_suppressed(db, address):
        skip = SkipReason.SUPPRESSED
    elif domain_status in ("invalid", "no_mail_server"):
        skip = SkipReason.BAD_EMAIL
    elif _already_told_about_job(db, application, address):
        skip = SkipReason.DUPLICATE
    elif sent_in_last_day(db, owner_id) >= settings.CANDIDATE_EMAILS_PER_HR_PER_DAY:
        skip = SkipReason.DAILY_LIMIT

    event = None
    if skip is not None:
        notification.status = NotificationStatus.SKIPPED.value
        notification.reason = skip.value
        notification.queued_at = None
    else:
        notification.status = NotificationStatus.QUEUED.value
        notification.queued_at = _utcnow()
        db.flush()
        from app.services.outbox import record_outbox_event  # avoid an import cycle

        event = record_outbox_event(db, EVENT_TYPE, {"notification_id": notification.id})
    db.commit()
    db.refresh(notification)
    return QueueResult(notification, event)


def _already_told_about_job(db: Session, application: Application, address: str) -> bool:
    return (
        db.scalar(
            select(CandidateNotification.id).where(
                CandidateNotification.job_id == application.job_id,
                CandidateNotification.email == address,
                CandidateNotification.kind == KIND_REVIEW_STARTED,
                CandidateNotification.application_id != application.id,
                CandidateNotification.status.in_(NOTIFIED_STATUSES),
            )
        )
        is not None
    )


def publish(db: Session, result: QueueResult | None) -> None:
    if result is not None and result.event is not None:
        from app.services.outbox import publish_outbox_event  # avoid an import cycle

        publish_outbox_event(db, result.event)


# ---------------------------------------------------------------------------
# Sending (Celery)
# ---------------------------------------------------------------------------


def _base_url() -> str:
    return settings.FRONTEND_BASE_URL.strip().rstrip("/")


def _token(notification: CandidateNotification, purpose: str) -> str:
    days = (
        settings.CANDIDATE_TRACK_LINK_DAYS
        if purpose == TOKEN_PURPOSE_CANDIDATE_TRACK
        else settings.CANDIDATE_OPTOUT_LINK_DAYS
    )
    return create_candidate_email_token(
        notification.id,
        purpose=purpose,
        email_hash=email_hash(notification.email),
        expires_delta=timedelta(days=days),
    )


def track_url(token: str, language: str | None = None) -> str:
    query = {"token": token, **({"lang": language} if language else {})}
    return f"{_base_url()}{_TRACK_PATH}?{urlencode(query)}"


def optout_url(token: str, language: str) -> str:
    return f"{_base_url()}{_OPTOUT_PATH}?{urlencode({'token': token, 'lang': language})}"


def unsubscribe_api_url(token: str) -> str:
    return f"{_base_url()}{settings.API_PREFIX}{_UNSUBSCRIBE_API_PATH}?token={quote(token, safe='')}"


def _claim_for_sending(db: Session, notification_id: int) -> bool:
    """``queued`` -> ``sending`` atomically: only one worker may send."""
    claimed = affected_rows(db.execute(
        update(CandidateNotification)
        .where(
            CandidateNotification.id == notification_id,
            CandidateNotification.status == NotificationStatus.QUEUED.value,
        )
        .values(status=NotificationStatus.SENDING.value, updated_at=_utcnow())
    ))
    db.commit()
    return claimed == 1


def _finish(db: Session, notification: CandidateNotification, status: NotificationStatus, reason: str | None) -> str:
    notification.status = status.value
    notification.reason = reason
    db.commit()
    return status.value


def deliver(db: Session, notification_id: int) -> str:
    """Send one queued email; returns the resulting status (for the task log)."""
    if not _claim_for_sending(db, notification_id):
        return "not_queued"
    notification = db.get(CandidateNotification, notification_id)
    if notification is None:  # Deleted with its application meanwhile.
        return "gone"
    try:
        return _send(db, notification)
    except Exception:
        # Never leave the row "sending": HR would wait for an email that is
        # not coming. The error is logged; HR can press "Notify" again.
        logger.exception("Candidate email id=%s failed unexpectedly", notification_id)
        db.rollback()
        notification = db.get(CandidateNotification, notification_id)
        if notification is None:
            return "gone"
        return _finish(db, notification, NotificationStatus.FAILED, "error")


def _render(
    notification: CandidateNotification, track: str, optout: str
) -> candidate_emails.CandidateEmail:
    application = notification.application
    job = application.job
    language = notification.language
    common: dict[str, Any] = {
        "language": language,
        "name": application.name,
        "position": job.position,
        "company": None if job.hide_company_in_emails else job.company_name,
        "track_url": track_url(track),
        "optout_url": optout_url(optout, language),
        "language_urls": {code: track_url(track, code) for code in candidate_emails.LANGUAGES},
    }
    if notification.kind == KIND_REVIEW_STARTED:
        return candidate_emails.render_review_started(**common)

    from app.services.candidate_updates import InterviewTopic  # avoid an import cycle

    common["can_register"] = application.candidate_account_id is None
    if notification.kind == KIND_STATUS_UPDATE:
        return candidate_emails.render_update(event=notification.topic or "", **common)
    topic = InterviewTopic.decode(notification.topic or "")
    interview = next((i for i in application.interviews if i.id == notification.interview_id), None)
    return candidate_emails.render_update(
        event=f"interview_{topic.change}",
        when=topic.scheduled_at,
        duration_minutes=interview.duration_minutes if interview is not None else None,
        **common,
    )


def _send(db: Session, notification: CandidateNotification) -> str:
    from app.services import candidate_updates  # avoid an import cycle

    application = notification.application
    is_update = notification.kind != KIND_REVIEW_STARTED
    if is_suppressed(db, notification.email):
        return _finish(db, notification, NotificationStatus.SKIPPED, SkipReason.SUPPRESSED.value)
    if is_update:
        refusal = candidate_updates.refusal(db, notification)
        if refusal is not None:
            return _finish(db, notification, NotificationStatus.SKIPPED, refusal.value)

    track = _token(notification, TOKEN_PURPOSE_CANDIDATE_TRACK)
    optout = _token(notification, TOKEN_PURPOSE_CANDIDATE_OPTOUT)
    message = _render(notification, track, optout)

    if email_service._api_key() is None:
        email_service.log_development_link(f"Candidate {notification.kind} email not sent.", track_url(track))
        return _finish(db, notification, NotificationStatus.FAILED, "email_not_configured")

    payload: dict[str, Any] = {
        "from": email_service._configured_sender(),
        "to": [notification.email],
        "subject": message.subject,
        "html": message.html,
        "text": message.text,
        "headers": {
            # RFC 8058 one-click unsubscribe: mail clients POST to this URL.
            "List-Unsubscribe": f"<{unsubscribe_api_url(optout)}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
    }
    result = email_service._post_email(
        payload, context=f"candidate email id={notification.id} to {email_service._mask_email(notification.email)}"
    )
    if not result.success:
        if is_update and candidate_updates.retry_later(db, notification, result.status_code):
            return NotificationStatus.SCHEDULED.value
        reason = f"provider_{result.status_code}" if result.status_code else "provider_unreachable"
        return _finish(db, notification, NotificationStatus.FAILED, reason)

    now = _utcnow()
    notification.provider_message_id = (result.message_id or "")[:128] or None
    notification.sent_at = now
    if not is_update:
        application.candidate_notified_at = now
    return _finish(db, notification, NotificationStatus.SENT, None)


# ---------------------------------------------------------------------------
# Links in the email (public, signed)
# ---------------------------------------------------------------------------


def notification_from_token(db: Session, token: str, purpose: str) -> CandidateNotification:
    """The notification a link belongs to, or ``CandidateLinkError``.

    Forged, expired, wrong-purpose tokens, a deleted application and a token
    for an address the notification no longer has all look the same.
    """
    try:
        payload = decode_token_for_purpose(token, purpose)
        notification_id = int(payload["sub"])
        token_hash = str(payload["eh"])
    except (InvalidTokenError, KeyError, TypeError, ValueError):
        raise CandidateLinkError from None
    notification = db.get(CandidateNotification, notification_id)
    if notification is None or token_hash != email_hash(notification.email):
        raise CandidateLinkError
    return notification


@dataclass(frozen=True)
class TrackInfo:
    application: Application
    notification: CandidateNotification
    company_name: str | None
    emails_stopped: bool
    interviews: list[CandidateTrackInterview]


def _refused(notification: CandidateNotification) -> bool:
    """The owner of this address said, in any of our emails, "this is not me"."""
    return any(
        other.status == NotificationStatus.NOT_ME.value and other.email == notification.email
        for other in notification.application.candidate_notifications
    )


def _interviews_ahead(notification: CandidateNotification) -> list[CandidateTrackInterview]:
    """Upcoming interviews, for the application's current address only.

    Once HR corrects a wrong address, links in emails sent to the old one
    must not open the candidate's meeting.
    """
    from app.services.candidate_portal import _safe_link  # avoid an import cycle
    from app.services.telegram.notifier import interview_state

    application = notification.application
    if normalize_email(application.email) != notification.email:
        return []
    ahead = [
        interview
        for interview in application.interviews
        if (state := interview_state(interview)) is not None and state.is_ahead
    ]
    return [
        CandidateTrackInterview(
            scheduled_at=interview.scheduled_at,
            duration_minutes=interview.duration_minutes,
            meeting_link=_safe_link(interview.meeting_link),
        )
        for interview in sorted(ahead, key=lambda interview: interview.scheduled_at)
    ]


def track_info(db: Session, token: str) -> TrackInfo:
    notification = notification_from_token(db, token, TOKEN_PURPOSE_CANDIDATE_TRACK)
    if _refused(notification):
        raise CandidateLinkError
    application = notification.application
    job = application.job
    return TrackInfo(
        application=application,
        notification=notification,
        company_name=None if job.hide_company_in_emails else job.company_name,
        emails_stopped=is_suppressed(db, notification.email),
        interviews=_interviews_ahead(notification),
    )


def opt_out(db: Session, token: str, *, not_me: bool) -> CandidateNotification:
    """"Not me" or "stop emails": suppress the address; idempotent."""
    notification = notification_from_token(db, token, TOKEN_PURPOSE_CANDIDATE_OPTOUT)
    suppress(db, notification.email, OptOutReason.NOT_ME if not_me else OptOutReason.OPT_OUT)
    if not_me:
        notification.status = NotificationStatus.NOT_ME.value
        application = notification.application
        account = application.candidate_account
        # Whoever linked it through this address said it is not them.
        if account is not None and normalize_email(account.email) == notification.email:
            application.candidate_account_id = None
    elif notification.status != NotificationStatus.NOT_ME.value:
        notification.status = NotificationStatus.OPTED_OUT.value
    db.commit()
    return notification


def claim(db: Session, candidate: CandidateAccount, token: str) -> Application:
    """Link the tracked application to the signed-in candidate's account.

    Only when the account's email is verified and is the address the email
    went to: owning the inbox is the proof.
    """
    notification = notification_from_token(db, token, TOKEN_PURPOSE_CANDIDATE_TRACK)
    if _refused(notification):
        raise CandidateLinkError
    if not candidate.is_email_verified:
        raise ClaimError("Verify your email first, then open the link again.", 403)
    if normalize_email(candidate.email) != notification.email:
        raise ClaimError(
            "This application was sent to another email address. Sign in with that address.", 403
        )
    application = notification.application
    if normalize_email(application.email) != notification.email:
        # HR corrected a wrong address: its owner must not take the application.
        raise CandidateLinkError
    if application.candidate_account_id not in (None, candidate.id):
        raise ClaimError("This application is already linked to another account.", 409)
    if application.candidate_account_id is None:
        application.candidate_account_id = candidate.id
        db.commit()
        db.refresh(application)
    return application


# ---------------------------------------------------------------------------
# Provider webhook (Resend)
# ---------------------------------------------------------------------------


def handle_provider_event(db: Session, event: dict[str, Any]) -> str:
    """Apply one verified Resend event; returns what was done (for the log).

    ``email.delivered`` marks delivery; ``email.bounced`` (permanent) and
    ``email.complained`` mark the email and suppress the address. Events for
    emails this module did not send are ignored.
    """
    kind = str(event.get("type") or "")
    raw_data = event.get("data")
    data: dict[str, Any] = raw_data if isinstance(raw_data, dict) else {}
    message_id = str(data.get("email_id") or "")[:128]
    if kind not in ("email.delivered", "email.bounced", "email.complained") or not message_id:
        return "ignored"
    notification = db.scalar(
        select(CandidateNotification).where(CandidateNotification.provider_message_id == message_id)
    )
    if notification is None:
        return "unknown_message"

    if kind == "email.delivered":
        if notification.status == NotificationStatus.SENT.value:
            notification.status = NotificationStatus.DELIVERED.value
            db.commit()
        return "delivered"

    if kind == "email.bounced":
        raw_bounce = data.get("bounce")
        bounce: dict[str, Any] = raw_bounce if isinstance(raw_bounce, dict) else {}
        if str(bounce.get("type") or "").lower() == "transient":
            return "transient_bounce"
        new_status, reason = NotificationStatus.BOUNCED, OptOutReason.BOUNCED
    else:
        new_status, reason = NotificationStatus.COMPLAINED, OptOutReason.COMPLAINED

    suppress(db, notification.email, reason)
    if notification.status in _PROVIDER_UPDATABLE:
        notification.status = new_status.value
    db.commit()
    return new_status.value
