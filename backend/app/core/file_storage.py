"""Where uploaded files live, and how they are encrypted at rest.

Every stored file (candidates' CVs, CV drafts, profile images, export files)
goes through :func:`get_file_storage`. Callers use *keys*, the same relative
references the database stores (``resumes/<uuid>.pdf``, ``profile/<uuid>.jpg``),
never filesystem paths, so the backend can change without touching them.

Backends (``STORAGE_BACKEND``):

* ``local``: a directory (``UPLOAD_DIR``), e.g. a Docker volume. Fine for one
  server.
* ``s3``: any S3-compatible object store (``S3_*`` settings): a self-hosted
  SeaweedFS or MinIO, or a provider in the region the data must stay in
  (Uzbekistan's personal-data law requires citizens' data to be stored on
  servers in the country). Needed once more than one host serves the app.

Encryption at rest (``FILE_ENCRYPTION_KEY``) is independent of the backend:
each file is sealed with AES-256-GCM before it leaves the process, so a copied
disk, volume, bucket or backup holds no readable CV. Format::

    b"YLF1" | key id (8 bytes) | nonce (12 bytes) | ciphertext + GCM tag

The key id (first 8 bytes of SHA-256 of the key) picks the key on read, so
``FILE_ENCRYPTION_PREVIOUS_KEYS`` keeps old files readable after a rotation.
The file's name (the last part of its key, a server-generated UUID) is the
associated data: a sealed file cannot be passed off as another one, yet a
draft keeps its seal when it is moved to ``resumes/``.

Files written before encryption was turned on have no header and are read as
they are; ``python -m app.core.storage_cli encrypt`` seals them (and ``copy``
moves everything from one backend to another).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import logging
import os
import re
import secrets
import tempfile
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings

logger = logging.getLogger(__name__)

MAGIC = b"YLF1"
_KEY_ID_BYTES = 8
_NONCE_BYTES = 12
_HEADER_BYTES = len(MAGIC) + _KEY_ID_BYTES + _NONCE_BYTES

#: ``<folder>/<name>``: one level, server-generated names only. Anything else
#: (absolute paths, ``..``, backslashes, URLs) is refused before any I/O.
_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}/[A-Za-z0-9][A-Za-z0-9._-]{0,200}$")


class StorageError(Exception):
    """The storage backend failed (I/O error, unreachable object store)."""


class StoredFileNotFoundError(StorageError):
    """No file under that key."""


class StorageConfigurationError(StorageError):
    """Settings that cannot work (bad key, missing bucket, ...)."""


def validate_key(key: str) -> str:
    """Return ``key`` when it is a safe storage key, else raise ``ValueError``."""
    if not isinstance(key, str) or not _KEY_RE.match(key) or ".." in key:
        raise ValueError("Invalid storage key")
    return key


def _file_id(key: str) -> bytes:
    return key.rsplit("/", 1)[-1].encode()


# ---------------------------------------------------------------------------
# Encryption
# ---------------------------------------------------------------------------


def _decode_key(raw: str, name: str) -> bytes:
    try:
        key = base64.urlsafe_b64decode(raw.strip() + "=" * (-len(raw.strip()) % 4))
    except (binascii.Error, ValueError):
        raise StorageConfigurationError(f"{name} is not valid base64") from None
    if len(key) != 32:
        raise StorageConfigurationError(f"{name} must be 32 bytes (base64-encoded)")
    return key


def _key_id(key: bytes) -> bytes:
    return hashlib.sha256(key).digest()[:_KEY_ID_BYTES]


@dataclass(frozen=True)
class Keyring:
    """The current key (seals new files) and every key that may open one."""

    current: bytes | None
    by_id: dict[bytes, bytes]

    @classmethod
    def from_settings(cls) -> Keyring:
        current = (
            _decode_key(settings.FILE_ENCRYPTION_KEY, "FILE_ENCRYPTION_KEY")
            if settings.FILE_ENCRYPTION_KEY.strip()
            else None
        )
        keys = [current] if current else []
        for index, raw in enumerate(filter(None, (k.strip() for k in settings.FILE_ENCRYPTION_PREVIOUS_KEYS.split(",")))):
            keys.append(_decode_key(raw, f"FILE_ENCRYPTION_PREVIOUS_KEYS[{index}]"))
        return cls(current=current, by_id={_key_id(k): k for k in keys})

    def seal(self, key: str, data: bytes) -> bytes:
        if self.current is None:
            return data
        nonce = secrets.token_bytes(_NONCE_BYTES)
        header = MAGIC + _key_id(self.current) + nonce
        aad = header[: len(MAGIC) + _KEY_ID_BYTES] + _file_id(key)
        return header + AESGCM(self.current).encrypt(nonce, data, aad)

    def open(self, key: str, blob: bytes) -> bytes:
        if not is_sealed(blob):
            return blob  # written before encryption was turned on
        key_id = blob[len(MAGIC) : len(MAGIC) + _KEY_ID_BYTES]
        nonce = blob[len(MAGIC) + _KEY_ID_BYTES : _HEADER_BYTES]
        secret = self.by_id.get(key_id)
        if secret is None:
            raise StorageError(
                f"{key} is encrypted with a key that is not configured "
                "(FILE_ENCRYPTION_KEY / FILE_ENCRYPTION_PREVIOUS_KEYS)"
            )
        try:
            return AESGCM(secret).decrypt(nonce, blob[_HEADER_BYTES:], MAGIC + key_id + _file_id(key))
        except InvalidTag:
            raise StorageError(f"{key} failed its integrity check (tampered or not this file)") from None

    def is_current(self, blob: bytes) -> bool:
        """True when ``blob`` is sealed with the current key (nothing to re-seal)."""
        if self.current is None:
            return not is_sealed(blob)
        return is_sealed(blob) and blob[len(MAGIC) : len(MAGIC) + _KEY_ID_BYTES] == _key_id(self.current)


def is_sealed(blob: bytes) -> bool:
    return len(blob) >= _HEADER_BYTES and blob.startswith(MAGIC)


# ---------------------------------------------------------------------------
# Backends
# ---------------------------------------------------------------------------


class Backend(Protocol):
    name: str

    def write(self, key: str, data: bytes) -> None: ...
    def read(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...
    def exists(self, key: str) -> bool: ...
    def move(self, src: str, dst: str) -> None: ...
    def keys(self, prefix: str) -> Iterator[tuple[str, float]]: ...
    def probe(self) -> None: ...


class LocalBackend:
    """Files in a directory; writes are atomic (temp file + rename)."""

    name = "local"

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        path = self.root / validate_key(key)
        # A symlink (or anything else) that leads out of its folder is not a
        # stored file: nothing outside the uploads tree is ever read or touched.
        if path.is_symlink() or path.resolve().parent != path.parent.resolve():
            raise StoredFileNotFoundError(key)
        return path

    def write(self, key: str, data: bytes) -> None:
        path = self._path(key)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(data)
                os.replace(tmp, path)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise
        except OSError as exc:
            raise StorageError(f"Could not write {key}") from exc

    def read(self, key: str) -> bytes:
        try:
            return self._path(key).read_bytes()
        except FileNotFoundError:
            raise StoredFileNotFoundError(key) from None
        except OSError as exc:
            raise StorageError(f"Could not read {key}") from exc

    def delete(self, key: str) -> None:
        try:
            self._path(key).unlink(missing_ok=True)
        except OSError as exc:
            raise StorageError(f"Could not delete {key}") from exc

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def move(self, src: str, dst: str) -> None:
        target = self._path(dst)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            # Atomic: of two moves of the same file only one finds it.
            self._path(src).rename(target)
        except FileNotFoundError:
            raise StoredFileNotFoundError(src) from None
        except OSError as exc:
            raise StorageError(f"Could not move {src}") from exc

    def keys(self, prefix: str) -> Iterator[tuple[str, float]]:
        folder = self.root / prefix.strip("/")
        if not folder.is_dir():
            return
        for path in folder.iterdir():
            if path.is_file() and not path.name.startswith(".tmp-"):
                try:
                    yield f"{prefix.strip('/')}/{path.name}", path.stat().st_mtime
                except OSError:
                    continue

    def probe(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        probe = self.root / ".health_probe_tmp"
        probe.write_text("ok")
        probe.unlink(missing_ok=True)


class S3Backend:
    """An S3-compatible bucket (AWS S3, SeaweedFS, MinIO, regional providers)."""

    name = "s3"

    def __init__(self) -> None:
        if not settings.S3_BUCKET:
            raise StorageConfigurationError("STORAGE_BACKEND=s3 needs S3_BUCKET")
        import boto3  # imported lazily: the local backend never needs it
        from botocore.config import Config

        self.bucket = settings.S3_BUCKET
        self.prefix = settings.S3_PREFIX.strip("/")
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.S3_ENDPOINT_URL or None,
            region_name=settings.S3_REGION or None,
            aws_access_key_id=settings.S3_ACCESS_KEY_ID or None,
            aws_secret_access_key=settings.S3_SECRET_ACCESS_KEY or None,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path" if settings.S3_ENDPOINT_URL else "auto"},
                connect_timeout=5,
                read_timeout=30,
                retries={"max_attempts": 3, "mode": "standard"},
            ),
        )
        from botocore.exceptions import BotoCoreError, ClientError

        self._errors = (BotoCoreError, ClientError)
        self._client_error = ClientError

    def _object(self, key: str) -> str:
        validate_key(key)
        return f"{self.prefix}/{key}" if self.prefix else key

    def _missing(self, exc: Exception) -> bool:
        if not isinstance(exc, self._client_error):
            return False
        code = str(exc.response.get("Error", {}).get("Code", ""))
        return code in {"NoSuchKey", "404", "NotFound"}

    def write(self, key: str, data: bytes) -> None:
        extra = {"ServerSideEncryption": settings.S3_SERVER_SIDE_ENCRYPTION} if settings.S3_SERVER_SIDE_ENCRYPTION else {}
        try:
            self._client.put_object(
                Bucket=self.bucket, Key=self._object(key), Body=data,
                ContentType="application/octet-stream", **extra,
            )
        except self._errors as exc:
            raise StorageError(f"Could not write {key}") from exc

    def read(self, key: str) -> bytes:
        try:
            return self._client.get_object(Bucket=self.bucket, Key=self._object(key))["Body"].read()
        except self._errors as exc:
            if self._missing(exc):
                raise StoredFileNotFoundError(key) from None
            raise StorageError(f"Could not read {key}") from exc

    def delete(self, key: str) -> None:
        try:
            self._client.delete_object(Bucket=self.bucket, Key=self._object(key))
        except self._errors as exc:
            raise StorageError(f"Could not delete {key}") from exc

    def exists(self, key: str) -> bool:
        try:
            self._client.head_object(Bucket=self.bucket, Key=self._object(key))
            return True
        except self._errors as exc:
            if self._missing(exc):
                return False
            raise StorageError(f"Could not check {key}") from exc

    def move(self, src: str, dst: str) -> None:
        # S3 has no rename: copy, then delete. Callers that must not move the
        # same file twice claim it first (see FileStorage.move).
        try:
            self._client.copy_object(
                Bucket=self.bucket, Key=self._object(dst),
                CopySource={"Bucket": self.bucket, "Key": self._object(src)},
            )
        except self._errors as exc:
            if self._missing(exc):
                raise StoredFileNotFoundError(src) from None
            raise StorageError(f"Could not move {src}") from exc
        self.delete(src)

    def keys(self, prefix: str) -> Iterator[tuple[str, float]]:
        folder = prefix.strip("/")
        full = f"{self.prefix}/{folder}/" if self.prefix else f"{folder}/"
        try:
            for page in self._client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=full):
                for item in page.get("Contents", []):
                    name = item["Key"][len(full):]
                    if name and "/" not in name:
                        yield f"{folder}/{name}", item["LastModified"].timestamp()
        except self._errors as exc:
            raise StorageError(f"Could not list {folder}") from exc

    def probe(self) -> None:
        try:
            self._client.head_bucket(Bucket=self.bucket)
        except self._errors as exc:
            raise StorageError(f"Bucket {self.bucket} is not reachable") from exc


# ---------------------------------------------------------------------------
# Facade
# ---------------------------------------------------------------------------


class FileStorage:
    """The backend plus encryption: what the rest of the app uses."""

    def __init__(self, backend: Backend, keyring: Keyring) -> None:
        self.backend = backend
        self.keyring = keyring

    @property
    def encrypted(self) -> bool:
        return self.keyring.current is not None

    def save(self, key: str, data: bytes) -> None:
        self.backend.write(validate_key(key), self.keyring.seal(key, data))

    def load(self, key: str) -> bytes:
        return self.keyring.open(key, self.backend.read(validate_key(key)))

    def delete(self, key: str) -> None:
        self.backend.delete(validate_key(key))

    def discard(self, key: str) -> None:
        """Best-effort delete (cleanup paths): logs instead of raising."""
        try:
            self.delete(key)
        except (StorageError, ValueError):
            logger.warning("Could not delete stored file %s", key)

    def exists(self, key: str) -> bool:
        return self.backend.exists(validate_key(key))

    def move(self, src: str, dst: str) -> None:
        """Move a file to another folder; the name (and so the seal) stays.

        Atomic on the local backend. On S3 it is a copy then a delete, so a
        caller that must not move one file twice claims it first (see
        ``cv_upload.confirm_draft``).
        """
        validate_key(src)
        validate_key(dst)
        if _file_id(src) != _file_id(dst):
            raise ValueError("A move keeps the file name")
        self.backend.move(src, dst)

    def keys(self, prefix: str) -> Iterator[tuple[str, float]]:
        return self.backend.keys(prefix)

    def probe(self) -> None:
        self.backend.probe()


_storage: FileStorage | None = None
_storage_lock = threading.Lock()


def build_file_storage() -> FileStorage:
    backend: Backend = S3Backend() if settings.STORAGE_BACKEND == "s3" else LocalBackend(settings.UPLOAD_DIR)
    return FileStorage(backend, Keyring.from_settings())


def get_file_storage() -> FileStorage:
    """The process-wide storage, built from settings on first use."""
    global _storage
    if _storage is None:
        with _storage_lock:
            if _storage is None:
                _storage = build_file_storage()
    return _storage


def reset_file_storage() -> None:
    """Forget the cached storage (tests that change settings)."""
    global _storage
    _storage = None
