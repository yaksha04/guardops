"""Session cookie and CSRF edge cases that must fail closed."""

from __future__ import annotations

import dataclasses

import pytest

from app.auth import csrf_ok, new_session, passwords_match, read_session, _serializer
from app.config import load_settings


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SECRET_KEY", "unit-test-session-secret")
    return load_settings()


def test_missing_or_empty_cookie_is_no_session(settings) -> None:
    assert read_session(settings, None) is None
    assert read_session(settings, "") is None


def test_tampered_cookie_is_rejected(settings) -> None:
    token = new_session(settings, "demo")
    tampered = token[:-2] + ("aa" if not token.endswith("aa") else "bb")
    assert read_session(settings, tampered) is None


def test_cookie_signed_with_another_secret_is_rejected(settings) -> None:
    other = dataclasses.replace(settings, secret_key="a-different-secret")
    token = new_session(other, "demo")
    assert read_session(settings, token) is None


def test_expired_cookie_is_rejected(settings) -> None:
    short = dataclasses.replace(settings, session_max_age_sec=-1)
    token = new_session(short, "demo")
    assert read_session(short, token) is None


def test_signed_payload_without_csrf_or_user_is_rejected(settings) -> None:
    assert read_session(settings, _serializer(settings).dumps({"u": "demo"})) is None
    assert read_session(settings, _serializer(settings).dumps({"u": "   ", "csrf": "abc"})) is None
    assert read_session(settings, _serializer(settings).dumps(["demo", "abc"])) is None


def test_valid_cookie_round_trips_user_and_csrf(settings) -> None:
    data = read_session(settings, new_session(settings, "alice"))
    assert data is not None
    assert data["u"] == "alice"
    assert csrf_ok(data, data["csrf"]) is True


def test_csrf_rejects_missing_session_empty_or_wrong_token(settings) -> None:
    data = read_session(settings, new_session(settings, "alice"))
    assert csrf_ok(None, "anything") is False
    assert csrf_ok(data, "") is False
    assert csrf_ok(data, data["csrf"] + "x") is False


def test_password_compare_handles_different_lengths_and_unicode() -> None:
    assert passwords_match("correct horse", "correct horse") is True
    assert passwords_match("short", "a much longer password") is False
    assert passwords_match("pässwörd", "pässwörd") is True
    assert passwords_match("pässwörd", "password") is False
