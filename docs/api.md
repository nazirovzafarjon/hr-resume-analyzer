# API Reference

Every HTTP endpoint group. The live OpenAPI spec is at `/docs` when `DEBUG=true`.

[← Back to README](../README.md)

## API Reference Catalog

The API is served with the `/api` prefix.

### 1. Authentication & Profile (`/api/auth`)
| Method | Endpoint | Auth | Description |
|---|---|---|---|
| `POST` | `/api/auth/register` | None | Initiates 2-phase registration; sends 6-digit OTP code or link via email |
| `POST` | `/api/auth/verify-email` | None | Verifies OTP code or link token and creates the permanent account |
| `POST` | `/api/auth/resend-verification-code` | None | Resends a 6-digit verification code subject to cooldown limits |
| `POST` | `/api/auth/login` | None | Authenticates with email and password; returns JWT access/refresh tokens |
| `POST` | `/api/auth/google` | None | Exchanges Google OAuth authorization code for session tokens |
| `POST` | `/api/auth/logout` | Bearer | Revokes current token in token registry |
| `POST` | `/api/auth/refresh` | None | Exchanges valid refresh token for a fresh token pair (rotation) |
| `POST` | `/api/auth/forgot-password` | None | Generates and emails password reset token |
| `POST` | `/api/auth/verify-reset-token` | None | Checks validity and expiration of password reset token |
| `POST` | `/api/auth/reset-password` | None | Resets password using valid token and revokes earlier sessions |
| `POST` | `/api/auth/select-role` | Optional | Switches session workspace between HR and Admin |
| `GET` | `/api/auth/me` | Bearer | Retrieves authenticated user profile |
| `PATCH` | `/api/auth/me` | Bearer | Updates authenticated user's name or email |
| `PATCH` | `/api/auth/me/password` | Bearer | Changes password; revokes all earlier sessions |
| `POST` | `/api/auth/me/profile-image` | Bearer | Uploads profile picture (JPEG/PNG/WebP, max 5MB) |
| `DELETE` | `/api/auth/me/profile-image` | Bearer | Removes profile picture |
| `GET` | `/api/auth/me/ai-provider` | Bearer | Gets user's custom AI provider configuration |
| `PUT` | `/api/auth/me/ai-provider` | Bearer | Saves encrypted custom AI provider credentials |
| `DELETE` | `/api/auth/me/ai-provider` | Bearer | Deactivates custom AI provider configuration |
| `POST` | `/api/auth/me/ai-provider/test` | Bearer | Tests live connection to configured AI provider |

### 2. Jobs & Vacancies (`/api/jobs`)
| Method | Endpoint | Auth | Description |
|---|---|---|---|
| `GET` | `/api/jobs` | Bearer | Lists vacancies owned by the authenticated HR (or all for Admin) |
| `POST` | `/api/jobs` | Bearer | Creates a new job vacancy |
| `POST` | `/api/jobs/analyze` | Bearer | Uses AI to parse unstructured vacancy text into structured fields |
| `GET` | `/api/jobs/{id}` | Bearer | Retrieves vacancy details by ID |
| `PUT` | `/api/jobs/{id}` | Bearer | Updates vacancy details |
| `DELETE` | `/api/jobs/{id}` | Bearer | Deletes vacancy and cascade-removes its applications |
| `GET` | `/api/jobs/{id}/application-form` | Bearer | Retrieves custom application form configuration |
| `PUT` | `/api/jobs/{id}/application-form` | Bearer | Updates custom application form fields |
| `POST` | `/api/jobs/{id}/application-form/publish` | Bearer | Generates or regenerates public form submission token |
| `DELETE` | `/api/jobs/{id}/application-form` | Bearer | Resets custom application form |

### 3. Applications & Candidates (`/api/applications`)
| Method | Endpoint | Auth | Description |
|---|---|---|---|
| `GET` | `/api/applications` | Bearer | Lists applications with status, candidate, search, and sort filters |
| `POST` | `/api/applications` | Bearer | Manually records an application and increments job leads count |
| `GET` | `/api/applications/{id}` | Bearer | Retrieves detailed application record and responses |
| `PATCH` | `/api/applications/{id}` | Bearer | Updates application, hiring, or interview status |
| `DELETE` | `/api/applications/{id}` | Bearer | Deletes application record |
| `POST` | `/api/applications/{id}/analyze` | Bearer | Triggers AI resume analysis against job requirements |
| `GET` | `/api/applications/{id}/analysis` | Bearer | Retrieves structured AI analysis results |
| `GET` | `/api/applications/{id}/resume` | Bearer | Downloads original applicant resume file |
| `POST` | `/api/applications/{id}/convert-to-candidate` | Bearer | Moves application into Candidate pipeline (`candidate_at`) |
| `GET` | `/api/applications/auto-analyze/available` | Bearer | Counts eligible applications matching auto-analyze filters |
| `POST` | `/api/applications/auto-analyze` | Bearer | Starts asynchronous background auto-analyze batch |
| `GET` | `/api/applications/auto-analyze/{batch_id}` | Bearer | Polls batch progress (processed, failed, remaining) |
| `POST` | `/api/applications/auto-analyze/{batch_id}/cancel` | Bearer | Cancels running auto-analyze batch |
| `GET` | `/api/applications/{id}/comparison` | Bearer | Retrieves relative percentile ranking within job pool |
| `GET` | `/api/applications/jobs/{job_id}/comparisons` | Bearer | Retrieves comparative rankings for all candidates in a job |

### 4. Candidate Portal (`/api/candidate`)
| Method | Endpoint | Auth | Description |
|---|---|---|---|
| `POST` | `/api/candidate/auth/register` | None | Registers candidate account with email verification |
| `POST` | `/api/candidate/auth/login` | None | Authenticates candidate account |
| `POST` | `/api/candidate/auth/google` | None | Google OAuth login for candidates |
| `POST` | `/api/candidate/auth/verify-email` | None | Verifies candidate email address |
| `POST` | `/api/candidate/auth/refresh` | None | Refreshes candidate access token |
| `POST` | `/api/candidate/auth/logout` | Bearer | Revokes candidate session token |
| `POST` | `/api/candidate/auth/forgot-password` | None | Sends candidate password reset link |
| `POST` | `/api/candidate/auth/reset-password` | None | Resets candidate password |
| `GET` | `/api/candidate/profile` | Bearer | Retrieves candidate profile |
| `PATCH` | `/api/candidate/profile` | Bearer | Updates candidate profile |
| `PATCH` | `/api/candidate/profile/password` | Bearer | Changes candidate password |
| `POST` | `/api/candidate/profile/image` | Bearer | Uploads candidate profile photo |
| `DELETE` | `/api/candidate/profile/image` | Bearer | Deletes candidate profile photo |
| `GET` | `/api/candidate/dashboard` | Bearer | Retrieves dashboard counts and next interview |
| `GET` | `/api/candidate/applications` | Bearer | Lists candidate's submitted applications |
| `GET` | `/api/candidate/applications/{id}` | Bearer | Gets candidate-safe application details & timeline |
| `GET` | `/api/candidate/applications/{id}/resume` | Bearer | Downloads candidate's own submitted resume |
| `GET` | `/api/candidate/interviews` | Bearer | Lists candidate's scheduled interviews |
| `GET` | `/api/candidate/interviews/{id}` | Bearer | Retrieves specific interview details |

### 5. Interviews (`/api/interviews`)
| Method | Endpoint | Auth | Description |
|---|---|---|---|
| `GET` | `/api/interviews` | Bearer | Lists interviews with status, search, and date filters |
| `GET` | `/api/interviews/stats` | Bearer | Retrieves interview metrics by status |
| `POST` | `/api/interviews` | Bearer | Schedules an interview for a candidate |
| `GET` | `/api/interviews/{id}` | Bearer | Retrieves single interview details |
| `PATCH` | `/api/interviews/{id}` | Bearer | Updates interview status, notes, meeting link, or time |
| `DELETE` | `/api/interviews/{id}` | Bearer | Deletes scheduled interview |

### 6. Dashboard & Analytics (`/api/dashboard`)
| Method | Endpoint | Auth | Description |
|---|---|---|---|
| `GET` | `/api/dashboard/overview` | Bearer | Hiring pipeline analytics grouped by company/position |
| `GET` | `/api/dashboard/recent-leads` | Bearer | Most recent candidate submissions in caller's scope |
| `GET` | `/api/dashboard/recent-jobs` | Bearer | Most recent job vacancies in caller's scope |
| `GET` | `/api/dashboard/analytics` | Bearer | Comprehensive analytics for 7d, 30d, or 90d periods |

### 7. Universal Data Exports (`/api/exports`)
| Method | Endpoint | Auth | Description |
|---|---|---|---|
| `POST` | `/api/exports` | Bearer | Generates and streams PDF, XLSX, or DOCX exports of jobs, applications, candidates, or interviews |

### 8. Admin Console (`/api/admin`)
| Method | Endpoint | Auth | Description |
|---|---|---|---|
| `GET` | `/api/admin/dashboard` | Superuser | Platform KPIs, 30-day trends, and activity overview |
| `GET` | `/api/admin/analytics` | Superuser | Platform analytics over 7d, 30d, 90d, or 12m |
| `GET` | `/api/admin/filters` | Superuser | Filter options for recruiter owners and companies |
| `GET` | `/api/admin/users` | Superuser | Paginated list of registered users with activity stats |
| `GET` | `/api/admin/users/{id}` | Superuser | User details, usage statistics, and recent activity |
| `GET` | `/api/admin/jobs` | Superuser | Platform-wide job listing |
| `GET` | `/api/admin/jobs/{id}` | Superuser | Job details with application breakdown |
| `DELETE` | `/api/admin/jobs/{id}` | Superuser | Moderation delete of a job and its applications |
| `GET` | `/api/admin/applications` | Superuser | Platform-wide application listing |
| `GET` | `/api/admin/candidates` | Superuser | Platform-wide candidate pipeline listing |
| `GET` | `/api/admin/applications/{id}` | Superuser | Application details and stored AI evaluation |
| `GET` | `/api/admin/interviews` | Superuser | Platform-wide scheduled interview directory |
| `GET` | `/api/admin/ai-analysis` | Superuser | AI health metrics, volume, and error categories |
| `GET` | `/api/admin/ai-analysis/runs` | Superuser | Detailed historical AI provider execution logs |
| `GET` | `/api/admin/audit-logs/meta` | Superuser | Available audit action and resource type filters |
| `GET` | `/api/admin/audit-logs` | Superuser | Searchable, immutable platform audit trail |
| `GET` | `/api/admin/system-errors` | Superuser | Log of 5xx server exceptions |
| `GET` | `/api/admin/settings` | Superuser | Runtime settings and configuration presence |
| `PATCH` | `/api/admin/settings` | Superuser | Updates runtime switches (e.g., registration) |
| `GET` | `/api/admin/system-health` | Superuser | Real-time health checks of DB, API, AI, Email, Storage |

### 9. User Administration (`/api/users`)
| Method | Endpoint | Auth | Description |
|---|---|---|---|
| `GET` | `/api/users` | Superuser | Lists all users with pagination |
| `GET` | `/api/users/{id}` | Superuser | Retrieves user by ID |
| `PUT` | `/api/users/{id}` | Superuser | Updates name, active status, or superuser privileges |
| `DELETE` | `/api/users/{id}` | Superuser | Deletes user and cascades to owned jobs/applications |

### 9a. Help Center Support Chat (`/api/support`, `/api/candidate/support`, `/api/admin/support`)
| Method | Endpoint | Auth | Description |
|---|---|---|---|
| `GET` | `/api/support/conversations` | HR (verified) | The caller's conversations with unread counts |
| `POST` | `/api/support/conversations` | HR (verified) | Opens a conversation with its first message (one open conversation at a time) |
| `GET` | `/api/support/conversations/{id}` | HR (verified) | Conversation with messages; marks admin replies read |
| `POST` | `/api/support/conversations/{id}/messages` | HR (verified) | Sends a message (409 once closed, rate limited) |
| `GET` | `/api/support/unread-count` | HR (verified) | Unread admin replies |
| `GET` | `/api/support/stream` | HR (verified) | Server-Sent Events: "conversation changed" notices |
| `*` | `/api/candidate/support/...` | Candidate | The same routes for Candidate Portal accounts |
| `GET` | `/api/admin/support/conversations` | Superuser | Inbox (`status`, `kind`, `q`, `page`, `limit`) |
| `GET` | `/api/admin/support/conversations/{id}` | Superuser | Conversation detail; marks it read for admins |
| `POST` | `/api/admin/support/conversations/{id}/messages` | Superuser | Replies as the signed-in admin |
| `POST` | `/api/admin/support/conversations/{id}/close` | Superuser | Closes the conversation (audited as `SUPPORT_CLOSED`) |
| `GET` | `/api/admin/support/unread-count` | Superuser | Conversations with unread requester messages |
| `GET` | `/api/admin/support/stream` | Superuser | Server-Sent Events for every support change |

Stream events carry only `{type, conversation_id}`; the browser reloads the conversation through the REST endpoints. Streams are read with `fetch` so the bearer token never appears in a URL, and send a keep-alive comment every 20 s (keep proxy read timeouts above that).

### 10. Public Endpoints (`/api/public` & System)
| Method | Endpoint | Auth | Description |
|---|---|---|---|
| `GET` | `/api/public/jobs/{job_id}` | None | Public job presentation summary |
| `GET` | `/api/public/applications/{token}` | None | Gets public application form schema by token |
| `POST` | `/api/public/applications/{token}/submit` | Optional | Submits candidate form answers and resume |
| `POST` | `/api/public/contact` | None | Submits Contact Us inquiry from landing site |
| `GET` | `/health` | None | Basic API liveness probe (`{"status": "ok"}`) |
| `GET` | `/uploads/profile/{filename}` | None | Static file mount for user profile avatars |
