"""Edge cases when GitHub Actions logs arrive as plain text, empty, or a broken zip."""

from __future__ import annotations

import io
import zipfile

from app.webhooks import extract_logs_from_zip


def test_empty_bytes_give_empty_logs() -> None:
    assert extract_logs_from_zip(b"") == ""


def test_plain_text_logs_are_returned_as_text() -> None:
    assert extract_logs_from_zip(b"ERROR: plain text log\n") == "ERROR: plain text log\n"


def test_corrupt_zip_falls_back_to_decoded_text() -> None:
    broken = b"PK\x03\x04 this is not really a zip"
    assert "not really a zip" in extract_logs_from_zip(broken)


def test_directory_entries_and_non_log_files_are_skipped() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("job/", "")
        zf.writestr("job/image.png", "binary-ish")
        zf.writestr("job/3_test.log", "Traceback: boom")
    extracted = extract_logs_from_zip(buf.getvalue())
    assert "3_test.log" in extracted
    assert "image.png" not in extracted
