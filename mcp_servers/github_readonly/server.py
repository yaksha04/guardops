"""MCP adapter for the GitHub tools.

Reads are ordinary tools. `create_issue_comment` and `create_draft_pr` ignore
model-supplied repo and file arguments. They read those fields from a signed
approval token minted by the app after OPA returned allow.
"""

from __future__ import annotations

import json
import os

from mcp.server.mcpserver import MCPServer

from app.approvals import ApprovalError, verify_approval
from app.config import load_settings
from mcp_servers.github_readonly.tools import GitHubTools

server = MCPServer(
    "guardops-github",
    instructions=(
        "Read tools return CI logs, commits, workflow YAML, and open issues. "
        "Write tools accept only a signed approval token."
    ),
)


def _tools() -> GitHubTools:
    settings = load_settings()
    return GitHubTools(
        api_base=settings.github_api_base,
        token=settings.github_token,
        fixture_mode=settings.fixture_mode,
        owner=settings.github_owner,
        repo=settings.github_repo,
    )


def _secret() -> str:
    return load_settings().secret_key


@server.tool(description="Fetch a failed workflow log. Read-only.")
def get_failed_logs(owner: str, repo: str, run_id: str) -> str:
    return json.dumps(_tools().get_failed_logs(owner, repo, run_id))


@server.tool(description="List recent commit SHAs and subjects. Read-only.")
def get_recent_commits(owner: str, repo: str, limit: int = 5) -> str:
    return json.dumps(_tools().get_recent_commits(owner, repo, limit))


@server.tool(description="Read a workflow YAML file. Read-only.")
def read_workflow_yaml(owner: str, repo: str, path: str) -> str:
    return json.dumps(_tools().read_workflow_yaml(owner, repo, path))


@server.tool(description="Search open issues. Read-only.")
def search_open_issues(owner: str, repo: str, query: str) -> str:
    return json.dumps(_tools().search_open_issues(owner, repo, query))


@server.tool(description="Post an issue comment. Requires a signed approval token.")
def create_issue_comment(approval_token: str) -> str:
    try:
        subject = verify_approval(approval_token, "create_issue_comment", secret=_secret())
        result = _tools().create_issue_comment(
            owner=str(subject["owner"]),
            repo=str(subject["repo"]),
            issue_number=int(subject["issue_number"]),
            body=str(subject["body"]),
            approved=True,
        )
    except (ApprovalError, KeyError, PermissionError, TypeError, ValueError) as exc:
        raise RuntimeError(f"comment refused: {exc}") from exc
    return json.dumps(result)


@server.tool(description="Open a draft pull request. Requires a signed approval token.")
def create_draft_pr(approval_token: str) -> str:
    try:
        subject = verify_approval(approval_token, "create_draft_pr", secret=_secret())
        files = subject.get("files") or {}
        if not isinstance(files, dict):
            raise ApprovalError("files must be an object")
        result = _tools().create_draft_pr(
            owner=str(subject["owner"]),
            repo=str(subject["repo"]),
            title=str(subject["title"]),
            body=str(subject["body"]),
            head=str(subject["head"]),
            base=str(subject["base"]),
            files={str(key): str(value) for key, value in files.items()},
            approved=True,
        )
    except (ApprovalError, KeyError, PermissionError, TypeError, ValueError) as exc:
        raise RuntimeError(f"draft PR refused: {exc}") from exc
    return json.dumps(result)


def main() -> None:
    transport = os.environ.get("MCP_TRANSPORT", "stdio")
    if transport == "streamable-http":
        server.run(
            transport="streamable-http",
            host=os.environ.get("MCP_HOST", "0.0.0.0"),
            port=int(os.environ.get("PORT", "8081")),
        )
        return
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
