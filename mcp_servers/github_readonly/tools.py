"""GitHub tool functions shared by the MCP server and the in-process broker.

Read tools return fixture data when `fixture_mode` is on or no token is set.
Write tools refuse to run unless the caller passes `approved=True`. That flag
is set only after OPA allows the action and, on the MCP boundary, after the
signed approval token is verified. This module does not decide policy.
"""

from __future__ import annotations

import base64
from typing import Callable

import httpx

from mcp_servers.github_readonly.fixtures import (
    SAMPLE_COMMITS,
    SAMPLE_ISSUES,
    SAMPLE_LOG,
    SAMPLE_WORKFLOW,
)
from mcp_servers.http_retry import PermanentHTTPError, call_with_retries, raise_for_status

# Transport returns (status_code, json-or-text body).
Transport = Callable[[str, str, dict | None], tuple[int, object]]

_PROTECTED_HEADS = {"main", "master", "production", "prod"}


class GitHubTools:
    """Small GitHub client. Inject `transport` in tests to avoid the network."""

    def __init__(
        self,
        *,
        api_base: str = "https://api.github.com",
        token: str = "",
        fixture_mode: bool = True,
        owner: str = "example-org",
        repo: str = "guardops-demo",
        transport: Transport | None = None,
        timeout_sec: float = 10.0,
    ) -> None:
        self.api_base = api_base.rstrip("/")
        self.token = token
        self.fixture_mode = fixture_mode or not token
        self.owner = owner
        self.repo = repo
        self.transport = transport
        self.timeout_sec = timeout_sec

    def get_failed_logs(self, owner: str, repo: str, run_id: str) -> dict:
        """Return text for a failed workflow run. Fixture mode ignores run_id content."""
        if self.fixture_mode:
            return {"source": "fixture", "run_id": run_id, "text": SAMPLE_LOG, "owner": owner, "repo": repo}
        body = self._request("GET", f"/repos/{owner}/{repo}/actions/runs/{run_id}/logs")
        text = body if isinstance(body, str) else str(body)
        return {"source": "github", "run_id": run_id, "text": text, "owner": owner, "repo": repo}

    def get_recent_commits(self, owner: str, repo: str, limit: int = 5) -> dict:
        if self.fixture_mode:
            return {"source": "fixture", "commits": list(SAMPLE_COMMITS)[:limit]}
        body = self._request("GET", f"/repos/{owner}/{repo}/commits?per_page={limit}")
        commits = []
        if isinstance(body, list):
            for item in body[:limit]:
                if not isinstance(item, dict):
                    continue
                commit = item.get("commit") if isinstance(item.get("commit"), dict) else {}
                commits.append(
                    {
                        "sha": str(item.get("sha", "")),
                        "message": str(commit.get("message", "")).split("\n", 1)[0],
                    }
                )
        return {"source": "github", "commits": commits}

    def read_workflow_yaml(self, owner: str, repo: str, path: str) -> dict:
        if self.fixture_mode:
            return {"source": "fixture", "path": path, "text": SAMPLE_WORKFLOW}
        safe = _safe_repo_path(path)
        body = self._request("GET", f"/repos/{owner}/{repo}/contents/{safe}")
        text = ""
        if isinstance(body, dict) and isinstance(body.get("content"), str):
            text = base64.b64decode(body["content"]).decode("utf-8", errors="replace")
        return {"source": "github", "path": path, "text": text}

    def search_open_issues(self, owner: str, repo: str, query: str) -> dict:
        if self.fixture_mode:
            return {"source": "fixture", "issues": list(SAMPLE_ISSUES)}
        encoded = query.replace(" ", "+")
        body = self._request("GET", f"/search/issues?q=repo:{owner}/{repo}+is:open+{encoded}")
        issues = []
        items = body.get("items", []) if isinstance(body, dict) else []
        for item in items[:5]:
            if not isinstance(item, dict):
                continue
            issues.append(
                {
                    "number": item.get("number"),
                    "title": str(item.get("title", "")),
                    "body": str(item.get("body", ""))[:500],
                    "state": item.get("state", "open"),
                }
            )
        return {"source": "github", "issues": issues}

    def create_issue_comment(
        self,
        *,
        owner: str,
        repo: str,
        issue_number: int,
        body: str,
        approved: bool = False,
    ) -> dict:
        """Post a comment. Refuses when `approved` is false, including in fixture mode."""
        _require_approved(approved)
        if self.fixture_mode:
            return {
                "source": "fixture",
                "owner": owner,
                "repo": repo,
                "issue_number": issue_number,
                "body": body,
                "url": f"https://github.com/{owner}/{repo}/issues/{issue_number}#issuecomment-synthetic",
            }
        payload = self._request(
            "POST",
            f"/repos/{owner}/{repo}/issues/{issue_number}/comments",
            {"body": body},
        )
        if not isinstance(payload, dict):
            payload = {}
        return {"source": "github", "url": payload.get("html_url", ""), "id": payload.get("id")}

    def create_draft_pr(
        self,
        *,
        owner: str,
        repo: str,
        title: str,
        body: str,
        head: str,
        base: str,
        files: dict[str, str],
        approved: bool = False,
    ) -> dict:
        """Open a draft pull request. Never writes a protected branch name as `head`."""
        _require_approved(approved)
        if head in _PROTECTED_HEADS or head.startswith(("-", "/")) or ".." in head.split("/"):
            raise PermissionError("refusing to write a protected or unsafe branch name")
        for path in files:
            _safe_repo_path(path)
        if self.fixture_mode:
            return {
                "source": "fixture",
                "draft": True,
                "number": 0,
                "url": f"https://github.com/{owner}/{repo}/pull/synthetic",
                "title": title,
                "head": head,
                "base": base,
                "files": sorted(files),
            }
        self._create_branch(owner, repo, head, base)
        for path, content in files.items():
            self._put_file(owner, repo, path, content, head, title)
        pull = self._request(
            "POST",
            f"/repos/{owner}/{repo}/pulls",
            {"title": title, "head": head, "base": base, "body": body, "draft": True},
        )
        if not isinstance(pull, dict):
            pull = {}
        return {
            "source": "github",
            "draft": bool(pull.get("draft", True)),
            "number": pull.get("number"),
            "url": pull.get("html_url", ""),
            "title": title,
            "head": head,
            "base": base,
            "files": sorted(files),
        }

    def _create_branch(self, owner: str, repo: str, head: str, base: str) -> None:
        ref = self._request("GET", f"/repos/{owner}/{repo}/git/ref/heads/{base}")
        sha = ""
        if isinstance(ref, dict):
            obj = ref.get("object")
            if isinstance(obj, dict):
                sha = str(obj.get("sha", ""))
        if not sha:
            raise PermanentHTTPError(422, "base branch has no sha")
        self._request(
            "POST",
            f"/repos/{owner}/{repo}/git/refs",
            {"ref": f"refs/heads/{head}", "sha": sha},
        )

    def _put_file(self, owner: str, repo: str, path: str, content: str, head: str, title: str) -> None:
        safe = _safe_repo_path(path)
        existing_sha = None
        try:
            current = self._request("GET", f"/repos/{owner}/{repo}/contents/{safe}?ref={head}")
            if isinstance(current, dict) and isinstance(current.get("sha"), str):
                existing_sha = current["sha"]
        except PermanentHTTPError as exc:
            if exc.status != 404:
                raise
        payload: dict = {
            "message": f"GuardOps draft: {title}",
            "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
            "branch": head,
        }
        if existing_sha:
            payload["sha"] = existing_sha
        self._request("PUT", f"/repos/{owner}/{repo}/contents/{safe}", payload)

    def _request(self, method: str, path: str, json_body: dict | None = None) -> object:
        """HTTP entry point. Retries 429 and 5xx. The token is never put in an error."""

        def once() -> object:
            status, body = self._send(method, path, json_body)
            raise_for_status(status, body)
            return body

        return call_with_retries(once)

    def _send(self, method: str, path: str, json_body: dict | None) -> tuple[int, object]:
        if self.transport is not None:
            return self.transport(method, path, json_body)
        if not self.token:
            raise PermanentHTTPError(401, "github token is not configured")
        url = path if path.startswith("http") else f"{self.api_base}{path}"
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "guardops-mcp",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        try:
            response = httpx.request(
                method,
                url,
                headers=headers,
                json=json_body,
                timeout=self.timeout_sec,
            )
        except httpx.HTTPError as exc:
            raise PermanentHTTPError(599, "github network error") from exc
        content_type = response.headers.get("content-type", "")
        if "application/json" in content_type:
            try:
                body: object = response.json()
            except ValueError:
                body = response.text
        else:
            body = response.text
        return response.status_code, body


def _require_approved(approved: bool) -> None:
    if approved is not True:
        raise PermissionError("write tool requires approved=True after an OPA allow")


def _safe_repo_path(path: str) -> str:
    if not path or path.startswith("/") or ".." in path.split("/"):
        raise PermissionError("refusing an unsafe repository path")
    return path
