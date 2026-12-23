#!/bin/sh
# Release the production stack: the procedure of
# docs/operations/PRODUCTION_DEPLOYMENT.md as one command, run on the server
# in the checkout next to `.env` (or by the Deploy workflow over SSH).
#
#   sh scripts/deploy.sh                  deploy the current checkout
#   sh scripts/deploy.sh --ref <git-ref>  fetch, then deploy that commit
#   sh scripts/deploy.sh --check [--ref]  preflight only, change nothing
#
# Steps: preflight -> checkout -> build -> data stores healthy -> backup ->
# migrate -> start, waiting for health checks -> smoke test. It stops at the
# first failure. A failure before "start" leaves the running release
# untouched; the migrate step only ever moves the schema forward.
#
# COMPOSE overrides the compose command (the local rehearsal runs it with its
# own project, overlay and env file).
set -eu
cd "$(dirname "$0")/.." || exit 1

COMPOSE=${COMPOSE:-"docker compose -f docker-compose.prod.yml"}
REF=""
CHECK_ONLY=no
while [ $# -gt 0 ]; do
    case "$1" in
        --ref) REF=${2:?--ref needs a git ref}; shift 2 ;;
        --check) CHECK_ONLY=yes; shift ;;
        *) echo "usage: $0 [--ref <git-ref>] [--check]" >&2; exit 2 ;;
    esac
done

step() { printf '\n==> %s  %s\n' "$(date -u +%H:%M:%S)" "$*"; }
fail() { printf '\n[DEPLOY FAILED] %s\n' "$*" >&2; exit 1; }
# shellcheck disable=SC2086  # COMPOSE is a command with arguments
compose() { $COMPOSE "$@"; }

# --- preflight ------------------------------------------------------------------
step "Preflight"
command -v docker >/dev/null || fail "docker is not installed"
compose version >/dev/null 2>&1 || fail "docker compose v2 is not available"
compose config --quiet || fail "the compose configuration does not resolve (missing .env values?)"
if [ -n "$REF" ]; then
    git diff --quiet && git diff --cached --quiet \
        || fail "the checkout has local changes; deploy only committed code"
    git fetch --quiet --prune origin || fail "git fetch failed"
    # origin first: the server's own `main` is never updated and would deploy an old release.
    TARGET=$(git rev-parse --verify --quiet "origin/$REF^{commit}" || git rev-parse --verify --quiet "$REF^{commit}") \
        || fail "unknown git ref: $REF"
else
    TARGET=$(git rev-parse HEAD 2>/dev/null || echo unknown)
fi
PREVIOUS=$(git rev-parse HEAD 2>/dev/null || echo unknown)
free_kb=$(df -Pk . | awk 'NR == 2 {print $4}')
[ "${free_kb:-0}" -ge 3145728 ] || fail "less than 3 GB free on the disk ($((free_kb / 1024)) MB)"
echo "  deploying $(echo "$TARGET" | cut -c1-12) (running: $(echo "$PREVIOUS" | cut -c1-12)), $((free_kb / 1024 / 1024)) GB free"
[ "$CHECK_ONLY" = yes ] && { echo "  preflight passed (--check: nothing changed)"; exit 0; }

# --- release --------------------------------------------------------------------
if [ -n "$REF" ] && [ "$TARGET" != "$PREVIOUS" ]; then
    step "Checkout $TARGET"
    git checkout --quiet --detach "$TARGET"
fi

step "Build images"
compose build --pull || fail "build failed; the running release is untouched"

step "Data stores"
compose up -d --wait postgres redis || fail "postgres/redis did not become healthy"

if compose config --services | grep -qx backup \
   && [ -n "$(compose ps --status running -q backup 2>/dev/null)" ]; then
    step "Backup before migrating"
    compose exec -T backup bash /opt/backup/backup_postgres.sh \
        || fail "pre-migration backup failed; nothing was changed"
fi

step "Migrate the database"
compose run --rm --no-deps api python -m app.core.migrations \
    || fail "migration failed; the running containers still run the previous release"

step "Start the release (waits for health checks)"
compose up -d --wait --wait-timeout 600 --remove-orphans \
    || fail "services did not become healthy: docker compose ps; docker compose logs <service>"

# Their mounted config files are replaced by the checkout, which a running
# container does not see: without this, new alert rules stay switched off.
step "Reload monitoring"
compose restart prometheus alertmanager || fail "monitoring did not restart"

step "Smoke test"
compose exec -T api curl -fsS http://localhost:8000/health/readiness >/dev/null \
    || fail "API readiness check failed"
compose exec -T nginx nginx -t -q || fail "nginx configuration test failed"

echo "$(date -u +%FT%TZ) $TARGET" >> .deploy-history
step "Deployed $(echo "$TARGET" | cut -c1-12)"
if [ "$PREVIOUS" != "$TARGET" ] && [ "$PREVIOUS" != unknown ]; then
    echo "  to go back to the previous code: sh scripts/deploy.sh --ref $PREVIOUS"
    echo "  (the schema stays migrated; migrations are additive, see section 7 of the docs)"
fi
