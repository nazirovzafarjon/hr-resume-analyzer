#!/usr/bin/env bash
# ==============================================================================
# Resume Analyzer - restore drill
# ==============================================================================
# A backup is only as good as its last successful restore. This restores the
# newest database backup into a scratch database next to the live one
# (<db>_restore_drill), checks the critical tables and that the schema
# revision matches the live database, then drops the scratch database. The
# backup service runs it after every backup; it never touches the live data.
#
#   docker compose -f docker-compose.prod.yml exec backup bash /opt/backup/verify_restore.sh
# ==============================================================================

set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-/backups/postgres}"
LIVE_DB="${PGDATABASE:-resume_analyzer}"
DRILL_DB="${LIVE_DB}_restore_drill"

latest="$(find "$BACKUP_DIR" -maxdepth 1 -type f -name "${LIVE_DB}_backup_*.dump" | sort | tail -n 1)"
if [[ -z "$latest" ]]; then
    echo "[ERROR] No backup of ${LIVE_DB} in ${BACKUP_DIR} to verify."
    exit 1
fi

drop_drill() { dropdb --if-exists --maintenance-db=postgres "$DRILL_DB"; }
drop_drill
trap drop_drill EXIT

echo "Restore drill: ${latest} -> ${DRILL_DB}"
started=$(date +%s)
bash "$(dirname "$0")/restore_postgres.sh" --backup "$latest" --target-db "$DRILL_DB" > /tmp/restore-drill.log 2>&1 || {
    cat /tmp/restore-drill.log
    echo "[ERROR] Restore drill FAILED: ${latest} does not restore."
    exit 1
}
grep -E '^(✓|\[SUCCESS\])' /tmp/restore-drill.log | sed 's/^/  /'

live_rev="$(psql -d "$LIVE_DB" -tAc 'SELECT version_num FROM alembic_version' 2>/dev/null || true)"
drill_rev="$(psql -d "$DRILL_DB" -tAc 'SELECT version_num FROM alembic_version' 2>/dev/null || true)"
if [[ -z "$drill_rev" || "$drill_rev" != "$live_rev" ]]; then
    echo "[ERROR] Restored schema revision '${drill_rev}' differs from the live '${live_rev}'."
    exit 1
fi

echo "[SUCCESS] Restore drill passed in $(( $(date +%s) - started ))s: ${latest##*/} restores to revision ${drill_rev}."
