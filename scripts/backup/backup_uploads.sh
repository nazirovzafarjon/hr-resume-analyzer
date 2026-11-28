#!/usr/bin/env bash
# ==============================================================================
# Resume Analyzer - uploaded files backup (resumes, avatars)
# ==============================================================================
# A tar.gz of UPLOAD_DIR's contents with a SHA256 checksum, then the same
# grandfather-father-son retention as the database (retention.sh). Run right
# after backup_postgres.sh so files and rows are close in time.
#
#   docker compose -f docker-compose.prod.yml exec backup bash /opt/backup/backup_uploads.sh
# ==============================================================================

set -euo pipefail
# shellcheck source=retention.sh
. "$(dirname "$0")/retention.sh"

UPLOAD_DIR="${UPLOAD_DIR:-uploads}"
BACKUP_DIR="${BACKUP_DIR_UPLOADS:-/backups/uploads}"

if [[ ! -d "$UPLOAD_DIR" ]]; then
    echo "[ERROR] Upload directory not found: $UPLOAD_DIR"
    exit 1
fi

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

TIMESTAMP="$(date -u +"%Y%m%d_%H%M%S")"
ARCHIVE_NAME="uploads_backup_${TIMESTAMP}.tar.gz"
ARCHIVE_PATH="${BACKUP_DIR}/${ARCHIVE_NAME}"
PARTIAL_PATH="${BACKUP_DIR}/.${ARCHIVE_NAME}.partial"
rm -f "$BACKUP_DIR"/.*.partial
trap 'rm -f "$PARTIAL_PATH"' EXIT

echo "Uploads backup of ${UPLOAD_DIR} started $(date -u +%FT%TZ)"
# Contents relative to UPLOAD_DIR, so a restore can target any directory.
tar -czf "$PARTIAL_PATH" -C "$UPLOAD_DIR" .
gzip -t "$PARTIAL_PATH"
chmod 600 "$PARTIAL_PATH"
mv "$PARTIAL_PATH" "$ARCHIVE_PATH"
sha256sum "$ARCHIVE_PATH" | awk '{print $1}' > "${ARCHIVE_PATH}.sha256"
chmod 600 "${ARCHIVE_PATH}.sha256"
echo "  ${ARCHIVE_PATH} ($(du -h "$ARCHIVE_PATH" | cut -f1), $(tar -tzf "$ARCHIVE_PATH" | grep -vc '/$') files)"

prune_backups "$BACKUP_DIR" uploads_backup
echo "Uploads backup finished $(date -u +%FT%TZ)"
