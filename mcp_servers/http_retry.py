"""Shared retry policy for GitHub and Slack calls.

Only 429 and 5xx are retried. A 4xx other than 429 is the caller's bug or a
missing resource, and retrying it would hide that. Response text is scrubbed
before it is attached to an exception.
"""

from __future__ import annotations

from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.scrubber import redact_secrets, strip_controls

RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})


class TransientHTTPError(Exception):
    """A status the caller should try again. The body is already redacted."""

    def __init__(self, status: int, detail: str = "") -> None:
        super().__init__(f"transient status {status}")
        self.status = status
        self.detail = detail


class PermanentHTTPError(Exception):
    """A status that will not change if the same request is sent again."""

    def __init__(self, status: int, detail: str = "") -> None:
        super().__init__(f"permanent status {status}")
        self.status = status
        self.detail = detail


def scrub_detail(body: object) -> str:
    text, _count = redact_secrets(strip_controls(str(body)))
    return text[:300]


def call_with_retries(operation):
    """Run `operation` up to three times when it raises TransientHTTPError."""

    @retry(
        retry=retry_if_exception_type(TransientHTTPError),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=0.05, min=0.05, max=0.4),
        reraise=True,
    )
    def _wrapped():
        return operation()

    return _wrapped()


def raise_for_status(status: int, body: object) -> None:
    """Turn an HTTP status into the retryable or permanent error, or return on 2xx."""
    if 200 <= status < 300:
        return
    detail = scrub_detail(body)
    if status in RETRYABLE_STATUS:
        raise TransientHTTPError(status, detail)
    raise PermanentHTTPError(status, detail)
