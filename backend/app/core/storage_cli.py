"""Maintenance commands for stored files (see ``app.core.file_storage``).

    python -m app.core.storage_cli encrypt [--dry-run]
        Seal every stored file with the current FILE_ENCRYPTION_KEY: files
        written before encryption was turned on, and files sealed with an
        older key (FILE_ENCRYPTION_PREVIOUS_KEYS) after a rotation. Safe to
        re-run; files already sealed with the current key are skipped.

    python -m app.core.storage_cli copy --to s3 [--dry-run]
        Copy every file from UPLOAD_DIR into the S3 bucket configured by the
        S3_* settings (or ``--to local`` for the way back), byte for byte:
        sealed files stay sealed. Existing objects are skipped. Point
        STORAGE_BACKEND at the target only after the copy succeeded.

Only file names and counts are printed, never file contents.
"""

from __future__ import annotations

import argparse
import sys

from app.core.config import settings
from app.core.file_storage import (
    FileStorage,
    Keyring,
    LocalBackend,
    S3Backend,
    StorageError,
    build_file_storage,
)

#: Every folder the app stores files in.
FOLDERS = ("resumes", "cv-drafts", "profile", "exports")


def encrypt(storage: FileStorage, *, dry_run: bool = False) -> dict[str, int]:
    if not storage.encrypted:
        raise SystemExit("FILE_ENCRYPTION_KEY is not set: nothing to encrypt with.")
    counts = {"sealed": 0, "already": 0, "failed": 0}
    for folder in FOLDERS:
        for key, _ in list(storage.keys(folder)):
            try:
                blob = storage.backend.read(key)
                if storage.keyring.is_current(blob):
                    counts["already"] += 1
                    continue
                plain = storage.keyring.open(key, blob)
                if not dry_run:
                    storage.save(key, plain)
                counts["sealed"] += 1
            except (StorageError, ValueError) as exc:
                print(f"failed: {key}: {exc}", file=sys.stderr)
                counts["failed"] += 1
    return counts


def copy(source: FileStorage, target: FileStorage, *, dry_run: bool = False) -> dict[str, int]:
    counts = {"copied": 0, "skipped": 0, "failed": 0}
    for folder in FOLDERS:
        for key, _ in list(source.keys(folder)):
            try:
                if target.backend.exists(key):
                    counts["skipped"] += 1
                    continue
                if not dry_run:
                    target.backend.write(key, source.backend.read(key))
                counts["copied"] += 1
            except (StorageError, ValueError) as exc:
                print(f"failed: {key}: {exc}", file=sys.stderr)
                counts["failed"] += 1
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.core.storage_cli")
    commands = parser.add_subparsers(dest="command", required=True)
    enc = commands.add_parser("encrypt", help="seal every stored file with the current key")
    enc.add_argument("--dry-run", action="store_true")
    cp = commands.add_parser("copy", help="copy every file between local storage and S3")
    cp.add_argument("--to", choices=("s3", "local"), required=True)
    cp.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    if args.command == "encrypt":
        counts = encrypt(build_file_storage(), dry_run=args.dry_run)
    else:
        keyring = Keyring.from_settings()
        local = FileStorage(LocalBackend(settings.UPLOAD_DIR), keyring)
        s3 = FileStorage(S3Backend(), keyring)
        source, target = (local, s3) if args.to == "s3" else (s3, local)
        counts = copy(source, target, dry_run=args.dry_run)
    prefix = "would be " if args.dry_run else ""
    print(", ".join(f"{prefix}{name}: {n}" if name != "failed" else f"{name}: {n}" for name, n in counts.items()))
    return 1 if counts["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
