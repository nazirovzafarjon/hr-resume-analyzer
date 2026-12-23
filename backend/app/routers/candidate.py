"""Candidate Portal API (``/api/candidate/*``).

Security boundary
-----------------
* Every endpoint except the sign-in ones depends on ``get_current_candidate``,
  which accepts only ``candidate_access`` tokens (HR tokens get 401 here, and
  candidate tokens get 401 on every HR endpoint).
* Every query is scoped to the authenticated account's id. Another
  candidate's application or interview answers exactly like a missing one
  (404), so ids cannot be probed.
* Responses are explicit candidate schemas: no HR recommendation, interviewer
  notes, internal AI text, job owner or other applicants.

Endpoints
---------
POST  /candidate/auth/register | login | refresh | logout
POST  /candidate/auth/forgot-password | reset-password
GET   /candidate/profile, PATCH /candidate/profile
PATCH /candidate/profile/password
POST  /candidate/profile/delete
POST  /candidate/profile/image, DELETE /candidate/profile/image
GET   /candidate/dashboard
GET   /candidate/applications, GET /candidate/applications/{id}
GET   /candidate/applications/{id}/resume
GET   /candidate/interviews, GET /candidate/interviews/{id}

Applying goes through the existing public form
(``POST /api/public/applications/{token}/submit``); sent with a candidate
token, the application is linked to the account.
"""

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.responses import Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError
from sqlalchemy.orm import Session

from app.core import refresh_cookie
from app.core.database import get_db
from app.core.security import TOKEN_PURPOSE_CANDIDATE_ACCESS, decode_token_for_purpose
from app.crud import candidate_account as candidate_crud
from app.dependencies.candidate_auth import get_current_candidate
from app.models.candidate_account import CandidateAccount
from app.schemas.auth import GoogleAuthRequest, VerifyEmailTokenRequest
from app.schemas.candidate_notification import CandidateClaimResponse, CandidateLinkRequest
from app.schemas.candidate import (
    CandidateApplicationDetail,
    CandidateApplicationSummary,
    CandidateAuthResult,
    CandidateDashboard,
    CandidateEmailChanged,
    CandidateForgotPasswordRequest,
    CandidateInterview,
    CandidateLoginRequest,
    CandidateLogoutRequest,
    CandidatePasswordChange,
    CandidateProfile,
    CandidateProfileUpdate,
    CandidateRefreshRequest,
    CandidateRegisterRequest,
    CandidateResetPasswordRequest,
    CandidateTokens,
)
from app.schemas.user import DeleteAccountRequest, EmailChangeConfirm
from app.services import account_deletion
from app.services import candidate_auth
from app.services import candidate_notifications
from app.services import candidate_portal
from app.services import login_throttle
from app.services import current_password
from app.services import email as email_service
from app.services import email_change
from app.services import profile as profile_service
from app.services import registration_proof
from app.services import reset_request_throttle
from app.services import resume_file as resume_file_service
from app.services import signup_throttle
from app.services.google_auth import GoogleAuthError

logger = logging.getLogger(__name__)

router = APIRouter()

_bearer_scheme = HTTPBearer(auto_error=False)


def _profile(candidate: CandidateAccount, db: Session | None = None) -> CandidateProfile:
    return CandidateProfile(
        pending_email=email_change.pending_email(db, candidate) if db is not None else None,
        id=candidate.id,
        email=candidate.email,
        full_name=candidate.full_name,
        phone=candidate.phone,
        profile_image=candidate.profile_image,
        created_at=candidate.created_at,
        has_password=candidate.has_password,
        is_email_verified=candidate.is_email_verified,
    )


def _auth_result(candidate: CandidateAccount, tokens: CandidateTokens) -> CandidateAuthResult:
    key = None
    if not candidate.is_email_verified:
        key = registration_proof.registration_key(
            registration_proof.CANDIDATE, candidate.id, candidate.hashed_password
        )
    return CandidateAuthResult(
        **tokens.model_dump(), candidate=_profile(candidate), registration_key=key
    )


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------


@router.post("/auth/register", response_model=CandidateAuthResult, status_code=status.HTTP_201_CREATED)
def register(
    payload: CandidateRegisterRequest, request: Request, db: Session = Depends(get_db)
) -> CandidateAuthResult:
    """Create a candidate account and sign it in (429 for too many sign-ups)."""
    try:
        signup_throttle.check_signup(
            signup_throttle.CANDIDATE,
            str(payload.email),
            request.client.host if request.client else None,
        )
    except signup_throttle.SignupThrottledError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=exc.message,
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
    try:
        candidate = candidate_auth.register(
            db,
            email=str(payload.email),
            full_name=payload.full_name,
            password=payload.password,
            phone=payload.phone,
        )
    except candidate_auth.DuplicateEmailError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _auth_result(candidate, candidate_auth.issue_tokens(candidate))


@router.post("/auth/login", response_model=CandidateAuthResult)
def login(
    payload: CandidateLoginRequest, request: Request, db: Session = Depends(get_db)
) -> CandidateAuthResult:
    """Sign in with email and password (401 for wrong credentials or a deactivated account).

    Repeated wrong passwords lock the email and the client address for a while
    (429 with Retry-After; see app.services.login_throttle).
    """
    email = str(payload.email)
    ip = request.client.host if request.client else None
    try:
        login_throttle.ensure_allowed(login_throttle.CANDIDATE, email, ip)
    except login_throttle.LoginThrottledError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=exc.message,
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
    try:
        candidate = candidate_auth.authenticate(db, email, payload.password)
    except candidate_auth.CandidateAuthError as exc:
        login_throttle.record_failure(login_throttle.CANDIDATE, email, ip)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    login_throttle.record_success(login_throttle.CANDIDATE, email)
    return _auth_result(candidate, candidate_auth.issue_tokens(candidate))


@router.post("/auth/google", response_model=CandidateAuthResult)
async def google_login(
    payload: GoogleAuthRequest,
    db: Session = Depends(get_db),
) -> CandidateAuthResult:
    """Sign in or register a candidate with a Google authorization ``code``."""
    try:
        candidate = await candidate_auth.login_with_google(
            db, payload.code, redirect_uri=payload.redirect_uri
        )
        return _auth_result(candidate, candidate_auth.issue_tokens(candidate))
    except GoogleAuthError as exc:
        logger.warning("Candidate Google sign-in failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    except candidate_auth.CandidateAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    # Anything else reaches the app-wide handler (generic 500 + request id,
    # the real error in the admin error log).


@router.post("/auth/verify-email", response_model=CandidateAuthResult)
def verify_email(payload: VerifyEmailTokenRequest, db: Session = Depends(get_db)) -> CandidateAuthResult:
    """Confirm a candidate email from the verification link and sign them in.

    409 ``PASSWORD_REQUIRED`` outside the browser that registered: repeat with
    a ``password``, which becomes the account's password.
    """
    try:
        candidate = candidate_auth.verify_email(
            db,
            payload.token,
            registration_key=payload.registration_key,
            password=payload.password,
        )
    except candidate_auth.CandidateAuthError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _auth_result(candidate, candidate_auth.issue_tokens(candidate))


@router.post("/auth/resend-verification")
def resend_verification(payload: CandidateForgotPasswordRequest, db: Session = Depends(get_db)) -> dict:
    """Email a fresh candidate verification link (generic, throttled)."""
    try:
        candidate_auth.resend_verification_email(db, str(payload.email))
    except candidate_auth.ResendThrottledError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=exc.message
        ) from exc
    return {"message": candidate_auth.EMAIL_VERIFICATION_SENT_MESSAGE}


@router.post("/auth/refresh", response_model=CandidateTokens)
def refresh(
    request: Request,
    payload: CandidateRefreshRequest | None = None,
    db: Session = Depends(get_db),
) -> CandidateTokens:
    """Exchange a candidate refresh token (body or HttpOnly cookie) for a new pair (single use)."""
    refresh_token = refresh_cookie.presented_refresh_token(
        request, payload.refresh_token if payload else None, refresh_cookie.CANDIDATE
    )
    try:
        if not refresh_token:
            raise candidate_auth.CandidateAuthError("Invalid or expired refresh token")
        return candidate_auth.refresh(db, refresh_token)
    except candidate_auth.CandidateAuthError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    payload: CandidateLogoutRequest | None = None,
    db: Session = Depends(get_db),
    candidate: CandidateAccount = Depends(get_current_candidate),
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> None:
    """Revoke the current access token (and the refresh token: body or HttpOnly cookie)."""
    if credentials is None:  # already validated by the dependency
        return None
    try:
        access_payload = decode_token_for_purpose(credentials.credentials, TOKEN_PURPOSE_CANDIDATE_ACCESS)
    except InvalidTokenError:  # already validated by the dependency
        return None
    refresh_token = refresh_cookie.presented_refresh_token(
        request, payload.refresh_token if payload else None, refresh_cookie.CANDIDATE
    )
    candidate_auth.logout(db, access_payload, refresh_token)
    return None


@router.post("/auth/forgot-password")
def forgot_password(
    payload: CandidateForgotPasswordRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> dict:
    """Email a reset link. Same answer for every address (no account enumeration).

    Paced per address and per client (429), and sent after the response, so
    the timing does not reveal whether the account exists either.
    """
    try:
        reset_request_throttle.check(
            reset_request_throttle.CANDIDATE,
            str(payload.email),
            request.client.host if request.client else None,
        )
    except reset_request_throttle.ResetRequestThrottledError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=exc.message,
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
    job = candidate_auth.prepare_reset_email(db, str(payload.email))
    if job is not None:
        background_tasks.add_task(candidate_auth.deliver_reset_email, *job)
    return {"message": "If an account exists for this email, a reset link has been sent."}


@router.post("/auth/reset-password", response_model=CandidateAuthResult)
def reset_password(payload: CandidateResetPasswordRequest, db: Session = Depends(get_db)) -> CandidateAuthResult:
    """Set a new password from the emailed link and sign in."""
    try:
        candidate, tokens = candidate_auth.reset_password(db, payload.token, payload.new_password)
    except candidate_auth.CandidateAuthError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _auth_result(candidate, tokens)


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------


@router.get("/profile", response_model=CandidateProfile)
def get_profile(
    candidate: CandidateAccount = Depends(get_current_candidate), db: Session = Depends(get_db)
) -> CandidateProfile:
    return _profile(candidate, db)


def _email_change_http_error(exc: email_change.EmailChangeError) -> HTTPException:
    headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
    return HTTPException(status_code=exc.status_code, detail=exc.message, headers=headers)


@router.patch("/profile", response_model=CandidateProfile)
def update_profile(
    payload: CandidateProfileUpdate,
    db: Session = Depends(get_db),
    candidate: CandidateAccount = Depends(get_current_candidate),
) -> CandidateProfile:
    """Update name and phone, or start an email change.

    A new email is not applied here: a 6-digit code goes to it and the
    response shows it as ``pending_email`` until
    ``POST /profile/email/confirm``. It needs ``current_password`` (400 when
    missing or wrong; 409 when the email belongs to another
    candidate, 429 when asked too often, 503 when the code cannot be sent).
    """
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("full_name") is None:
        changes.pop("full_name", None)
    new_email = changes.pop("email", None)
    password = changes.pop("current_password", None)
    if changes:
        candidate = candidate_crud.update(db, candidate, changes)
    if new_email is not None:
        try:
            email_change.request_change(db, candidate, str(new_email), password)
        except email_change.EmailChangeError as exc:
            if exc.message == email_change.EMAIL_TAKEN_MESSAGE:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc
            raise _email_change_http_error(exc) from exc
    return _profile(candidate, db)


@router.post("/profile/email/confirm", response_model=CandidateEmailChanged)
def confirm_email_change(
    payload: EmailChangeConfirm,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    candidate: CandidateAccount = Depends(get_current_candidate),
) -> CandidateEmailChanged:
    """Switch to the pending email with the code mailed to it (400 when wrong or expired).

    Every older session ends; the response carries a fresh one for this
    device. The previous address is told about the change.
    """
    old_email = candidate.email
    try:
        candidate, cutoff = email_change.confirm_change(db, candidate, payload.code)
    except email_change.EmailChangeError as exc:
        raise _email_change_http_error(exc) from exc
    background_tasks.add_task(email_service.send_email_changed_notice, old_email, candidate.email)
    tokens = candidate_auth.issue_tokens(candidate, issued_at=cutoff)
    return CandidateEmailChanged(**_profile(candidate, db).model_dump(), **tokens.model_dump())


@router.delete("/profile/email/pending", response_model=CandidateProfile)
def cancel_email_change(
    db: Session = Depends(get_db), candidate: CandidateAccount = Depends(get_current_candidate)
) -> CandidateProfile:
    """Forget a pending email change."""
    email_change.cancel(db, candidate)
    return _profile(candidate, db)


@router.patch("/profile/password", response_model=CandidateTokens)
def change_password(
    payload: CandidatePasswordChange,
    db: Session = Depends(get_db),
    candidate: CandidateAccount = Depends(get_current_candidate),
) -> CandidateTokens:
    """Change the password; other sessions are signed out, this one gets a fresh pair."""
    try:
        return candidate_auth.change_password(db, candidate, payload.current_password, payload.new_password)
    except current_password.CurrentPasswordError as exc:
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
        raise HTTPException(status_code=exc.status_code, detail=exc.message, headers=headers) from exc
    except candidate_auth.CandidateAuthError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/profile/delete", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    payload: DeleteAccountRequest,
    db: Session = Depends(get_db),
    candidate: CandidateAccount = Depends(get_current_candidate),
) -> None:
    """Delete the caller's own account. Sent applications stay with the hiring teams."""
    try:
        account_deletion.delete_candidate_account(db, candidate, payload.current_password)
    except current_password.CurrentPasswordError as exc:
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
        raise HTTPException(status_code=exc.status_code, detail=exc.message, headers=headers) from exc


@router.post("/profile/image", response_model=CandidateProfile)
def upload_profile_image(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    candidate: CandidateAccount = Depends(get_current_candidate),
) -> CandidateProfile:
    """Upload or replace the profile image (same validation as HR users).

    A plain ``def`` (the thread pool): the image work and database write must
    not run on the event loop.
    """
    content = file.file.read()
    try:
        new_path = profile_service.store_profile_image(content, file.content_type)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    old_path = candidate.profile_image
    candidate = candidate_crud.update(db, candidate, {"profile_image": new_path})
    if old_path:
        profile_service.delete_profile_image_file(old_path)
    return _profile(candidate)


@router.delete("/profile/image", response_model=CandidateProfile)
def remove_profile_image(
    db: Session = Depends(get_db),
    candidate: CandidateAccount = Depends(get_current_candidate),
) -> CandidateProfile:
    old_path = candidate.profile_image
    if old_path:
        candidate = candidate_crud.update(db, candidate, {"profile_image": None})
        profile_service.delete_profile_image_file(old_path)
    return _profile(candidate)


# ---------------------------------------------------------------------------
# Dashboard, applications, interviews (own data only)
# ---------------------------------------------------------------------------


@router.get("/dashboard", response_model=CandidateDashboard)
def get_dashboard(
    db: Session = Depends(get_db),
    candidate: CandidateAccount = Depends(get_current_candidate),
) -> CandidateDashboard:
    return candidate_portal.dashboard(db, candidate)


@router.get("/applications", response_model=list[CandidateApplicationSummary])
def list_applications(
    db: Session = Depends(get_db),
    candidate: CandidateAccount = Depends(get_current_candidate),
) -> list[CandidateApplicationSummary]:
    return candidate_portal.list_applications(db, candidate)


@router.post("/applications/claim", response_model=CandidateClaimResponse)
def claim_application(
    payload: CandidateLinkRequest,
    db: Session = Depends(get_db),
    candidate: CandidateAccount = Depends(get_current_candidate),
) -> CandidateClaimResponse:
    """Link an application HR created to this account, from the email's track link.

    Needs a verified account email equal to the address the email went to;
    afterwards the application's news reaches the portal and the Telegram bot.
    """
    try:
        application = candidate_notifications.claim(db, candidate, payload.token)
    except candidate_notifications.CandidateLinkError:
        raise HTTPException(
            status_code=status.HTTP_410_GONE, detail=candidate_notifications.CandidateLinkError.message
        ) from None
    except candidate_notifications.ClaimError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    return CandidateClaimResponse(application_id=application.id)


def _own_application(db: Session, candidate: CandidateAccount, application_id: int):
    application = candidate_portal.get_application(db, candidate, application_id)
    if application is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found")
    return application


@router.get("/applications/{application_id}", response_model=CandidateApplicationDetail)
def get_application(
    application_id: int,
    db: Session = Depends(get_db),
    candidate: CandidateAccount = Depends(get_current_candidate),
) -> CandidateApplicationDetail:
    """Job, answers, safe AI feedback, timeline and interviews of one own application."""
    return candidate_portal.application_detail(_own_application(db, candidate, application_id))


@router.get("/applications/{application_id}/resume", response_class=Response)
def get_application_resume(
    application_id: int,
    db: Session = Depends(get_db),
    candidate: CandidateAccount = Depends(get_current_candidate),
) -> Response:
    """Download the CV the candidate submitted with their own application."""
    application = _own_application(db, candidate, application_id)
    if not candidate_portal.candidate_may_download_resume(application):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not available")
    try:
        resume = resume_file_service.get_resume_file(application)
    except resume_file_service.ResumeUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc
    return resume_file_service.resume_response(resume, download=True)


@router.get("/interviews", response_model=list[CandidateInterview])
def list_interviews(
    db: Session = Depends(get_db),
    candidate: CandidateAccount = Depends(get_current_candidate),
) -> list[CandidateInterview]:
    return candidate_portal.list_interviews(db, candidate)


@router.get("/interviews/{interview_id}", response_model=CandidateInterview)
def get_interview(
    interview_id: int,
    db: Session = Depends(get_db),
    candidate: CandidateAccount = Depends(get_current_candidate),
) -> CandidateInterview:
    interview = candidate_portal.get_interview(db, candidate, interview_id)
    if interview is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Interview not found")
    return interview
