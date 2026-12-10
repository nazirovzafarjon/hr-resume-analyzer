"""Read the text of a PDF or an image, OCR included, in a process of its own.

``app.services.requirement_file`` runs this file as a separate, short-lived
process (``python -I document_reader.py <kind> <path> [<ocr pages>]``) for
every PDF or image HR uploads as a vacancy's requirement file, and
``app.services.resume_text`` does the same for every PDF CV. Everything that
parses the untrusted bytes in native code (PDFium, Tesseract and the image libraries
under it) happens here, so a malformed or hostile file can at worst crash or
stall this process, never the API that started it:

* memory, CPU time, file size and core dumps are capped first thing, before
  any parser is loaded (Tesseract inherits the caps);
* the parent kills the whole process group when its time is up;
* only the standard library and ``pypdfium2`` are imported: no settings,
  secrets or database connection exist in this process.

PDFs are read as text first (PDFium knows the fonts' Unicode maps). A PDF
with almost no text is a scan: its first pages are rendered as grayscale
images and read by Tesseract, like an uploaded photo or screenshot. The
optional third argument caps how many scanned pages are read that way
(``0`` turns OCR off); the default is ``MAX_OCR_PAGES``.

Output, one JSON object on stdout:

* success, exit code 0: ``{"text": str, "pages": int, "pages_read": int, "ocr": bool}``
  (a text PDF adds ``"truncated": bool``: pages or characters were left out)
* a known problem, exit code 2: ``{"error": "<code>"}`` with a code from
  ``ERRORS``
"""

from __future__ import annotations

import json
import os
import resource
import subprocess
import sys
import tempfile

#: Caps for this process and the Tesseract it starts.
MEMORY_LIMIT_BYTES = 1536 * 1024 * 1024
CPU_LIMIT_SECONDS = 90
FILE_SIZE_LIMIT_BYTES = 64 * 1024 * 1024

#: Pages whose text is read from a text PDF, and pages read by OCR from a scan.
MAX_TEXT_PAGES = 30
MAX_OCR_PAGES = 5
#: Most characters of text kept from a PDF: one page can hold megabytes of
#: tiny text, and the callers keep far less than this.
MAX_TEXT_CHARS = 400_000
#: Fewer letters than this in the whole PDF means it is a scan.
MIN_TEXT_LETTERS = 40
#: Rendering for OCR: 200 dpi, the longest side at most this many pixels.
OCR_DPI = 200
MAX_RENDER_SIDE = 4000
#: Seconds Tesseract may spend on one page or image.
TESSERACT_TIMEOUT_SECONDS = 40
#: Uzbek (Latin and Cyrillic), Russian and English: the languages vacancies
#: here are written in, often mixed in one text.
TESSERACT_LANGUAGES = "uzb+uzb_cyrl+rus+eng"

KINDS = ("pdf", "png", "jpeg", "webp")
ERRORS = ("encrypted", "unreadable", "ocr_failed", "ocr_unavailable")


class ReadError(Exception):
    """A problem with the file the caller explains to the user (``ERRORS``)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _limit_resources() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT_BYTES, MEMORY_LIMIT_BYTES))
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_LIMIT_SECONDS, CPU_LIMIT_SECONDS))
    resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_SIZE_LIMIT_BYTES, FILE_SIZE_LIMIT_BYTES))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def _letters(text: str) -> int:
    return sum(1 for ch in text if ch.isalpha())


def ocr_image(path: str) -> str:
    """Text Tesseract reads from one image file."""
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        # One thread: the API caps how many readers run at once instead.
        "OMP_THREAD_LIMIT": "1",
    }
    try:
        result = subprocess.run(
            ["tesseract", path, "stdout", "-l", TESSERACT_LANGUAGES, "--psm", "3"],
            capture_output=True,
            timeout=TESSERACT_TIMEOUT_SECONDS,
            env=env,
            check=False,
        )
    except FileNotFoundError as exc:
        raise ReadError("ocr_unavailable") from exc
    except subprocess.TimeoutExpired as exc:
        raise ReadError("ocr_failed") from exc
    if result.returncode != 0:
        raise ReadError("ocr_failed")
    return result.stdout.decode("utf-8", errors="replace")


def _write_pgm(bitmap, path: str) -> None:
    """Save a one-channel PDFium bitmap as binary PGM (Tesseract reads it)."""
    width, height, stride = bitmap.width, bitmap.height, bitmap.stride
    data = memoryview(bitmap.buffer).cast("B")
    with open(path, "wb") as out:
        out.write(f"P5\n{width} {height}\n255\n".encode("ascii"))
        if stride == width:
            out.write(data[: width * height])
        else:
            for row in range(height):
                out.write(data[row * stride : row * stride + width])


def read_pdf(path: str, workdir: str, ocr_pages: int = MAX_OCR_PAGES) -> dict:
    import pypdfium2 as pdfium

    try:
        document = pdfium.PdfDocument(path)
    except pdfium.PdfiumError as exc:
        raise ReadError("encrypted" if "password" in str(exc).lower() else "unreadable") from exc
    try:
        pages = len(document)
        texts = []
        kept = 0
        for index in range(min(pages, MAX_TEXT_PAGES)):
            page = document[index]
            part = page.get_textpage().get_text_bounded()[: MAX_TEXT_CHARS - kept]
            texts.append(part)
            kept += len(part)
            if kept >= MAX_TEXT_CHARS:
                break
        text = "\n\n".join(part.strip() for part in texts if part.strip())
        if _letters(text) >= MIN_TEXT_LETTERS or ocr_pages <= 0:
            return {
                "text": text,
                "pages": pages,
                "pages_read": len(texts),
                "ocr": False,
                "truncated": kept >= MAX_TEXT_CHARS or len(texts) < pages,
            }

        ocr_texts = []
        for index in range(min(pages, ocr_pages, MAX_OCR_PAGES)):
            page = document[index]
            width, height = page.get_size()
            scale = OCR_DPI / 72
            longest = max(width, height) * scale
            if longest > MAX_RENDER_SIDE:
                scale *= MAX_RENDER_SIDE / longest
            bitmap = page.render(scale=scale, grayscale=True)
            image_path = os.path.join(workdir, f"page-{index + 1}.pgm")
            _write_pgm(bitmap, image_path)
            ocr_texts.append(ocr_image(image_path).strip())
            os.remove(image_path)
        text = "\n\n".join(part for part in ocr_texts if part)
        return {"text": text, "pages": pages, "pages_read": len(ocr_texts), "ocr": True}
    finally:
        document.close()


def read_image(path: str) -> dict:
    return {"text": ocr_image(path), "pages": 1, "pages_read": 1, "ocr": True}


def main(argv: list[str]) -> int:
    _limit_resources()
    if len(argv) not in (3, 4) or argv[1] not in KINDS:
        print(json.dumps({"error": "unreadable"}))
        return 2
    kind, path = argv[1], argv[2]
    ocr_pages = MAX_OCR_PAGES
    if len(argv) == 4:
        if not argv[3].isdigit():
            print(json.dumps({"error": "unreadable"}))
            return 2
        ocr_pages = int(argv[3])
    try:
        with tempfile.TemporaryDirectory(prefix="reader-") as workdir:
            result = read_pdf(path, workdir, ocr_pages) if kind == "pdf" else read_image(path)
    except ReadError as exc:
        print(json.dumps({"error": exc.code}))
        return 2
    except MemoryError:
        print(json.dumps({"error": "unreadable"}))
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
