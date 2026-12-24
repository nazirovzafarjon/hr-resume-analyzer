"""Best-effort plain-text extraction from stored resume files.

Resumes are stored exactly as the applicant uploaded them (PDF/DOC/DOCX/TXT):

* ``.txt``  — decoded directly (UTF-8, else Windows-1251 or 1252).
* ``.docx`` — a ZIP archive; paragraph text is read from ``word/document.xml``
  with the standard library only.
* ``.pdf``  — read by PDFium (``pypdfium2``) in ``document_reader``, a separate
  process with memory, CPU and time caps: the file is an untrusted upload
  parsed by native code. PDFium applies each font's Unicode map, so Russian
  and Uzbek (Latin and Cyrillic) CVs exported by Word or Google Docs come out
  as real text. A scan with almost no text layer has its first
  ``PDF_OCR_PAGES`` pages read by Tesseract.
* ``.doc``  — the legacy binary Word format cannot be parsed without a real
  parser; callers get a clear reason and continue without resume text.

Extraction never raises for a missing/corrupt/unsupported file: it returns a
:class:`ResumeText` describing what happened, so an analysis can still run on
the job requirements + application-form answers and the UI can tell HR that the
uploaded resume could not be read.
"""

import json
import logging
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

from app.core.file_storage import StorageError, StoredFileNotFoundError, get_file_storage, validate_key

logger = logging.getLogger(__name__)

#: Hard cap on decoded text (the AI prompt is capped separately).
MAX_EXTRACTED_CHARS = 200_000

#: Most the DOCX body may inflate to. A CV is far smaller; the cap stops a
#: small "zip bomb" file from inflating to gigabytes in the API process.
MAX_INFLATED_BYTES = 8 * 1024 * 1024
#: Stored files above this size are not read at all (uploads are capped at
#: 10 MB; this guards against anything else that ends up in the folder).
MAX_RESUME_FILE_BYTES = 20 * 1024 * 1024


@dataclass(frozen=True)
class ResumeText:
    """Result of a resume extraction attempt."""

    text: str = ""
    #: Human-readable reason why no text is available (never a stack trace).
    unavailable_reason: str | None = None
    #: True when the extracted text was cut at the length limit.
    truncated: bool = False

    @property
    def available(self) -> bool:
        """True when usable resume text was extracted."""
        return bool(self.text.strip())


def _storage_key(relative_path: str) -> str | None:
    """The storage key of a stored ``resumes/<file>`` reference, or ``None``.

    Anything that is not a plain ``<folder>/<server-generated name>`` key is
    refused (defence in depth: values come from our own database).
    """
    try:
        return validate_key(relative_path) if relative_path else None
    except ValueError:
        return None


#: Three high bytes in a row: a Cyrillic word. Western text has single accents.
_CYRILLIC_BYTES = re.compile(rb"[\xc0-\xff]{3}")


def _decode_text_file(content: bytes) -> str:
    """Plain text: UTF-8 (with or without BOM), UTF-16 with BOM, else the legacy
    Windows encoding: 1251 for Russian and Uzbek Cyrillic, 1252 for Western text."""
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        return content.decode("utf-16", errors="replace")
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        encoding = "cp1251" if _CYRILLIC_BYTES.search(content) else "cp1252"
        return content.decode(encoding, errors="replace")


_PDF_READER = Path(__file__).with_name("document_reader.py")
#: Seconds the reader process may take for one CV (OCR of a scan included).
PDF_READER_TIMEOUT_SECONDS = 60
#: Scanned pages read by OCR: a CV's first pages carry the name and the
#: experience, and OCR is the costly part.
PDF_OCR_PAGES = 2
#: Readers one process (API or worker) runs at once; more wait for a slot.
MAX_CONCURRENT_PDF_READERS = 2
_pdf_reader_slots = threading.BoundedSemaphore(MAX_CONCURRENT_PDF_READERS)

_PDF_DAMAGED = (
    "The uploaded resume PDF could not be read (it may be damaged); the "
    "analysis used the application answers only."
)
_PDF_ENCRYPTED = (
    "The uploaded resume PDF is password-protected and could not be read; "
    "the analysis used the application answers only."
)
_PDF_BUSY = (
    "The uploaded resume could not be read right now; the analysis used the "
    "application answers only."
)


def _run_pdf_reader(content: bytes) -> dict | None:
    """Run ``document_reader`` on the PDF ``content`` in its own process group.

    The (decrypted) bytes are written to a private temporary directory that
    is removed as soon as the reader is done.

    PDFium parses the untrusted bytes there under memory, CPU and time caps,
    with no settings or secrets in its environment. Returns the reader's JSON
    answer, ``{"error": "timeout"}`` when it was killed for taking too long,
    or ``None`` when it could not run or answered nothing usable (crash or a
    cap reached).
    """
    if not _pdf_reader_slots.acquire(timeout=PDF_READER_TIMEOUT_SECONDS):
        return {"error": "busy"}
    try:
        with tempfile.TemporaryDirectory(prefix="resume-") as workdir:
            path = Path(workdir) / "resume.pdf"
            path.write_bytes(content)
            process = subprocess.Popen(
                [sys.executable, "-I", str(_PDF_READER), "pdf", str(path), str(PDF_OCR_PAGES)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=workdir,
                env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": workdir},
                start_new_session=True,
            )
            try:
                stdout, stderr = process.communicate(timeout=PDF_READER_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate()
                logger.warning("Resume PDF reader timed out: size=%s", len(content))
                return {"error": "timeout"}
    except OSError:
        logger.exception("Resume PDF reader could not be started")
        return None
    finally:
        _pdf_reader_slots.release()

    try:
        result = json.loads(stdout.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        result = None
    if not isinstance(result, dict):
        logger.warning(
            "Resume PDF reader failed: code=%s stderr=%s",
            process.returncode,
            stderr[-300:].decode("utf-8", errors="replace"),
        )
        return None
    return result


def _extract_pdf_text(content: bytes) -> tuple[str, bool, str | None]:
    """``(text, truncated, reason)`` for a PDF CV; ``reason`` explains no text.

    PDFium reads the text with each font's Unicode map, so Cyrillic and
    Uzbek CVs exported by Word or Google Docs (embedded TrueType subsets)
    come out as real letters, whatever filters the streams use. A scan with
    almost no text layer has its first pages read by OCR.
    """
    result = _run_pdf_reader(content)
    if result is None:
        return "", False, _PDF_DAMAGED
    error = result.get("error")
    if error == "encrypted":
        return "", False, _PDF_ENCRYPTED
    if error in ("busy", "timeout"):
        return "", False, _PDF_BUSY
    if error in ("ocr_failed", "ocr_unavailable"):
        # A scan that could not be read by OCR: the "no readable text" reason.
        return "", False, None
    if error:
        return "", False, _PDF_DAMAGED
    text = result.get("text")
    if not isinstance(text, str):
        return "", False, _PDF_DAMAGED
    return text, bool(result.get("truncated")), None


#: One pass over the document: a text run, a tab / line break, or a paragraph's
#: end. No part can run past the next tag, so the time grows with the file's
#: size only: matching up to a closing tag that never comes was quadratic, and
#: a small crafted file froze the API process for hours.
_DOCX_TOKEN_RE = re.compile(
    rb"<w:t(?: [^<>]*)?>([^<]*)|(<w:(?:tab|br|cr)[ />])|(</w:p>)"
)


def _extract_docx_text(content: bytes) -> str:
    """Extract paragraph text from a DOCX (OOXML) file."""
    import html
    import io
    import zipfile

    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            # Streamed and capped: the declared size in the archive can lie.
            with archive.open("word/document.xml") as member:
                document = member.read(MAX_INFLATED_BYTES)
    except (zipfile.BadZipFile, KeyError, OSError, NotImplementedError, RuntimeError, ValueError, EOFError):
        return ""

    paragraphs: list[str] = []
    chunk: list[bytes] = []

    def end_paragraph() -> None:
        text = " ".join(html.unescape(b"".join(chunk).decode("utf-8", "replace")).split())
        chunk.clear()
        if text:
            paragraphs.append(text)

    for match in _DOCX_TOKEN_RE.finditer(document):
        run, space, paragraph_end = match.groups()
        if paragraph_end:
            end_paragraph()
        else:
            chunk.append(b" " if space else run)
    end_paragraph()
    return "\n".join(paragraphs)


def extract_resume_text(
    relative_path: str, *, max_chars: int = MAX_EXTRACTED_CHARS
) -> ResumeText:
    """Extract plain text from a stored resume file.

    Args:
        relative_path: Value stored in ``applications.resume_path`` (e.g.
            ``resumes/<hex>.pdf``).
        max_chars: Upper bound for the returned text.

    Returns:
        A :class:`ResumeText` with either the extracted text or a reason why no
        text is available. Never raises.
    """
    key = _storage_key(relative_path)
    if key is None:
        return ResumeText(
            unavailable_reason="No resume file is attached to this application."
        )

    suffix = Path(key).suffix.lower()
    if suffix == ".doc":
        return ResumeText(
            unavailable_reason=(
                "Legacy .doc (Word 97-2003) files cannot be read automatically; "
                "the analysis used the application answers only."
            )
        )

    if suffix not in (".txt", ".docx", ".pdf"):
        return ResumeText(
            unavailable_reason=(
                "Unsupported resume format; the analysis used the application "
                "answers only."
            )
        )

    try:
        content = get_file_storage().load(key)
    except StoredFileNotFoundError:
        return ResumeText(
            unavailable_reason="The uploaded resume file could not be found."
        )
    except StorageError:
        logger.exception("Resume file could not be read from storage")
        return ResumeText(
            unavailable_reason="The uploaded resume file could not be read."
        )
    if len(content) > MAX_RESUME_FILE_BYTES:
        return ResumeText(
            unavailable_reason=(
                "The uploaded resume file is too large to be read; the "
                "analysis used the application answers only."
            )
        )

    cut = False
    if suffix == ".txt":
        text = _decode_text_file(content)
    elif suffix == ".docx":
        text = _extract_docx_text(content)
    else:
        text, cut, reason = _extract_pdf_text(content)
        if reason:
            return ResumeText(unavailable_reason=reason)

    text = " ".join(text.split())
    truncated = cut or len(text) > max_chars
    if truncated:
        text = text[:max_chars]

    if not text.strip():
        return ResumeText(
            unavailable_reason=(
                "No readable text was found in the uploaded resume (it may be a "
                "scanned/image-only file); the analysis used the application "
                "answers only."
            )
        )
    return ResumeText(text=text, truncated=truncated)
