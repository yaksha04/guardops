"""Unit checks for the GitLab, Sentry, and Alertmanager webhook authenticators."""

from __future__ import annotations

import hashlib
import hmac

from app.webhooks import (
    verify_alertmanager_auth,
    verify_github_signature,
    verify_gitlab_token,
    verify_sentry_signature,
)

BODY = b'{"hello": "world"}'
SECRET = "unit-test-webhook-secret"


def _hex(secret: str = SECRET, body: bytes = BODY) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_github_signature_requires_sha256_prefix_and_matching_body() -> None:
    good = "sha256=" + _hex()
    assert verify_github_signature(BODY, good, SECRET) is True
    assert verify_github_signature(BODY + b" ", good, SECRET) is False
    assert verify_github_signature(BODY, _hex(), SECRET) is False
    assert verify_github_signature(BODY, good, "") is False
    assert verify_github_signature(BODY, None, SECRET) is False


def test_gitlab_token_matches_exactly_and_ignores_surrounding_spaces() -> None:
    assert verify_gitlab_token(SECRET, SECRET) is True
    assert verify_gitlab_token("  " + SECRET + "  ", SECRET) is True
    assert verify_gitlab_token(SECRET.upper(), SECRET) is False
    assert verify_gitlab_token(None, SECRET) is False
    assert verify_gitlab_token(SECRET, "") is False


def test_sentry_signature_accepts_bare_or_prefixed_hex() -> None:
    digest = _hex()
    assert verify_sentry_signature(BODY, digest, SECRET) is True
    assert verify_sentry_signature(BODY, "sha256=" + digest, SECRET) is True
    assert verify_sentry_signature(BODY, "sha256=", SECRET) is False
    assert verify_sentry_signature(b"other", digest, SECRET) is False
    assert verify_sentry_signature(BODY, None, SECRET) is False


def test_alertmanager_accepts_bearer_token_or_hmac_signature() -> None:
    assert verify_alertmanager_auth(BODY, "Bearer " + SECRET, None, SECRET) is True
    assert verify_alertmanager_auth(BODY, "bearer " + SECRET, None, SECRET) is True
    assert verify_alertmanager_auth(BODY, None, _hex(), SECRET) is True
    assert verify_alertmanager_auth(BODY, None, "sha256=" + _hex(), SECRET) is True


def test_alertmanager_rejects_wrong_or_missing_credentials() -> None:
    assert verify_alertmanager_auth(BODY, "Bearer wrong", None, SECRET) is False
    assert verify_alertmanager_auth(BODY, "Basic " + SECRET, None, SECRET) is False
    assert verify_alertmanager_auth(BODY, None, "deadbeef", SECRET) is False
    assert verify_alertmanager_auth(BODY, None, None, SECRET) is False
    assert verify_alertmanager_auth(BODY, "Bearer " + SECRET, None, "") is False


def test_alertmanager_wrong_bearer_does_not_fall_back_to_signature() -> None:
    # A present but wrong Authorization header is a failed auth, not a retry.
    assert verify_alertmanager_auth(BODY, "Bearer wrong", _hex(), SECRET) is False
