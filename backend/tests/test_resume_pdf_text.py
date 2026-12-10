"""PDF CVs are read by PDFium in a capped reader process (``resume_text``).

The hand-written regex parser this replaced turned embedded-TrueType text
(how Word and Google Docs export PDFs) into control bytes, so Russian and
Uzbek CVs reached the AI as garbage, and read nothing from streams with an
``[/ASCII85Decode /FlateDecode]`` filter chain (reportlab's default).
"""

import io
import time
import uuid
import zlib
from pathlib import Path

import pytest

from app.core.config import settings
from app.services import resume_text
from tests.test_requirement_file import (
    VACANCY,
    _pdf,
    _render_gray,
    _scanned_pdf,
    _stream,
    _text_pdf,
    needs_tesseract,
)

DEJAVU = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
needs_dejavu = pytest.mark.skipif(not DEJAVU.is_file(), reason="DejaVu Sans is not installed")

RUSSIAN = "Мария Иванова — Python разработчик, опыт 5 лет"
UZBEK_LATIN = "Oʻzbekiston, Toshkent: dasturchi oʻrinbosari, gʻalaba"
UZBEK_CYRILLIC = "Ўзбекистон, Тошкент: дастурчи, Ғайрат Қодиров, Ҳамза"


def _store(content: bytes, suffix: str = ".pdf") -> str:
    """Save ``content`` as a resume upload and return its stored reference."""
    name = f"resumes/{uuid.uuid4().hex}{suffix}"
    target = Path(settings.UPLOAD_DIR) / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return name


def _reportlab_pdf(pages: list[list[str]], *, font: str = "Helvetica", **canvas_options) -> bytes:
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, **canvas_options)
    for lines in pages:
        pdf.setFont(font, 12)
        for row, line in enumerate(lines):
            pdf.drawString(50, 780 - row * 20, line)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def _ttf_pdf(lines: list[str]) -> bytes:
    """Text in an embedded TrueType subset, the way Word and Google Docs export."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    pdfmetrics.registerFont(TTFont("DejaVuSans", str(DEJAVU)))
    return _reportlab_pdf([lines], font="DejaVuSans")


# --- Real text comes out as real letters ---------------------------------------------------


@needs_dejavu
def test_embedded_truetype_russian_and_uzbek_text_is_read():
    content = _ttf_pdf([RUSSIAN, UZBEK_LATIN, UZBEK_CYRILLIC])
    assert b"FontFile2" in content  # the font really is an embedded TrueType subset

    result = resume_text.extract_resume_text(_store(content))

    assert result.available and result.unavailable_reason is None
    for line in (RUSSIAN, UZBEK_LATIN, UZBEK_CYRILLIC):
        assert line in result.text
    assert not any(ord(ch) < 32 for ch in result.text)


def test_ascii85_and_flate_streams_are_read():
    content = _reportlab_pdf([["Aziz Karimov", "Senior Python developer, FastAPI, PostgreSQL"]])
    assert b"/ASCII85Decode" in content and b"/FlateDecode" in content

    result = resume_text.extract_resume_text(_store(content))

    assert result.text == "Aziz Karimov Senior Python developer, FastAPI, PostgreSQL"


def test_a_plain_text_pdf_is_read():
    result = resume_text.extract_resume_text(_store(_text_pdf(VACANCY)))
    assert result.text == " ".join(VACANCY)
    assert result.truncated is False


def test_the_text_is_cut_at_max_chars():
    result = resume_text.extract_resume_text(_store(_text_pdf(VACANCY)), max_chars=20)
    assert result.text == " ".join(VACANCY)[:20]
    assert result.truncated is True


# --- Scans and PDFs without text -------------------------------------------------------------


def test_a_pdf_without_text_has_the_no_text_reason():
    blank = _pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R >>",
            _stream(b""),
        ]
    )
    result = resume_text.extract_resume_text(_store(blank))
    assert not result.available
    assert "No readable text" in result.unavailable_reason


@needs_tesseract
def test_a_scanned_cv_is_read_by_ocr():
    width, height, pixels = _render_gray(_text_pdf(VACANCY))
    result = resume_text.extract_resume_text(_store(_scanned_pdf(width, height, pixels)))
    assert result.available
    assert "Django" in result.text


# --- Hostile and broken files never raise ----------------------------------------------------


@pytest.mark.parametrize(
    "content",
    [
        b"%PDF-1.4\n%%EOF\n",
        b"%PDF-1.4\n" + b"\x00garbage" * 500,
        b"MZ\x90\x00 not a pdf at all",
        b"",
    ],
)
def test_a_corrupt_pdf_has_a_reason_and_no_text(content):
    result = resume_text.extract_resume_text(_store(content))
    assert not result.available
    assert result.unavailable_reason


def test_a_password_protected_pdf_says_so():
    content = _reportlab_pdf([["Aziz Karimov"]], encrypt="secret")
    result = resume_text.extract_resume_text(_store(content))
    assert not result.available
    assert "password-protected" in result.unavailable_reason


def test_a_compression_bomb_stays_within_the_caps():
    zeros = zlib.compress(b" " * (64 * 1024 * 1024), 9)
    bomb = _pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R >>",
            _stream(zeros, b"/Filter /FlateDecode "),
        ]
    )
    started = time.monotonic()
    result = resume_text.extract_resume_text(_store(bomb))
    assert not result.available
    assert time.monotonic() - started < 30


def test_only_the_first_pages_of_a_huge_pdf_are_read():
    pages = [[f"Page number {n} of the CV"] for n in range(1, 41)]
    result = resume_text.extract_resume_text(_store(_reportlab_pdf(pages)))
    assert "Page number 30 of" in result.text
    assert "Page number 31 of" not in result.text
    assert result.truncated is True


def test_an_oversized_file_is_not_read(monkeypatch):
    monkeypatch.setattr(resume_text, "MAX_RESUME_FILE_BYTES", 100)
    monkeypatch.setattr(resume_text, "_run_pdf_reader", lambda path: pytest.fail("must not be read"))
    result = resume_text.extract_resume_text(_store(_text_pdf(VACANCY)))
    assert "too large" in result.unavailable_reason


def _fake_reader(tmp_path, monkeypatch, body: str) -> None:
    script = tmp_path / "reader.py"
    script.write_text(body, encoding="utf-8")
    monkeypatch.setattr(resume_text, "_PDF_READER", script)


@pytest.mark.parametrize("output", ["Segmentation fault", "[1, 2]", '{"text": 5}', '{"error": "unreadable"}'])
def test_a_crashed_or_confused_reader_is_a_reason(tmp_path, monkeypatch, output):
    _fake_reader(tmp_path, monkeypatch, f"print({output!r})")
    result = resume_text.extract_resume_text(_store(b"%PDF-1.7 whatever"))
    assert not result.available
    assert "could not be read" in result.unavailable_reason


def test_a_stuck_reader_is_killed(tmp_path, monkeypatch):
    _fake_reader(tmp_path, monkeypatch, "import time\ntime.sleep(30)\n")
    monkeypatch.setattr(resume_text, "PDF_READER_TIMEOUT_SECONDS", 1)
    started = time.monotonic()
    result = resume_text.extract_resume_text(_store(b"%PDF-1.7 whatever"))
    assert time.monotonic() - started < 10
    assert "could not be read right now" in result.unavailable_reason


def test_the_reader_gets_no_secrets_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "do-not-leak")
    _fake_reader(
        tmp_path,
        monkeypatch,
        "import json, os\nprint(json.dumps({'text': ' '.join(sorted(os.environ))}))\n",
    )
    result = resume_text.extract_resume_text(_store(b"%PDF-1.7 whatever"))
    assert "SECRET_KEY" not in result.text
    assert "PATH" in result.text
