"""HR uploads a candidate's CV: a draft to review, then the application.

Two steps, so nothing is created from an AI guess that HR has not seen:

1. :func:`store_draft_file` keeps the uploaded file under
   ``UPLOAD_DIR/cv-drafts`` (never served, never a resume yet). The router
   reads the text, finds email and phone by pattern (:func:`find_emails`,
   :func:`find_phones`), asks the AI for name and years of experience
   (``app.services.ai.cv_parser``), checks the email domain
   (:func:`check_email_domain`) and earlier applications with that email
   (:func:`find_duplicates`), and returns the draft with a signed token.
2. :func:`confirm_draft` checks the token (same HR user, same job, not
   expired), moves the file into ``resumes/`` and creates the application
   with ``source="hr_upload"``. Moving the file is what makes a token single
   use: a second confirm finds no draft.

Drafts nobody confirms are removed after :data:`DRAFT_TTL` by
:func:`sweep_expired_drafts`, which every upload runs first.

No candidate is contacted here: ``candidate_notified_at`` stays empty and the
CRM shows "candidate not notified".
"""

import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import dns.exception
import dns.resolver
from email_validator import EmailNotValidError, validate_email
from jwt import InvalidTokenError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.file_storage import StorageError, StoredFileNotFoundError, get_file_storage
from app.core.redis import get_redis_client
from app.core.security import create_cv_draft_token, decode_cv_draft_token
from app.crud import application as application_crud
from app.crud import application_response as application_response_crud
from app.models.application import SOURCE_HR_UPLOAD, Application
from app.models.job import Job
from app.schemas.application import ApplicationCreate
from app.services import job as job_service

logger = logging.getLogger(__name__)

DRAFTS_DIR = "cv-drafts"
_RESUMES_DIR = "resumes"

#: How long HR has to confirm a draft (the token's lifetime).
DRAFT_TTL = timedelta(hours=1)
#: Drafts are deleted a little after their token expires, never before.
_SWEEP_GRACE = timedelta(minutes=10)

MAX_CV_SIZE_BYTES = 10 * 1024 * 1024  # same as the public form

#: Accepted files: suffix -> how the file must start (checked, not trusted).
_SIGNATURES: dict[str, tuple[bytes, ...]] = {
    ".pdf": (b"%PDF-",),
    ".docx": (b"PK\x03\x04",),
    ".doc": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",),
    ".txt": (),
}
_CONTENT_TYPES = {
    "application/pdf": ".pdf",
    "application/msword": ".doc",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "text/plain": ".txt",
}
#: A stored draft name: server-generated, so anything else is refused.
_STORED_NAME_RE = re.compile(r"^[0-9a-f]{32}\.(?:pdf|docx|doc|txt)$")

#: Email states the CRM explains to HR.
EMAIL_OK = "ok"
EMAIL_MISSING = "missing"
EMAIL_INVALID = "invalid"
EMAIL_NO_MAIL_SERVER = "no_mail_server"
EMAIL_UNKNOWN = "unknown"

#: Seconds the email domain check may take in total.
_DNS_LIFETIME_SECONDS = 3.0


class CVUploadError(Exception):
    """A user-facing problem with the upload or the draft (safe to show)."""

    def __init__(self, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


DRAFT_GONE = "This CV upload has expired or was already saved. Please upload the CV again."


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------


def check_cv_file(filename: str, content_type: str, content: bytes) -> str:
    """Return the safe suffix for an uploaded CV, or raise :class:`CVUploadError`.

    The name and the browser's content type only pick the expected format;
    the bytes must then really be that format (a renamed executable or HTML
    page is refused).
    """
    if not content:
        raise CVUploadError("The file is empty.")
    if len(content) > MAX_CV_SIZE_BYTES:
        raise CVUploadError("The file is larger than 10 MB.", status_code=413)
    suffix = Path(filename or "").suffix.lower()
    if suffix not in _SIGNATURES:
        suffix = _CONTENT_TYPES.get((content_type or "").split(";")[0].strip().lower(), "")
    if suffix not in _SIGNATURES:
        raise CVUploadError("Unsupported file type. Allowed: PDF, DOC, DOCX, TXT.")
    signatures = _SIGNATURES[suffix]
    if signatures and not content.startswith(signatures):
        raise CVUploadError("The file's content does not match its type. Allowed: PDF, DOC, DOCX, TXT.")
    if suffix == ".txt" and b"\x00" in content[:8192]:
        raise CVUploadError("The file's content does not match its type. Allowed: PDF, DOC, DOCX, TXT.")
    return suffix


def store_draft_file(content: bytes, suffix: str) -> str:
    """Store the upload under ``cv-drafts`` with a random name; return that name."""
    name = f"{uuid4().hex}{suffix}"
    get_file_storage().save(draft_relative_path(name), content)
    return name


def draft_relative_path(name: str) -> str:
    """The draft's storage key (what the text reader takes)."""
    return f"{DRAFTS_DIR}/{name}"


def discard_draft_file(name: str) -> None:
    """Delete a draft file (best effort)."""
    if not _STORED_NAME_RE.match(name or ""):
        return
    get_file_storage().discard(draft_relative_path(name))


def sweep_expired_drafts(now: float | None = None) -> int:
    """Delete drafts older than their token can be; return how many went."""
    cutoff = (now if now is not None else time.time()) - (DRAFT_TTL + _SWEEP_GRACE).total_seconds()
    storage = get_file_storage()
    removed = 0
    try:
        expired = [key for key, modified in storage.keys(DRAFTS_DIR) if modified < cutoff]
    except StorageError:
        logger.warning("Could not list CV drafts for the sweep")
        return 0
    for key in expired:
        try:
            storage.delete(key)
            removed += 1
        except (StorageError, ValueError):
            logger.warning("Could not remove expired CV draft %s", key)
    return removed


def _claim_draft(name: str) -> None:
    """Let only one confirm use a draft, whatever the storage backend.

    On local storage the move itself is atomic; an object store copies then
    deletes, so two confirms racing on one draft could both succeed. Redis
    (``SET NX``) decides the winner there; when Redis is down an S3-backed
    confirm is refused rather than risk a duplicate application.
    """
    try:
        won = get_redis_client().set(f"cv-draft-claim:{name}", "1", nx=True, ex=int(DRAFT_TTL.total_seconds()) + 600)
    except Exception:  # noqa: BLE001 -- any Redis failure
        if get_file_storage().backend.name == "local":
            return
        logger.warning("Redis unavailable: refusing to confirm CV draft on object storage")
        raise CVUploadError("Saving is unavailable right now. Please try again.", status_code=503) from None
    if not won:
        raise CVUploadError(DRAFT_GONE, status_code=410)


# ---------------------------------------------------------------------------
# Contact details by pattern (no AI)
# ---------------------------------------------------------------------------

_EMAIL_TOKEN_RE = re.compile(
    r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?){0,8}\.[A-Za-z]{2,24}"
)
#: Phone-looking runs: bounded length, so matching stays linear on any text.
_PHONE_RUN_RE = re.compile(r"(?<![\d+(])\+?\(?\d[\d ()-]{6,22}\d(?!\d)")
_EDGE_PUNCTUATION = "<>()[]{}\"',;:."


def find_emails(text: str) -> list[str]:
    """Distinct email addresses in the CV text, in order of appearance.

    Only whitespace-separated words that contain "@" are looked at (each at
    most 254 characters), so a hostile file cannot make the search slow.
    """
    found: list[str] = []
    seen: set[str] = set()
    for word in text.split():
        if "@" not in word or len(word) > 300:
            continue
        word = word.strip(_EDGE_PUNCTUATION)
        if word.lower().startswith("mailto:"):
            word = word[7:]
        if len(word) > 254 or not _EMAIL_TOKEN_RE.fullmatch(word):
            continue
        key = word.casefold()
        if key not in seen:
            seen.add(key)
            found.append(word)
    return found


def find_phones(text: str) -> list[str]:
    """Distinct phone numbers (9-15 digits) in the CV text; "+" numbers first."""
    found: list[str] = []
    seen: set[str] = set()
    for match in _PHONE_RUN_RE.finditer(text):
        value = " ".join(match.group().split())
        digits = re.sub(r"\D", "", value)
        if not 9 <= len(digits) <= 15 or digits in seen:
            continue
        seen.add(digits)
        found.append(value)
    return sorted(found, key=lambda phone: not phone.startswith("+"))


def check_email_domain(email: str) -> str:
    """Whether mail to ``email`` can be delivered at all (format + DNS).

    ``no_mail_server`` only when DNS clearly says so (domain does not exist,
    a null MX, or neither MX nor address records). A slow or failing lookup
    is ``unknown``, never a false "does not work". Runs blocking DNS queries
    (at most ``_DNS_LIFETIME_SECONDS`` each): call it from a worker thread.
    """
    try:
        domain = validate_email(email, check_deliverability=False).ascii_domain
    except EmailNotValidError:
        return EMAIL_INVALID
    try:
        resolver = dns.resolver.Resolver()
        resolver.lifetime = _DNS_LIFETIME_SECONDS
        try:
            answer = resolver.resolve(domain, "MX")
        except dns.resolver.NoAnswer:
            # No MX record: mail goes to the domain's own address (RFC 5321 5.1).
            for record_type in ("A", "AAAA"):
                try:
                    resolver.resolve(domain, record_type)
                    return EMAIL_OK
                except dns.resolver.NoAnswer:
                    continue
            return EMAIL_NO_MAIL_SERVER
        # "0 ." is a null MX: the domain says it takes no mail (RFC 7505).
        hosts = [record for record in answer if str(record.exchange) != "."]
        return EMAIL_OK if hosts else EMAIL_NO_MAIL_SERVER
    except dns.resolver.NXDOMAIN:
        return EMAIL_NO_MAIL_SERVER
    except dns.exception.DNSException:
        return EMAIL_UNKNOWN
    except Exception:  # noqa: BLE001 -- resolver setup problems are "unknown"
        logger.warning("Email domain check failed unexpectedly", exc_info=True)
        return EMAIL_UNKNOWN


# ---------------------------------------------------------------------------
# Earlier applications with the same email
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Duplicate:
    application_id: int
    job_id: int
    position: str
    company_name: str
    submitted_at: datetime
    same_job: bool


def find_duplicates(db: Session, *, owner_id: int, job_id: int, email: str, limit: int = 10) -> list[Duplicate]:
    """``owner_id``'s applications with this email: the upload's own job first."""
    if not email:
        return []
    rows = db.execute(
        select(Application.id, Application.job_id, Job.position, Job.company_name, Application.submitted_at)
        .join(Job, Application.job_id == Job.id)
        .where(Job.owner_id == owner_id, func.lower(Application.email) == email.lower())
        .order_by(Application.submitted_at.desc(), Application.id.desc())
        .limit(limit)
    ).all()
    duplicates = [
        Duplicate(
            application_id=row.id,
            job_id=row.job_id,
            position=row.position or "",
            company_name=row.company_name or "",
            submitted_at=row.submitted_at,
            same_job=row.job_id == job_id,
        )
        for row in rows
    ]
    return sorted(duplicates, key=lambda item: not item.same_job)


# ---------------------------------------------------------------------------
# Token and confirm
# ---------------------------------------------------------------------------


def issue_draft_token(*, user_id: int, job_id: int, file_name: str) -> tuple[str, datetime]:
    """Signed reference to the draft and when it expires."""
    expires_at = datetime.now(timezone.utc) + DRAFT_TTL
    token = create_cv_draft_token(user_id, job_id=job_id, file_name=file_name, expires_delta=DRAFT_TTL)
    return token, expires_at


def _draft_name_from_token(token: str, *, user_id: int, job_id: int) -> str:
    """The draft file the token refers to, if it belongs to this user and job."""
    try:
        claims = decode_cv_draft_token(token)
    except InvalidTokenError:
        raise CVUploadError(DRAFT_GONE, status_code=410) from None
    name = claims.get("file")
    if (
        str(claims.get("sub")) != str(user_id)
        or claims.get("job") != job_id
        or not isinstance(name, str)
        or not _STORED_NAME_RE.match(name)
    ):
        # Same answer as an expired token: nothing to learn by trying.
        raise CVUploadError(DRAFT_GONE, status_code=410)
    return name


@dataclass(frozen=True)
class ConfirmedFields:
    name: str
    email: str
    phone: str
    years_of_experience: float | None


def _answers(fields: ConfirmedFields, resume_path: str) -> list[dict[str, Any]]:
    """The stored answers, shaped like a form submission (the CRM labels them by key)."""
    entries: list[tuple[str, str, str, Any]] = [
        ("full_name", "Full name", "text", fields.name),
        ("email", "Email", "email", fields.email),
        ("phone", "Phone", "phone", fields.phone),
        ("resume", "Resume", "file", resume_path),
        (
            "years_of_experience",
            "Years of experience",
            "number",
            "" if fields.years_of_experience is None else fields.years_of_experience,
        ),
    ]
    return [
        {"field_id": f"cv_{key}", "key": key, "label": label, "type": kind, "value": value}
        for key, label, kind, value in entries
    ]


def confirm_draft(
    db: Session, *, job: Job, user_id: int, token: str, fields: ConfirmedFields
) -> Application:
    """Create the application from a confirmed draft (see the module docstring).

    Raises:
        CVUploadError: The token is invalid, expired, for another user or job,
            or the draft was already used (410).
    """
    name = _draft_name_from_token(token, user_id=user_id, job_id=job.id)
    _claim_draft(name)
    storage = get_file_storage()
    resume_path = f"{_RESUMES_DIR}/{name}"
    try:
        # Of two confirms of the same draft only one finds the file.
        storage.move(draft_relative_path(name), resume_path)
    except StoredFileNotFoundError:
        raise CVUploadError(DRAFT_GONE, status_code=410) from None
    try:
        application = application_crud.create_application(
            db,
            job.id,
            ApplicationCreate(
                name=fields.name, email=fields.email, resume_path=resume_path, source=SOURCE_HR_UPLOAD
            ),
        )
    except Exception:
        storage.discard(resume_path)
        raise
    application_response_crud.create_response(db, application.id, _answers(fields, resume_path))
    job_service.increment_leads_count(db, job.id)
    db.refresh(application)
    return application
