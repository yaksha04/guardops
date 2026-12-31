"""Structured redaction for audit payloads, and line counting across newline styles."""

from app.scrubber import redact_structure, scrub_log

FAKE_TOKEN = "ghp_" + "ExampleTokenValue1234567890"


def test_redact_structure_walks_dicts_lists_and_tuples() -> None:
    payload = {
        "headers": {"authorization": "authorization: Bearer abcdefghijklmnop"},
        "steps": [f"token {FAKE_TOKEN}", {"contact": "dev@example.com"}],
        "pair": (f"key {FAKE_TOKEN}", 3),
        "attempt": 2,
        "ok": False,
        "note": None,
    }
    redacted = redact_structure(payload)
    flat = repr(redacted)
    assert FAKE_TOKEN not in flat
    assert "abcdefghijklmnop" not in flat
    assert "dev@example.com" not in flat
    assert redacted["attempt"] == 2
    assert redacted["ok"] is False
    assert redacted["note"] is None
    assert isinstance(redacted["pair"], list)


def test_redact_structure_strips_ansi_before_redacting() -> None:
    redacted = redact_structure({"log": f"tok\x1b[31men={FAKE_TOKEN}"})
    assert "\x1b" not in redacted["log"]
    assert FAKE_TOKEN not in redacted["log"]


def test_redact_structure_stringifies_unknown_objects() -> None:
    class Weird:
        def __str__(self) -> str:
            return f"password=hunter2secret {FAKE_TOKEN}"

    redacted = redact_structure(Weird())
    assert isinstance(redacted, str)
    assert FAKE_TOKEN not in redacted
    assert "hunter2secret" not in redacted


def test_original_line_count_handles_crlf_and_missing_trailing_newline() -> None:
    assert scrub_log("").original_line_count == 0
    assert scrub_log("one line").original_line_count == 1
    assert scrub_log("one line\n").original_line_count == 1
    assert scrub_log("a\r\nb\r\nc").original_line_count == 3
    assert scrub_log("a\rb\rc\r").original_line_count == 3


def test_crlf_log_is_normalized_to_lf() -> None:
    result = scrub_log("step ok\r\nERROR: boom\r\n")
    assert "\r" not in result.text
    assert "ERROR: boom" in result.text
