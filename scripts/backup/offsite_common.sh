#!/bin/sh
# Shared by the off-site backup scripts: checks the settings before restic uses
# them. restic reads RESTIC_REPOSITORY, RESTIC_PASSWORD and AWS_* itself
# (docker-compose.prod.yml fills them from the BACKUP_OFFSITE_* settings).

# shellcheck disable=SC2034  # used by the scripts that source this file
OFFSITE_HOST=yollab
# shellcheck disable=SC2034
OFFSITE_TAG=nightly

offsite_check_settings() {
    _bad=0
    case "${RESTIC_REPOSITORY:-}" in
        s3:https://?*/?*) ;;
        # Only test_offsite.sh sets this: its S3 server has no certificate.
        s3:http://?*/?*) [ "${OFFSITE_ALLOW_HTTP:-}" = 1 ] || {
            echo "[ERROR] BACKUP_OFFSITE_REPOSITORY must use https" >&2; _bad=1; } ;;
        *) echo "[ERROR] BACKUP_OFFSITE_REPOSITORY must look like s3:https://<endpoint>/<bucket>" >&2; _bad=1 ;;
    esac
    [ -n "${AWS_ACCESS_KEY_ID:-}" ] || { echo "[ERROR] BACKUP_OFFSITE_ACCESS_KEY_ID is empty" >&2; _bad=1; }
    [ -n "${AWS_SECRET_ACCESS_KEY:-}" ] || { echo "[ERROR] BACKUP_OFFSITE_SECRET_ACCESS_KEY is empty" >&2; _bad=1; }
    _password=${RESTIC_PASSWORD:-}
    [ "${#_password}" -ge 24 ] || {
        echo "[ERROR] BACKUP_OFFSITE_PASSWORD needs at least 24 characters" >&2; _bad=1; }
    [ "$_bad" = 0 ]
}

file_sha256() { sha256sum "$1" | cut -d' ' -f1; }
