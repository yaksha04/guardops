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
    # A signed session is accepted for the demo account or any account created
    # on the sign-in page. The signature and expiry are checked above.
    if not isinstance(data, dict) or not isinstance(data.get("u"), str) or not data["u"].strip():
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


DEFAULT_SECRET = "dev-only-change-me"
DEFAULT_DEMO_PASSWORD = "demo-pass"
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def shared_deploy_problems(settings: Settings) -> list[str]:
    """Reasons the demo defaults must not serve a shared deploy. Empty means fine.

    GUARDOPS_ENV=dev (the default) allows the demo password and the default
    signing secret only when the server binds a loopback address. Any other
    GUARDOPS_ENV, or a non-loopback bind such as 0.0.0.0 in a container, needs
    its own SECRET_KEY and its own DEMO_PASSWORD.
    """
    problems = []
    loopback = settings.bind_host in _LOOPBACK_HOSTS
    if settings.guardops_env == "dev" and loopback:
        return problems
    if settings.secret_key == DEFAULT_SECRET:
        problems.append("SECRET_KEY is the default dev-only-change-me")
    if settings.demo_password == DEFAULT_DEMO_PASSWORD:
        problems.append("DEMO_PASSWORD is the default demo-pass")
    if settings.guardops_env != "dev" and not settings.cookie_secure:
        problems.append("COOKIE_SECURE is false outside GUARDOPS_ENV=dev")
    return problems
