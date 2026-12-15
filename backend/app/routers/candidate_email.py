"""Public endpoints behind the links of candidate notification emails.

POST /api/public/candidate-email/track        — status of the one application (signed token)
POST /api/public/candidate-email/opt-out      — "not me" or "stop emails"
POST /api/public/candidate-email/unsubscribe  — RFC 8058 one-click unsubscribe (mail clients)
POST /api/webhooks/resend                     — Resend delivery events (Svix-signed)

No session: the signed token in the link is the only credential, and it
opens only its own application's candidate-facing status. Tokens travel in
the request body, except for one-click unsubscribe, whose URL the mail client
calls as is. Every bad token gets the same 410.
"""

import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.rate_limit import SlidingWindowLimiter
from app.schemas.candidate_notification import (
    CandidateLinkRequest,
    CandidateOptOutRequest,
    CandidateOptOutResponse,
    CandidateTrackResponse,
)
from app.services import candidate_notifications as service
from app.services import candidate_portal, resend_webhook

logger = logging.getLogger(__name__)

router = APIRouter()
webhook_router = APIRouter()

#: Link requests per client address per minute (tokens are unguessable; this
#: only keeps a scraper or a stuck client from hammering the database).
LINK_REQUESTS_PER_MINUTE = 30
_link_limiter = SlidingWindowLimiter(
    max_events=LINK_REQUESTS_PER_MINUTE, window_seconds=60, name="candidate-email-link"
)
#: Largest webhook body accepted (Resend events are a few KB).
MAX_WEBHOOK_BODY_BYTES = 256 * 1024


def reset_rate_limits() -> None:
    """Forget recorded link requests (used by the test suite)."""
    _link_limiter.reset()


def _check_pace(request: Request) -> None:
    key = request.client.host if request.client else "unknown"
    if not _link_limiter.check(key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please try again in a minute.",
            headers={"Retry-After": str(max(1, int(_link_limiter.retry_after(key)) + 1))},
        )


def _gone() -> HTTPException:
    return HTTPException(status_code=status.HTTP_410_GONE, detail=service.CandidateLinkError.message)


@router.post("/track", response_model=CandidateTrackResponse)
def track_application(
    payload: CandidateLinkRequest, request: Request, db: Session = Depends(get_db)
) -> CandidateTrackResponse:
    """The candidate-facing status of the application the email was about."""
    _check_pace(request)
    try:
        info = service.track_info(db, payload.token)
    except service.CandidateLinkError:
        raise _gone() from None
    application = info.application
    return CandidateTrackResponse(
        position=application.job.position,
        company_name=info.company_name,
        status=candidate_portal.candidate_status(application),
        submitted_at=application.submitted_at,
        language=info.notification.language,
        emails_stopped=info.emails_stopped,
        linked=application.candidate_account_id is not None,
        interviews=info.interviews,
    )


@router.post("/opt-out", response_model=CandidateOptOutResponse)
def opt_out(
    payload: CandidateOptOutRequest, request: Request, db: Session = Depends(get_db)
) -> CandidateOptOutResponse:
    """"Not me" (HR has the wrong address) or "stop emails". Idempotent."""
    _check_pace(request)
    try:
        service.opt_out(db, payload.token, not_me=payload.reason == "not_me")
    except service.CandidateLinkError:
        raise _gone() from None
    return CandidateOptOutResponse(status="not_me" if payload.reason == "not_me" else "opted_out")


@router.post("/unsubscribe", status_code=status.HTTP_200_OK)
def one_click_unsubscribe(
    request: Request,
    token: str = Query(min_length=20, max_length=2048),
    db: Session = Depends(get_db),
) -> Response:
    """RFC 8058: the mail client POSTs ``List-Unsubscribe=One-Click`` here.

    POST only, so link scanners that open GET links cannot unsubscribe anyone.
    """
    _check_pace(request)
    try:
        service.opt_out(db, token, not_me=False)
    except service.CandidateLinkError:
        raise _gone() from None
    return Response(status_code=status.HTTP_200_OK)


@webhook_router.post("/resend", status_code=status.HTTP_204_NO_CONTENT)
async def resend_webhook_endpoint(request: Request, db: Session = Depends(get_db)) -> Response:
    """Delivered / bounced / complained events from Resend (Svix signature).

    Off (404) until ``RESEND_WEBHOOK_SECRET`` is set. A bad signature, an old
    timestamp or an oversized body is refused before anything is parsed.
    """
    secret = settings.RESEND_WEBHOOK_SECRET.strip()
    if not secret:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_WEBHOOK_BODY_BYTES:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Payload too large")
    body = await request.body()
    if len(body) > MAX_WEBHOOK_BODY_BYTES:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Payload too large")
    try:
        resend_webhook.verify(
            secret,
            message_id=request.headers.get("svix-id"),
            timestamp=request.headers.get("svix-timestamp"),
            signature_header=request.headers.get("svix-signature"),
            body=body,
        )
    except resend_webhook.WebhookSignatureError as exc:
        logger.warning("Resend webhook refused: %s", exc)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid signature") from None
    try:
        event = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON") from None
    if not isinstance(event, dict):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid event")
    outcome = await run_in_threadpool(service.handle_provider_event, db, event)
    logger.info("Resend webhook %s: %s", str(event.get("type"))[:40], outcome)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
