"""Locate a candidate's stored CV for the protected view/download endpoint.

Resumes live in file storage under ``resumes/`` with server-generated
names (see ``app.services.application_form.save_resume_file``), encrypted at
rest; they are decrypted in memory to be served. The stored ``resume_path``
is still treated as untrusted: only a ``resumes/<name>`` key with a
whitelisted extension is ever served, so ``..``, absolute paths, symlinks
out of the folder, profile images, ``.env`` or source files can never be
reached.

Ownership (the application's job belongs to the caller) is checked by the
router before this is called.
"""

import logging
import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import quote

from fastapi.responses import Response

from app.core.file_storage import StorageError, StoredFileNotFoundError, get_file_storage, validate_key
from app.models.application import Application

_RESUMES_DIR = "resumes"

#: Served content type per extension (same whitelist as uploads).
_MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain; charset=utf-8",
}

NO_RESUME = "No CV is available for this application."
FILE_MISSING = "The CV file could not be found."


class ResumeUnavailableError(Exception):
    """The application has no servable CV (safe message for the client)."""

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ResumeFile:
    #: The decrypted file.
    content: bytes
    media_type: str
    #: Friendly download name, e.g. "Jane Doe - CV.pdf" (never the stored name).
    filename: str


def resume_response(resume: ResumeFile, *, download: bool) -> Response:
    """The CV as an HTTP response: never cached, never sniffed."""
    kind = "attachment" if download else "inline"
    if resume.filename.isascii():
        disposition = f'{kind}; filename="{resume.filename}"'
    else:  # RFC 5987, as Starlette's FileResponse does it
        disposition = f"{kind}; filename*=utf-8''{quote(resume.filename)}"
    return Response(
        content=resume.content,
        media_type=resume.media_type,
        headers={
            "Content-Disposition": disposition,
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def _download_name(candidate_name: str, suffix: str) -> str:
    cleaned = re.sub(r"[^\w .-]+", "", candidate_name or "", flags=re.UNICODE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")[:80]
    return f"{cleaned or 'Candidate'} - CV{suffix}"


def get_resume_file(application: Application) -> ResumeFile:
    """Return the CV to serve for ``application``.

    Raises:
        ResumeUnavailableError: No CV recorded, an unsafe/unsupported stored
            path, or the file is gone from disk.
    """
    stored = (application.resume_path or "").strip()
    try:
        key = validate_key(stored)
    except ValueError:
        raise ResumeUnavailableError(NO_RESUME) from None

    relative = PurePosixPath(key)
    if relative.parent.name != _RESUMES_DIR:
        raise ResumeUnavailableError(NO_RESUME)

    suffix = relative.suffix.lower()
    media_type = _MEDIA_TYPES.get(suffix)
    if media_type is None:
        raise ResumeUnavailableError(NO_RESUME)

    try:
        content = get_file_storage().load(key)
    except StoredFileNotFoundError:
        raise ResumeUnavailableError(FILE_MISSING) from None
    except StorageError:
        logger.exception("Stored CV could not be read: application=%s", application.id)
        raise ResumeUnavailableError(FILE_MISSING) from None

    return ResumeFile(
        content=content,
        media_type=media_type,
        filename=_download_name(application.name, suffix),
    )
