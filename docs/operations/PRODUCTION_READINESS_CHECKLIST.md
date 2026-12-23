# Production Readiness Checklist

The state of every production control, and how it is verified. "Verified"
means checked by CI or by the production rehearsal
(`scripts/staging-rehearsal.sh up`, which deploys `docker-compose.prod.yml`
with `scripts/deploy.sh` on a developer machine and runs its smoke checks),
not only written down.

## 1. Status Legend

- ✅ **Verified:** implemented, and checked by CI or the rehearsal.
- 🟡 **Needs an external decision or account:** ready in code; waits for a
  server, a domain, a paid service or a credential.
- ℹ️ **Known limitation:** a documented trade-off.
- ❌ **Not implemented yet.**

---

## 2. CI/CD

| Check | Status | Evidence |
| :--- | :---: | :--- |
| Backend tests and lint | ✅ | `ci.yml`: ruff, ~1,300 pytest tests on Postgres 16 and Redis 7, Python version read from `backend/Dockerfile` |
| CRM and landing | ✅ | `ci.yml`: lint, typecheck, vitest, build; landing prerender output and nginx routing checked |
| Production configuration | ✅ | `ci.yml` (`deploy-config`): compose resolves from the `.env` template, `promtool check config`, `nginx -t` on the rendered template, shellcheck, backup retention test |
| Security scanning | ✅ | `security.yml`: pip-audit, npm audit, Gitleaks, Trivy (fails on fixable CRITICAL) |
| Dependency updates | ✅ | Dependabot: Actions, pip, npm, Dockerfiles, compose images; data-store and monitoring majors are held for manual upgrades |
| Protected main | ✅ | Ruleset: required checks, branch up to date before merge |
| PRs kept up to date | 🟡 | `auto-update-prs.yml` merges main into auto-merge PRs that fall behind (Dependabot PRs get `@dependabot rebase`); needs the `PR_UPDATER_TOKEN` secret in the `pr-updater` environment (main only) |
| Deployment | 🟡 | `scripts/deploy.sh` (rehearsed) and `deploy.yml` (SSH, production only from `main`, reviewers); needs a server and the `DEPLOY_*` secrets |

---

## 3. Backups & Disaster Recovery

| Check | Status | Evidence |
| :--- | :---: | :--- |
| Scheduled database and uploads backups | ✅ | `backup` service, daily at `BACKUP_TIME`; first run on start (rehearsal) |
| Grandfather-father-son retention | ✅ | `scripts/backup/retention.sh`, `test_retention.sh` in CI; the newest backup is never deleted |
| Archive verification and checksums | ✅ | `pg_restore --list` before a dump is kept, SHA256 per file, `.partial` until verified |
| Nightly restore drill | ✅ | `verify_restore.sh` restores into a scratch database and compares the schema revision (rehearsal) |
| All-or-nothing restore | ✅ | `restore_postgres.sh`: one transaction, `--exit-on-error`; refuses the live database without `--force-production-overwrite` |
| Backup before each migration | ✅ | `scripts/deploy.sh` |
| Missed or failed backups visible | ✅ | `backup` container unhealthy after 26 h without a good run |
| Off-site copies | 🟡 | `backup-offsite` service: encrypted with restic, read back after each run, restore tested in CI (`test_offsite.sh`). Needs a bucket at another provider and `COMPOSE_PROFILES=offsite` |
| Database and uploads at the same instant | ℹ️ | Dumped one after the other; see the backup guide, section 7.2 |

---

## 4. Monitoring & Observability

| Check | Status | Evidence |
| :--- | :---: | :--- |
| Metrics: API | ✅ | HTTP and DB pool metrics, scraped by Prometheus (rehearsal) |
| Metrics: workers | ✅ | Task, AI provider, resume and batch metrics from the 5 workers (multiprocess mode, rehearsal) |
| Dashboards | ✅ | 4 Grafana dashboards provisioned with a fixed data source uid (rehearsal) |
| Alert rules | ✅ | 11 rules (API, workers, bot and node-exporter down, 5xx, latency, DB pool, task failures, AI errors, old backup, low disk), `promtool` in CI |
| Alert delivery | ✅ / 🟡 | Alertmanager → Telegram: a stopped API reaches Alertmanager as `APIInstanceDown` (rehearsal); messages need `ALERT_TELEGRAM_CHAT_ID` and the bot token |
| Error tracking (Sentry) | 🟡 | Integrated with PII scrubbing; needs a Sentry project DSN |
| Health checks | ✅ | Every long-running service has one that tests the service itself (rehearsal: no container unhealthy) |
| Structured logs | ✅ | JSON logs with request ids; tokens and passwords masked (tests) |

---

## 5. Infrastructure & Security

| Check | Status | Evidence |
| :--- | :---: | :--- |
| Required configuration enforced | ✅ | `docker compose` refuses missing secrets and domains; the API refuses a weak `SECRET_KEY` |
| TLS | ✅ / 🟡 | Automatic Let's Encrypt with renewal and nginx reload; rehearsed with the placeholder certificate, the real one needs DNS pointing at the server |
| Security headers | ✅ | Once per response, including avatars (rehearsal) |
| Real client addresses | ✅ | Rate limits per visitor; a forged `X-Forwarded-For` is ignored (rehearsal) |
| Rolling updates | ✅ | nginx follows recreated containers (rehearsal) |
| Private services | ✅ | Only nginx publishes ports; Postgres, Redis, API and metrics stay internal |
| Non-root API and workers | ✅ | `backend/Dockerfile` (`appuser`) |
| Resource limits, worker recycling, graceful stop | ✅ | `docker-compose.prod.yml` |
| Server | 🟡 | A host for the stack (see section 2 of the deployment guide) |
| Domains | 🟡 | `APP_DOMAIN` and `SITE_DOMAIN` with DNS records |
| Email domain | 🟡 | `EMAIL_FROM` on a domain verified in Resend (SPF/DKIM) |
| Telegram bot | 🟡 | `TELEGRAM_BOT_TOKEN` from BotFather, `COMPOSE_PROFILES=telegram` |
