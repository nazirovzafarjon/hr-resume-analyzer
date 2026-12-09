"""The text of a vacancy's requirement file: TXT, DOCX, PDF or an image.

HR attaches the file while creating a vacancy; its text goes into the AI
analysis next to what HR typed. Nothing is stored: the bytes are checked,
read and dropped, and HR reviews (and can correct) the text before it is
used.

* TXT and DOCX are read here, with the bounded readers CVs use.
* PDFs and images go to ``document_reader`` in a separate process with
  memory, CPU and time caps (PDFium and Tesseract are native code reading
  untrusted bytes). A scanned PDF or a photo is read by OCR there.

Every problem is a :class:`RequirementFileError` with a stable ``code`` the
CRM translates, an English ``message`` and the HTTP status to answer with.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

from app.services.resume_text import _extract_docx_text

logger = logging.getLogger(__name__)

MAX_FILE_BYTES = 10 * 1024 * 1024
#: Text handed back; leaves room in the 50 000-character analysis request for
#: what HR typed (the job description itself is capped at 20 000).
MAX_TEXT_CHARS = 20_000
#: Images with more pixels are refused before any decoder touches them.
MAX_IMAGE_PIXELS = 40_000_000
#: Seconds the reader process may take for one file (OCR of 5 scanned pages
#: included); below nginx's 90 s proxy timeout.
READER_TIMEOUT_SECONDS = 75
#: Readers one API process runs at once; OCR is CPU-heavy, so more wait.
MAX_CONCURRENT_READERS = 2

_READER = Path(__file__).with_name("document_reader.py")

#: suffix -> kind, and how each kind's bytes must start (checked, not trusted).
_SUFFIXES = {
    ".txt": "txt",
    ".docx": "docx",
    ".pdf": "pdf",
    ".png": "png",
    ".jpg": "jpeg",
    ".jpeg": "jpeg",
    ".webp": "webp",
}
_CONTENT_TYPES = {
    "text/plain": "txt",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/pdf": "pdf",
    "image/png": "png",
    "image/jpeg": "jpeg",
    "image/webp": "webp",
}
_SIGNATURES = {
    "docx": (b"PK\x03\x04",),
    "pdf": (b"%PDF-",),
    "png": (b"\x89PNG\r\n\x1a\n",),
    "jpeg": (b"\xff\xd8\xff",),
}
_LEGACY_DOC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

ALLOWED = "PDF, DOCX, TXT, PNG, JPG, WEBP"


class RequirementFileError(Exception):
    """A problem with the file, safe to show (``code`` is what the CRM translates)."""

    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class RequirementText:
    text: str
    kind: str
    #: True when the text was recognised in an image (it may contain errors).
    ocr: bool
    #: Pages in the file, and pages the text came from (PDF limits apply).
    pages: int
    pages_read: int
    #: True when the text was cut at ``MAX_TEXT_CHARS``.
    truncated: bool


# ---------------------------------------------------------------------------
# Checking the bytes
# ---------------------------------------------------------------------------


def check_file(filename: str, content_type: str, content: bytes) -> str:
    """The file's kind (``txt``, ``docx``, ``pdf``, ``png``, ``jpeg``, ``webp``).

    The name or the browser's content type picks the expected kind; the
    bytes must then really be that kind (a renamed program or HTML page is
    refused). Legacy ``.doc`` gets its own answer: it cannot be read.
    """
    if not content:
        raise RequirementFileError("empty", "The file is empty.")
    if len(content) > MAX_FILE_BYTES:
        raise RequirementFileError("too_large", "The file is larger than 10 MB.", 413)
    suffix = Path((filename or "").replace("\\", "/")).suffix.lower()
    if suffix == ".doc" or content.startswith(_LEGACY_DOC):
        raise RequirementFileError(
            "legacy_doc",
            "Old Word (.doc) files cannot be read. Save it as .docx or PDF and upload it again.",
            415,
        )
    kind = _SUFFIXES.get(suffix) or _CONTENT_TYPES.get((content_type or "").split(";")[0].strip().lower())
    if kind is None:
        raise RequirementFileError("unsupported", f"Unsupported file type. Allowed: {ALLOWED}.", 415)
    if not _looks_like(kind, content):
        raise RequirementFileError(
            "mismatch", f"The file's content does not match its type. Allowed: {ALLOWED}.", 415
        )
    return kind


def _looks_like(kind: str, content: bytes) -> bool:
    if kind == "txt":
        return b"\x00" not in content[:8192] or content.startswith((b"\xff\xfe", b"\xfe\xff"))
    if kind == "webp":
        return len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP"
    return content.startswith(_SIGNATURES[kind])


def image_size(kind: str, content: bytes) -> tuple[int, int] | None:
    """Width and height from the image header, or ``None`` when it is unreadable.

    Read from the header alone, so a small file that would decode into an
    enormous bitmap is refused before a decoder allocates it.
    """
    try:
        if kind == "png":
            if content[12:16] != b"IHDR":
                return None
            return struct.unpack(">II", content[16:24])
        if kind == "webp":
            return _webp_size(content)
        if kind == "jpeg":
            return _jpeg_size(content)
    except struct.error:
        return None
    return None


def _webp_size(content: bytes) -> tuple[int, int] | None:
    chunk = content[12:16]
    if chunk == b"VP8X":
        width = int.from_bytes(content[24:27], "little") + 1
        height = int.from_bytes(content[27:30], "little") + 1
        return width, height
    if chunk == b"VP8L":
        if content[20:21] != b"\x2f":
            return None
        bits = int.from_bytes(content[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if chunk == b"VP8 ":
        if content[23:26] != b"\x9d\x01\x2a":
            return None
        width, height = struct.unpack("<HH", content[26:30])
        return width & 0x3FFF, height & 0x3FFF
    return None


#: JPEG start-of-frame markers (they carry the image size).
_JPEG_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def _jpeg_size(content: bytes) -> tuple[int, int] | None:
    index = 2
    while index + 9 < len(content):
        if content[index] != 0xFF:
            return None
        marker = content[index + 1]
        if marker == 0xFF:  # fill byte
            index += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            index += 2
            continue
        length = struct.unpack(">H", content[index + 2 : index + 4])[0]
        if marker in _JPEG_SOF:
            height, width = struct.unpack(">HH", content[index + 5 : index + 9])
            return width, height
        if length < 2:
            return None
        index += 2 + length
    return None


# ---------------------------------------------------------------------------
# Reading the text
# ---------------------------------------------------------------------------


def _decode_text(content: bytes) -> str:
    """Plain text: UTF-8 (with or without BOM), UTF-16 with BOM, else Windows-1251.

    Windows-1251 is the legacy encoding of Uzbek and Russian documents, so it
    goes before the Western ones the CV reader tries.
    """
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        return content.decode("utf-16", errors="replace")
    for encoding in ("utf-8-sig", "cp1251"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("latin-1")


_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_BLANK_LINES = re.compile(r"\n{3,}")
_SPACES = re.compile(r"[ \t ]+")


def _tidy(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n")
    text = _CONTROL.sub("", text)
    lines = [_SPACES.sub(" ", line).strip() for line in text.split("\n")]
    return _BLANK_LINES.sub("\n\n", "\n".join(lines)).strip()


_reader_slots = threading.BoundedSemaphore(MAX_CONCURRENT_READERS)


def ocr_available() -> bool:
    return shutil.which("tesseract") is not None


def _run_reader(kind: str, content: bytes) -> dict:
    """Run ``document_reader`` on ``content`` in its own process group."""
    if not _reader_slots.acquire(blocking=False):
        raise RequirementFileError(
            "busy", "Other files are being read right now. Please try again in a few seconds.", 503
        )
    try:
        with tempfile.TemporaryDirectory(prefix="requirement-") as workdir:
            path = os.path.join(workdir, f"upload.{kind}")
            with open(path, "wb") as handle:
                handle.write(content)
            process = subprocess.Popen(
                [sys.executable, "-I", str(_READER), kind, path],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=workdir,
                env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": workdir},
                start_new_session=True,
            )
            try:
                stdout, stderr = process.communicate(timeout=READER_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate()
                logger.warning("Requirement file reader timed out: kind=%s size=%s", kind, len(content))
                raise RequirementFileError(
                    "timeout", "Reading this file took too long. Try a smaller file or fewer pages.", 422
                ) from None
    finally:
        _reader_slots.release()

    try:
        result = json.loads(stdout.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        result = None
    if not isinstance(result, dict):
        # Killed by a cap (memory, CPU) or crashed inside a native parser.
        logger.warning(
            "Requirement file reader failed: kind=%s code=%s stderr=%s",
            kind,
            process.returncode,
            stderr[-300:].decode("utf-8", errors="replace"),
        )
        raise RequirementFileError("unreadable", "This file could not be read. It may be damaged.")
    error = result.get("error")
    if error == "encrypted":
        raise RequirementFileError("encrypted", "This PDF is password-protected. Upload a copy without a password.")
    if error == "ocr_unavailable":
        logger.error("Tesseract is not installed: images and scanned PDFs cannot be read")
        raise RequirementFileError(
            "ocr_unavailable", "Reading text from images is not available right now.", 503
        )
    if error:
        raise RequirementFileError("unreadable", "This file could not be read. It may be damaged.")
    return result


def extract(filename: str, content_type: str, content: bytes) -> RequirementText:
    """Check ``content`` and return its text (see the module docstring)."""
    kind = check_file(filename, content_type, content)
    pages = pages_read = 1
    ocr = False
    if kind == "txt":
        text = _decode_text(content)
    elif kind == "docx":
        text = _extract_docx_text(content)
    else:
        if kind != "pdf":
            size = image_size(kind, content)
            if size is None:
                raise RequirementFileError("unreadable", "This image could not be read. It may be damaged.")
            if size[0] * size[1] > MAX_IMAGE_PIXELS:
                raise RequirementFileError(
                    "image_too_large", "The image is too large. Use one under 40 megapixels.", 413
                )
        result = _run_reader(kind, content)
        text = str(result.get("text", ""))
        ocr = bool(result.get("ocr"))
        pages = int(result.get("pages", 1))
        pages_read = int(result.get("pages_read", 1))

    text = _tidy(text)
    if not text:
        raise RequirementFileError(
            "no_text",
            "No text was found in this file."
            + (" If it is a photo, make sure the text is sharp and well lit." if ocr else ""),
        )
    truncated = len(text) > MAX_TEXT_CHARS
    return RequirementText(
        text=text[:MAX_TEXT_CHARS],
        kind=kind,
        ocr=ocr,
        pages=pages,
        pages_read=pages_read,
        truncated=truncated,
    )
