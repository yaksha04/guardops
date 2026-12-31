"""BYOK Fernet encryption and workspace sanitizing."""

from __future__ import annotations

import pytest
from cryptography.fernet import InvalidToken

from app.workspaces import (
    decrypt_api_key,
    encrypt_api_key,
    sanitize_workspace,
    validate_policy,
)

SECRET = "unit-test-byok-secret"
FAKE_KEY = "gsk_" + "ExampleOnlyKeyValue1234"


def test_byok_round_trip_and_masked_hint() -> None:
    ciphertext, hint = encrypt_api_key("  " + FAKE_KEY + "  ", secret_key=SECRET)
    assert FAKE_KEY not in ciphertext
    assert hint == "••••" + FAKE_KEY[-4:]
    assert decrypt_api_key(ciphertext, secret_key=SECRET) == FAKE_KEY


def test_byok_short_key_hint_does_not_reveal_the_key() -> None:
    _ciphertext, hint = encrypt_api_key("abc", secret_key=SECRET)
    assert hint == "••••"


def test_byok_empty_key_is_rejected() -> None:
    with pytest.raises(ValueError, match="api_key is required"):
        encrypt_api_key("   ", secret_key=SECRET)


def test_byok_cannot_be_decrypted_with_another_secret() -> None:
    ciphertext, _hint = encrypt_api_key(FAKE_KEY, secret_key=SECRET)
    with pytest.raises(InvalidToken):
        decrypt_api_key(ciphertext, secret_key="some-other-secret")
    assert decrypt_api_key("", secret_key=SECRET) == ""


def test_sanitize_workspace_drops_internal_columns() -> None:
    clean = sanitize_workspace({"id": "w1", "name": "Team", "_byok_ciphertext": "secret"})
    assert clean == {"id": "w1", "name": "Team"}


