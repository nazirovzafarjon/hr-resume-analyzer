#!/bin/sh
# Entry point of the `backup-offsite` service (docker-compose.prod.yml).
#
# Waits for the `backup` service to finish a run (dump, uploads, restore
# drill), then sends it off-site. A failed run is retried every 15 minutes.
# The container turns "unhealthy" when the last good run is older than 28
# hours (offsite_healthcheck.sh), also when there was no new local backup.
set -u
cd "$(dirname "$0")" || exit 1
# shellcheck source=offsite_common.sh
. ./offsite_common.sh
offsite_check_settings || exit 1

LOCAL_MARKER=/backups/.last-success
MARKER=/state/.last-success
STARTED=/state/.run-started

trap 'echo "off-site backup stopping"; exit 0' TERM INT

pause() { sleep "$1" & wait $!; }

echo "off-site backup waiting for the next local backup"
while :; do
    if [ -f "$LOCAL_MARKER" ] && { [ ! -f "$MARKER" ] || [ "$LOCAL_MARKER" -nt "$MARKER" ]; }; then
        echo "$(date -u +%FT%TZ) off-site run started"
        # The marker carries the start time: a local backup that finishes
        # during this run is newer and gets its own run.
        touch "$STARTED"
        if sh offsite_backup.sh; then
            mv "$STARTED" "$MARKER"
            echo "$(date -u +%FT%TZ) off-site run succeeded"
        else
            echo "$(date -u +%FT%TZ) [ERROR] off-site run FAILED; next try in ${OFFSITE_RETRY_SECONDS:-900}s" >&2
            pause "${OFFSITE_RETRY_SECONDS:-900}"
        fi
    fi
    pause "${OFFSITE_POLL_SECONDS:-60}"
done
