"""Demo session cookie.

One shared password is enough for a local demo and is not an identity provider.
The cookie is signed, HttpOnly, and SameSite=Lax. A CSRF token inside the same
signed payload must match the form on every state-changing request.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.config import Settings

COOKIE = "guardops_session"
_SALT = "guardops-session-v1"


def passwords_match(given: str, expected: str) -> bool:
    """Compare hashes so a length mismatch does not raise or short-circuit."""
    return hmac.compare_digest(
        hashlib.sha256(given.encode("utf-8")).digest(),
        hashlib.sha256(expected.encode("utf-8")).digest(),
    )


def new_session(settings: Settings, username: str) -> str:
    payload = {"u": username, "csrf": secrets.token_urlsafe(24)}
    return _serializer(settings).dumps(payload)


def read_session(settings: Settings, token: str | None) -> dict | None:
    if not token:
        return None
    try:
        data = _serializer(settings).loads(token, max_age=settings.session_max_age_sec)
    except (BadSignature, SignatureExpired):
        return None
    if not isinstance(data, dict) or data.get("u") != settings.demo_username:
        return None
    if not isinstance(data.get("csrf"), str):
        return None
    return data


def csrf_ok(session: dict | None, submitted: str) -> bool:
    if session is None or not submitted:
        return False
    return hmac.compare_digest(session["csrf"].encode("utf-8"), submitted.encode("utf-8"))


def _serializer(settings: Settings) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.secret_key, salt=_SALT)
