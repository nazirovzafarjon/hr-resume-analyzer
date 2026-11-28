#!/bin/sh
# Test of the backup retention (scripts/backup/retention.sh), with busybox in
# the image the backup service uses or with GNU tools:
#
#   docker run --rm -v "$PWD/scripts/backup:/opt/backup:ro" postgres:16-alpine \
#     sh /opt/backup/test_retention.sh
set -eu
. "$(dirname "$0")/retention.sh"

dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT

# One backup set a day for 120 days, up to Sunday 2026-11-29 (ISO week 48).
now=$(date -u -d 2026-11-29 +%s)
i=0
while [ "$i" -le 120 ]; do
    day=$(date -u -d "@$((now - i * 86400))" +%Y%m%d)
    touch "$dir/db_backup_${day}_023000.dump" "$dir/db_backup_${day}_023000.dump.sha256"
    i=$((i + 1))
done
touch "$dir/unrelated_backup_20200101_000000.dump" "$dir/notes.txt"

RETENTION_NOW=$((now + 2 * 3600 + 30 * 60)) RETENTION_DAYS=7 RETENTION_WEEKS=4 RETENTION_MONTHS=3 \
    prune_backups "$dir" db_backup

kept=$(find "$dir" -name 'db_backup_*.dump' | sed 's|.*db_backup_\([0-9]*\)_.*|\1|' | sort | tr '\n' ' ')
# daily: the last 7 days; weekly: newest of weeks 47, 46, 45 (week 44's
# newest is 28 days old); monthly: newest of October, September, August.
want="20260831 20260930 20261031 20261108 20261115 20261122 20261123 20261124 20261125 20261126 20261127 20261128 20261129 "
if [ "$kept" != "$want" ]; then
    echo "FAIL kept sets"
    echo "  got:  $kept"
    echo "  want: $want"
    exit 1
fi
[ "$(find "$dir" -name 'db_backup_*.sha256' | wc -l)" -eq 13 ] || { echo "FAIL checksums not pruned with their set"; exit 1; }
[ -f "$dir/unrelated_backup_20200101_000000.dump" ] && [ -f "$dir/notes.txt" ] \
    || { echo "FAIL deleted files of another prefix"; exit 1; }

# The newest set survives even when it is older than every window.
rm -f "$dir"/db_backup_*
touch "$dir/db_backup_20200101_000000.dump"
RETENTION_NOW=$now prune_backups "$dir" db_backup >/dev/null
[ -f "$dir/db_backup_20200101_000000.dump" ] || { echo "FAIL deleted the only backup"; exit 1; }

echo "retention: all checks passed"
