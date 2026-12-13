"""File storage: keys, AES-GCM sealing, local/S3 backends, the maintenance CLI.

Also checks, end to end, that with FILE_ENCRYPTION_KEY set a CV on disk is
ciphertext while the owner still downloads (and the AI reads) the original.
"""

from __future__ import annotations

import base64
import io
import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from botocore.exceptions import ClientError

from app.core import file_storage as fs
from app.core import storage_cli
from app.core.config import settings
from tests.payloads import APPLICATION_PAYLOAD

KEY_A = base64.urlsafe_b64encode(b"A" * 32).decode()
KEY_B = base64.urlsafe_b64encode(b"B" * 32).decode()
CV = b"%PDF-1.4\nJane Doe, Senior Backend Engineer, jane@example.com\n"


def _keyring(monkeypatch, current: str = "", previous: str = "") -> fs.Keyring:
    monkeypatch.setattr(settings, "FILE_ENCRYPTION_KEY", current)
    monkeypatch.setattr(settings, "FILE_ENCRYPTION_PREVIOUS_KEYS", previous)
    return fs.Keyring.from_settings()


@pytest.fixture
def encrypted(monkeypatch):
    """The app's storage with encryption on (KEY_A), rebuilt around the test."""
    monkeypatch.setattr(settings, "FILE_ENCRYPTION_KEY", KEY_A)
    fs.reset_file_storage()
    yield fs.get_file_storage()
    fs.reset_file_storage()


# ---------------------------------------------------------------------------
# Keys
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("key", ["resumes/abc.pdf", "cv-drafts/0f.txt", "profile/x.webp", "exports/a_b-1.xlsx"])
def test_valid_keys(key):
    assert fs.validate_key(key) == key


@pytest.mark.parametrize(
    "key",
    [
        "", "abc.pdf", "/resumes/a.pdf", "resumes/../a.pdf", "resumes/..pdf", "../resumes/a.pdf",
        "resumes\\a.pdf", "resumes/a/b.pdf", "https://example.com/a.pdf", "Resumes/a.pdf",
        "resumes/.hidden", "resumes/a b.pdf", None,
    ],
)
def test_unsafe_keys_are_refused(key):
    with pytest.raises(ValueError):
        fs.validate_key(key)


# ---------------------------------------------------------------------------
# Sealing
# ---------------------------------------------------------------------------


def test_seal_round_trip_hides_the_content(monkeypatch):
    ring = _keyring(monkeypatch, KEY_A)
    blob = ring.seal("resumes/a.pdf", CV)
    assert blob.startswith(fs.MAGIC)
    assert b"Jane" not in blob and b"jane@example.com" not in blob
    assert ring.open("resumes/a.pdf", blob) == CV
    # Same content, fresh nonce: two seals never match.
    assert ring.seal("resumes/a.pdf", CV) != blob


def test_a_seal_survives_a_move_but_not_a_rename(monkeypatch):
    ring = _keyring(monkeypatch, KEY_A)
    blob = ring.seal("cv-drafts/a.pdf", CV)
    assert ring.open("resumes/a.pdf", blob) == CV  # draft confirmed: same name
    with pytest.raises(fs.StorageError, match="integrity"):
        ring.open("resumes/b.pdf", blob)  # another file's ciphertext


def test_tampering_is_detected(monkeypatch):
    ring = _keyring(monkeypatch, KEY_A)
    blob = bytearray(ring.seal("resumes/a.pdf", CV))
    blob[-1] ^= 1
    with pytest.raises(fs.StorageError, match="integrity"):
        ring.open("resumes/a.pdf", bytes(blob))


def test_rotation_keeps_old_files_readable(monkeypatch):
    old = _keyring(monkeypatch, KEY_A).seal("resumes/a.pdf", CV)
    rotated = _keyring(monkeypatch, KEY_B, previous=f" {KEY_A} ,")
    assert rotated.open("resumes/a.pdf", old) == CV
    assert not rotated.is_current(old)
    assert rotated.is_current(rotated.seal("resumes/a.pdf", CV))


def test_an_unknown_key_is_a_clear_error(monkeypatch):
    blob = _keyring(monkeypatch, KEY_A).seal("resumes/a.pdf", CV)
    with pytest.raises(fs.StorageError, match="not configured"):
        _keyring(monkeypatch, KEY_B).open("resumes/a.pdf", blob)


def test_files_from_before_encryption_are_read_as_they_are(monkeypatch):
    ring = _keyring(monkeypatch, KEY_A)
    assert ring.open("resumes/a.pdf", CV) == CV
    assert not ring.is_current(CV)


def test_without_a_key_nothing_is_sealed(monkeypatch):
    ring = _keyring(monkeypatch)
    assert ring.current is None
    assert ring.seal("resumes/a.pdf", CV) == CV
    assert ring.is_current(CV)


@pytest.mark.parametrize("bad", ["%%%", base64.urlsafe_b64encode(b"short").decode()])
def test_a_malformed_key_is_refused(monkeypatch, bad):
    with pytest.raises(fs.StorageConfigurationError):
        _keyring(monkeypatch, bad)
    with pytest.raises(fs.StorageConfigurationError, match="PREVIOUS"):
        _keyring(monkeypatch, KEY_A, previous=bad)


# ---------------------------------------------------------------------------
# Local backend
# ---------------------------------------------------------------------------


def test_local_backend_operations(tmp_path, monkeypatch):
    storage = fs.FileStorage(fs.LocalBackend(tmp_path), _keyring(monkeypatch, KEY_A))
    storage.save("cv-drafts/a.pdf", CV)
    assert (tmp_path / "cv-drafts" / "a.pdf").read_bytes().startswith(fs.MAGIC)
    assert [key for key, _ in storage.keys("cv-drafts")] == ["cv-drafts/a.pdf"]

    storage.move("cv-drafts/a.pdf", "resumes/a.pdf")
    assert storage.load("resumes/a.pdf") == CV
    assert not storage.exists("cv-drafts/a.pdf")
    with pytest.raises(fs.StoredFileNotFoundError):
        storage.move("cv-drafts/a.pdf", "resumes/a.pdf")  # already confirmed
    with pytest.raises(ValueError):
        storage.move("resumes/a.pdf", "profile/b.pdf")  # a move keeps the name

    storage.delete("resumes/a.pdf")
    storage.delete("resumes/a.pdf")  # idempotent
    with pytest.raises(fs.StoredFileNotFoundError):
        storage.load("resumes/a.pdf")
    assert list(storage.keys("exports")) == []
    assert not any(p.name.startswith(".tmp-") for p in (tmp_path / "cv-drafts").iterdir())


@pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")
def test_local_backend_never_follows_a_symlink(tmp_path, monkeypatch):
    secret = tmp_path / "secret.txt"
    secret.write_bytes(b"outside")
    root = tmp_path / "uploads"
    (root / "resumes").mkdir(parents=True)
    (root / "resumes" / "link.pdf").symlink_to(secret)
    (root / "resumes" / "dir").symlink_to(tmp_path)
    storage = fs.FileStorage(fs.LocalBackend(root), _keyring(monkeypatch))
    with pytest.raises(fs.StoredFileNotFoundError):
        storage.load("resumes/link.pdf")
    with pytest.raises(fs.StoredFileNotFoundError):
        storage.delete("resumes/link.pdf")
    assert secret.exists()


# ---------------------------------------------------------------------------
# S3 backend (against an in-memory stand-in for the boto3 client)
# ---------------------------------------------------------------------------


class _Body:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def read(self) -> bytes:
        return self._data


def _missing(op: str) -> ClientError:
    return ClientError({"Error": {"Code": "NoSuchKey", "Message": "gone"}}, op)


class FakeS3:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.put_extra: dict = {}
        self.down = False

    def _check(self, op):
        if self.down:
            raise ClientError({"Error": {"Code": "503", "Message": "down"}}, op)

    def put_object(self, Bucket, Key, Body, ContentType, **extra):
        self._check("PutObject")
        self.objects[Key] = Body
        self.put_extra = extra

    def get_object(self, Bucket, Key):
        self._check("GetObject")
        if Key not in self.objects:
            raise _missing("GetObject")
        return {"Body": _Body(self.objects[Key])}

    def delete_object(self, Bucket, Key):
        self._check("DeleteObject")
        self.objects.pop(Key, None)

    def head_object(self, Bucket, Key):
        self._check("HeadObject")
        if Key not in self.objects:
            raise ClientError({"Error": {"Code": "404", "Message": "Not Found"}}, "HeadObject")

    def head_bucket(self, Bucket):
        self._check("HeadBucket")

    def copy_object(self, Bucket, Key, CopySource):
        self._check("CopyObject")
        if CopySource["Key"] not in self.objects:
            raise _missing("CopyObject")
        self.objects[Key] = self.objects[CopySource["Key"]]

    def get_paginator(self, name):
        fake = self

        class Paginator:
            def paginate(self, Bucket, Prefix):
                fake._check("ListObjectsV2")
                now = datetime.now(timezone.utc)
                yield {"Contents": [{"Key": k, "LastModified": now} for k in sorted(fake.objects) if k.startswith(Prefix)]}

        return Paginator()


@pytest.fixture
def s3(monkeypatch):
    monkeypatch.setattr(settings, "S3_BUCKET", "yollab-test")
    monkeypatch.setattr(settings, "S3_ENDPOINT_URL", "http://s3.invalid:8333")
    monkeypatch.setattr(settings, "S3_PREFIX", "/staging/")
    monkeypatch.setattr(settings, "S3_SERVER_SIDE_ENCRYPTION", "AES256")
    backend = fs.S3Backend()
    backend._client = FakeS3()
    return backend


def test_s3_backend_operations(s3, monkeypatch):
    storage = fs.FileStorage(s3, _keyring(monkeypatch, KEY_A))
    storage.save("cv-drafts/a.pdf", CV)
    assert set(s3._client.objects) == {"staging/cv-drafts/a.pdf"}
    assert s3._client.objects["staging/cv-drafts/a.pdf"].startswith(fs.MAGIC)
    assert s3._client.put_extra == {"ServerSideEncryption": "AES256"}
    assert [key for key, _ in storage.keys("cv-drafts")] == ["cv-drafts/a.pdf"]

    storage.move("cv-drafts/a.pdf", "resumes/a.pdf")
    assert storage.load("resumes/a.pdf") == CV
    assert storage.exists("resumes/a.pdf") and not storage.exists("cv-drafts/a.pdf")
    with pytest.raises(fs.StoredFileNotFoundError):
        storage.move("cv-drafts/a.pdf", "resumes/a.pdf")
    with pytest.raises(fs.StoredFileNotFoundError):
        storage.load("resumes/missing.pdf")
    storage.probe()

    s3._client.down = True
    for call in (lambda: storage.load("resumes/a.pdf"), lambda: storage.save("resumes/b.pdf", CV), storage.probe,
                 lambda: storage.exists("resumes/a.pdf"), lambda: list(storage.keys("resumes"))):
        with pytest.raises(fs.StorageError) as error:
            call()
        assert not isinstance(error.value, fs.StoredFileNotFoundError)
    storage.discard("resumes/a.pdf")  # best effort: logs, never raises


def test_s3_needs_a_bucket(monkeypatch):
    monkeypatch.setattr(settings, "S3_BUCKET", "")
    with pytest.raises(fs.StorageConfigurationError):
        fs.S3Backend()


def test_settings_pick_the_backend(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "STORAGE_BACKEND", "local")
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    assert fs.build_file_storage().backend.name == "local"
    monkeypatch.setattr(settings, "STORAGE_BACKEND", "s3")
    monkeypatch.setattr(settings, "S3_BUCKET", "b")
    assert fs.build_file_storage().backend.name == "s3"


# ---------------------------------------------------------------------------
# Maintenance CLI
# ---------------------------------------------------------------------------


def test_cli_encrypt_seals_old_files_and_reseals_after_rotation(tmp_path, monkeypatch, capsys):
    (tmp_path / "resumes").mkdir()
    (tmp_path / "resumes" / "old.pdf").write_bytes(CV)
    (tmp_path / "profile").mkdir()
    (tmp_path / "profile" / "x.png").write_bytes(b"\x89PNG")
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "STORAGE_BACKEND", "local")
    monkeypatch.setattr(settings, "FILE_ENCRYPTION_KEY", KEY_A)

    assert storage_cli.main(["encrypt", "--dry-run"]) == 0
    assert (tmp_path / "resumes" / "old.pdf").read_bytes() == CV
    assert storage_cli.main(["encrypt"]) == 0
    assert "sealed: 2" in capsys.readouterr().out
    sealed = (tmp_path / "resumes" / "old.pdf").read_bytes()
    assert sealed.startswith(fs.MAGIC) and b"Jane" not in sealed
    assert storage_cli.main(["encrypt"]) == 0
    assert "already: 2" in capsys.readouterr().out

    monkeypatch.setattr(settings, "FILE_ENCRYPTION_KEY", KEY_B)
    monkeypatch.setattr(settings, "FILE_ENCRYPTION_PREVIOUS_KEYS", KEY_A)
    assert storage_cli.main(["encrypt"]) == 0
    monkeypatch.setattr(settings, "FILE_ENCRYPTION_PREVIOUS_KEYS", "")
    assert fs.build_file_storage().load("resumes/old.pdf") == CV  # KEY_B alone opens it


def test_cli_encrypt_needs_a_key(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "STORAGE_BACKEND", "local")
    monkeypatch.setattr(settings, "FILE_ENCRYPTION_KEY", "")
    with pytest.raises(SystemExit):
        storage_cli.main(["encrypt"])


def test_cli_copy_moves_files_byte_for_byte(tmp_path, s3, monkeypatch):
    ring = _keyring(monkeypatch, KEY_A)
    local = fs.FileStorage(fs.LocalBackend(tmp_path), ring)
    target = fs.FileStorage(s3, ring)
    local.save("resumes/a.pdf", CV)
    local.save("exports/r.xlsx", b"xlsx")
    target.save("resumes/a.pdf", b"already there")

    counts = storage_cli.copy(local, target)

    assert counts == {"copied": 1, "skipped": 1, "failed": 0}
    assert s3._client.objects["staging/exports/r.xlsx"] == (tmp_path / "exports" / "r.xlsx").read_bytes()
    assert target.load("exports/r.xlsx") == b"xlsx"


# ---------------------------------------------------------------------------
# The app, end to end, with encryption on
# ---------------------------------------------------------------------------


def test_cv_is_ciphertext_on_disk_but_served_and_read_in_clear(
    encrypted, client, user, sample_job, application_factory
):
    from app.services.application_form import save_resume_file
    from app.services.resume_text import extract_resume_text

    key = save_resume_file("cv.txt", "text/plain", b"Jane Doe\nPython, FastAPI, 7 years")
    on_disk = (Path(settings.UPLOAD_DIR) / key).read_bytes()
    assert on_disk.startswith(fs.MAGIC) and b"FastAPI" not in on_disk

    assert "FastAPI" in extract_resume_text(key).text

    response = application_factory(sample_job["id"], payload={**APPLICATION_PAYLOAD, "resume_path": key})
    assert response.status_code == 201, response.text
    download = client.get(f"/api/applications/{response.json()['id']}/resume", headers=user["headers"])
    assert download.status_code == 200
    assert download.content == b"Jane Doe\nPython, FastAPI, 7 years"
    assert download.headers["cache-control"] == "private, no-store"


def test_a_tampered_cv_is_not_served(encrypted, client, user, sample_job, application_factory):
    from app.services.application_form import save_resume_file

    key = save_resume_file("cv.pdf", "application/pdf", CV)
    path = Path(settings.UPLOAD_DIR) / key
    blob = bytearray(path.read_bytes())
    blob[-1] ^= 1
    path.write_bytes(bytes(blob))

    response = application_factory(sample_job["id"], payload={**APPLICATION_PAYLOAD, "resume_path": key})
    download = client.get(f"/api/applications/{response.json()['id']}/resume", headers=user["headers"])
    assert download.status_code == 404
    assert b"Jane" not in download.content


def test_profile_images_are_sealed_and_served(encrypted, client):
    from app.services.profile import store_profile_image

    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    url = store_profile_image(png, "image/png")
    name = url.rsplit("/", 1)[1]
    assert (Path(settings.UPLOAD_DIR) / "profile" / name).read_bytes().startswith(fs.MAGIC)

    response = client.get(url)
    assert response.status_code == 200
    assert response.content == png
    assert response.headers["content-type"] == "image/png"
    assert response.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("name", ["missing0000000000000000000000000.png", f"{uuid4().hex}.png", "..%2F..%2Fetc%2Fpasswd", f"{uuid4().hex}.svg"])
def test_unknown_profile_images_are_404(client, name):
    assert client.get(f"/uploads/profile/{name}").status_code == 404


def test_cv_drafts_are_sealed_and_expire(encrypted):
    from app.services import cv_upload

    name = cv_upload.store_draft_file(CV, ".pdf")
    assert (Path(settings.UPLOAD_DIR) / "cv-drafts" / name).read_bytes().startswith(fs.MAGIC)
    assert cv_upload.sweep_expired_drafts(now=0) == 0
    assert cv_upload.sweep_expired_drafts(now=10**12) >= 1
    assert not encrypted.exists(f"cv-drafts/{name}")


class _Redis:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.keys: set[str] = set()

    def set(self, key, value, nx, ex):
        if self.fail:
            raise ConnectionError("redis down")
        if key in self.keys:
            return None
        self.keys.add(key)
        return True


def test_a_draft_is_claimed_once(monkeypatch):
    from app.services import cv_upload

    redis = _Redis()
    monkeypatch.setattr(cv_upload, "get_redis_client", lambda: redis)
    cv_upload._claim_draft("a.pdf")
    with pytest.raises(cv_upload.CVUploadError) as error:
        cv_upload._claim_draft("a.pdf")
    assert error.value.status_code == 410


def test_without_redis_only_local_storage_confirms(monkeypatch, s3):
    from app.services import cv_upload

    monkeypatch.setattr(cv_upload, "get_redis_client", lambda: _Redis(fail=True))
    cv_upload._claim_draft("a.pdf")  # local: the rename is the claim
    monkeypatch.setattr(cv_upload, "get_file_storage", lambda: fs.FileStorage(s3, fs.Keyring(None, {})))
    with pytest.raises(cv_upload.CVUploadError) as error:
        cv_upload._claim_draft("b.pdf")
    assert error.value.status_code == 503


def test_export_files_are_stored_by_name_only(encrypted, monkeypatch):
    from app.tasks import exports

    class Service:
        def __init__(self, *args) -> None:
            pass

        def export(self, **kwargs):
            return io.BytesIO(b"report"), "applications_report.xlsx", 1

    monkeypatch.setattr(exports, "ExportService", Service)
    result = exports.generate_export_task.run(
        resource="applications", filters=None, columns=None, format="xlsx",
        output_filename="../../etc/evil.xlsx",
    )
    assert result["status"] == "completed"
    assert result["filename"] == "evil.xlsx"
    assert encrypted.load("exports/evil.xlsx") == b"report"
    assert not (Path(settings.UPLOAD_DIR).parent / "etc").exists()
