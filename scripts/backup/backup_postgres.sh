#!/usr/bin/env bash
# ==============================================================================
# Resume Analyzer - PostgreSQL backup
# ==============================================================================
# pg_dump in custom format (-Fc), verified with pg_restore --list, SHA256
# checksum, then grandfather-father-son retention (retention.sh).
#
# Runs daily in the `backup` service of docker-compose.prod.yml, or by hand:
#   docker compose -f docker-compose.prod.yml exec backup bash /opt/backup/backup_postgres.sh
#
# Connection: the standard libpq variables (PGHOST, PGPORT, PGUSER,
# PGPASSWORD, PGDATABASE), or DATABASE_URL when set.
# ==============================================================================

set -euo pipefail
# shellcheck source=retention.sh
. "$(dirname "$0")/retention.sh"

BACKUP_DIR="${BACKUP_DIR:-/backups/postgres}"

if [[ -n "${DATABASE_URL:-}" ]]; then
    # libpq takes the URL itself; only SQLAlchemy's "+driver" part must go.
    CONNECTION="$(echo "$DATABASE_URL" | sed -E 's|^postgresql\+[a-z0-9]+://|postgresql://|')"
    PGDATABASE="$(echo "$CONNECTION" | sed -E 's|^[^/]*//[^/]*/([^?]*).*$|\1|')"
else
    PGDATABASE="${PGDATABASE:-resume_analyzer}"
    CONNECTION="$PGDATABASE"
fi

TIMESTAMP="$(date -u +"%Y%m%d_%H%M%S")"
BACKUP_FILENAME="${PGDATABASE}_backup_${TIMESTAMP}.dump"
BACKUP_FILEPATH="${BACKUP_DIR}/${BACKUP_FILENAME}"
# Written under a hidden name and renamed once verified, so an interrupted
# dump is never mistaken for a backup (or kept by retention as the newest).
PARTIAL_FILEPATH="${BACKUP_DIR}/.${BACKUP_FILENAME}.partial"

if [[ -n "${BACKUP_ENCRYPTION_PASSPHRASE:-}" ]] && ! command -v openssl >/dev/null; then
    echo "[ERROR] BACKUP_ENCRYPTION_PASSPHRASE is set but openssl is not installed here."
    exit 1
fi

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
rm -f "$BACKUP_DIR"/.*.partial
trap 'rm -f "$PARTIAL_FILEPATH"' EXIT

echo "PostgreSQL backup of ${PGDATABASE} started $(date -u +%FT%TZ)"

pg_dump \
    --dbname="$CONNECTION" \
    --format=custom \
    --compress=6 \
    --large-objects \
    --no-owner \
    --no-privileges \
    --file="$PARTIAL_FILEPATH"

if ! pg_restore --list "$PARTIAL_FILEPATH" > /dev/null; then
    echo "[ERROR] The dump is not a readable archive (pg_restore --list failed); not kept."
    exit 1
fi

chmod 600 "$PARTIAL_FILEPATH"
mv "$PARTIAL_FILEPATH" "$BACKUP_FILEPATH"
sha256sum "$BACKUP_FILEPATH" | awk '{print $1}' > "${BACKUP_FILEPATH}.sha256"
chmod 600 "${BACKUP_FILEPATH}.sha256"
echo "  ${BACKUP_FILEPATH} ($(du -h "$BACKUP_FILEPATH" | cut -f1)), archive verified, sha256 $(cut -c1-16 "${BACKUP_FILEPATH}.sha256")..."

# Optional encrypted copy, meant for off-site storage (the plain dump stays
# for the local restore drill).
if [[ -n "${BACKUP_ENCRYPTION_PASSPHRASE:-}" ]]; then
    openssl enc -aes-256-cbc -salt -pbkdf2 -iter 100000 \
        -in "$BACKUP_FILEPATH" \
        -out "${BACKUP_FILEPATH}.enc" \
        -pass env:BACKUP_ENCRYPTION_PASSPHRASE
    chmod 600 "${BACKUP_FILEPATH}.enc"
    sha256sum "${BACKUP_FILEPATH}.enc" | awk '{print $1}' > "${BACKUP_FILEPATH}.enc.sha256"
    echo "  encrypted copy: ${BACKUP_FILEPATH}.enc"
fi

prune_backups "$BACKUP_DIR" "${PGDATABASE}_backup"
echo "PostgreSQL backup finished $(date -u +%FT%TZ)"
