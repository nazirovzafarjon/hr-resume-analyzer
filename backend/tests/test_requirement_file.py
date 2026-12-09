"""A vacancy's requirement file: TXT, DOCX, PDF and images (OCR) read into text."""

import io
import shutil
import struct
import sys
import textwrap
import zipfile
import zlib

import pytest

from app.routers import jobs as jobs_router
from app.services import requirement_file as rf
from tests.test_telegram_linking import _register_candidate

URL = "/api/jobs/requirement-file"

needs_tesseract = pytest.mark.skipif(shutil.which("tesseract") is None, reason="Tesseract is not installed")


@pytest.fixture(autouse=True)
def _fresh_limits():
    jobs_router.reset_rate_limits()
    yield
    jobs_router.reset_rate_limits()


# --- Building test files ------------------------------------------------------------------


def _pdf(objects: list[bytes]) -> bytes:
    """A PDF from numbered object bodies, with a correct cross-reference table."""
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % number + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for offset in offsets:
        out.write(b"%010d 00000 n \n" % offset)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref))
    return out.getvalue()


def _stream(data: bytes, extra: bytes = b"") -> bytes:
    return b"<< /Length %d %s>>\nstream\n" % (len(data), extra) + data + b"\nendstream"


def _text_pdf(lines: list[str], size: int = 28) -> bytes:
    """One A4 page with ``lines`` in Helvetica (real text, not a picture)."""
    content = b"BT /F1 %d Tf 50 780 Td %d TL\n" % (size, size + 10)
    for line in lines:
        content += b"(" + line.encode("latin-1") + b") Tj T*\n"
    content += b"ET"
    return _pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
            _stream(content),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        ]
    )


def _render_gray(pdf: bytes, scale: float = 200 / 72) -> tuple[int, int, bytes]:
    """The first page of ``pdf`` as 8-bit grayscale pixels (a "photo" of it)."""
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(pdf)
    try:
        bitmap = document[0].render(scale=scale, grayscale=True)
        width, height, stride = bitmap.width, bitmap.height, bitmap.stride
        data = bytes(bitmap.buffer)
        rows = b"".join(data[row * stride : row * stride + width] for row in range(height))
        return width, height, rows
    finally:
        document.close()


def _png(width: int, height: int, pixels: bytes) -> bytes:
    """A grayscale PNG (no filtering) from raw 8-bit pixels."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    raw = b"".join(b"\x00" + pixels[row * width : (row + 1) * width] for row in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def _scanned_pdf(width: int, height: int, pixels: bytes) -> bytes:
    """A PDF whose only page is a picture: what a scanner produces."""
    image = _stream(
        zlib.compress(pixels),
        b"/Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceGray "
        b"/BitsPerComponent 8 /Filter /FlateDecode " % (width, height),
    )
    page_w, page_h = width * 72 // 200, height * 72 // 200
    return _pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] "
            b"/Resources << /XObject << /Im0 5 0 R >> >> /Contents 4 0 R >>" % (page_w, page_h),
            _stream(b"q %d 0 0 %d 0 0 cm /Im0 Do Q" % (page_w, page_h)),
            image,
        ]
    )


def _docx(paragraphs: list[str]) -> bytes:
    body = "".join(f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body>{body}</w:body></w:document>",
        )
    return buffer.getvalue()


VACANCY = ["Senior Python Developer", "Required: Django, PostgreSQL", "Experience: 3 years"]


# --- Checking the file --------------------------------------------------------------------


@pytest.mark.parametrize(
    "name, content, code, status",
    [
        ("a.txt", b"", "empty", 422),
        ("a.pdf", b"%PDF-" + b"x" * rf.MAX_FILE_BYTES, "too_large", 413),
        ("old.doc", b"anything", "legacy_doc", 415),
        ("renamed.pdf", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1rest", "legacy_doc", 415),
        ("tool.exe", b"MZ\x90\x00", "unsupported", 415),
        ("page.pdf", b"<html><script>alert(1)</script></html>", "mismatch", 415),
        ("photo.png", b"\xff\xd8\xff\xe0jpeg bytes", "mismatch", 415),
        ("binary.txt", b"abc\x00\x01\x02", "mismatch", 415),
        ("fake.webp", b"RIFF\x00\x00\x00\x00WAVEfmt ", "mismatch", 415),
        ("notes", b"no suffix and no type", "unsupported", 415),
    ],
)
def test_bad_files_are_refused_with_a_code(name, content, code, status):
    with pytest.raises(rf.RequirementFileError) as caught:
        rf.check_file(name, "", content)
    assert (caught.value.code, caught.value.status_code) == (code, status)


def test_the_content_type_picks_the_kind_when_the_name_has_no_suffix():
    assert rf.check_file("blob", "application/pdf; charset=binary", b"%PDF-1.7") == "pdf"
    assert rf.check_file("C:\\Users\\hr\\vacancy.JPEG", "", b"\xff\xd8\xff\xdb") == "jpeg"


def test_image_sizes_are_read_from_the_header_only():
    png = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\x0dIHDR" + struct.pack(">II", 1200, 900) + b"\x08\x00\x00\x00\x00"
    assert rf.image_size("png", png) == (1200, 900)
    jpeg = b"\xff\xd8" + b"\xff\xe0\x00\x04ab" + b"\xff\xc0\x00\x11\x08" + struct.pack(">HH", 600, 800) + b"\x03" * 12
    assert rf.image_size("jpeg", jpeg) == (800, 600)
    vp8x = b"RIFF\x00\x00\x00\x00WEBPVP8X" + b"\x0a\x00\x00\x00\x00\x00\x00\x00" + (639).to_bytes(3, "little") + (479).to_bytes(3, "little")
    assert rf.image_size("webp", vp8x) == (640, 480)
    bits = (100 - 1) | ((50 - 1) << 14)
    vp8l = b"RIFF\x00\x00\x00\x00WEBPVP8L" + b"\x00\x00\x00\x00\x2f" + bits.to_bytes(4, "little")
    assert rf.image_size("webp", vp8l) == (100, 50)
    vp8 = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 4 + b"\x00\x00\x00\x9d\x01\x2a" + struct.pack("<HH", 320, 240)
    assert rf.image_size("webp", vp8) == (320, 240)
    assert rf.image_size("jpeg", b"\xff\xd8\x00garbage") is None
    assert rf.image_size("png", b"\x89PNG\r\n\x1a\nshort") is None


def test_an_image_bomb_is_refused_before_any_decoder_runs(monkeypatch):
    monkeypatch.setattr(rf, "_run_reader", lambda *args: pytest.fail("the reader must not run"))
    header = b"\x00\x00\x00\x0dIHDR" + struct.pack(">II", 100_000, 100_000) + b"\x08\x00\x00\x00\x00"
    with pytest.raises(rf.RequirementFileError) as caught:
        rf.extract("bomb.png", "image/png", b"\x89PNG\r\n\x1a\n" + header + b"\x00" * 64)
    assert (caught.value.code, caught.value.status_code) == ("image_too_large", 413)


def test_an_image_without_a_readable_header_is_refused(monkeypatch):
    monkeypatch.setattr(rf, "_run_reader", lambda *args: pytest.fail("the reader must not run"))
    with pytest.raises(rf.RequirementFileError) as caught:
        rf.extract("x.jpg", "", b"\xff\xd8\xff\x00broken")
    assert caught.value.code == "unreadable"


# --- Text and Word files (read in the API process) ----------------------------------------


@pytest.mark.parametrize(
    "content",
    [
        "Талаблар: Python, 3 йил тажриба".encode("utf-8"),
        "Talablar: Python".encode("utf-8-sig"),
        "Требования: Python, опыт 3 года".encode("cp1251"),
        "Talablar: Python".encode("utf-16"),
    ],
)
def test_plain_text_in_common_encodings(content):
    text = rf.extract("req.txt", "text/plain", content).text
    assert "Python" in text and "\ufffd" not in text


def test_cp1251_cyrillic_is_not_mistaken_for_western_text():
    assert rf.extract("req.txt", "", "Опыт работы".encode("cp1251")).text == "Опыт работы"


def test_word_documents_are_read():
    result = rf.extract("vacancy.docx", "", _docx(VACANCY + ["Ish joyi: Toshkent &amp; masofaviy"]))
    assert result.text.splitlines() == VACANCY + ["Ish joyi: Toshkent & masofaviy"]
    assert (result.kind, result.ocr) == ("docx", False)


def test_a_broken_word_file_has_no_text():
    with pytest.raises(rf.RequirementFileError) as caught:
        rf.extract("vacancy.docx", "", b"PK\x03\x04 not really a zip")
    assert caught.value.code == "no_text"


def test_text_is_tidied_and_capped():
    messy = "Line\x07 one\r\n\r\n\r\n\r\n   two\t\twords   \x00\n" + "x" * (rf.MAX_TEXT_CHARS + 50)
    result = rf.extract("req.txt", "", messy.encode("utf-8").replace(b"\x00", b""))
    assert result.text.startswith("Line one\n\ntwo words\n")
    assert len(result.text) == rf.MAX_TEXT_CHARS and result.truncated


# --- PDFs and images (the separate reader process) ----------------------------------------


def test_a_text_pdf_is_read_without_ocr():
    result = rf.extract("vacancy.pdf", "application/pdf", _text_pdf(VACANCY))
    assert result.text.splitlines() == VACANCY
    assert (result.kind, result.ocr, result.pages, result.pages_read) == ("pdf", False, 1, 1)


def test_a_damaged_pdf_is_unreadable():
    with pytest.raises(rf.RequirementFileError) as caught:
        rf.extract("broken.pdf", "", b"%PDF-1.4\n" + b"\x00garbage" * 50)
    assert caught.value.code == "unreadable"


@needs_tesseract
def test_a_photo_of_a_vacancy_is_read_by_ocr():
    width, height, pixels = _render_gray(_text_pdf(VACANCY))
    result = rf.extract("photo.png", "image/png", _png(width, height, pixels))
    assert result.ocr and result.kind == "png"
    assert "Python Developer" in result.text and "PostgreSQL" in result.text


@needs_tesseract
def test_a_scanned_pdf_falls_back_to_ocr():
    width, height, pixels = _render_gray(_text_pdf(VACANCY))
    result = rf.extract("scan.pdf", "", _scanned_pdf(width, height, pixels))
    assert result.ocr and result.kind == "pdf"
    assert "Django" in result.text


@needs_tesseract
def test_a_blank_photo_has_no_text():
    with pytest.raises(rf.RequirementFileError) as caught:
        rf.extract("blank.png", "", _png(400, 300, b"\xff" * 400 * 300))
    assert caught.value.code == "no_text"
    assert "sharp" in caught.value.message


def _fake_reader(tmp_path, monkeypatch, body: str) -> None:
    script = tmp_path / "reader.py"
    script.write_text(textwrap.dedent(body), encoding="utf-8")
    monkeypatch.setattr(rf, "_READER", script)


@pytest.mark.parametrize(
    "output, code, status",
    [
        ('{"error": "encrypted"}', "encrypted", 422),
        ('{"error": "unreadable"}', "unreadable", 422),
        ('{"error": "ocr_failed"}', "unreadable", 422),
        ('{"error": "ocr_unavailable"}', "ocr_unavailable", 503),
        ("Segmentation fault", "unreadable", 422),
        ("[1, 2]", "unreadable", 422),
    ],
)
def test_reader_answers_become_clear_errors(tmp_path, monkeypatch, output, code, status):
    _fake_reader(tmp_path, monkeypatch, f"print({output!r})")
    with pytest.raises(rf.RequirementFileError) as caught:
        rf.extract("scan.pdf", "", b"%PDF-1.7 whatever")
    assert (caught.value.code, caught.value.status_code) == (code, status)


def test_a_stuck_reader_is_killed(tmp_path, monkeypatch):
    _fake_reader(tmp_path, monkeypatch, "import time\ntime.sleep(30)\n")
    monkeypatch.setattr(rf, "READER_TIMEOUT_SECONDS", 1)
    with pytest.raises(rf.RequirementFileError) as caught:
        rf.extract("scan.pdf", "", b"%PDF-1.7 whatever")
    assert caught.value.code == "timeout"


def test_the_reader_gets_no_secrets_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "must-not-leak")
    _fake_reader(
        tmp_path,
        monkeypatch,
        """
        import json, os
        print(json.dumps({"text": " ".join(sorted(os.environ)), "pages": 1, "pages_read": 1, "ocr": False}))
        """,
    )
    names = rf.extract("x.pdf", "", b"%PDF-1.7").text.split()
    assert "SECRET_KEY" not in names and set(names) <= {"PATH", "HOME", "LC_CTYPE"}


def test_only_a_few_readers_run_at_once(monkeypatch):
    held = [rf._reader_slots.acquire(blocking=False) for _ in range(rf.MAX_CONCURRENT_READERS)]
    try:
        assert all(held)
        with pytest.raises(rf.RequirementFileError) as caught:
            rf.extract("scan.pdf", "", b"%PDF-1.7")
        assert (caught.value.code, caught.value.status_code) == ("busy", 503)
    finally:
        for _ in held:
            rf._reader_slots.release()


# --- The endpoint ---------------------------------------------------------------------------


def _upload(client, headers, name, content, content_type="application/octet-stream"):
    return client.post(URL, files={"file": (name, content, content_type)}, headers=headers)


def test_the_endpoint_returns_the_text(client, user):
    response = _upload(client, user["headers"], "../../etc/vacancy.pdf", _text_pdf(VACANCY), "application/pdf")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["text"].splitlines() == VACANCY
    assert body["file_name"] == "vacancy.pdf"
    assert (body["kind"], body["ocr"], body["truncated"]) == ("pdf", False, False)


def test_errors_carry_a_code_for_the_crm(client, user):
    response = _upload(client, user["headers"], "old.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
    assert response.status_code == 415
    assert response.json()["code"] == "legacy_doc" and ".docx" in response.json()["detail"]


def test_busy_readers_ask_the_client_to_retry(client, user, monkeypatch):
    def busy(*args):
        raise rf.RequirementFileError("busy", "Busy.", 503)

    monkeypatch.setattr(rf, "extract", busy)
    response = _upload(client, user["headers"], "a.pdf", b"%PDF-1.7")
    assert response.status_code == 503 and response.headers["Retry-After"] == "5"
    assert response.json()["code"] == "busy"


def test_only_signed_in_hr_users_can_upload(client):
    assert _upload(client, {}, "a.txt", b"text").status_code == 401
    candidate = _register_candidate(client, "jane@example.com")
    assert _upload(client, candidate["headers"], "a.txt", b"text").status_code in (401, 403)


def test_uploads_are_rate_limited(client, user):
    for _ in range(jobs_router.REQUIREMENT_FILES_PER_MINUTE):
        assert _upload(client, user["headers"], "a.txt", b"Python").status_code == 200
    response = _upload(client, user["headers"], "a.txt", b"Python")
    assert response.status_code == 429 and int(response.headers["Retry-After"]) >= 1


def test_the_reader_script_refuses_unknown_kinds(tmp_path):
    import subprocess

    target = tmp_path / "x.bin"
    target.write_bytes(b"data")
    result = subprocess.run(
        [sys.executable, "-I", str(rf._READER), "exe", str(target)], capture_output=True, timeout=30
    )
    assert result.returncode == 2 and b'"unreadable"' in result.stdout
