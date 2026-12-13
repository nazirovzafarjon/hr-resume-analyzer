# Development Guide

Local setup, running, testing, quality checks and production builds.

[← Back to README](../README.md)

- [Prerequisites](#prerequisites)
- [Installation & Local Setup](#installation--local-setup)
- [Running the Applications](#running-the-applications)
- [Testing & Quality Assurance](#testing--quality-assurance)
- [Production Build Instructions](#production-build-instructions)

## Prerequisites

Ensure the following tools are installed on your host system:

- **Python**: 3.12 or newer for local development. The Docker images and CI use the version in `backend/Dockerfile` (currently 3.15); CI reads it from there, so the two never drift.
- **Node.js**: 22.22.2+ or 24.15+ (the `engines` field of `crm/` and `landing/`, required by Vite 8 and jsdom 31). The Docker build stage and CI use the version in the Dockerfiles (currently Node 26 LTS).
- **Package Manager**: `npm` (version 9 or higher)
- **PostgreSQL**: Version 14 or higher running locally or accessible via network

---

## Installation & Local Setup

### 1. Clone the Repository
```bash
git clone <repository-url>
cd resume_analyzer
```

### 2. Configure the Backend
```bash
cd backend

# Create and activate a Python virtual environment
python3 -m venv env
source env/bin/activate

# Install dependencies (hashed lock: exact versions, verified downloads)
pip install --require-hashes --no-deps -r requirements.txt -r requirements-dev.txt

# Create environment configuration
cp .env.example .env
# Open .env and adjust DATABASE_URL, SECRET_KEY, and optional credentials
```

**Python dependencies.** `requirements.in` (runtime) and `requirements-dev.in`
(tests and development tools: pytest, ruff, mypy, flower...) list the direct
dependencies; `requirements.txt` and
`requirements-dev.txt` are locks compiled from them with every package,
transitive ones included, pinned with its sha256 hashes. The Dockerfile and CI
install them with `--require-hashes`, so a build never resolves anything new
and a swapped download fails. Dependabot keeps the locks current; to add or
change a dependency, edit the `.in` file and re-lock on the image's Python:
```bash
docker run --rm -v "$PWD:/w" -w /w python:3.15-slim sh -c "pip install -q pip-tools && \
  pip-compile -q --generate-hashes --allow-unsafe --strip-extras --no-emit-index-url requirements.in && \
  pip-compile -q --generate-hashes --allow-unsafe --strip-extras --no-emit-index-url requirements-dev.in"
```
The production image ships only `requirements.txt`. For tests in Docker,
build the development variant and mount the code (the image has no `tests/`):
```bash
docker build --build-arg PYTHON_DEPS=dev-deps -t yollab-backend:dev backend
docker run --rm --network hr-resume-analyzer_default -v "$PWD/backend:/app" -w /app \
  -e TEST_DATABASE_URL=postgresql://postgres:postgres@postgres:5432/resume_analyzer_test \
  yollab-backend:dev python -m pytest tests -m "not integration" -q
```

**Python version.** The image runs Python 3.15 (released October 2026), and CI
tests exactly that version (`.github/scripts/runtime-versions.sh` reads it from
the Dockerfile). Reviewed on 2026-12-12 (audit P2-13): every locked package
ships a wheel for 3.15, the full suite passes on it, and both the image and CI
install wheels only (`--only-binary=:all:`). A release without a 3.15 wheel
(as lxml 6.2.1 was) therefore fails the build by name, never a deploy. We stay
on 3.15; go back to 3.14 (supported until 2030) only if a package we need
stops publishing 3.15 wheels.

Generate a secure encryption key for `AI_CREDENTIAL_ENCRYPTION_KEY`:
```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

### 3. Configure the CRM Frontend
```bash
cd ../crm

# Install dependencies
npm install

# Create environment configuration
cp .env.example .env.local
```

### 4. Configure the Landing Website
```bash
cd ../landing

# Install dependencies
npm install

# Create environment configuration
cp .env.example .env.local
```

---

## Running the Applications

### 1. Start the Backend API
```bash
cd backend
source env/bin/activate
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```
- API Base URL: `http://localhost:8000/api`
- Interactive Swagger Documentation: `http://localhost:8000/docs`
- ReDoc Documentation: `http://localhost:8000/redoc`
- Health Check: `http://localhost:8000/health`

### 2. Start the HR CRM Frontend
In a separate terminal:
```bash
cd crm
npm run dev
```
- CRM Application URL: `http://localhost:5173`

### 3. Start the Landing Website
In a separate terminal:
```bash
cd landing
npm run dev
```
- Landing Page URL: `http://localhost:5174`

### 4. Public Test Access (ngrok)
To let testers use the CRM and the Telegram bot from anywhere while the Docker
stack runs on your machine, set `NGROK_AUTHTOKEN` and `NGROK_DOMAIN` in the root
`.env` (see `.env.example`) and run:

```powershell
.\scripts\public.ps1 up     # https://<NGROK_DOMAIN> is live
.\scripts\public.ps1 down   # back to local-only
```

Details, Google sign-in setup and limits: [docs/operations/PUBLIC_TEST_ACCESS.md](operations/PUBLIC_TEST_ACCESS.md).

---

## Testing & Quality Assurance

### Backend Test Suite (Pytest)
The backend features 1,650+ test functions (more cases once parametrized) covering authentication, security, AI rate limiting, application forms, candidate portal flows, role authorization, and data exports.

The test suite runs against a dedicated test database (`resume_analyzer_test`) configured in `backend/tests/conftest.py`, ensuring real development data is never altered:

```bash
cd backend
source env/bin/activate

# Run the complete test suite
pytest

# Run tests with short traceback
pytest -q

# Run specific domain test suites
pytest tests/test_security.py
pytest tests/test_services.py
pytest tests/test_auth.py
pytest tests/test_candidate_portal.py
pytest tests/test_ai_provider.py
```

### Static Type Check (mypy)
CI runs `mypy` over `backend/app` (settings in `backend/pyproject.toml`
`[tool.mypy]`): every function body is checked, stale `# type: ignore`
comments fail the run, and libraries without type information are listed by
name. The first run found sentry-sdk 3 rejecting an option, which had kept
Sentry switched off. No module is excluded (the Telegram bot included: its
commands live in `app/bot/actions/`, one module per area). In Docker:

```bash
docker run --rm -v "$PWD/backend:/app:ro" -w /app yollab-backend:dev python -m mypy --cache-dir=/tmp/mypy
```

### CRM Frontend Test Suite (Vitest)
The CRM includes 87 tests across 14 test suites covering role selection, URL filter state synchronizers, authentication guards, user dialogs, and candidate portal views:

```bash
cd crm

# Run all frontend tests once
npm run test

# Run tests in watch mode
npm run test:watch

# With coverage (what CI runs; floors in vite.config.ts)
npm run test:coverage
```

### Coverage
CI measures coverage on every pull request and fails when it drops under a
floor set a little below the measured total: `--cov-fail-under` in
`.github/workflows/ci.yml` for the backend (`pytest --cov`, settings in
`backend/pyproject.toml`), `test.coverage.thresholds` in `crm/vite.config.ts`
for the CRM. Raise the floors as coverage grows; never lower them to merge.

### End-to-End Tests (Playwright)
`e2e/` drives the core hiring flow through the real CRM, API, Celery worker,
database and file storage: HR signs up and confirms the email, creates a
vacancy and its public form, a candidate applies with a CV, HR runs the AI
analysis and sees the result, and an HR-uploaded CV emails the candidate.

The stack (`e2e/docker-compose.yml`) is its own compose project on port 8095.
The AI provider and Resend are replaced by `e2e/mock-services` (a fixed
analysis, and a mail catcher the tests read), and the backend has no outside
DNS, so a run never reaches a real provider or mailbox.

```bash
docker compose -f e2e/docker-compose.yml up -d --build --wait
cd e2e && npm ci && npx playwright install --with-deps chromium
npx playwright test            # E2E_BASE_URL overrides http://localhost:8095
cd .. && docker compose -f e2e/docker-compose.yml down -v
```

The `End-to-end tests` workflow runs the same on every pull request and keeps
the Playwright report, traces and stack logs of a failed run as an artifact.

### Load Test (k6)
`loadtest/` puts the E2E stack under load: many candidates apply at once, HR
uploads a batch of CVs, and the AI works through a large Auto Analyze batch,
all at the same time (production-split Celery workers, a mock AI with a 1.5 s
delay). It also checks that abuse (one address flooding the apply form,
password guessing) is refused with `429` and never becomes a `5xx`.

```bash
docker compose -f e2e/docker-compose.yml -f loadtest/docker-compose.yml up -d --build --wait
docker compose -f e2e/docker-compose.yml -f loadtest/docker-compose.yml --profile load run --rm k6
docker compose -f e2e/docker-compose.yml -f loadtest/docker-compose.yml --profile load down -v
```

k6 exits non-zero when a threshold fails. Knobs, thresholds and the recorded
baseline are in [`loadtest/README.md`](../loadtest/README.md); the `Load test`
workflow runs it weekly, by hand, and on pull requests that change the load
test (not a required check: shared runners are noisy).

### Security Scans in CI
Every pull request and `main` commit runs, besides the test jobs:
- **Gitleaks** secret scanning (pinned, checksum-verified binary).
- **Dependency audit** (blocking): `pip-audit --require-hashes` on the hashed
  Python locks and `npm audit` for the CRM and landing. A finding fails the
  build unless it has a reviewed, dated entry in `.github/audit-exceptions.txt`
  (policy in `.github/scripts/audit-gate.py`).
- **Trivy** image scanning.

The `main` branch requires all of these checks to pass on an up-to-date branch.

---

## Production Build Instructions

### Building the CRM Frontend
```bash
cd crm
npm run build
```
Produces an optimized static bundle in `crm/dist/` ready to be served by Nginx, Caddy, or Cloudflare Pages.

### Building the Landing Website
```bash
cd landing
npm run build
```
Produces an optimized static bundle in `landing/dist/`.

### Production Backend Execution
Production runs the API image (`backend/Dockerfile`) behind the Nginx edge in `docker-compose.prod.yml`. The image starts Uvicorn, which reads `WEB_CONCURRENCY` for its number of worker processes (`2` in the production compose file):
```bash
cd backend
WEB_CONCURRENCY=2 uvicorn app.main:app --host 0.0.0.0 --port 8000
```
