# Security

Authentication, tokens, rate limits and deployment security notes.

[← Back to README](../README.md)

- [Authentication & Security](#authentication--security)
- [Security Considerations](#security-considerations)

## Authentication & Security

### Token Lifecycle & Purpose Claims
The platform issues HMAC-SHA256 JWT tokens containing dedicated `typ` purpose claims to enforce cryptographic separation:
- `access`: Standard HR access token (default lifetime: 60 minutes).
- `refresh`: Long-lived single-use refresh token (default lifetime: 7 days).
- `password_reset`: Short-lived single-use password reset token (default lifetime: 30 minutes).
- `candidate_access`: Access token scoped exclusively to the Candidate Portal.
- `candidate_refresh`: Refresh token scoped exclusively to candidate sessions.
- `candidate_password_reset`: Password reset token for candidate accounts.

Neither token type can be used on the other party's endpoints: the HR dependency rejects candidate tokens, and the candidate dependency rejects HR tokens.

**Refresh-token transport.** A browser client that sends `X-Refresh-Token-Transport: cookie` (the CRM does) never sees a refresh token: `app/core/refresh_cookie.py` moves it from every auth response into an HttpOnly cookie (`yl_refresh` with `Path=/api/auth`, `yl_candidate_refresh` with `Path=/api/candidate/auth`; `SameSite=Strict`, `Secure` on HTTPS). The refresh and logout endpoints read the cookie when the body has no token; logout and a refused refresh clear it. Clients that do not send the header (the Telegram bot, scripts, the test suite) keep getting the token in the JSON body.

### Token Revocation Registry
- **JTI Blacklist (`revoked_tokens`)**: Tokens invalidated by explicit logout are recorded in the database and rejected immediately.
- **Monotonic Session Cutoffs (`session_cutoffs`)**: When a user changes their password, a cutoff timestamp is recorded. All tokens issued before that cutoff timestamp are invalidated instantly.

### Two-Phase Email Verification
New HR and candidate registrations undergo two-phase verification:
1. Registration payload is validated and staged in `pending_registrations` (no active user is created in `users`).
2. A 6-digit OTP code and a secure verification link are dispatched via Resend.
3. Verification (`POST /api/auth/verify-email`) verifies the hash, moves the user into `users`, marks `is_email_verified = True`, and issues session tokens.
4. Resend requests enforce cooldowns (`EMAIL_VERIFICATION_RESEND_COOLDOWN_SECONDS = 60s`) and hourly limits (`EMAIL_VERIFICATION_MAX_PER_HOUR = 5`).
5. **Whose password it is** (`app/services/registration_proof.py`): the link or code proves the address, not who started the sign-up. Confirming also needs the `registration_key` the sign-up returned (kept by that browser) or a `password`, which becomes the account's password. Without either the API answers **409 `PASSWORD_REQUIRED`** and consumes nothing. So a stranger who signs up with someone's address never ends up knowing the password of the confirmed account; for candidates their sessions end too.
6. **Pace** (`app/services/signup_throttle.py`, per hour): 5 sign-ups per address, 20 per client; 10 wrong codes per address, 30 per client, counted across new codes. A code's 5 attempts are counted in one atomic UPDATE, so parallel guesses cannot exceed them. Wrong codes never block the emailed link.

### Changing the Email or Password
- Both need the **current password** (`app/services/current_password.py`); 5 wrong ones in 15 minutes lock these changes for that account (429). A Google-only account adds a password through "Forgot password" first.
- A new email is applied only with the 6-digit code mailed to it. The switch ends every other session and unused reset link, and the old address gets a notice.
- **Reset links work once**, and never after a later password or email change.

### Sign-in Brute-Force Protection & Rate Limits
- **Account lockout**: `LOGIN_MAX_FAILURES_PER_ACCOUNT` (5) wrong passwords for one email within `LOGIN_FAILURE_WINDOW_SECONDS` (15 min) lock that email on `POST /api/auth/login` and `POST /api/candidate/auth/login` (HR and candidate accounts are counted separately). Unknown emails are locked exactly like real ones, so the answer never reveals whether an account exists; the email is kept only as a SHA-256 hash.
- **Address lockout**: `LOGIN_MAX_FAILURES_PER_IP` (30) wrong passwords from one address across any emails lock that address (password spraying, credential stuffing).
- A locked request gets **429 with `Retry-After`** before the password is checked (no bcrypt work). Locks expire on their own, so nobody can lock a victim out permanently; a correct password clears the account's count.
- **Shared limits**: every limiter (sign-in, verification resends, Contact form, CV uploads, support messages, ...) lives in Redis (`RATE_LIMIT_BACKEND=redis`), so all uvicorn workers and API containers share one count and a restart does not reset it. If Redis does not answer within 0.5 s the limiter falls back to per-worker counting for 30 s and logs a warning; it never fails open.
- **Edge cap**: production nginx also allows each address 10 sign-in requests per minute (burst 10) before the API is reached.

---

## Security Considerations

1. **Secret Keys**: Always generate a high-entropy string of at least 32 characters for `SECRET_KEY`. Running with default keys in non-debug mode logs a prominent startup warning.
2. **Encrypted AI Keys**: Always configure `AI_CREDENTIAL_ENCRYPTION_KEY`. If this key is lost, previously saved user AI API keys cannot be decrypted and must be re-entered.
3. **SSRF Mitigation**: Custom base URLs configured for generic OpenAI-compatible providers must resolve to public addresses only: private, loopback, link-local, shared (CGNAT `100.64.0.0/10`), reserved and cloud-metadata ranges are refused. Never disable this validation.
4. **Resend Email Domain**: The default `onboarding@resend.dev` sender is restricted to delivering messages to the account owner's email address. Configure a verified custom domain before deploying to production.
5. **CORS Configuration**: Restrict `BACKEND_CORS_ORIGINS` to the exact production domains of the CRM and Landing frontend deployments.
6. **File Storage Permissions**: Ensure `uploads/` permissions restrict direct script execution. The `/uploads/profile` path only serves static images; resume files in `uploads/resumes/` are served strictly via authenticated API endpoints (`GET /api/applications/{id}/resume`).
