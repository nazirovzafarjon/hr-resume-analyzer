# Production Deployment Guide

## 1. Overview & Architecture

YolLab is designed for deployment on modern Linux servers (Ubuntu 22.04/24.04 LTS or Debian 12) using Docker and Docker Compose with an edge Nginx reverse proxy.

```
Internet (HTTPS 443 / HTTP 80)
            |
            v
   [ Nginx Reverse Proxy ]
     (Edge SSL Termination & Static Assets)
     |               |               |
     v               v               v
  [ API ]         [ CRM ]        [ Landing ]
 (FastAPI)     (React SPA)     (React Static)
     |
     +------------+------------+
     |                         |
     v                         v
[ PostgreSQL 16 ]        [ Redis 7 (AOF) ]
     ^                         |
     |                         v
     +----------------- [ Celery Workers ]
                          - worker-ai (2 concurrency)
                          - worker-batch (4 concurrency)
                          - worker-notifications (2 concurrency)
                          - worker-exports (2 concurrency)
                          - worker-default (1 concurrency)
                          - celery-beat (outbox recovery scanner)
```

---

## 2. Infrastructure Prerequisites

### Minimum Production Host Requirements
- **CPU:** 4 vCPUs (recommended: 8 vCPUs for heavy concurrent AI resume batching)
- **RAM:** 8 GB RAM (recommended: 16 GB RAM)
- **Storage:** 80 GB SSD/NVMe (PostgreSQL data, Docker images, and resume uploads)
- **Operating System:** Ubuntu 22.04 LTS / 24.04 LTS x86_64
- **Network Ports:**
  - `80/tcp` (HTTP -> Redirected to HTTPS, ACME challenge)
  - `443/tcp` (HTTPS - Public Web Traffic)
  - `22/tcp` (SSH - Restricted to admin IPs / VPN)
  - All internal ports (`5432`, `6379`, `8000`, `5555`) must remain closed to the public internet!

### Installed Host Software
```bash
# Docker Engine and Compose Plugin
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER

# Verify
docker --version
docker compose version
```

---

## 3. Environment & Secrets Provisioning

Everything is configured from **one `.env`** next to `docker-compose.prod.yml`
(`/opt/resume-analyzer/.env`). Start from the template:

```bash
cp .env.production.example .env
chmod 600 .env
```

> [!CAUTION]
> Never commit `.env` or production credentials into source control.

Fill in at least the values marked **REQUIRED** in the template; `docker compose`
refuses to start with a clear message when one is missing:

| Variable | What it is |
|---|---|
| `APP_DOMAIN` | Host of the CRM and the API, e.g. `app.example.com` |
| `SITE_DOMAIN` | Host of the landing page, e.g. `example.com` |
| `SECRET_KEY` | Signs every session token. The API **will not start** with an empty, default or short key while `DEBUG` is off. |
| `AI_CREDENTIAL_ENCRYPTION_KEY` | Encrypts HR users' own AI keys (Fernet) |
| `FILE_ENCRYPTION_KEY` | Seals every stored file (CVs, avatars, exports) with AES-256-GCM. The API **will not start** without it while `DEBUG` is off. |
| `POSTGRES_USER`, `POSTGRES_PASSWORD` | Database credentials |
| `GRAFANA_ADMIN_PASSWORD` | Grafana admin (no default) |

```bash
# SECRET_KEY
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
# AI_CREDENTIAL_ENCRYPTION_KEY
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
# FILE_ENCRYPTION_KEY
python3 -c "import base64,secrets;print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
```

> [!IMPORTANT]
> Store `FILE_ENCRYPTION_KEY` in a password manager, **apart from the backups**.
> A backup of the uploads holds only ciphertext: without the key it cannot be
> read, by an attacker or by you.

### File storage

CVs are personal data, so every stored file is sealed by the app before it is
written (AES-256-GCM, a fresh nonce per file, the file name bound in so one
file cannot be swapped for another). Where the files live is a setting:

- `STORAGE_BACKEND=local` (default): the `uploads-data` volume on this server,
  backed up nightly. Right for one server.
- `STORAGE_BACKEND=s3`: an S3-compatible bucket (`S3_BUCKET`, `S3_ENDPOINT_URL`,
  `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, optional `S3_PREFIX`,
  `S3_SERVER_SIDE_ENCRYPTION`). Needed once more than one server runs the
  app. Uzbekistan's personal-data law requires citizens' data to be stored on
  servers in the country: use a provider or a self-hosted store (SeaweedFS,
  MinIO) there. A self-hosted store must not be reachable from the internet;
  give the app its own access key with rights to that one bucket only. The
  nightly volume backup does not cover a bucket: use the provider's
  versioning or replication.

Commands (run in the `api` container, e.g.
`docker compose -f docker-compose.prod.yml run --rm api python -m app.core.storage_cli ...`):

| Task | Command |
|---|---|
| Seal files written before encryption was on | `encrypt` (`--dry-run` first; safe to re-run) |
| Rotate the key | move the old key to `FILE_ENCRYPTION_PREVIOUS_KEYS`, set a new `FILE_ENCRYPTION_KEY`, restart, run `encrypt`, then remove the old key |
| Move files to a bucket | set the `S3_*` values, run `copy --to s3`, then set `STORAGE_BACKEND=s3` and restart |
| Move back to the volume | `copy --to local`, then `STORAGE_BACKEND=local` |

`copy` moves the sealed bytes as they are and skips files already there.

**Retention.** Personal data is not kept longer than needed: a daily task
(`app.tasks.retention`, Celery beat) deletes applications with no activity
(no status change, no interview) for `CANDIDATE_DATA_RETENTION_DAYS` (default
183, about 6 months) whose candidate was not hired, with their answers,
interviews and files; candidate accounts with no application left that have
not signed in for as long; export files after a day; and CV files that no
application references any more (after a deleted job or HR account). The
audit log records only the counts (`RETENTION_PURGE`). Backups keep deleted
data until they rotate out.
People can also delete their own account in the settings
(`app.services.account_deletion`): an HR user's vacancies and applications go
with it, while the applications a candidate has sent stay with the companies.
Administrators get an email when the contact form has a new message (at most 20
a day); the message itself is in the admin panel.

`/health/readiness` checks the volume is writable or the bucket reachable;
the admin panel's health page shows which backend is in use and whether
encryption is on.

How the values reach the services:

- **Every backend process** (API, all workers, beat, bot) reads the whole `.env`,
  so a setting added to the app reaches all of them without editing the compose
  file. Only container-internal addresses (`DATABASE_URL`, `REDIS_URL`, Celery)
  and `DEBUG=false` are set by the compose file.
- Derived from the domains unless set in `.env`: `FRONTEND_BASE_URL`
  (`https://APP_DOMAIN`, used in email links), `GOOGLE_REDIRECT_URI`
  and `BACKEND_CORS_ORIGINS` (both domains).
- The **CRM** is built to call its API on the same origin (`/api`), the
  **landing page** for `https://SITE_DOMAIN` with its API at
  `https://APP_DOMAIN/api`.
- `EMAIL_FROM` must be on a domain verified in Resend; the sandbox sender
  (`@resend.dev`) only delivers to the Resend account owner.

---

## 4. TLS & HTTPS (automatic)

The `certbot` service manages one certificate for `APP_DOMAIN` and
`SITE_DOMAIN`; nothing is copied by hand.

1. Point both domains' DNS (A/AAAA) at the server and open ports 80 and 443.
2. Set `LETSENCRYPT_EMAIL` in `.env`. For the very first run, also set
   `LETSENCRYPT_STAGING=1`: the staging CA has no rate limits, so DNS or
   firewall mistakes cost nothing. Once its (untrusted) certificate appears,
   empty `LETSENCRYPT_STAGING`, run
   `docker compose -f docker-compose.prod.yml exec certbot sh -c 'rm -rf /etc/letsencrypt/live/app /etc/letsencrypt/archive/app /etc/letsencrypt/renewal/app.conf'`
   and `docker compose -f docker-compose.prod.yml restart certbot` to get the real one.
3. On start the service writes a short-lived self-signed placeholder so nginx
   can start and answer the ACME challenge on port 80, then replaces it with
   the Let's Encrypt certificate. A failed attempt restores the placeholder and
   retries hourly (`docker compose -f docker-compose.prod.yml logs certbot`).
4. It renews twice a day (certbot only renews within 30 days of expiry), and
   nginx reloads itself within a minute of any certificate change.

> [!WARNING]
> nginx is the edge: it sends the API the visitor's address in
> `X-Forwarded-For`, which the API trusts for rate limits and audit logs. If
> you put a CDN or another proxy in front (Cloudflare, a load balancer),
> configure nginx's `realip` module with that provider's address ranges first;
> otherwise every visitor appears as the CDN.

---

## 5. Deployment & Database Initialization

> [!TIP]
> Sections 5.2 to 5.5 are what `sh scripts/deploy.sh` does in one command
> (section 6), for the first deploy as for every later one. They are spelled
> out here to explain each step and to help when one fails.

### 5.1 Clone Repository
```bash
sudo git clone https://github.com/your-org/hr-resume-analyzer.git /opt/resume-analyzer
cd /opt/resume-analyzer
```

### 5.2 Build Images
```bash
docker compose -f docker-compose.prod.yml build
```

### 5.3 Database Migration Procedure

> [!IMPORTANT]
> In production, `DB_AUTO_MIGRATE=false` is enforced. Migrations must be run explicitly as a pre-deployment step so failures abort the release before any user-facing containers are updated.

```bash
# 1-2. Start database and cache, and wait until both are healthy (on the
#      first deploy Postgres initialises its volume before it accepts connections)
docker compose -f docker-compose.prod.yml up -d --wait postgres redis

# 3. Bring the schema to the current revision
docker compose -f docker-compose.prod.yml run --rm api python -m app.core.migrations
```

`python -m app.core.migrations` is the same procedure the API runs at startup
with `DB_AUTO_MIGRATE=true`, under the same advisory lock:

- **empty database** (first deploy): creates the schema from the models and
  stamps it at the Alembic head. A bare `alembic upgrade head` cannot do this,
  because the migration chain starts from a schema older than Alembic;
- **behind**: runs `alembic upgrade head`;
- **at head**: does nothing, so it is safe to run on every release;
- **tables but no Alembic version**: refuses with exit code 1 instead of
  guessing; inspect the database before stamping it by hand.

A non-zero exit code aborts the release before any container is replaced.

### 5.4 Launch Services
```bash
docker compose -f docker-compose.prod.yml up -d
```

The `backup` service takes the first backup right away and then one every day
at `BACKUP_TIME`, each followed by a restore drill; see
[DATABASE_BACKUP_AND_RECOVERY.md](DATABASE_BACKUP_AND_RECOVERY.md). They
live on the same server, so also turn on the encrypted off-site copy (section
3.4 there) before real users arrive.

### 5.5 Verify Service Health
```bash
# Container states (every service "healthy" or "running")
docker compose -f docker-compose.prod.yml ps

# API probes, from inside the network (port 8000 is not published)
docker compose -f docker-compose.prod.yml exec api curl -fs http://localhost:8000/health/readiness

# Through nginx and TLS: the CRM, an API route (401 without a session) and the landing page
curl -fsI https://app.example.com/
curl -s -o /dev/null -w '%{http_code}\n' https://app.example.com/api/jobs   # 401
curl -fsI https://example.com/
```

### 5.6 Rehearse a release locally first

`scripts/staging-rehearsal.sh up` runs this whole procedure (build, migrate,
start) with `docker-compose.prod.yml` on a developer machine, using
`app.localhost`/`localhost` on ports 8480/8443 and a self-signed certificate,
next to the development stack. It then checks HTTPS for both domains, the HTTP
redirect, the security headers (including on avatars), that the CRM bundle
calls a same-origin API, the certificate names, API readiness, the five
Celery workers, beat, the first backup and its restore drill, that rate limits apply per visitor (and a forged
`X-Forwarded-For` does not bypass them), that nginx follows a recreated
container, Prometheus targets and alert rules, the Grafana dashboards and data
source, container health and the logs.
`scripts/staging-rehearsal.sh down` removes it again.

---

## 6. Releasing a New Version

### 6.1 `scripts/deploy.sh`
Every release, the first one included, is one command on the server:

```bash
cd /opt/resume-analyzer
sh scripts/deploy.sh --ref main            # or a tag / commit
sh scripts/deploy.sh --ref main --check    # preflight only, changes nothing
```

It runs the steps of section 5 and stops at the first failure:

1. **Preflight:** docker compose v2 present, the compose file resolves with
   `.env`, no local changes in the checkout, the ref exists, at least 3 GB free.
2. **Checkout** the commit (detached).
3. **Build** the images (`--pull` for current base images). A failed build
   leaves the running release untouched.
4. **Data stores** healthy (`up -d --wait postgres redis`).
5. **Backup** the database (when the backup service runs), so the state
   before the migration can always be restored.
6. **Migrate** with `python -m app.core.migrations`. A failure stops here,
   with the previous release still serving.
7. **Start** the release: `up -d --wait` recreates the changed services and
   waits for every health check (API, workers, beat, backup, certificate).
   nginx re-resolves the recreated containers by itself.
8. **Reload monitoring:** Prometheus and Alertmanager restart, so they read the
   new config and alert rules.
9. **Smoke test:** API readiness and `nginx -t`.

Each release is appended to `.deploy-history`. The script prints the command
to return to the previous code.

`scripts/staging-rehearsal.sh up` deploys through this same script, so every
local rehearsal also tests it (section 5.6).

### 6.2 From GitHub (Deploy workflow)
`.github/workflows/deploy.yml` runs `scripts/deploy.sh` on the server over
SSH. It is started by hand (Actions -> Deploy -> Run workflow) with the
environment, the ref and optionally "preflight only". Production only accepts
commits that are on `main`, which merge only with green CI. One deploy per
environment runs at a time and is never cancelled midway.

Set up once per GitHub environment (`staging`, `production`):

| Kind | Name | Value |
| :--- | :--- | :--- |
| Secret | `DEPLOY_HOST` | Server name or address |
| Secret | `DEPLOY_USER` | SSH user in the `docker` group, owner of the checkout |
| Secret | `DEPLOY_SSH_KEY` | Private key of a key pair used for nothing else |
| Secret | `DEPLOY_KNOWN_HOSTS` | `ssh-keyscan -t ed25519 <host>`, so the host key is checked |
| Variable | `DEPLOY_PATH` | Checkout on the server (default `/opt/resume-analyzer`) |

For `production`, add **required reviewers** in the environment's protection
rules, so a release needs a second person's approval.

---

## 7. Migration Safety & Rollback Considerations

### Why Database Migrations Cannot Always Be Rolled Back
- Destructive column removals or column renames destroy data that cannot be recovered by running `alembic downgrade`.
- When an updated schema has already recorded new rows from production traffic, running a downgrade can corrupt or reject active records.

### The Expand/Contract Pattern (Mandatory for Production)
1. **Expand (Phase 1):** Add new columns as nullable or with defaults. Code writes to both old and new columns, but reads from old.
2. **Backfill:** Populate new columns in background batches.
3. **Switch:** Code starts reading from new columns.
4. **Contract (Phase 2):** Drop old columns in a subsequent release only after verifying zero remaining dependencies.
