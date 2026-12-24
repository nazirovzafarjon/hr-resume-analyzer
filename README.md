<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/logo-lockup-dark.png" />
    <img src="docs/brand/logo-lockup.png" alt="YolLab" width="420" />
  </picture>
</p>

# YolLab

A modern, full-stack recruitment platform and applicant tracking system (ATS) powered by multi-provider AI analysis, granular role-based access control, and dedicated workspaces for HR recruiters, platform administrators, and job applicants.

---

## Table of Contents

- [Overview](#overview)
- [System Architecture](#system-architecture)
- [Key Features](#key-features)
- [User Roles & Permissions](#user-roles--permissions)
- [Technology Stack](#technology-stack)
- [Repository Structure](#repository-structure)
- [Quick Start](#quick-start)
- [Documentation](#documentation)
- [Phase 1 Production Operations & Disaster Recovery](#phase-1-production-operations--disaster-recovery)
- [Deployment Status & Known Limitations](#deployment-status--known-limitations)

---

## Overview

**YolLab** is a recruitment management platform (pre-production: a public demo runs, the production launch is being prepared) consisting of three tightly integrated applications:

1. **Backend REST API (`backend/`)**: A high-performance FastAPI service backed by PostgreSQL and SQLAlchemy, featuring multi-provider LLM integrations (OpenRouter, Groq, Google Gemini, Anthropic, OpenAI, DeepSeek, and SSRF-safe custom endpoints), sandboxed resume text extraction (PDF via PDFium with Tesseract OCR for scans, DOCX, TXT), automated background batch processing, document export generation (PDF, Excel, Word), and cryptographic security.
2. **HR & Admin CRM (`crm/`)**: A responsive single-page application built with React 19, TypeScript, Vite, and React Router v7. It features dedicated workspaces for HR recruiters, a superuser admin console, a candidate application portal, and dynamic public application forms.
3. **Public Landing Website (`landing/`)**: A marketing and lead generation application built with React 19, TypeScript, and Vite. It offers 4-language localization (`en`, `ru`, `uz`, `kiril`), theme synchronization, direct integration with the backend public contact service, and automatic CRM session detection.

---

## System Architecture

```mermaid
graph TB
    subgraph Clients["Client Layer (Browsers)"]
        Visitor["Public Visitor / Applicant"]
        HRUser["HR Recruiter"]
        AdminUser["Platform Administrator"]
        CandidateUser["Job Candidate"]
    end

    subgraph FrontendApps["Frontend Applications"]
        Landing["Landing Website (landing/)<br/>React 19 + TypeScript + Vite<br/>Port 5174"]
        CRM["HR CRM & Portal (crm/)<br/>React 19 + TypeScript + Vite<br/>Port 5173"]
    end

    subgraph BackendApp["API & Business Logic (backend/)"]
        FastAPI["FastAPI REST Service<br/>Uvicorn | Port 8000 (/api)"]
        AuthModule["Auth & Security<br/>JWT Purpose Claims | Fernet | Bcrypt"]
        DocParser["Resume Text Reader<br/>PDFium + Tesseract OCR (capped process) | DOCX XML | TXT"]
        AIEngine["AI Orchestration Layer<br/>Provider Routing | Retries | SSRF Guard"]
        ExportEngine["Export Engine<br/>ReportLab | OpenPyXL | python-docx"]
        BatchEngine["Auto Analyze Engine<br/>Async Background Worker"]
    end

    subgraph Persistence["Data Layer"]
        Postgres[("PostgreSQL Database<br/>Alembic Migrations")]
        Storage[("File Storage (local or S3, AES-256-GCM)<br/>Profile Avatars | Candidate Resumes")]
    end

    subgraph ExternalServices["External Services"]
        OpenRouter["OpenRouter API"]
        Groq["Groq API"]
        Gemini["Google Gemini API"]
        Anthropic["Anthropic Messages API"]
        OpenAICompatible["OpenAI / DeepSeek / Custom AI"]
        Resend["Resend REST API (Transactional Email)"]
        GoogleOAuth["Google Cloud OAuth 2.0"]
    end

    Visitor -->|Views pages / Contact inquiry| Landing
    Visitor -->|Submits public application /apply/:token| CRM
    HRUser -->|Recruitment pipeline & AI scoring| CRM
    AdminUser -->|System console & user moderation| CRM
    CandidateUser -->|Follows applications & interviews| CRM

    Landing -.->|Checks resumeAnalyzer.signedIn cookie| CRM
    Landing -->|POST /api/public/contact| FastAPI
    CRM -->|REST API Requests with Bearer JWT| FastAPI

    FastAPI --> AuthModule
    FastAPI --> DocParser
    FastAPI --> AIEngine
    FastAPI --> ExportEngine
    FastAPI --> BatchEngine

    FastAPI -->|SQLAlchemy ORM + Advisory Locks| Postgres
    FastAPI -->|Direct File I/O| Storage

    AIEngine --> OpenRouter
    AIEngine --> Groq
    AIEngine --> Gemini
    AIEngine --> Anthropic
    AIEngine --> OpenAICompatible
    AuthModule --> Resend
    AuthModule --> GoogleOAuth
```

---

## Key Features

### Recruitment & Vacancy Management
- **Vacancy Creation & AI Parser**: HR can create jobs manually or paste unstructured job posting text to let AI automatically extract the title, company name, requirements, skills, experience, and generate customized application questions.
- **Customizable Public Application Forms**: Every job can configure tailored application form questions (text, email, phone, single choice, and file uploads). Forms are published with a cryptographically secure token (`/apply/:token`) that can be regenerated or revoked at any time.
- **Application Tracking Pipeline**: Complete hiring lifecycle tracking from `new` to `screening`, `interviewing`, `offered`, `hired`, or `rejected`.
- **Resume Text Extraction**: `.pdf` files are read by PDFium in a separate process with memory, CPU and time caps (the upload is untrusted input to native code); a scan without a text layer has its first pages read by Tesseract OCR (Uzbek Latin and Cyrillic, Russian, English). `.docx` is read from its XML and `.txt` is decoded directly.
- **AI Resume Match & Candidate Scoring**: Analyzes applicant resumes against job requirements and custom form answers, outputting an objective match score (0–100%), structured strengths, missing requirements, risk factors, and advisory recommendations (`strong_hire`, `hire`, `weak_hire`, `do_not_hire`).
- **Auto Analyze Background Batches**: Bulk screen up to 1,000 new, unanalyzed applications asynchronously in the background with real-time progress tracking and cancellation controls.
- **Comparative Candidate Analysis**: Generates relative percentile rankings and pool statistics comparing candidates within the same job vacancy based on completed AI evaluations.
- **Interview Scheduling & Management**: Schedule interviews with date/time, duration, interviewer assignment, video meeting links, and status workflows (`upcoming`, `completed`, `cancelled`).
- **Universal Multi-Format Export**: Export filtered tables of jobs, applications, candidates, and interviews to publication-ready PDF, Excel (`.xlsx`), or Word (`.docx`) documents.

### Candidate Portal
- **Independent Candidate Identity**: Job seekers maintain dedicated candidate accounts (`candidate_accounts`) completely separated from staff identities.
- **Application Status & Timeline**: Real-time tracking of candidate application progress, stages, and candidate-safe evaluation feedback (never leaking internal HR notes or recruiter rankings).
- **Interview Calendar**: Direct visibility into scheduled interview times, interviewers, and meeting URLs.
- **Profile Management**: Profile image upload, password management, and seamless account linking via Google OAuth.

### Platform Administration & Monitoring
- **User Directory & Lifecycle Controls**: Platform-wide user management to inspect activity, activate/deactivate accounts, promote or demote administrators, and delete users (with built-in safeguards preventing self-demotion or removing the last active administrator).
- **Cross-Organization Governance**: Global directory of all jobs, applications, candidates, and interviews across all recruiters, with moderation controls to remove inappropriate job postings.
- **AI Performance & Usage Monitoring**: Real-time tracking of AI provider health, latency, request volume, error classifications, and detailed inspection of individual analysis runs.
- **Audit Logs & Security Trail**: Immutable, searchable audit logs tracking all sensitive actions (auth events, user mutations, job deletions, batch starts) enriched with actor ID, IP address, user agent, and unique request IDs.
- **System Errors & Diagnostics**: Centralized logging of server-side 5xx errors with automated request-ID tracing and zero sensitive-data leakage.
- **Runtime Feature Toggles & Health Checks**: Runtime toggles for public user registration and live health reports checking API status, PostgreSQL connectivity, AI providers, email delivery, and disk storage.
- **Help Center Support Chat**: A floating Help button in the HR panel and the Candidate Portal opens a chat with the platform team. Admins answer every conversation from the **Support** inbox (live updates over Server-Sent Events fanned out through Redis pub/sub, an unread badge in the navigation, search and HR/candidate filters) and close a conversation when the problem is solved; a closed conversation is read-only and the requester starts a new one.

---

## User Roles & Permissions

| Role | Scope | Data Access | Available Workspaces | Key Capabilities |
|---|---|---|---|---|
| **HR Recruiter** | Tenant-isolated (`users` table, `is_superuser=False`) | Own data only (`owner_id = user.id`) | HR Workspace (`/dashboard`, `/jobs`, `/applications`, `/candidates`, `/interviews`, `/analytics`, `/settings`) | Create and manage vacancies, publish application forms, review applications, trigger AI evaluations, schedule interviews, export reports, configure custom AI provider keys. |
| **Platform Admin** | Global superuser (`users` table, `is_superuser=True`) | All platform data (`owner_id = None`) | Admin Console (`/admin/*`) & HR Workspace | Full HR capabilities across all recruiter data, user management (activate/deactivate/promote/delete), job moderation, AI performance monitoring, audit log inspection, error tracking, runtime settings. |
| **Candidate** | Dedicated portal (`candidate_accounts` table) | Own applications and interviews only | Candidate Portal (`/candidate/*`) | Track application statuses, view interview dates and meeting links, receive candidate-safe feedback, manage personal profile. Isolated from HR/admin endpoints. |
| **Anonymous Visitor** | Public unauthenticated | Public endpoints only | Landing Page (`landing/`) & Apply Form (`/apply/:token`) | Browse landing marketing content, submit contact messages, apply for published job openings via secure token. |

---

## Technology Stack

### Backend Application (`backend/`)
- **Runtime**: Python 3.15 (Docker image `python:3.15-slim`; see [Development](docs/development.md) for when to revisit)
- **Framework**: FastAPI, Uvicorn
- **ORM & Database**: SQLAlchemy 2.x, PostgreSQL 14+, Alembic (database migrations)
- **Validation & Settings**: Pydantic v2, Pydantic Settings, email-validator
- **Security & Cryptography**: PyJWT (JWT generation and verification), bcrypt (password hashing), Cryptography (Fernet for user AI API keys, AES-256-GCM for stored files), Python-Multipart
- **HTTP Client**: HTTPX (asynchronous client for AI provider APIs, Google OAuth 2.0 exchange, and Resend transactional email)
- **Document Exporting**: ReportLab (PDF generation), OpenPyXL (Excel `.xlsx` generation), python-docx (Word `.docx` generation)
- **Document Parsing**: PDFium (`pypdfium2`) in a separate, resource-capped process for PDF; Tesseract OCR for scanned PDFs (first pages); the standard library (`zipfile`, XML) for DOCX and plain decoding for TXT
- **Background Processing & Message Broker**: Celery 5.x, Redis 7+ (distributed task execution, dedicated queues)
- **Reliability & Data Consistency**: Transactional Outbox pattern, idempotent execution, bounded exponential backoff
- **Testing**: Pytest, FastAPI TestClient

### CRM Frontend Application (`crm/`)
- **Runtime**: Node.js 22.22+ or 24.15+ (Docker builds use Node 26)
- **Framework**: React 19, TypeScript 6 (held on 6 until typescript-eslint supports TypeScript 7)
- **Bundler & Dev Server**: Vite 8
- **Routing**: React Router v7 (code-splitting with React `lazy` and `Suspense`)
- **UI Components & Icons**: Custom token-based design system, Lucide React
- **Data Visualization**: Recharts (trend charts, breakdown charts, pipeline funnels)
- **Authentication**: Short-lived access JWT in `localStorage`, refresh token in an HttpOnly cookie, silent refresh interceptors, `@react-oauth/google`
- **Testing**: Vitest, React Testing Library, JSDOM

### Landing Website (`landing/`)
- **Runtime**: Node.js 22.22+ or 24.15+ (Docker builds use Node 26)
- **Framework**: React 19, TypeScript 7
- **Bundler & Dev Server**: Vite 8
- **Internationalization (i18n)**: Fully typed multi-language system (`en`, `ru`, `uz`, `kiril`)
- **Theme Engine**: Light / Dark / System themes with CSS custom properties synced via `localStorage`
- **Integration**: CRM session detection via shared cookie, direct Contact form submission to FastAPI

---

## Repository Structure

```text
hr-resume-analyzer/
├── README.md                      # Primary technical documentation and onboarding guide
├── docker-compose.yml             # Local development stack (API, Redis, Postgres, Celery workers)
├── docker-compose.prod.yml        # Production stack (split workers, Nginx edge, monitoring)
├── docker-compose.staging.yml     # Staging overrides for the production stack
├── docker-compose.public.yml      # Public demo overlay (ngrok edge, CRM and landing builds)
├── .gitignore                     # Repository-wide Git ignore rules
│
├── backend/                       # FastAPI REST API & Database Service
│   ├── Dockerfile                 # Production multi-stage Dockerfile for API & Celery workers
│   ├── alembic.ini                # Alembic migration configuration
│   ├── pytest.ini                 # Pytest configuration
│   ├── requirements.in            # Direct Python dependencies (edit this)
│   ├── requirements.txt           # Hashed lock compiled from requirements.in
│   ├── .env.example               # Backend environment variable template
│   ├── alembic/                   # Database migration scripts
│   │   ├── env.py                 # Alembic migration environment
│   │   └── versions/              # Incremental Alembic schema migrations
│   ├── app/
│   │   ├── main.py                # FastAPI initialization, middleware, lifecycle, static mounts
│   │   ├── core/                  # Core infrastructure (config, database, security, celery_app, redis)
│   │   ├── crud/                  # Database access layer (SQLAlchemy query models)
│   │   ├── dependencies/          # Dependency injection (HR auth, admin scope, candidate auth)
│   │   ├── models/                # SQLAlchemy model modules (including batch items & outbox)
│   │   ├── routers/               # API router modules (auth, jobs, applications, admin, support, etc.)
│   │   ├── schemas/               # Pydantic validation and serialization schemas
│   │   ├── services/              # Business logic (AI pipelines, exports, auth, email, parsing, outbox)
│   │   └── tasks/                 # Celery background tasks (ai_analysis, notifications, outbox, retention)
│   ├── tests/                     # 1,650+ test functions covering all backend domains & background queues
│   └── uploads/                   # Shared file storage (profile avatars, uploaded resumes, exports)
│
├── crm/                           # HR & Admin CRM Single Page Application
│   ├── package.json               # Frontend dependencies and scripts
│   ├── vite.config.ts             # Vite configuration
│   ├── tsconfig.json              # TypeScript compiler configuration
│   ├── eslint.config.js           # ESLint configuration
│   ├── .env.example               # CRM environment variable template
│   ├── index.html                 # CRM HTML entry point
│   └── src/
│       ├── main.tsx               # React application entry point
│       ├── App.tsx                # Context providers and root routing gate
│       ├── config.ts              # Cross-application URL configuration
│       ├── auth/                  # Token storage, Google OAuth helper, session roles
│       ├── components/            # Reusable UI components, modals, guards, layouts
│       ├── context/               # AuthContext, CandidateAuthContext
│       ├── contexts/              # ThemeContext, LanguageContext, ToastContext
│       ├── hooks/                 # Custom React hooks (URL filters, debounce, media queries)
│       ├── pages/                 # CRM view pages (HR workspace, Admin, Candidate, Public forms)
│       ├── routes/                # Central route definitions and authorization guards
│       ├── services/              # API clients and HTTP interceptors
│       ├── translations/          # UI translation bundles
│       └── types/                 # TypeScript type and interface definitions
│
├── landing/                       # Public Marketing & Lead Generation Website
│   ├── package.json               # Landing dependencies and scripts
│   ├── vite.config.ts             # Vite configuration
│   ├── tsconfig.json              # TypeScript compiler configuration
│   ├── .env.example               # Landing environment variable template
│   ├── index.html                 # Landing HTML entry point
│   ├── README.md                  # Landing site documentation
│   └── src/
│       ├── main.tsx               # React application entry point
│       ├── App.tsx                # Router-free page switcher
│       ├── components/            # Section components (Hero, Features, Pricing, Contact, etc.)
│       ├── hooks/                 # Document metadata and section reveal hooks
│       ├── i18n/                  # Typed translation catalogs (EN, RU, UZ, Kiril)
│       ├── lib/                   # API clients, theme utilities, configuration
│       ├── pages/                 # LandingPage, SimplePage (Terms, Privacy, 404)
│       └── styles/                # CSS tokens, base styles, landing page layouts
│
├── e2e/                           # Playwright end-to-end tests on a hermetic stack (mock AI and mail)
├── loadtest/                      # k6 load test (parallel applies, CV uploads, AI batch, abuse limits)
├── monitoring/                    # Prometheus, Alertmanager and Grafana provisioning
├── deploy/                        # Nginx edge configs (production with TLS, public demo) and certbot
├── scripts/                       # Deploy, backup/restore, staging rehearsal, brand assets, demo videos
├── docs/                          # Operations guides and the brand kit
└── .github/                       # CI, security scans, E2E and load-test workflows, Dependabot
```

---

## Quick Start

The whole stack (API, PostgreSQL, Redis, Celery workers) runs with Docker Compose:

```bash
cp backend/.env.example backend/.env   # then set SECRET_KEY and the other values you need
docker compose up -d
docker compose logs -f
```

Running without Docker, the CRM and landing dev servers, and all test and lint commands are in the [Development Guide](docs/development.md).

---

## Documentation

| Guide | What it covers |
|---|---|
| [Architecture](docs/architecture.md) | How the backend, CRM, landing site, AI engine and integrations fit together. |
| [Background Jobs (Celery + Redis)](docs/background-jobs.md) | Queues, workers, retries, monitoring and troubleshooting of the background processing. |
| [Database](docs/database.md) | Schema, tables and migrations. |
| [API Reference](docs/api.md) | Every HTTP endpoint group. The live OpenAPI spec is at `/docs` when `DEBUG=true`. |
| [Security](docs/security.md) | Authentication, tokens, rate limits and deployment security notes. |
| [Configuration](docs/configuration.md) | Environment variables of the backend, CRM and landing site. |
| [Development Guide](docs/development.md) | Local setup, running, testing, quality checks and production builds. |
| [Troubleshooting](docs/troubleshooting.md) | Common problems and their fixes. |

Operations runbooks (deployment, backups, monitoring, incidents) are listed in [Phase 1 Production Operations](#phase-1-production-operations--disaster-recovery) below.

---

## Phase 1 Production Operations & Disaster Recovery

Phase 1 provides the production foundation: operational documentation, backup/disaster recovery tooling, monitoring, container hardening, and automated CI/CD workflows:

- **[Production Deployment Guide](docs/operations/PRODUCTION_DEPLOYMENT.md)**: Host infrastructure prerequisites, environment provisioning, SSL/TLS, database migrations, and zero-downtime rolling update instructions.
- **[Database Backup & Disaster Recovery](docs/operations/DATABASE_BACKUP_AND_RECOVERY.md)**: Automated PostgreSQL logical backups (`-Fc`), cryptographic SHA256 integrity verification, configurable retention policies (7d daily, 4w weekly, 3m monthly), resume storage backups, and verified isolated restoration procedures.
- **[Monitoring & Observability Guide](docs/operations/MONITORING_AND_ALERTING.md)**: Sentry error tracking with PII scrubbing, Prometheus metrics (`/metrics`), Grafana dashboard provisioning, distinct `/health/liveness` vs `/health/readiness` probes, structured JSON logging, and alert rule catalog.
- **[Incident Response Guide](docs/operations/INCIDENT_RESPONSE.md)**: Step-by-step diagnostic and safe recovery playbooks for SEV-1 to SEV-4 incidents (API outages, database outages, Redis broker disconnects, Celery worker stalls, backup failures, disk exhaustion, and external provider issues).
- **[Environment Configuration Reference](docs/operations/ENVIRONMENT_CONFIGURATION.md)**: Complete security-classified audit of all configuration settings across Backend, CRM, and Landing.
- **[Production Readiness Checklist](docs/operations/PRODUCTION_READINESS_CHECKLIST.md)**: Transparent status breakdown of implemented and verified controls vs external setup requirements.
- **[Brand Mark](docs/brand/README.md)**: The folded-page logo kit (mark, lockups, app icon, one-colour versions), colours, usage rules, and the script that regenerates favicons, app icons and the Open Graph image.

---

## Deployment Status & Known Limitations

- **Containerization**: Full Docker containerization is supported via `backend/Dockerfile` and root `docker-compose.yml` for multi-worker background processing with Celery, Redis, PostgreSQL, and Flower. The application can also run natively on Node.js and Python runtimes for local development.
- **Document Text Extraction**: OCR covers the first two pages of a scanned CV (where the name and experience usually are), so later pages of a scan are not read. Legacy `.doc` files are not parsed. In both cases the analysis also uses the submitted form answers.
- **Legacy Word Files (`.doc`)**: Word 97-2003 binary formats are unsupported by the built-in parser. Applicants should upload modern `.docx` or searchable `.pdf` documents.
