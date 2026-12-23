#!/bin/sh
# Entry point of the `backup` service (docker-compose.prod.yml), in the
# postgres image so pg_dump matches the server's major version.
#
# Every day at BACKUP_TIME (UTC, HH:MM): database backup, uploads backup,
# restore drill. A run that fails keeps every earlier backup and is logged as
# an error; the container turns "unhealthy" when the last good run is older
# than 26 hours (healthcheck.sh). On start it backs up at once when the last
# good run is older than a day (first deploy, or a missed night).
set -u
cd "$(dirname "$0")" || exit 1

BACKUP_TIME="${BACKUP_TIME:-02:30}"
MARKER=/backups/.last-success
METRICS_DIR=/metrics

case "$BACKUP_TIME" in
    [01][0-9]:[0-5][0-9] | 2[0-3]:[0-5][0-9]) ;;
    *) echo "[ERROR] BACKUP_TIME must be HH:MM in UTC, got '$BACKUP_TIME'"; exit 1 ;;
esac

# docker stop sends SIGTERM to PID 1; a shell ignores it unless trapped.
trap 'echo "backup scheduler stopping"; exit 0' TERM INT

# The marker's time for Prometheus (node-exporter's textfile collector), written
# whole and then renamed. Never fails the backup itself.
publish_metric() {
    [ -d "$METRICS_DIR" ] && [ -f "$MARKER" ] || return 0
    printf 'backup_last_success_timestamp_seconds %s\n' "$(date -u -r "$MARKER" +%s)" \
        > "$METRICS_DIR/backup.tmp" \
        && chmod 644 "$METRICS_DIR/backup.tmp" \
        && mv "$METRICS_DIR/backup.tmp" "$METRICS_DIR/backup.prom" \
        || echo "[WARN] could not publish the backup metric" >&2
}

run_backups() {
    echo "$(date -u +%FT%TZ) backup run started"
    if bash backup_postgres.sh && bash backup_uploads.sh && bash verify_restore.sh; then
        touch "$MARKER"
        publish_metric
        echo "$(date -u +%FT%TZ) backup run succeeded"
    else
        echo "$(date -u +%FT%TZ) [ERROR] backup run FAILED; earlier backups are kept" >&2
    fi
}

seconds_until_next_run() {
    now=$(date -u +%s)
    next=$(date -u -d "$(date -u +%Y-%m-%d) $BACKUP_TIME" +%s)
    [ "$next" -le "$now" ] && next=$((next + 86400))
    echo $((next - now))
}

publish_metric
if [ ! -f "$MARKER" ] || [ -n "$(find "$MARKER" -mmin +1440)" ]; then
    run_backups
fi

while :; do
    wait_s=$(seconds_until_next_run)
    echo "next backup at $BACKUP_TIME UTC (in ${wait_s}s)"
    sleep "$wait_s" &
    wait $!
    run_backups
done
