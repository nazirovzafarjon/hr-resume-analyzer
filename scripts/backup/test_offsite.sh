#!/bin/sh
# Test of the encrypted off-site backup: a real upload to a local S3 server,
# then the loss of every local file and a restore from the bucket.
#
#   sh scripts/backup/test_offsite.sh      (from anywhere; needs Docker)
set -eu
cd "$(dirname "$0")/../.."

env_file=$(mktemp ./.env.offsite-test.XXXXXX)
# Placeholders for the settings docker-compose.prod.yml requires.
sed -E 's/^((SECRET|AI_CREDENTIAL_ENCRYPTION|FILE_ENCRYPTION)_KEY|POSTGRES_PASSWORD|GRAFANA_ADMIN_PASSWORD)=.*/\1=placeholder/' \
    .env.production.example > "$env_file"

compose() {
    # Git Bash on Windows would rewrite container paths in the arguments.
    MSYS_NO_PATHCONV=1 docker compose --progress quiet -p yollab-offsite-test --env-file "$env_file" \
        -f docker-compose.prod.yml -f scripts/backup/test-offsite.compose.yml "$@"
}
cleanup() {
    compose --profile '*' down -v --remove-orphans >/dev/null 2>&1 || true
    rm -rf "$env_file" "${config_dir:-$env_file}"
}
trap cleanup EXIT
trap 'exit 1' INT TERM

ok() { echo "  ok    $1"; }
die() { echo "  FAIL  $1" >&2; compose logs --tail 40 backup-offsite >&2 || true; exit 1; }
# A shell with write access to the (test) backup and uploads volumes.
volumes() { compose run --rm -T --no-deps --entrypoint sh offsite-restore -c "$1"; }
runs() { compose logs backup-offsite 2>/dev/null | grep -c "$1" || true; }
wait_for() {  # wait_for <log text> <count>
    for _ in $(seq 1 60); do
        [ "$(runs "$1")" -ge "$2" ] && return 0
        sleep 1
    done
    return 1
}
take_local_backup() {  # take_local_backup <timestamp> <content>
    volumes "set -e; mkdir -p /backups/postgres; cd /backups/postgres
        echo '$2' > resume_analyzer_backup_$1.dump
        sha256sum resume_analyzer_backup_$1.dump | cut -d' ' -f1 > resume_analyzer_backup_$1.dump.sha256
        touch /backups/.last-success"
}

compose up -d --quiet-pull s3
volumes 'mkdir -p /data/uploads/resumes && echo SECRET-CV-TEXT > /data/uploads/resumes/cv.bin
    chown -R 10001:10001 /data/uploads && chmod 700 /data/uploads/resumes && chmod 600 /data/uploads/resumes/cv.bin'
take_local_backup 20261201_023000 SECRET-DUMP-ONE

compose up -d --no-deps backup-offsite
wait_for 'off-site run succeeded' 1 || die "first run did not succeed"
compose exec -T backup-offsite sh /opt/backup/offsite_healthcheck.sh || die "not healthy after a good run"
ok "dump and uploads sent, read back and checked"

# The test server answers an upload before the file is on its disk: wait for
# the first (config) and the last (snapshot) file of a run.
compose exec -T s3 sh -c 'for _ in $(seq 1 30); do
    [ -f /data/yollab-backups/config ] && [ -n "$(ls -A /data/yollab-backups/snapshots 2>/dev/null)" ] && exit 0; sleep 1
done; exit 1' || die "the bucket holds no repository"
if compose exec -T s3 grep -rqE 'SECRET-|resume_analyzer|cv\.bin' /data/yollab-backups; then
    die "the bucket holds readable data"
fi
ok "the bucket holds only ciphertext (contents and file names)"

# A new local backup triggers a run; a damaged dump is refused, then retried.
take_local_backup 20261202_023000 SECRET-DUMP-TWO
wait_for 'off-site run succeeded' 2 || die "a new local backup was not sent"
volumes 'echo damaged > /backups/postgres/resume_analyzer_backup_20261203_023000.dump
    echo 0000 > /backups/postgres/resume_analyzer_backup_20261203_023000.dump.sha256; touch /backups/.last-success'
wait_for 'does not match its checksum; not uploaded' 1 || die "a damaged dump was not refused"
volumes 'rm /backups/postgres/resume_analyzer_backup_20261203_*'
wait_for 'off-site run succeeded' 3 || die "no retry after a failed run"
ok "new backups are sent, a damaged dump is refused, failures are retried"

refused() {  # refused <password> <message>
    if out=$(OFFSITE_TEST_PASSWORD=$1 compose run --rm -T --no-deps --entrypoint sh backup-offsite \
        /opt/backup/offsite_backup.sh 2>&1); then return 1; fi
    echo "$out" | grep -q "$2"
}
refused another-password-another-password 'wrong password' || die "a wrong password was not refused"
refused short 'at least 24 characters' || die "a short password was not refused"
ok "wrong and short passwords are refused"

# The server is lost: both volumes are empty.
compose stop backup-offsite >/dev/null 2>&1
volumes 'rm -rf /backups/postgres /backups/.last-success /data/uploads/resumes; chown 0:0 /data/uploads'
compose run --rm -T --no-deps offsite-restore --uploads >/dev/null || die "restore failed"
volumes 'set -e
    grep -qx SECRET-DUMP-TWO /backups/postgres/resume_analyzer_backup_20261202_023000.dump
    grep -qx SECRET-CV-TEXT /data/uploads/resumes/cv.bin
    [ "$(stat -c %u:%a /data/uploads/resumes/cv.bin)" = 10001:600 ]
    [ "$(stat -c %u /data/uploads)" = 10001 ]' || die "restored files differ"
ok "dump, uploads and their owner restored from the bucket alone"

# Existing files are never overwritten by a restore.
volumes 'echo NEWER > /data/uploads/resumes/cv.bin'
compose run --rm -T --no-deps offsite-restore --uploads >/dev/null || die "second restore failed"
volumes 'grep -qx NEWER /data/uploads/resumes/cv.bin' || die "a restore overwrote an existing file"
ok "a restore leaves existing files alone"

# No application container may see the off-site credentials from .env.
# Resolved in a folder of its own: `env_file` reads the `.env` next to the file.
config_dir=$(mktemp -d ./.env.offsite-config.XXXXXX)
cp docker-compose.prod.yml "$config_dir/"
sed -E 's/^(BACKUP_OFFSITE_[A-Z_]+)=.*/\1=LEAKED/' "$env_file" > "$config_dir/.env"
resolved=$(cd "$config_dir" && docker compose -f docker-compose.prod.yml --profile '*' config)
leaks=$(echo "$resolved" \
    | awk '/^  [a-z0-9-]+:$/ {service=$1} /LEAKED/ {print service}' | sort -u | tr '\n' ' ')
[ "$leaks" = "backup-offsite: offsite-restore: " ] || die "off-site credentials reach: $leaks"
ok "only the off-site services get the credentials"

echo "off-site backup: all checks passed"
