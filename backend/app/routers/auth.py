"""Authentication API endpoints.

Register, login, logout, forgot/reset password.
"""

from fastapi import APIRouter, BackgroundTasks, Body, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

import logging
import math

from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.rate_limit import SlidingWindowLimiter
from app.core.errors import EmailVerificationRequiredError
from app.core import refresh_cookie
from app.dependencies.audit import get_audit_context
from app.core.roles import available_roles
from app.dependencies.auth import CurrentSession, get_current_session, get_current_user
from app.models.user import User
from app.schemas.auth import (
    EmailVerificationRequest,
    ForgotPasswordRequest,
    GoogleAuthRequest,
    LoginRequest,
    LogoutRequest,
    RefreshTokenRequest,
    RegisterRequest,
    RegisterResponse,
    ResendVerificationRequest,
    ResetPasswordRequest,
    ResetTokenInfo,
    SelectRoleRequest,
    SignInResult,
    SkipResetRequest,
    Token,
)
from app.schemas.user import (
    ChangePasswordRequest,
    DeleteAccountRequest,
    EmailChangeConfirm,
    EmailChangedResponse,
    UserProfileResponse,
    UserProfileUpdate,
)
from app.schemas.ai_provider import (
    AIProviderConfigResponse,
    AIProviderConfigUpdate,
    AIProviderTestRequest,
    AIProviderTestResult,
    AIUsageResponse,
)
from app.services.ai import provider as ai_provider_service
from app.services import account_deletion
from app.services import auth as auth_service
from app.services import audit
from app.services import email_verification as email_verification_service
from app.services import login_throttle
from app.services import current_password
from app.services import email as email_service
from app.services import email_change
from app.services import profile as profile_service
from app.services import registration_proof
from app.services import reset_request_throttle
from app.services import signup_throttle
from app.services.audit import AuditAction, AuditContext, AuditResource
from app.services.google_auth import GoogleAuthError

logger = logging.getLogger(__name__)

router = APIRouter()

#: Connection tests per user in ``AI_PROVIDER_TEST_WINDOW_SECONDS``. Each one
#: sends a request with a user-supplied key, often to a user-supplied URL, so
#: the endpoint must not become a free relay or a fast key checker.
AI_PROVIDER_TESTS_PER_USER = 10
AI_PROVIDER_TEST_WINDOW_SECONDS = 5 * 60
_ai_provider_test_limiter = SlidingWindowLimiter(
    max_events=AI_PROVIDER_TESTS_PER_USER,
    window_seconds=AI_PROVIDER_TEST_WINDOW_SECONDS,
    name="ai-provider-test",
)

# Optional bearer: select-role accepts either a selection token or a session.
_optional_bearer = HTTPBearer(auto_error=False)

SIGN_IN_DOC = (
    " Returns a session, or — for accounts with several workspaces — "
    "`requires_role_selection: true` with a short-lived `selection_token` to "
    "exchange at `POST /api/auth/select-role`."
)


@router.post(
    "/register",
    response_model=RegisterResponse,
    status_code=status.HTTP_201_CREATED,
)
def register(
    payload: RegisterRequest,
    db: Session = Depends(get_db),
    audit_ctx: AuditContext = Depends(get_audit_context),
) -> RegisterResponse:
    """Initiate two-phase HR registration.

    Stores the registration details in `pending_registrations` and emails a
    secure verification link and code. No permanent account is created in
    `users` and zero session tokens are issued until email verification succeeds.

    The pending row is persisted even when the email provider rejects the
    message, so the response reports `verification_email_sent: false` (with a
    safe `email_delivery_error`) rather than a 502: the registration itself was
    accepted and can be completed by requesting a new code.

    Errors:
    * 400 — the email is already registered
    * 403 — an administrator has switched registration off
    * 429 — too many sign-ups for this address or from this client
    """
    try:
        signup_throttle.check_signup(signup_throttle.HR, str(payload.email), audit_ctx.ip_address)
    except signup_throttle.SignupThrottledError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=exc.message,
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
    try:
        pending, delivery = auth_service.initiate_registration(db, payload, audit_ctx)
    except auth_service.RegistrationDisabledError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    return RegisterResponse(
        message=(
            "Please check your email to complete registration."
            if delivery.success
            else "We couldn't send the verification email. Request a new code to try again."
        ),
        email=pending.email,
        requires_verification=True,
        verification_email_sent=delivery.success,
        email_delivery_error=delivery.error if not delivery.success else None,
        registration_key=registration_proof.registration_key(
            registration_proof.HR, pending.id, pending.hashed_password
        ),
    )


@router.post("/login", response_model=SignInResult, description="Sign in with email and password." + SIGN_IN_DOC)
def login(
    payload: LoginRequest,
    db: Session = Depends(get_db),
    audit_ctx: AuditContext = Depends(get_audit_context),
) -> SignInResult:
    """Authenticate credentials and return an access token.

    Repeated wrong passwords lock the email and the client address for a while
    (429 with Retry-After; see app.services.login_throttle).
    """
    email = str(payload.email)
    try:
        login_throttle.ensure_allowed(login_throttle.HR, email, audit_ctx.ip_address)
    except login_throttle.LoginThrottledError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=exc.message,
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
    user = auth_service.authenticate_user(db, payload.email, payload.password)
    if user is None:
        login_throttle.record_failure(login_throttle.HR, email, audit_ctx.ip_address)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
        )
    login_throttle.record_success(login_throttle.HR, email)
    # An unverified account must confirm its email before it can enter the HR
    # panel; the frontend redirects to the verification screen.
    if not user.is_email_verified:
        raise EmailVerificationRequiredError(
            "Please verify your email before logging in."
        )
    auth_service.record_sign_in(db, user, "password", audit_ctx)
    return auth_service.begin_session(user)


@router.post("/google", response_model=SignInResult)
async def google_login(
    payload: GoogleAuthRequest,
    db: Session = Depends(get_db),
    audit_ctx: AuditContext = Depends(get_audit_context),
) -> SignInResult:
    """Sign in with a Google authorization ``code``.

    The frontend (`@react-oauth/google`, auth-code flow) sends the one-time
    code plus the ``redirect_uri`` it was issued against; this endpoint
    exchanges it server-side, creates/links the local account and returns the
    application's standard JWT access token.

    Error mapping (never a bare ``401`` for a flow failure):
    * 400 — the code/redirect_uri was rejected by Google (with Google's own
      ``error_description`` when available) or the OAuth config is broken.
    * 400 — the resolved account is deactivated / unresolvable.
    * 500 — anything unexpected, logged with a full traceback.
    """
    logger.info(
        "POST /auth/google: code=…%s redirect_uri=%r",
        payload.code[-6:] if payload.code else "<empty>",
        payload.redirect_uri,
    )
    try:
        return await auth_service.login_with_google(
            db, payload.code, redirect_uri=payload.redirect_uri, context=audit_ctx
        )
    except GoogleAuthError as exc:
        # Flow-level failure (bad/expired code, redirect_uri mismatch, network,
        # misconfiguration). Descriptive 400 instead of a blanket 401.
        logger.warning("Google sign-in failed: %s", exc)
        logger.exception("Google sign-in traceback (GoogleAuthError)")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    except auth_service.RegistrationDisabledError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        logger.warning("Google sign-in rejected for account reasons: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    # Anything else reaches the app-wide handler: a generic 500 with the
    # request id, and the real error in the admin error log.


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    payload: LogoutRequest | None = Body(default=None),
    db: Session = Depends(get_db),
    session: CurrentSession = Depends(get_current_session),
    audit_ctx: AuditContext = Depends(get_audit_context),
) -> None:
    """End the session.

    The presented access token is revoked (and the refresh token, from the
    body or the HttpOnly cookie), so the session and its workspace cannot be resumed; the
    client discards both. Signing in again starts over, including the
    workspace choice for accounts that have several.
    """
    current_user = session.user
    refresh_token = refresh_cookie.presented_refresh_token(
        request, payload.refresh_token if payload else None, refresh_cookie.HR
    )
    auth_service.logout(current_user, session.payload, refresh_token)
    audit.record(
        db,
        AuditAction.LOGOUT,
        resource_type=AuditResource.USER,
        resource_id=current_user.id,
        actor=current_user,
        context=audit_ctx,
    )
    return None


@router.post(
    "/verify-email",
    response_model=SignInResult,
    summary="Confirm an HR email and complete registration",
)
def verify_email(
    payload: EmailVerificationRequest,
    db: Session = Depends(get_db),
    audit_ctx: AuditContext = Depends(get_audit_context),
) -> SignInResult:
    """Confirm an HR registration with either the emailed link token or 6-digit code.

    Atomically creates the permanent user in `users`, sets is_email_verified = True,
    consumes the pending registration, and issues the legitimate access/refresh tokens.

    Errors:
    * 400 — invalid, expired or already-used credential
    * 400 — the email is already verified
    * 409 ``PASSWORD_REQUIRED`` — confirmed outside the browser that registered:
      repeat with a ``password``, which becomes the account's password
    * 429 — too many wrong codes for this address or from this client
    """
    code_email = str(payload.email) if payload.email and not payload.token else None
    try:
        if code_email:
            signup_throttle.ensure_code_allowed(code_email, audit_ctx.ip_address)
    except signup_throttle.SignupThrottledError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=exc.message,
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
    try:
        user = auth_service.verify_email(
            db,
            token=payload.token,
            email=str(payload.email) if payload.email else None,
            code=payload.code,
            audit_ctx=audit_ctx,
            registration_key=payload.registration_key,
            password=payload.password,
        )
    except email_verification_service.InvalidVerificationCode as exc:
        if code_email:
            signup_throttle.record_code_failure(code_email, audit_ctx.ip_address)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message
        ) from exc
    except email_verification_service.EmailAlreadyVerified as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message
        ) from exc
    auth_service.record_sign_in(db, user, "email_verification", audit_ctx)
    return auth_service.begin_session(user)


@router.post("/resend-verification-code")
def resend_verification_code(
    payload: ResendVerificationRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Email a fresh 6-digit verification code.

    The answer is generic for unknown/unverified addresses so it never reveals
    account existence; already-verified addresses get a clear safe message.
    Throttled per address (429 when asked again too soon or too often).

    The credentials are regenerated synchronously, then the message is handed
    to a FastAPI background task so the response never waits on the provider.
    """
    try:
        job = auth_service.prepare_resend_verification(db, str(payload.email))
    except email_verification_service.EmailAlreadyVerified as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message
        ) from exc
    except email_verification_service.ResendThrottledError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=exc.message
        ) from exc
    if job is not None:
        from app.tasks.notifications import send_email_task

        email_key, raw_token, code = job
        send_email_task.delay(
            email_type="hr_registration",
            recipient=email_key,
            token=raw_token,
            code=code,
        )
    return {"message": email_verification_service.CODE_SENT_MESSAGE}


@router.post("/forgot-password")
def forgot_password(
    payload: ForgotPasswordRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    audit_ctx: AuditContext = Depends(get_audit_context),
) -> dict[str, str]:
    """Request a password reset for an email address.

    Generates a short-lived reset token and delivers a reset link by email (in
    development the link is written to the server log). Unknown addresses, and
    Google-only accounts, get exactly the same response, so the endpoint never
    confirms whether an email is registered.

    Paced per address and per client (429 with ``Retry-After``, for unknown
    addresses too), and the email goes out after the response, so neither
    the answer nor its timing depends on whether the account exists.
    """
    try:
        reset_request_throttle.check(reset_request_throttle.HR, str(payload.email), audit_ctx.ip_address)
    except reset_request_throttle.ResetRequestThrottledError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=exc.message,
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
    job = auth_service.prepare_reset_email(db, payload.email)
    if job is not None:
        background_tasks.add_task(auth_service.deliver_reset_email, *job)
    return {"message": "If that email exists, a reset link has been sent"}


@router.post("/verify-reset-token", response_model=ResetTokenInfo)
def verify_reset_token(
    payload: SkipResetRequest, db: Session = Depends(get_db)
) -> ResetTokenInfo:
    """Describe the account behind a reset link so the page can adapt its UX.

    Tells the frontend whether the account already has a local password and
    whether it is linked to Google, which is how the reset page can say "set a
    password for your Google account" instead of "change your password".
    """
    try:
        return auth_service.describe_reset_token(db, payload.token)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc


@router.post("/reset-password", response_model=SignInResult)
def reset_password(
    payload: ResetPasswordRequest,
    db: Session = Depends(get_db),
    audit_ctx: AuditContext = Depends(get_audit_context),
) -> SignInResult:
    """Reset a password using the token from the reset email.

    On success the new password is hashed, sessions issued before the change are
    invalidated, and a fresh access/refresh pair is returned so the client can
    sign the user in immediately.
    """
    try:
        return auth_service.reset_password(
            db, payload.token, payload.new_password, context=audit_ctx
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc


@router.post("/skip-reset", response_model=SignInResult)
def skip_reset(
    payload: SkipResetRequest,
    db: Session = Depends(get_db),
    audit_ctx: AuditContext = Depends(get_audit_context),
) -> SignInResult:
    """Keep the current password and turn the reset link into a live session.

    Backs the "Skip" button: the reset token is validated, the password is left
    untouched, and a fresh access/refresh pair is returned.
    """
    try:
        return auth_service.skip_reset(db, payload.token, context=audit_ctx)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc


@router.post("/refresh", response_model=Token)
def refresh(
    request: Request,
    payload: RefreshTokenRequest | None = Body(default=None),
    db: Session = Depends(get_db),
) -> Token:
    """Exchange a refresh token for a new access/refresh pair.

    The token comes from the body or, for the CRM, from the HttpOnly cookie
    (app.core.refresh_cookie), which then also receives the new one.

    The presented refresh token is single-use; replaying it fails with a 401,
    which the API client answers by sending the user back to the login page.
    """
    refresh_token = refresh_cookie.presented_refresh_token(
        request, payload.refresh_token if payload else None, refresh_cookie.HR
    )
    try:
        if not refresh_token:
            raise ValueError("Invalid or expired refresh token")
        return auth_service.refresh_access_token(db, refresh_token)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
# ---------------------------------------------------------------------------
# Authenticated user's own profile (Settings page)
# ---------------------------------------------------------------------------


@router.post(
    "/select-role",
    response_model=Token,
    summary="Choose the session's workspace (HR or admin)",
    description=(
        "With `selection_token` (from a sign-in that returned "
        "`requires_role_selection`): finish signing in. Without it: switch the "
        "workspace of the current bearer session, whose access token is revoked. "
        "The requested role is honoured only if the account really has it (403 "
        "otherwise); an invalid/expired selection token gives 401."
    ),
)
def select_role(
    payload: SelectRoleRequest,
    db: Session = Depends(get_db),
    credentials: HTTPAuthorizationCredentials | None = Depends(_optional_bearer),
    audit_ctx: AuditContext = Depends(get_audit_context),
) -> Token:
    try:
        if payload.selection_token:
            return auth_service.select_role(db, payload.selection_token, payload.role, audit_ctx)
        # Switching: a normal session is required (raises 401 otherwise).
        session = get_current_session(db=db, credentials=credentials)
        return auth_service.switch_role(db, session.user, session.payload, payload.role, audit_ctx)
    except auth_service.RoleNotAvailableError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def _profile(user: User, session: CurrentSession, db: Session | None = None) -> UserProfileResponse:
    """Own profile plus the session's workspace information."""
    return UserProfileResponse.model_validate(user).model_copy(
        update={
            "available_roles": [role.value for role in available_roles(user)],
            "active_role": session.role.value,
            "pending_email": email_change.pending_email(db, user) if db is not None else None,
        }
    )


def _email_change_http_error(exc: email_change.EmailChangeError) -> HTTPException:
    headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
    return HTTPException(status_code=exc.status_code, detail=exc.message, headers=headers)


def _current_password_http_error(exc: current_password.CurrentPasswordError) -> HTTPException:
    headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
    return HTTPException(status_code=exc.status_code, detail=exc.message, headers=headers)


@router.get("/me", response_model=UserProfileResponse)
def get_my_profile(
    session: CurrentSession = Depends(get_current_session), db: Session = Depends(get_db)
) -> UserProfileResponse:
    """Return the authenticated user's own profile and session workspace.

    The user is resolved from the JWT, never from a request-supplied id, so
    this can only ever return the caller's own account.
    """
    return _profile(session.user, session, db)


@router.patch("/me", response_model=UserProfileResponse)
def update_my_profile(
    payload: UserProfileUpdate,
    db: Session = Depends(get_db),
    session: CurrentSession = Depends(get_current_session),
) -> UserProfileResponse:
    """Update the authenticated user's own name, or start an email change.

    The name changes at once. A new email does **not**: a 6-digit code is
    mailed to it and the response carries it as ``pending_email``; only
    ``POST /me/email/confirm`` with that code switches the account's email.
    It needs ``current_password`` (400 when missing or wrong, 429 after too
    many wrong ones).
    The account is resolved from the JWT, so no other user can be modified.

    Errors:
    * 400 — the new email already belongs to another account
    * 422 — empty name, invalid email
    * 429 — too many email change requests (``Retry-After``)
    * 503 — the code could not be sent
    """
    user = profile_service.update_profile(db, session.user, payload)
    if payload.email is not None:
        try:
            email_change.request_change(db, user, str(payload.email), payload.current_password)
        except email_change.EmailChangeError as exc:
            raise _email_change_http_error(exc) from exc
    return _profile(user, session, db)


@router.post("/me/email/confirm", response_model=EmailChangedResponse)
def confirm_my_email_change(
    payload: EmailChangeConfirm,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    session: CurrentSession = Depends(get_current_session),
    audit_ctx: AuditContext = Depends(get_audit_context),
) -> EmailChangedResponse:
    """Switch to the pending email with the code mailed to it (400 when wrong or expired).

    Every older session ends; the response carries a fresh one for this
    device. The previous address is told about the change.
    """
    old_email = session.user.email
    try:
        user, cutoff = email_change.confirm_change(db, session.user, payload.code)
    except email_change.EmailChangeError as exc:
        raise _email_change_http_error(exc) from exc
    audit.record(
        db,
        AuditAction.UPDATE_USER,
        resource_type=AuditResource.USER,
        resource_id=user.id,
        actor=user,
        details={"fields": ["email"]},
        context=audit_ctx,
    )
    background_tasks.add_task(email_service.send_email_changed_notice, old_email, user.email)
    tokens = auth_service.issue_token(user, session.role, issued_at=cutoff)
    return EmailChangedResponse(
        **_profile(user, session, db).model_dump(),
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
    )


@router.delete("/me/email/pending", response_model=UserProfileResponse)
def cancel_my_email_change(
    db: Session = Depends(get_db), session: CurrentSession = Depends(get_current_session)
) -> UserProfileResponse:
    """Forget a pending email change (the account keeps its current email)."""
    email_change.cancel(db, session.user)
    return _profile(session.user, session, db)


@router.patch("/me/password", response_model=Token)
def change_my_password(
    payload: ChangePasswordRequest,
    db: Session = Depends(get_db),
    session: CurrentSession = Depends(get_current_session),
    audit_ctx: AuditContext = Depends(get_audit_context),
) -> Token:
    """Change the authenticated user's own password.

    Requires the current password. On success every previously issued session
    is revoked and a fresh access/refresh pair is returned so the client can
    stay signed in.

    Errors:
    * 400 — no local password (Google-only account) or wrong current password
    * 422 — missing/over-long new password
    """
    try:
        return auth_service.change_password(
            db,
            session.user,
            payload.current_password,
            payload.new_password,
            context=audit_ctx,
            role=session.role,
        )
    except current_password.CurrentPasswordError as exc:
        raise _current_password_http_error(exc) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc


@router.post("/me/delete", status_code=status.HTTP_204_NO_CONTENT)
def delete_my_account(
    payload: DeleteAccountRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    audit_ctx: AuditContext = Depends(get_audit_context),
) -> None:
    """Delete the caller's own account with its vacancies and applications. Cannot be undone.

    Errors:
    * 400: missing or wrong current password, or no local password (Google-only)
    * 403: the caller is an administrator
    * 429: too many wrong passwords
    """
    try:
        account_deletion.delete_hr_account(db, current_user, payload.current_password, audit_ctx)
    except account_deletion.AccountDeletionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except current_password.CurrentPasswordError as exc:
        raise _current_password_http_error(exc) from exc


@router.post("/me/profile-image", response_model=UserProfileResponse)
def upload_my_profile_image(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> User:
    """Upload or replace the authenticated user's own profile image.

    Accepts multipart/form-data with a ``file`` field (JPG, PNG or WEBP, at
    most ``PROFILE_IMAGE_MAX_SIZE_MB`` MB). The image is validated by content
    (not just the filename), stored under a fresh UUID name and served from
    the ``/uploads`` static mount.

    Errors:
    * 400 — unsupported file type, mismatched content, or oversized upload

    A plain ``def`` (the thread pool): the body is already received, and
    decoding the image and writing it must not run on the event loop.
    """
    content = file.file.read()
    try:
        return profile_service.save_profile_image(
            db,
            current_user,
            content,
            content_type=file.content_type,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc


@router.delete("/me/profile-image", response_model=UserProfileResponse)
def remove_my_profile_image(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> User:
    """Remove the authenticated user's own profile image.

    When no image is set the request still succeeds (nothing to remove).
    """
    return profile_service.remove_profile_image(db, current_user)


# ---------------------------------------------------------------------------
# Settings -> "Connect your provider and API key"
# ---------------------------------------------------------------------------
# Always the caller's own configuration (resolved from the JWT). Responses
# never contain the API key, only a masked hint of its last characters.


@router.get("/me/ai-provider", response_model=AIProviderConfigResponse)
def get_my_ai_provider(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AIProviderConfigResponse:
    """Return which AI provider the user's analyses use (no secrets)."""
    return ai_provider_service.get_status(db, current_user.id)


@router.get("/me/ai-usage", response_model=AIUsageResponse)
def get_my_ai_usage(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AIUsageResponse:
    """This month's AI limits and what is left (the indicator on every page)."""
    return ai_provider_service.get_usage(db, current_user.id)


@router.put("/me/ai-provider", response_model=AIProviderConfigResponse)
def save_my_ai_provider(
    payload: AIProviderConfigUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AIProviderConfigResponse:
    """Save the user's provider, model and (encrypted) API key.

    Errors:
    * 422 — invalid provider/model/key, or no key for a new provider
    * 503 — the server has no encryption key configured
    """
    try:
        return ai_provider_service.save_config(db, current_user.id, payload)
    except ai_provider_service.AIProviderSettingsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.delete("/me/ai-provider", response_model=AIProviderConfigResponse)
def delete_my_ai_provider(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AIProviderConfigResponse:
    """Remove the user's provider; analyses use the platform provider again."""
    return ai_provider_service.delete_config(db, current_user.id)


@router.post("/me/ai-provider/test", response_model=AIProviderTestResult)
async def test_my_ai_provider(
    payload: AIProviderTestRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AIProviderTestResult:
    """Check credentials with one small provider request, without saving.

    Limited per user (429 with ``Retry-After``).
    """
    user_id = current_user.id
    key = str(user_id)
    if not _ai_provider_test_limiter.check(key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many connection tests. Please wait a few minutes and try again.",
            headers={
                "Retry-After": str(max(1, math.ceil(_ai_provider_test_limiter.retry_after(key))))
            },
        )
    try:
        return await ai_provider_service.test_connection(db, user_id, payload)
    except ai_provider_service.AIProviderSettingsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
