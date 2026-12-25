"""Slack incoming-webhook client and Block Kit triage card builder.

An empty webhook URL is a normal configuration, not an error: the tool reports
`webhook_not_configured` and does not pretend the message was delivered.
Retries apply only when a webhook is configured and Slack returns 429 or 5xx.
"""

from __future__ import annotations

from typing import Callable

import httpx

from mcp_servers.http_retry import PermanentHTTPError, call_with_retries, raise_for_status

Transport = Callable[[str, dict], tuple[int, object]]


def build_triage_blocks(
    *,
    triage_id: str,
    repo: str,
    workflow_name: str,
    branch: str,
    root_cause: str,
    category: str,
    sandbox_passed: bool,
    review_url: str = "",
    injection_blocked: bool = False,
) -> dict:
    """Build valid Slack Block Kit JSON (blocks + plain-text fallback) for a CI triage alert."""
    header_text = f"GuardOps CI Triage — {repo}"[:150]
    sandbox_label = (
        "Blocked (prompt injection)"
        if injection_blocked
        else ("Passed" if sandbox_passed else "Not verified")
    )
    safe_root = (root_cause or "Failure triaged").strip()[:600]
    fallback_text = (
        f"[GuardOps] {repo} ({workflow_name} on {branch}) | "
        f"Category: {category} | Sandbox: {sandbox_label} | {safe_root}"
    )

    blocks: list[dict] = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": header_text, "emoji": True},
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Repository:*\n`{repo}`"},
                {"type": "mrkdwn", "text": f"*Workflow:*\n{workflow_name}"},
                {"type": "mrkdwn", "text": f"*Branch:*\n`{branch}`"},
                {"type": "mrkdwn", "text": f"*Category:*\n`{category}`"},
                {"type": "mrkdwn", "text": f"*Sandbox:*\n{sandbox_label}"},
                {"type": "mrkdwn", "text": f"*Triage ID:*\n`{triage_id[:12]}`"},
            ],
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*Root Cause (scrubbed):*\n{safe_root}"},
        },
    ]

    if injection_blocked:
        blocks.append(
            {
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": "Prompt injection detected — Draft PR creation is blocked by OPA policy.",
                    }
                ],
            }
        )

    action_elements: list[dict] = []
    if not injection_blocked:
        action_elements.append(
            {
                "type": "button",
                "text": {"type": "plain_text", "text": "Approve & Open Draft PR", "emoji": True},
                "style": "primary",
                "action_id": "guardops_approve_pr",
                "value": triage_id,
            }
        )
        action_elements.append(
            {
                "type": "button",
                "text": {"type": "plain_text", "text": "Reject", "emoji": True},
                "style": "danger",
                "action_id": "guardops_reject_pr",
                "value": triage_id,
            }
        )
    if review_url:
        action_elements.append(
            {
                "type": "button",
                "text": {"type": "plain_text", "text": "Open in Dashboard", "emoji": True},
                "action_id": "guardops_open_dashboard",
                "url": review_url,
            }
        )
    if action_elements:
        blocks.append({"type": "actions", "elements": action_elements})

    return {"text": fallback_text, "blocks": blocks}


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

    @staticmethod
    def build_triage_blocks(
        *,
        triage_id: str,
        repo: str,
        workflow_name: str,
        branch: str,
        root_cause: str,
        category: str,
        sandbox_passed: bool,
        review_url: str = "",
        injection_blocked: bool = False,
    ) -> dict:
        return build_triage_blocks(
            triage_id=triage_id,
            repo=repo,
            workflow_name=workflow_name,
            branch=branch,
            root_cause=root_cause,
            category=category,
            sandbox_passed=sandbox_passed,
            review_url=review_url,
            injection_blocked=injection_blocked,
        )

    def post_triage_summary(
        self,
        summary: str,
        *,
        approved: bool = False,
        blocks: list[dict] | None = None,
    ) -> dict:
        """Send a scrubbed summary (plus optional Block Kit blocks). `approved` must reflect an OPA allow."""
        if approved is not True:
            raise PermissionError("slack post requires approved=True after an OPA allow")
        if not self.webhook_url:
            return {"delivered": False, "reason": "webhook_not_configured"}

        payload: dict = {"text": summary}
        if blocks:
            payload["blocks"] = blocks

        def once() -> dict:
            status, body = self._send(payload)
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
