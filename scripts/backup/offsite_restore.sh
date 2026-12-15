#!/bin/sh
# ==============================================================================
# YolLab - fetch a backup from the off-site bucket
# ==============================================================================
#   docker compose -f docker-compose.prod.yml run --rm offsite-restore [options]
#
#   --list            list the snapshots and stop
#   --snapshot <id>   this snapshot instead of the newest
#   --uploads         also put the uploaded files back into the uploads volume
#
# The database dump goes to /backups/postgres, checked against its checksum;
# restore it with restore_postgres.sh. Nothing that exists is overwritten:
# --uploads only adds files that are missing. On a running system that brings
# back files deleted since the snapshot, so it is meant for an empty server.
# ==============================================================================
set -eu
# shellcheck source=offsite_common.sh
. "$(dirname "$0")/offsite_common.sh"

snapshot=latest
uploads=no
list=no
while [ $# -gt 0 ]; do
    case "$1" in
        --list) list=yes; shift ;;
        --snapshot) snapshot=${2:?--snapshot needs an id}; shift 2 ;;
        --uploads) uploads=yes; shift ;;
        *) echo "usage: offsite-restore [--list] [--snapshot <id>] [--uploads]" >&2; exit 2 ;;
    esac
done
offsite_check_settings
mkdir -p "${TMPDIR:-/tmp}"

if [ "$list" = yes ]; then
    exec restic snapshots --host "$OFFSITE_HOST" --tag "$OFFSITE_TAG"
fi

fetch() {  # fetch <folder>: from the snapshot into the same folder here
    restic restore --host "$OFFSITE_HOST" --tag "$OFFSITE_TAG" \
        "$snapshot:$1" --target "$1" --overwrite never
}

dump=$(restic ls --host "$OFFSITE_HOST" --tag "$OFFSITE_TAG" "$snapshot" /backups/postgres | grep '\.dump$' | tail -n 1)
[ -n "$dump" ] || { echo "[ERROR] no database dump in snapshot $snapshot" >&2; exit 1; }
mkdir -p /backups/postgres
chmod 700 /backups/postgres
fetch /backups/postgres
[ "$(file_sha256 "$dump")" = "$(cut -d' ' -f1 "$dump.sha256")" ] || {
    echo "[ERROR] $dump does not match its checksum" >&2; exit 1; }
echo "[SUCCESS] $dump fetched, checksum verified"

if [ "$uploads" = yes ]; then
    fetch /data/uploads
    # A volume first filled here belongs to root; the API runs as 10001
    # (backend/Dockerfile) and must be able to write to it.
    chown 10001:10001 /data/uploads
    echo "[SUCCESS] uploaded files restored (existing files were left as they are)"
fi

echo "Next: docker compose -f docker-compose.prod.yml exec backup bash /opt/backup/restore_postgres.sh \\"
echo "        --backup $dump --target-db <database>"
