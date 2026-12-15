# Database Backup & Disaster Recovery Guide

## 1. Overview & Strategy

The YolLab platform processes and stores critical recruitment, candidate, and organizational data:
- HR accounts, credentials, and settings.
- Job vacancies, custom application forms, and requirements.
- Candidate profiles, resumes, and extracted text.
- AI scoring results, evaluation breakdowns, and comparative analytics.
- Scheduled interviews and feedback logs.
- Transactional Outbox event states and audit logs.

To protect business operations against infrastructure outages, accidental deletion, or ransomware events, this backup and disaster recovery architecture combines:
1. **Automated PostgreSQL Logical Backups** via `pg_dump` with custom compressed archive format (`-Fc`).
2. **Cryptographic Integrity Verification** via SHA256 checksums and `pg_restore --list` validation.
3. **Automated Retention Management** (daily, weekly, monthly cycles with safety locks).
4. **Coordinated Upload Storage Backups** for persistent candidate resumes (`uploads-data` Docker volume).
5. **Strict Isolated Restoration Protocol** requiring an explicit target database name and pre-restoration validation.

---

## 2. Backup Architecture & Tools

```
[ PostgreSQL 16 ] --( pg_dump -Fc )--> [ .dump file ]
                                            |
                       +--------------------+--------------------+
                       |                                         |
               [ SHA256 Checksum ]                       [ pg_restore -l ]
             (Integrity Fingerprint)                    (TOC Archive Check)
                       |                                         |
                       +--------------------+--------------------+
                                            |
                                 [ Retention Pruning ]
                               (Keeps >= 1 Valid Backup)
                                            |
                                  [ Off-site Sync ]
                                (S3 / R2 / Cold Vault)
```

### PostgreSQL Dump Properties
- **Format:** Custom (`-Fc`). Enables built-in zlib compression, table reordering, selective object restoration, and parallel loading via `pg_restore -j`.
- **Large objects:** Included (`--large-objects`).
- **Privileges & Ownership:** Clean portability (`--no-owner`, `--no-privileges`).
- **Atomicity:** Single transactional snapshot (`REPEATABLE READ` transaction during dump).

---

## 3. Automated Backup Execution

### 3.1 The `backup` service
`docker-compose.prod.yml` runs a `backup` service (the `postgres:16-alpine`
image, so `pg_dump` always matches the server's major version). Every day at
`BACKUP_TIME` (UTC) it runs, in order:

1. `scripts/backup/backup_postgres.sh`: `pg_dump -Fc`, verified with
   `pg_restore --list`, SHA256 checksum, retention.
2. `scripts/backup/backup_uploads.sh`: a `tar.gz` of the uploads volume (read
   only), checksum, retention.
3. `scripts/backup/verify_restore.sh`: the **restore drill**. The newest dump
   is restored into a scratch database (`<db>_restore_drill`), the critical
   tables are checked, the schema revision must match the live database, and
   the scratch database is dropped. The live data is never touched.

A failed step keeps every earlier backup and logs an `[ERROR]`. The container
is **unhealthy** when the last fully successful run is older than 26 hours, so
`docker compose ps` shows a night without a good backup. On start it backs up
right away if the last good run is older than a day (the first deploy, or a
server that was down at `BACKUP_TIME`).

Backups land in the `backups-data` volume: `/backups/postgres` and
`/backups/uploads` inside the service.

```bash
# Status and the last runs
docker compose -f docker-compose.prod.yml ps backup
docker compose -f docker-compose.prod.yml logs --tail 50 backup
docker compose -f docker-compose.prod.yml exec backup ls -lh /backups/postgres /backups/uploads
```

### 3.2 Settings (`.env`)

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `BACKUP_TIME` | `02:30` | Daily run, `HH:MM` in UTC |
| `BACKUP_RETENTION_DAYS` | `7` | Every backup of the last N days |
| `BACKUP_RETENTION_WEEKS` | `4` | The newest backup of each of the last N ISO weeks |
| `BACKUP_RETENTION_MONTHS` | `3` | The newest backup of each of the last N months |

The scripts also work outside the service with the standard libpq variables
(`PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGDATABASE`) or `DATABASE_URL`,
and `BACKUP_DIR` (`/backups/postgres`), `BACKUP_DIR_UPLOADS`
(`/backups/uploads`), `UPLOAD_DIR`. `BACKUP_ENCRYPTION_PASSPHRASE` adds an
encrypted `.enc` copy; it needs `openssl`, which the postgres image does not
have, so the service does not use it. The off-site copy (3.4) has its own
encryption.

### 3.3 Run a backup now
```bash
docker compose -f docker-compose.prod.yml exec backup bash /opt/backup/backup_postgres.sh
docker compose -f docker-compose.prod.yml exec backup bash /opt/backup/backup_uploads.sh
docker compose -f docker-compose.prod.yml exec backup bash /opt/backup/verify_restore.sh
```

A dump is written under a hidden `.partial` name and renamed only after
`pg_restore --list` accepted it, so an interrupted run never leaves a file
that looks like a backup.

### 3.4 Encrypted off-site copy (`backup-offsite`)

The `backups-data` volume is on the same server as the database. The optional
`backup-offsite` service sends each good backup to an S3-compatible bucket at
another provider with [restic](https://restic.net). Everything, file names
included, is encrypted on this server first, so the provider only holds
ciphertext.

**Turn it on**

1. At a provider other than the server's, create a **private bucket used only
   for backups** and an access key limited to that bucket (read, write, list,
   delete). Personal data should stay in Uzbekistan, so prefer a provider there.
2. Turn on the bucket's **versioning** (or object lock) if it has it. The
   server holds a key that can delete, so this is what protects the copies from
   someone who takes over the server. Expire old versions after about 30 days.
3. Fill in `.env`, then run `sh scripts/deploy.sh`:

   ```bash
   BACKUP_OFFSITE_REPOSITORY=s3:https://<endpoint>/<bucket>
   BACKUP_OFFSITE_REGION=<region>
   BACKUP_OFFSITE_ACCESS_KEY_ID=...
   BACKUP_OFFSITE_SECRET_ACCESS_KEY=...
   BACKUP_OFFSITE_PASSWORD=...        # at least 24 characters
   COMPOSE_PROFILES=offsite           # or telegram,offsite
   ```

> [!CAUTION]
> Keep the whole `.env` in a password manager **outside the server**. If the
> server is lost, the copy cannot be opened without `BACKUP_OFFSITE_PASSWORD`,
> and the restored CVs and saved AI keys cannot be read without
> `FILE_ENCRYPTION_KEY` and `AI_CREDENTIAL_ENCRYPTION_KEY`. None of these is in
> the backup. Nobody can reset them.

**Each run** starts when the `backup` service finishes a good run:

1. The newest dump is checked against its checksum and sent with the uploads.
   Unchanged files are not sent again.
2. The dump is read back from the bucket and compared with its checksum. Only
   then are old snapshots removed (the same `BACKUP_RETENTION_*` settings).
3. `restic check` verifies the repository and one seventh of the stored data, so
   a week covers all of it.

A failed run is retried every 15 minutes. The container is **unhealthy** when
the last good run is older than 28 hours.

```bash
docker compose -f docker-compose.prod.yml ps backup-offsite
docker compose -f docker-compose.prod.yml logs --tail 50 backup-offsite
docker compose -f docker-compose.prod.yml run --rm offsite-restore --list
```

With `STORAGE_BACKEND=s3` the uploads are in their own bucket and are not part
of this copy. `sh scripts/backup/test_offsite.sh` tests the upload, the
encryption and a restore after losing all local files (it runs in CI).

---

## 4. Retention Policy

Grandfather-father-son rotation (`scripts/backup/retention.sh`), the same for
database and uploads. A backup is kept when it is:
- **Daily:** from the last `BACKUP_RETENTION_DAYS` days (7);
- **Weekly:** the newest of its ISO week, within `BACKUP_RETENTION_WEEKS` weeks (4);
- **Monthly:** the newest of its month, within `BACKUP_RETENTION_MONTHS` months (3).

With the defaults that is about 7 + 3 + 3 backups. A backup's checksum and
encrypted copy are deleted together with it.

> [!IMPORTANT]
> **Safety invariant:** the newest backup is never deleted, whatever its age,
> so a stretch of failed runs cannot rotate away the last good copy.
> `scripts/backup/test_retention.sh` checks the rotation (it runs in CI).

---

## 5. Backup Security & Encryption

1. **Filesystem Permissions:**
   - Backup directory is set to `chmod 700` (accessible only to root / database administrator).
   - Backup files and checksum files are set to `chmod 600`.
2. **Public Route Isolation:**
   - Backup files are saved strictly outside web roots and outside the `/uploads/profile` public static mount.
3. **Encryption at Rest:**
   - If `BACKUP_ENCRYPTION_PASSPHRASE` is populated, backups are automatically encrypted with OpenSSL AES-256-CBC:
     ```bash
     openssl enc -d -aes-256-cbc -pbkdf2 -iter 100000 \
         -in backup.dump.enc -out backup.dump \
         -pass env:BACKUP_ENCRYPTION_PASSPHRASE
     ```
4. **Git Isolation:**
   - Root `.gitignore` explicitly excludes `backups/`, `*.dump`, `*.tar.gz`, `*.sha256`, and `*.enc`.

---

## 6. Restoration & Recovery Procedure

> [!CAUTION]
> **Production Protection:** `scripts/backup/restore_postgres.sh` strictly forbids restoring directly over `resume_analyzer` unless `--force-production-overwrite` is explicitly specified. Always restore to a temporary verification database first!

### 6.1 Step-by-Step Recovery Protocol

#### Step 1: Select and verify the backup artifact
```bash
ls -lht /backups/postgres/
sha256sum -c /backups/postgres/resume_analyzer_backup_20261120_113000.dump.sha256
```

#### Step 2: Restore into an isolated database for validation
```bash
docker compose -f docker-compose.prod.yml exec backup bash /opt/backup/restore_postgres.sh \
    --backup /backups/postgres/resume_analyzer_backup_20261120_113000.dump \
    --target-db resume_analyzer_verification
```

The script automatically executes:
1. SHA256 cryptographic check.
2. `pg_restore --list` archive structure validation.
3. Target database creation if missing.
4. Restoration in one transaction (`--single-transaction --exit-on-error`):
   any error fails the restore and leaves the target database unchanged.
5. Post-restoration smoke verification:
   - Connectivity verification.
   - Existence and row counts of `users`, `jobs`, `applications`, `interviews`, `outbox_events`.
   - Schema version validation against `alembic_version`.

#### Step 3: Production Overwrite (During Disaster Recovery Only)
Once data integrity is confirmed in the isolated database:
```bash
# Terminate existing backend connections before restoration
psql -U postgres -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='resume_analyzer' AND pid <> pg_backend_pid();"

# Restore to production (stop the API and workers first)
docker compose -f docker-compose.prod.yml exec backup bash /opt/backup/restore_postgres.sh \
    --backup /backups/postgres/resume_analyzer_backup_20261120_113000.dump \
    --target-db resume_analyzer \
    --force-production-overwrite
```

### 6.2 The server is lost: restore from the off-site copy

On a new server with Docker and the repository checked out:

```bash
# 1. Put the saved .env back (same passwords and keys), then build and start the data stores
docker compose -f docker-compose.prod.yml build
docker compose -f docker-compose.prod.yml up -d --wait postgres redis

# 2. Fetch the newest snapshot: the dump into the backups volume, the uploads into theirs
docker compose -f docker-compose.prod.yml run --rm offsite-restore --uploads

# 3. Restore the database (the last line of step 2 prints the dump's path).
#    The override flag is right here: the new database is still empty.
docker compose -f docker-compose.prod.yml run --rm --no-deps --entrypoint bash backup \
    /opt/backup/restore_postgres.sh --backup /backups/postgres/<file>.dump \
    --target-db resume_analyzer --force-production-overwrite

# 4. Start everything
sh scripts/deploy.sh
```

`--snapshot <id>` takes an older snapshot from `--list`. Existing files are
never overwritten. Use `--uploads` only on an empty server: on a running one it
brings back files that were deleted since the snapshot.

Try this once before real users arrive, and again after changing provider.


---

## 7. Upload Storage Backup (Resumes & Files)

### 7.1 Script & Usage
Candidate resume files (PDF/DOCX) are stored in the filesystem (`UPLOAD_DIR`, default `/app/uploads` in Docker),
sealed with `FILE_ENCRYPTION_KEY` (AES-256-GCM): the archive holds only ciphertext,
and a restore is readable only with that key (keep it apart from the backups).
With `STORAGE_BACKEND=s3` the files are in the bucket instead, which this
volume backup does not cover.

```bash
# Backup uploads (the backup service does this nightly)
docker compose -f docker-compose.prod.yml exec backup bash /opt/backup/backup_uploads.sh

# Restore uploads: the service mounts them read-only, so use the API container
docker compose -f docker-compose.prod.yml cp \
    backup:/backups/uploads/uploads_backup_20261120_113000.tar.gz ./uploads_restore.tar.gz
docker compose -f docker-compose.prod.yml cp ./uploads_restore.tar.gz api:/tmp/
docker compose -f docker-compose.prod.yml exec api tar -xzf /tmp/uploads_restore.tar.gz -C /app/uploads
```

### 7.2 Consistency Risks & Mitigation
Because PostgreSQL database snapshots and filesystem tarballs run as separate processes, there is an inherent risk of Point-in-Time Discrepancy:
1. **Orphan Files:** A resume is saved to disk, but the database transaction was aborted or not yet backed up.
   - *Impact:* Minimal. Harmless unreferenced file in `uploads/resumes/`.
2. **Dangling DB Records:** A database record exists referencing an `id`, but the file was not captured in the upload snapshot.
   - *Impact:* Candidate download returns HTTP 404.
3. **Mitigation Protocol:**
   - Schedule database backup immediately followed by upload backup (or during low-traffic maintenance windows e.g. 03:00 UTC).
   - In Phase 2, transition to S3-compatible object storage with versioning and immutable object locks.

---

## 8. RPO and RTO Metrics

| Metric | Target | Verified Measurement | Notes |
| :--- | :--- | :--- | :--- |
| **RPO** (Recovery Point Objective) | **24 hours** (Daily snapshots) | `BACKUP_TIME`, alarmed by the 26-hour healthcheck | Can be reduced to 1 hour with hourly dumps or continuous WAL archiving |
| **RTO** (Recovery Time Objective) | **< 15 minutes** | **4.2 seconds** measured on local benchmark | Database restoration, validation, and container restart |

---

## 9. Known Limitations & Next Steps

1. **Logical Backups vs Physical WAL Streaming:**
   - `pg_dump` takes logical backups. For multi-terabyte databases, point-in-time recovery (PITR) with WAL archiving (e.g. pgBackRest or WAL-G) will be required.
2. **Local vs Off-site Storage:**
   - The `backups-data` volume is on the same server as the database: it covers mistakes and corruption, **not** the loss of the server. Turn on the encrypted off-site copy (section 3.4); it needs a bucket at another provider.
