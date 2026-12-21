"""Slack incoming-webhook client.

An empty webhook URL is a normal configuration, not an error: the tool reports
`webhook_not_configured` and does not pretend the message was delivered.
Retries apply only when a webhook is configured and Slack returns 429 or 5xx.
"""

from __future__ import annotations

from typing import Callable

import httpx

from mcp_servers.http_retry import PermanentHTTPError, call_with_retries, raise_for_status

Transport = Callable[[str, dict], tuple[int, object]]


class SlackNotifier:
    def __init__(
        self,
        webhook_url: str = "",
        *,
        transport: Transport | None = None,
        timeout_sec: float = 10.0,
    ) -> None:
        self.webhook_url = webhook_url.strip()
        self.transport = transport
        self.timeout_sec = timeout_sec

    def post_triage_summary(self, summary: str, *, approved: bool = False) -> dict:
        """Send a scrubbed summary. `approved` must already reflect an OPA allow."""
        if approved is not True:
            raise PermissionError("slack post requires approved=True after an OPA allow")
        if not self.webhook_url:
            return {"delivered": False, "reason": "webhook_not_configured"}

        def once() -> dict:
            status, body = self._send({"text": summary})
            raise_for_status(status, body)
            return {"delivered": True, "reason": "sent"}

        return call_with_retries(once)

    def _send(self, payload: dict) -> tuple[int, object]:
        if self.transport is not None:
            return self.transport(self.webhook_url, payload)
        try:
            response = httpx.post(self.webhook_url, json=payload, timeout=self.timeout_sec)
        except httpx.HTTPError as exc:
            raise PermanentHTTPError(599, "slack network error") from exc
        return response.status_code, response.text
