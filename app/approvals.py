"""Signed, short-lived approvals for Tier 2 tools.

OPA is the policy decision. This token only proves that this process minted
the allow and binds it to one action plus one subject (repo, title, files).
The MCP write tools trust the token contents, not the arguments a model sends.
Tokens expire after 10 minutes.
"""

from __future__ import annotations

from typing import Any

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

APPROVAL_MAX_AGE_SEC = 600
_SALT = "guardops-approval-v1"


class ApprovalError(Exception):
    """The token is missing, expired, altered, or meant for a different action."""


def _serializer(secret: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(secret, salt=_SALT)


def mint_approval(action: str, subject: dict[str, Any], *, secret: str) -> str:
    """Bind `action` to `subject`. `subject` must be JSON-serializable."""
    if not action or not isinstance(subject, dict):
        raise ApprovalError("action and subject are required")
    return _serializer(secret).dumps({"action": action, "subject": subject})


def verify_approval(token: str, action: str, *, secret: str) -> dict[str, Any]:
    """Return the subject bound to `action`, or raise ApprovalError."""
    if not token:
        raise ApprovalError("approval token is missing")
    try:
        data = _serializer(secret).loads(token, max_age=APPROVAL_MAX_AGE_SEC)
    except SignatureExpired as exc:
        raise ApprovalError("approval token expired") from exc
    except BadSignature as exc:
        raise ApprovalError("approval token is not valid") from exc
    if not isinstance(data, dict) or data.get("action") != action:
        raise ApprovalError("approval token is for a different action")
    subject = data.get("subject")
    if not isinstance(subject, dict):
        raise ApprovalError("approval token is missing a subject")
    return subject
