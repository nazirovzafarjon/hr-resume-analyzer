# Architecture

How the backend, CRM, landing site, AI engine and integrations fit together.

[← Back to README](../README.md)

- [Backend Architecture](#backend-architecture)
- [CRM Frontend Architecture](#crm-frontend-architecture)
- [Landing Website](#landing-website)
- [Core Business Workflows](#core-business-workflows)
- [AI Integration & Analysis Engine](#ai-integration--analysis-engine)
- [External Integrations](#external-integrations)

## Backend Architecture

### Request Processing Lifecycle

```text
HTTP Request
  │
  ▼
RequestContextMiddleware  ────────► Injects unique X-Request-ID header & catches unhandled 5xx
  │
  ▼
CORSMiddleware           ────────► Validates Origins (CRM :5173, Landing :5174)
  │
  ▼
FastAPI APIRouter        ────────► Dispatches route (/api/auth, /api/jobs, /api/applications, etc.)
  │
  ▼
Dependency Injection     ────────► get_db (Session), get_current_session, get_access_scope
  │
  ▼
Service Layer            ────────► Domain business logic, AI orchestration, file processing
  │
  ▼
CRUD Layer               ────────► Scoped database queries (enforcing multi-tenant owner_id)
  │
  ▼
SQLAlchemy ORM           ────────► PostgreSQL database transactions
```

### Application Lifecycle & Startup Automation
During startup (`lifespan` in `backend/app/main.py`), the backend automatically:
1. **Validates Security Configuration**: Warns if default development `SECRET_KEY` or sandbox Resend email configurations are active.
2. **Auto-Bootstraps the Database**: Verifies PostgreSQL connectivity. If the target database does not exist, it connects to PostgreSQL's maintenance database and creates it automatically.
3. **Applies Schema Migrations Safely**: Acquires a dedicated PostgreSQL advisory lock (`0x52_41_53_43`) to prevent race conditions across multi-worker environments, verifies the current Alembic revision against the codebase head revision, applies pending migrations automatically (if `DB_AUTO_MIGRATE=true`), and stamps the database.
4. **Seeds the Configured Superuser**: Automatically ensures that the credentials specified in `SUPERUSER_EMAIL` exist, have superuser privileges, and are marked active and email-verified.
5. **Performs Housekeeping**: Automatically cleans up expired and consumed pending registrations from `pending_registrations`.
6. **Graceful Shutdown**: Shuts down the shared asynchronous HTTP client releasing all persistent AI connections.

### Resume Text Extraction (`resume_text.py`, `document_reader.py`)
A CV is an untrusted upload, so the parts that run native code on it are isolated:
- **`.txt`**: Decoded using UTF-8-SIG, Windows-1252, or Latin-1 fallbacks.
- **`.docx`**: Unzipped in memory using `zipfile`; extracts paragraph runs directly from `word/document.xml`.
- **`.pdf`**: Read by PDFium (`pypdfium2`) in `document_reader.py`, a separate process started for each file with memory (1.5 GB), CPU (90 s), file-size and wall-clock caps, at most two at a time per API process. PDFium applies each font's Unicode map, so Russian and Uzbek (Latin and Cyrillic) CVs come out as real text.
- **Scanned / Image PDFs**: When a PDF has almost no text layer, its first two pages are read by Tesseract OCR (`uzb`, `uzb_cyrl`, `rus`, `eng`). If OCR finds nothing either, the analysis proceeds on the form answers and HR sees that the resume could not be read.
- **`.doc`** (legacy binary Word): not parsed; HR is told why and the analysis continues without resume text.

---

## CRM Frontend Architecture

### Routing and Layout Matrix

The CRM uses React Router v7 with fine-grained route guards:

```text
/ (RootRedirect)
  │
  ├──► Public / Auth Routes (No Shell)
  │     ├── /login, /register, /forgot-password, /reset-password, /verify-email
  │     ├── /select-role (Workspace selector for superusers)
  │     ├── /oauth/callback (Google OAuth redirect handler)
  │     └── /apply/:token (Public token-based applicant form)
  │
  ├──► HR Recruiter Workspace (RequireAuth -> AppLayout)
  │     ├── /dashboard (Overview metrics, recent leads & vacancies)
  │     ├── /jobs, /jobs/create, /jobs/:id, /jobs/:id/edit
  │     ├── /applications, /applications/:id (AI analysis, CV viewer, status update)
  │     ├── /candidates, /candidates/:id (Candidate pipeline details)
  │     ├── /interviews, /interviews/:id (Scheduling calendar)
  │     ├── /analytics (Trend charts, funnel analysis)
  │     ├── /team (Team workspace, "coming soon" placeholder)
  │     └── /settings (Profile, password, custom AI provider keys)
  │
  ├──► Admin Console (RequireAdmin -> AppLayout[variant="admin"])
  │     ├── /admin/dashboard (Platform KPIs, 30-day activity)
  │     ├── /admin/users, /admin/users/:id (User management)
  │     ├── /admin/jobs (Moderation)
  │     ├── /admin/applications, /admin/candidates
  │     ├── /admin/interviews
  │     ├── /admin/ai-analysis (Run logs, error distribution)
  │     ├── /admin/analytics (Platform-wide metrics)
  │     ├── /admin/audit-logs (Searchable audit trail)
  │     ├── /admin/system-errors (5xx error inspector)
  │     ├── /admin/settings (Runtime registration toggles)
  │     └── /admin/system-health (Live subsystem checks)
  │
  └──► Candidate Portal (RequireCandidate -> CandidateLayout)
        ├── /candidate (Dashboard summary)
        ├── /candidate/applications, /candidate/applications/:id
        ├── /candidate/interviews
        └── /candidate/profile
```

### State Management & HTTP Layer
- **Centralized Authentication Contexts**: `AuthContext` manages HR/Admin tokens, active workspace roles, and automatic token refresh upon encountering 401 responses. `CandidateAuthContext` independently manages candidate portal sessions.
- **Silent JWT Refresh Interceptor**: The Axios/fetch client detects expired access tokens and seamlessly invokes `POST /api/auth/refresh` or `POST /api/candidate/auth/refresh`, replaying the original request without disrupting the user. The single-use refresh token never reaches page scripts: the CRM sends `X-Refresh-Token-Transport: cookie`, and the API moves the token into an HttpOnly, `SameSite=Strict` cookie scoped to the auth path (`yl_refresh`, `yl_candidate_refresh`), so an XSS cannot steal a long-lived credential. Only the short-lived access token is kept in `localStorage`.
- **URL-Driven Filtering (`useUrlFilters`)**: Data tables across jobs, applications, candidates, interviews, and admin directories synchronize search queries, status filters, sort columns, and pagination directly into browser URL search parameters for shareable states.

---

## Landing Website

The landing site (`landing/`) is an optimized, standalone presentation application:
- **Zero-Dependency Routing**: Because the site consists of a primary landing page and lightweight legal documents (`/privacy`, `/terms`), it implements a lightweight, router-free page switcher that reads the window pathname directly.
- **Internationalization (i18n)**: Features typed translation files (`src/i18n/en.ts`, `ru.ts`, `uz.ts`, `kiril.ts`). Adding a key to the English catalog enforces compilation-time type safety across all languages.
- **Theme & Design Tokens**: Design tokens (`tokens.css`) mirror the CRM's visual language. Theme preferences (`light`, `dark`, `system`) and language selections persist in `localStorage` under identical keys (`resume-analyzer-theme`, `resume-analyzer-language`). The two apps run on separate origins and cannot read each other's storage, so landing links into the CRM carry the page language as `?ui_lang=`; the CRM saves it unless the visitor already chose a language there.
- **Cross-App Session Awareness**: Reads the `resumeAnalyzer.signedIn=1` cookie set by the CRM to dynamically swap the navigation call-to-action between "Log in" / "Get started" and "Open workspace" (`/dashboard`).
- **Contact Form**: Directly communicates with `POST /api/public/contact`, with built-in client-side IP-based rate limiting on the backend.

---

## Core Business Workflows

### 1. Job Creation to Applicant Submission

```mermaid
sequenceDiagram
    autonumber
    actor HR as HR Recruiter
    participant CRM as CRM Frontend
    participant API as FastAPI Backend
    participant AI as AI Provider
    participant DB as PostgreSQL
    actor Candidate as Job Candidate

    HR->>CRM: Paste vacancy text
    CRM->>API: POST /api/jobs/analyze
    API->>AI: Analyze vacancy & extract requirements
    AI-->>API: Structured JSON (skills, description, questions)
    API-->>CRM: Formatted vacancy payload
    HR->>CRM: Review & save job
    CRM->>API: POST /api/jobs
    API->>DB: Store Job record
    HR->>CRM: Configure & publish application form
    CRM->>API: POST /api/jobs/:id/application-form/publish
    API->>DB: Generate public_token & store ApplicationForm
    API-->>CRM: Public URL (/apply/:token)

    Candidate->>CRM: Open /apply/:token
    CRM->>API: GET /api/public/applications/:token
    API-->>CRM: Public form fields & company info
    Candidate->>CRM: Upload resume + answers
    CRM->>API: POST /api/public/applications/:token/submit
    API->>DB: Save Application & ApplicationResponses
    API->>DB: Increment Job leads_count
    API-->>Candidate: 201 Created Confirmation
```

### 2. AI Screening to Hiring Decision

```mermaid
sequenceDiagram
    autonumber
    actor HR as HR Recruiter
    participant CRM as CRM Frontend
    participant API as FastAPI Backend
    participant Parser as Zero-Dep Resume Parser
    participant AI as AI Provider
    participant DB as PostgreSQL
    actor Candidate as Job Candidate

    HR->>CRM: Trigger analysis (or launch Auto Analyze batch)
    CRM->>API: POST /api/applications/:id/analyze
    API->>DB: Fetch Application, Job & Responses
    API->>Parser: Extract text from resume file (PDF/DOCX/TXT)
    Parser-->>API: Extracted plain text
    API->>AI: Send prompt (Requirements + Answers + Resume text)
    AI-->>API: Structured evaluation (Score, Strengths, Risks, Recommendation)
    API->>DB: Persist ai_score & ai_analysis_details
    API-->>CRM: Updated Application details

    HR->>CRM: View Comparative Ranking
    CRM->>API: GET /api/applications/:id/comparison
    API->>DB: Calculate percentile rank within same job pool
    API-->>CRM: Relative percentile & rank

    HR->>CRM: Move to Candidate Pipeline
    CRM->>API: POST /api/applications/:id/convert-to-candidate
    API->>DB: Set candidate_at timestamp

    HR->>CRM: Schedule Interview
    CRM->>API: POST /api/interviews
    API->>DB: Store Interview (date, interviewer, link)

    Candidate->>CRM: Logs into Candidate Portal (/candidate)
    CRM->>API: GET /api/candidate/applications & /interviews
    API-->>CRM: Candidate-safe status, timeline & interview link
```

---

## AI Integration & Analysis Engine

### Supported AI Providers
The platform implements a provider-agnostic architecture supporting both proprietary and open-source models:

| Provider ID | Implementation Type | Default / Recommended Models | Base URL Configuration |
|---|---|---|---|
| `openrouter` | OpenAI-compatible | `google/gemma-4-26b-a4b-it:free` | `https://openrouter.ai/api/v1` |
| `groq` | OpenAI-compatible | `llama-3.3-70b-versatile` | `https://api.groq.com/openai/v1` |
| `gemini` | Native Gemini REST API | `gemini-2.0-flash`, `gemini-1.5-pro` | `https://generativelanguage.googleapis.com/v1beta/models` |
| `anthropic` | Native Messages API | `claude-3-5-sonnet-20241022` | `https://api.anthropic.com/v1/messages` |
| `openai` | OpenAI-compatible | `gpt-4o`, `gpt-4o-mini` | `https://api.openai.com/v1` |
| `deepseek` | OpenAI-compatible | `deepseek-chat` | `https://api.deepseek.com/v1` |
| `generic` | OpenAI-compatible | Any compliant model ID | User-supplied custom base URL (SSRF validated) |

### Credential Resolution & Multi-Tenant Encryption
1. **Custom Provider Configuration**: HR recruiters can save their own AI provider, API key, model ID, and custom base URL in **Settings -> AI Provider**.
2. **Fernet Encryption**: User API keys are symmetrically encrypted before persistence in `user_ai_provider_configs.api_key_encrypted` using the server's `AI_CREDENTIAL_ENCRYPTION_KEY`. Plaintext keys are never logged and never returned to the frontend.
3. **Resolution Hierarchy (`resolve_for_user`)**:
   - If the user has an active custom AI configuration, it is always used.
   - If no custom configuration exists and `REQUIRE_USER_AI_CONFIG=true` (default), the API rejects the analysis request with a clear 400 error directing the user to configure their credentials in Settings.
   - If `REQUIRE_USER_AI_CONFIG=false`, the system falls back to platform environment variables (`AI_PROVIDER`, `AI_API_KEY`, `AI_MODEL`).
   - On the platform key, each HR user gets `PLATFORM_AI_DAILY_CV_LIMIT` (default 5) successful AI CV/application analyses per day (reset at midnight in `PLATFORM_AI_LIMIT_TIMEZONE`). Job creation and vacancy analysis are not limited; users with their own provider are never limited.
4. **SSRF Guard for Generic Providers (`url_security.py`)**: Custom base URLs provided by users undergo strict validation: HTTPS is required (HTTP only allowed on localhost in debug mode), ports are restricted to 443 and 8443, credentials and fragments are rejected, and DNS resolution blocks private, loopback, link-local, multicast, or cloud-metadata IP addresses (e.g., `169.254.169.254`).

### Resilience, Rate Limiting & Backoff
- **Transient Error Retries**: Automatically retries HTTP 429, 502, 503, and 504 errors using exponential backoff (`AI_RETRY_BASE_DELAY`).
- **Upstream Rate Limit Headers**: Explicitly inspects and obeys `Retry-After` (seconds or RFC 9110 HTTP date) and `X-RateLimit-Reset` (Unix timestamp) headers from providers.
- **Budget Caps**: Enforces a per-wait limit (`AI_MAX_RETRY_WAIT = 30s`) and a cumulative retry budget (`AI_RETRY_BUDGET = 45s`).

### Structured Prompt Contracts
AI prompts enforce strict rules:
- Candidate input and resume content are treated as untrusted data to protect against prompt injection.
- Hallucinations are strictly forbidden: missing requirements must be explicitly labelled as "not found in provided information".
- Returns strict JSON conforming to `ApplicationAnalysis`:
  - `match_percentage`: Number (0–100)
  - `summary`: Concise recruiter summary
  - `matched_requirements` & `missing_requirements`: Array of strings
  - `matched_skills` & `missing_skills`: Array of strings
  - `strengths`, `weaknesses`, `risks`: Array of strings
  - `experience_analysis` & `education_analysis`: Narrative strings
  - `relevant_experience` & `relevant_projects`: Array of strings
  - `ai_recommendation`: `"strong_hire" | "hire" | "weak_hire" | "do_not_hire"`

---

## External Integrations

1. **Google OAuth 2.0**:
   - Enables "Sign in with Google" for both HR recruiters and candidates.
   - Handles Google authorization codes issued via frontend redirects or Google popup flows (`postmessage` redirect URI).
   - Enforces that Google's `email_verified` claim is `true` before linking accounts.
2. **Resend Transactional Email API**:
   - Dispatches email verification codes and password reset links via direct HTTPS calls to `https://api.resend.com/emails`.
   - Uses bounded exponential backoff retries for transient HTTP 429/5xx errors.
   - Development fallback: When `RESEND_API_KEY` is not provided, email links and codes are logged directly to the server console.
3. **AI LLM Providers**:
   - Direct asynchronous HTTP integration with OpenRouter, Groq, Google Gemini, Anthropic, OpenAI, DeepSeek, and custom OpenAI-compatible endpoints.
4. **Telegram Bot** (optional, `backend/app/bot/`, aiogram 3):
   - HR users link Telegram in **Settings → Telegram**, candidates in **Profile → Telegram**. The page issues a single-use deep link (`https://t.me/<bot>?start=<token>`, valid `TELEGRAM_LINK_TOKEN_EXPIRE_MINUTES`); the bot consumes the token from `/start` and stores a `telegram_links` row. Only a SHA-256 digest of the token is kept, and accounts are never matched by phone number or username.
   - Bot commands: `/start`, `/status`, `/applications`, `/new`, `/jobs`, `/interviews`, `/stats`, `/settings`, `/unlink`, `/help` (private chats only; replies in Uzbek, Russian or English from the Telegram language).
   - Navigation: no screen is a dead end. Every section opened from the home menu (applications, jobs, interviews, stats, settings, a candidate's own applications) ends with **Main menu**; deeper screens (an application or interview card, a job, form answers, the AI summary, search results) end with **Back** and **Main menu** in one row. **Main menu** reopens the menu the screen belongs to (HR or candidate), and Settings return to the menu they were opened from. A question waiting for a typed answer (search, meeting link, interview note) has a **Cancel** button besides `/cancel`; the button disappears once the question is answered. Text answers (`/status`, `/help`, `/cancel`, an unrecognised message, an error) also carry **Main menu**.
   - Telegram Mini App: the full CRM inside Telegram, signed in without a password. The bot's chat menu button (**CRM**) and the **Open the CRM** / **Open my account** buttons in the home menus open `FRONTEND_BASE_URL/tg`; links to an application, a job or the analytics page open that page there too (`/tg?as=hr|candidate&next=/page`). The CRM sends Telegram's signed launch data (`initData`) to `POST /api/telegram/webapp/session`, which checks its HMAC signature with the bot token and its age (`TELEGRAM_WEBAPP_AUTH_MAX_AGE_SECONDS`, default 1 hour), then issues a normal session for the account that Telegram user linked through the bot (HR first when both are linked; HR sessions always start in the HR workspace, sign-ins are audited as `LOGIN` with `method: telegram`). An unlinked Telegram account gets an email sign-in screen instead. Inside Telegram the CRM follows Telegram's theme and language, Telegram's own back button walks back through the pages, and Google sign-in is hidden (Google blocks it in embedded browsers). It needs a public `https://` `FRONTEND_BASE_URL` (the ngrok domain or the production domain; Telegram refuses anything else); without one, or with `TELEGRAM_WEBAPP_ENABLED=false`, the buttons fall back to plain website links and the menu button to the command list. The CRM answers with `Content-Security-Policy: frame-ancestors 'self' https://web.telegram.org …` instead of `X-Frame-Options`, because Telegram Web shows Mini Apps in an iframe.
   - One person, two accounts: HR users and candidates are separate identities, so one email may have both and one Telegram user may link both (at most one HR and one candidate link; linking another account of the same kind replaces the old one, and the bot names the account it disconnected). Notifications of both accounts always arrive. With both linked, `/start` asks which menu to show (**HR** or **Candidate**) and each menu has a button to switch to the other; no "active role" is stored, since every command already knows which account it serves. `/unlink` then asks which account to disconnect, or both.
   - Candidate notifications: when an application submitted from a signed-in candidate account is received or its candidate-facing status changes, a `send_telegram` outbox event is written in the same transaction and delivered by `send_telegram_task` on the `notifications` queue. Internal HR moves (e.g. `reviewing -> shortlisted`) send nothing; a blocked bot (HTTP 403) deactivates the link, 429/5xx are retried.
   - `/applications` lists the candidate's applications (5 per page) with the same status wording as the Candidate Portal; each card shows the status, the next interview and the progress timeline. Dates use `TELEGRAM_TIMEZONE` (default `Asia/Tashkent`).
   - HR notifications: an application that arrives through the public apply form or the public apply endpoint notifies the job's owner (only that HR user) with the applicant's name, the job and the time, plus a **Details** button and, on a public host, an **Open in CRM** link. Applications HR enters by hand are not announced.
   - `/new` (HR) lists unreviewed (`new`) applications to the HR user's own jobs, 5 per page; each card shows the applicant's name and email, the HR status (CRM wording) and the AI match score once analysed. The bot always uses the HR workspace scope, also for admins.
   - HR application lists: for a linked HR user, `/applications` opens every application to their own jobs with status filters (New, Reviewing, Shortlisted, Interview, Hired, Rejected, All), a **Job** picker and a **Search** by applicant name or email (sent as a message; **Cancel** or `/cancel` stops waiting). A Telegram user who is also a linked candidate gets a button to their own applications. The card's **Back** returns to the list it was opened from.
   - Resume, form answers and AI analysis on the HR card: **Resume** sends the stored CV as a file (the bot mounts the uploads volume read-only), **Form answers** shows what the applicant submitted (file fields left out), **Send to AI analysis** / **Re-run analysis** start a run exactly like `POST /api/applications/{id}/analyze` (the same `start_analysis` service: the job owner's AI provider, one run at a time, outbox → AI worker), and **AI summary** shows the stored result (match, recommendation, summary, strengths, missing requirements, risks) without calling the provider. On the `New` list, **Send new ones to AI analysis** asks first and then starts an Auto Analyze batch (oldest first, at most 50), audited as `AI_BATCH_STARTED` with `via: telegram`.
   - Analysis results: when a run HR started by hand (CRM or bot) finishes or fails, the job owner gets a Telegram message with the match and recommendation (or the reason). A finished Auto Analyze batch sends one summary instead of a message per application; the analysis of a new public submission sends nothing extra. HR can switch these off with **AI analysis results** in `/settings` (`telegram_links.notify_analysis`).
   - `/jobs` (HR): the user's own jobs, newest first, with total and new applications. A job card shows applications by status, the AI-analysed count and average match, upcoming interviews and the public application form link (`FRONTEND_BASE_URL/apply/<token>`), with buttons to that job's applications, its new ones, bulk AI analysis, and (on a public host) the form and the CRM page. Jobs are created and edited on the website.
   - `/interviews` (HR): tabs Today, Tomorrow, 7 days and No outcome (over in the last 30 days but still `upcoming`), in `TELEGRAM_TIMEZONE`. An interview card can **Mark as completed** (only once it has started), **Add a note** (appended with a timestamp, never replacing the CRM notes), and for upcoming ones reschedule, cancel or set the meeting link. Changes go through the interview CRUD like `PATCH /api/interviews/{id}` and are audited as `UPDATE_INTERVIEW` with `via: telegram`; completing or annotating an interview sends the candidate nothing.
   - `/stats` (HR): the CRM's analytics (`GET /dashboard/analytics`, the same service) for 7, 30 or 90 days: new applications and booked interviews against the previous period, totals, applications by status, AI-analysed count and average match, and the top jobs.
   - HR actions: the card has buttons to move the application to Reviewing, Shortlisted, Interview, Hired or Rejected (the current status and withdrawn applications get none). Hiring and rejecting ask for confirmation first. A change goes through the same CRUD call as `PATCH /api/applications/{id}`, so the status history and the candidate's Telegram notification follow, and it is audited as `UPDATE_APPLICATION` with the HR user as actor and `via: telegram`.
   - Interview scheduling: the HR card has a **Schedule interview** button. HR picks a day (the next 7 days), a start time (every 30 minutes from 09:00 to 18:30 in `TELEGRAM_TIMEZONE`, at least 15 minutes ahead) and a duration (30/45/60/90 minutes), then confirms. The interview is created like `POST /api/interviews` with the HR user as interviewer, audited as `CREATE_INTERVIEW` with `via: telegram`, and gets the usual reminders. A meeting link can be added afterwards by sending it as a message (**Cancel** or `/cancel` stops waiting). Withdrawn, hired and rejected applications cannot be scheduled, and scheduling does not change the application status.
   - Rescheduling and cancelling: when the application has an upcoming interview, the HR card also shows **Reschedule** (the same day/time/duration pickers, keeping the current length) and **Cancel interview** (asks first). Both go through the same CRUD call as `PATCH /api/interviews/{id}` and are audited as `UPDATE_INTERVIEW` with `via: telegram`. A cancelled interview is kept with status `cancelled`; the application status does not change.
   - Interview changes for candidates: when an interview that is still ahead is scheduled, moved, cancelled (or deleted) or gets a meeting link — from the CRM or from the bot — a linked candidate gets a Telegram message (the new time, the previous one when moved, the duration and the link). Notes, interviewer and duration edits, completed and past interviews send nothing, and the HR user is not told about their own change. A message that went stale before delivery (moved again, reinstated) is dropped. The candidate's **Interviews: changes and reminders** switch in `/settings` covers these messages and the reminders.
   - Setup: create a bot with @BotFather, set `TELEGRAM_ENABLED=true`, `TELEGRAM_BOT_TOKEN` and `TELEGRAM_BOT_USERNAME` in `backend/.env`, then start the opt-in service with `docker compose --profile telegram up -d`. With the bot disabled the API answers `503` for new links and the candidate card stays hidden.
   - Interview reminders: a Celery beat task (`send_interview_reminders_task`, every 5 minutes) reminds the candidate and the HR user 24 hours and 1 hour before an upcoming interview (an interview booked less than an hour ahead only gets the 1-hour one). `telegram_interview_reminders` remembers what was sent per interview time, so a reminder is never duplicated and moving the interview arms it again; cancelled or moved interviews drop already-queued reminders. A web meeting link is included.
   - `/settings`: each linked account has its own switches (candidate: status changes, interviews; HR: new applications, reminders, AI analysis results), stored on `telegram_links` and checked both when a notification is queued and when it is sent.
   - Webhook mode: set `TELEGRAM_WEBHOOK_URL` (public `https://…/telegram/webhook`) and `TELEGRAM_WEBHOOK_SECRET`; the bot then serves updates on port 8081, nginx forwards `/telegram/webhook` to it, and updates without the secret header are rejected. With the URL empty the bot uses long polling.
