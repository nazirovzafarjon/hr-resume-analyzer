# Configuration

Environment variables of the backend, CRM and landing site.

[← Back to README](../README.md)

## Environment Variables

### Backend Configuration (`backend/.env`)

| Variable | Type | Default | Required | Purpose |
|---|---|---|---|---|
| `APP_NAME` | string | `YolLab API` | No | Application display name |
| `DEBUG` | boolean | `false` | No | Enables verbose logging and localhost HTTP for Generic AI |
| `API_PREFIX` | string | `/api` | No | Global URL routing prefix |
| `SECRET_KEY` | string | `change-me-in-production` | **Yes** | Cryptographic key for signing JWT tokens (min 32 chars) |
| `ALGORITHM` | string | `HS256` | No | JWT signing algorithm |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | integer | `60` | No | Access token expiration duration |
| `REFRESH_TOKEN_EXPIRE_DAYS` | integer | `7` | No | Refresh token expiration duration |
| `PASSWORD_RESET_TOKEN_EXPIRE_MINUTES` | integer | `30` | No | Expiration for password reset tokens |
| `EMAIL_VERIFICATION_CODE_EXPIRE_MINUTES` | integer | `10` | No | Expiration for 6-digit email OTP codes |
| `EMAIL_VERIFICATION_MAX_ATTEMPTS` | integer | `5` | No | Max invalid OTP attempts before invalidation |
| `EMAIL_VERIFICATION_RESEND_COOLDOWN_SECONDS` | integer | `60` | No | Cooldown period between code resend requests |
| `EMAIL_VERIFICATION_MAX_PER_HOUR` | integer | `5` | No | Max verification codes issued per email per hour |
| `FRONTEND_BASE_URL` | string | `http://localhost:5173` | **Yes** | CRM origin used to build absolute email action links |
| `RESEND_API_KEY` | string | `""` | No (Dev) / **Yes** (Prod) | Resend API key; logs to console if empty |
| `EMAIL_FROM` | string | `onboarding@resend.dev` | **Yes** | Sender email address (use verified custom domain in prod) |
| `EMAIL_FROM_NAME` | string | `""` | No | Friendly display name for outgoing emails |
| `EMAIL_REPLY_TO` | string | `""` | No | Reply-To address for outgoing emails |
| `EMAIL_MAX_RETRIES` | integer | `2` | No | Max delivery retry attempts for transient email errors |
| `EMAIL_RETRY_BASE_DELAY` | float | `1.0` | No | Base backoff delay for email retries |
| `EMAIL_MAX_RETRY_WAIT` | float | `10.0` | No | Max retry delay cap for email requests |
| `EMAIL_REQUEST_TIMEOUT` | integer | `10` | No | HTTP timeout (seconds) for Resend API calls |
| `GOOGLE_CLIENT_ID` | string | `""` | Optional | Google OAuth 2.0 Web Client ID |
| `GOOGLE_CLIENT_SECRET` | string | `""` | Optional | Google OAuth 2.0 Client Secret |
| `GOOGLE_REDIRECT_URI` | string | `http://localhost:5173/oauth/callback` | Optional | Authorized redirect URI for Google OAuth |
| `DATABASE_URL` | string | `postgresql://postgres:postgres@localhost:5432/resume_analyzer` | **Yes** | PostgreSQL connection connection URI |
| `DB_AUTO_MIGRATE` | boolean | `true` | No | Automatically applies pending Alembic migrations at startup |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | integer | `10` / `10` | No | SQLAlchemy connection pool per process |
| `DB_POOL_TIMEOUT` | number | `10` | No | Seconds to wait for a pooled connection before a 503 |
| `DB_POOL_RECYCLE` | integer | `1800` | No | Recycle pooled connections older than this (seconds) |
| `WEB_CONCURRENCY` | integer | `1` (`2` in prod compose) | No | uvicorn worker processes of the API |
| `BACKEND_CORS_ORIGINS` | string | `http://localhost:5173,http://localhost:5174` | **Yes** | Comma-separated list of allowed browser origins |
| `AI_CREDENTIAL_ENCRYPTION_KEY` | string | `""` | Optional | 32-byte url-safe base64 Fernet key to encrypt user AI keys |
| `FILE_ENCRYPTION_KEY` | string | `""` | **Yes** when `DEBUG=false` | 32-byte url-safe base64 key; every stored file (CVs, avatars, exports) is sealed with AES-256-GCM |
| `FILE_ENCRYPTION_PREVIOUS_KEYS` | string | `""` | No | Comma-separated old keys, read-only, during a key rotation |
| `CANDIDATE_DATA_RETENTION_DAYS` | integer | `183` | No | Days a candidate's data is kept after the last activity (not hired). A daily task deletes the application, answers and files; `0` turns it off |
| `STORAGE_BACKEND` | string | `local` | No | `local` (`UPLOAD_DIR`) or `s3` (`S3_BUCKET`, `S3_ENDPOINT_URL`, `S3_REGION`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `S3_PREFIX`, `S3_SERVER_SIDE_ENCRYPTION`) |
| `REQUIRE_USER_AI_CONFIG` | boolean | `true` | No | When true, recruiters must configure their own AI keys |
| `USER_AI_CONFIG_ENABLED` | boolean | `false` | No | Whether HR may connect their own AI key. Off = "not available yet": saving/testing a key is refused (403), a saved key is ignored, `REQUIRE_USER_AI_CONFIG` has no effect |
| `PLATFORM_AI_MONTHLY_CV_LIMIT` | integer | `100` | No | Free AI CV checks per HR user per calendar month on the platform key (0 = unlimited) |
| `PLATFORM_AI_MONTHLY_JOB_LIMIT` | integer | `3` | No | Free AI job creations per HR user per calendar month (0 = unlimited) |
| `PLATFORM_AI_LIMIT_TIMEZONE` | string | `Asia/Tashkent` | No | Time zone whose 1st-of-month midnight resets the monthly limits. Counted from server time and stored runs only; a client's device date is never used |
| `AI_MODEL_PRICES` | JSON | `{}` | No | USD per 1M `[input, output]` tokens by exact model id, e.g. `{"model-id": [0.30, 2.50]}`. Used for the admin AI usage report when the provider reports no cost itself (OpenRouter does). A model missing here shows tokens but no cost; costs are never estimated |
| `AI_PROVIDER` | string | `openrouter` | No | Platform fallback AI provider |
| `AI_MODEL` | string | `""` | No | Platform fallback model identifier |
| `AI_API_KEY` | string | `""` | No | Platform fallback AI API key |
| `AI_BASE_URL` | string | `""` | No | Custom base URL for fallback AI provider |
| `AI_MAX_RETRIES` | integer | `3` | No | Max retry attempts for transient AI errors |
| `AI_RETRY_BASE_DELAY` | integer | `2` | No | Base delay for AI exponential backoff |
| `AI_MAX_RETRY_WAIT` | integer | `30` | No | Max single delay cap honored for AI retries |
| `AI_RETRY_BUDGET` | integer | `45` | No | Cumulative timeout budget across all AI retries |
| `AI_REQUEST_TIMEOUT` | integer | `60` | No | HTTP timeout (seconds) for AI requests |
| `AI_HTTP_REFERER` | string | `""` | No | HTTP-Referer header passed for provider attribution |
| `AI_APP_TITLE` | string | `YolLab` | No | X-Title header passed for provider attribution |
| `OPENROUTER_API_KEY` | string | `""` | Optional | Legacy OpenRouter API key |
| `OPENROUTER_MODEL` | string | `google/gemma-4-26b-a4b-it:free` | No | Legacy OpenRouter model identifier |
| `OPENROUTER_REFERER` | string | `http://localhost:8000` | No | Legacy OpenRouter HTTP-Referer |
| `OPENROUTER_APP_TITLE` | string | `YolLab` | No | Legacy OpenRouter X-Title |
| `OPENROUTER_MAX_CONTENT_LENGTH` | integer | `50000` | No | Max characters allowed in vacancy text |
| `APPLICATION_RESUME_MAX_CHARS` | integer | `20000` | No | Max resume text characters sent to LLM prompt |
| `UPLOAD_DIR` | string | `uploads` | No | Relative or absolute directory for uploaded files |
| `PROFILE_IMAGE_MAX_SIZE_MB` | integer | `5` | No | Max allowed size for profile picture uploads (MB) |
| `SUPERUSER_EMAIL` | string | `""` | Optional | Email for initial administrator auto-seeding |
| `SUPERUSER_PASSWORD` | string | `""` | Optional | Initial password for seeded administrator (min 8 chars) |
| `SUPERUSER_FULL_NAME` | string | `Administrator` | No | Full name for seeded administrator |

### CRM Frontend Configuration (`crm/.env` or `crm/.env.local`)

| Variable | Type | Default | Required | Purpose |
|---|---|---|---|---|
| `VITE_API_BASE_URL` | string | `http://localhost:8000/api` | **Yes** | Base URL of the FastAPI backend |
| `VITE_GOOGLE_CLIENT_ID` | string | `""` | Optional | Google OAuth Web Client ID |
| `VITE_GOOGLE_REDIRECT_URI` | string | `http://localhost:5173/oauth/callback` | Optional | Google OAuth callback redirect URL |
| `VITE_LANDING_URL` | string | `http://localhost:5174` | No | Origin of the marketing landing website |
| `VITE_SESSION_COOKIE_DOMAIN` | string | `""` | No | Shared cookie domain for landing session hint (e.g. `.example.com`) |

### Landing Website Configuration (`landing/.env` or `landing/.env.local`)

| Variable | Type | Default | Required | Purpose |
|---|---|---|---|---|
| `VITE_APP_URL` | string | `http://localhost:5173` | **Yes** | Origin of the CRM application |
| `VITE_API_BASE_URL` | string | `http://localhost:8000/api` | **Yes** | Base URL of the FastAPI backend (for Contact form) |
| `VITE_SITE_URL` | string | `""` | No | Canonical public URL used for Open Graph metadata |
| `VITE_CONTACT_EMAIL` | string | `""` | No | Optional contact email address displayed as a `mailto:` link |
