"""MCP adapter for the Slack notifier. The summary is taken from the approval token."""

from __future__ import annotations

import json
import os

from mcp.server.mcpserver import MCPServer

from app.approvals import ApprovalError, verify_approval
from app.config import load_settings
from mcp_servers.slack_notifier.tools import SlackNotifier

server = MCPServer(
    "guardops-slack",
    instructions="Post a triage summary only when given a signed approval token.",
)


@server.tool(description="Post a scrubbed triage summary to Slack. Requires a signed approval token.")
def post_triage_summary(approval_token: str) -> str:
    try:
        subject = verify_approval(approval_token, "post_triage_summary", secret=load_settings().secret_key)
        result = SlackNotifier(load_settings().slack_webhook_url).post_triage_summary(
            str(subject["summary"]),
            approved=True,
        )
    except (ApprovalError, KeyError, PermissionError, TypeError, ValueError) as exc:
        raise RuntimeError(f"slack post refused: {exc}") from exc
    return json.dumps(result)


def main() -> None:
    transport = os.environ.get("MCP_TRANSPORT", "stdio")
    if transport == "streamable-http":
        server.run(
            transport="streamable-http",
            host=os.environ.get("MCP_HOST", "0.0.0.0"),
            port=int(os.environ.get("PORT", "8082")),
        )
        return
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
