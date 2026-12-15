#!/bin/sh
# ==============================================================================
# YolLab - one encrypted off-site backup run
# ==============================================================================
# Sends the newest verified database dump and the uploaded files to an
# S3-compatible bucket at another provider, with restic: everything is
# encrypted and authenticated here, so the provider only ever sees ciphertext,
# and unchanged files are not uploaded again.
#
# Old snapshots are removed only after the new one was read back from the
# bucket and matched. Run by offsite_scheduler.sh, or by hand:
#   docker compose -f docker-compose.prod.yml exec backup-offsite sh /opt/backup/offsite_backup.sh
# ==============================================================================
set -eu
# shellcheck source=offsite_common.sh
. "$(dirname "$0")/offsite_common.sh"
offsite_check_settings
mkdir -p "${TMPDIR:-/tmp}"

dump=$(find /backups/postgres -maxdepth 1 -type f -name "${PGDATABASE:-resume_analyzer}_backup_*.dump" | sort | tail -n 1)
[ -n "$dump" ] || { echo "[ERROR] no database dump in /backups/postgres yet" >&2; exit 1; }
want=$(cut -d' ' -f1 "$dump.sha256")
[ -n "$want" ] && [ "$(file_sha256 "$dump")" = "$want" ] || {
    echo "[ERROR] $dump does not match its checksum; not uploaded" >&2; exit 1; }

# Exit code 10 = the bucket holds no repository yet. Any other failure (wrong
# password, network, permissions) must not create a second, empty one.
code=0
restic cat config >/dev/null || code=$?
case "$code" in
    0) ;;
    10) echo "Empty bucket: creating the encrypted repository"; restic init ;;
    *) echo "[ERROR] cannot open the off-site repository (restic exit code $code)" >&2; exit 1 ;;
esac

# Locks of a run that was killed; locks of a running restic are left alone.
restic unlock

restic backup --host "$OFFSITE_HOST" --tag "$OFFSITE_TAG" "$dump" "$dump.sha256" /data/uploads

got=$(restic dump --host "$OFFSITE_HOST" --tag "$OFFSITE_TAG" latest "$dump" | sha256sum | cut -d' ' -f1)
[ "$got" = "$want" ] || {
    echo "[ERROR] the dump read back from the bucket differs; old snapshots are kept" >&2; exit 1; }
echo "Read back from the bucket: ${dump##*/} matches its checksum"

restic forget --host "$OFFSITE_HOST" --tag "$OFFSITE_TAG" --group-by host,tags --prune \
    --keep-daily "${RETENTION_DAYS:-7}" \
    --keep-weekly "${RETENTION_WEEKS:-4}" \
    --keep-monthly "${RETENTION_MONTHS:-3}"

# The structure every night and one seventh of the stored data, so a week
# covers all of it (uploads included).
restic check --read-data-subset="$(date -u +%u)/7"
