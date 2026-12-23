"""Live GitHub draft PR path, driven by a scripted HTTP transport. No network."""

import base64

import pytest

from mcp_servers.github_readonly.server import create_draft_pr as mcp_create_draft_pr
from mcp_servers.github_readonly.tools import GitHubTools
from mcp_servers.http_retry import PermanentHTTPError, TransientHTTPError

BASE_SHA = "b" * 40
EXISTING_SHA = "e" * 40


class ScriptedGitHub:
    """Answer the live draft sequence and record every call."""

    def __init__(self, *, existing: dict[str, str] | None = None, faults: dict | None = None) -> None:
        self.existing = existing or {}
        self.faults = {key: list(value) for key, value in (faults or {}).items()}
        self.calls: list[tuple[str, str, dict | None]] = []

    def __call__(self, method: str, path: str, body: dict | None):
        self.calls.append((method, path, body))
        key = (method, path.split("?", 1)[0])
        queue = self.faults.get(key) or self.faults.get(method)
        if queue:
            status = queue.pop(0)
            return status, {"message": "scripted fault"}
        if method == "GET" and "/git/ref/heads/" in path:
            return 200, {"ref": "refs/heads/main", "object": {"sha": BASE_SHA}}
        if method == "POST" and path.endswith("/git/refs"):
            return 201, {"ref": body["ref"], "object": {"sha": BASE_SHA}}
        if method == "GET" and "/contents/" in path:
            name = path.split("/contents/", 1)[1].split("?", 1)[0]
            if name in self.existing:
                return 200, {"sha": self.existing[name], "content": ""}
            return 404, {"message": "Not Found"}
        if method == "PUT" and "/contents/" in path:
            return 200, {"content": {"path": path}}
        if method == "POST" and path.endswith("/pulls"):
            return 201, {"number": 7, "draft": True, "html_url": "https://github.com/sandbox-owner/sandbox-repo/pull/7"}
        raise AssertionError(f"unexpected call {method} {path}")

    def sequence(self) -> list[tuple[str, str]]:
        return [(method, path) for method, path, _ in self.calls]


def _live(transport) -> GitHubTools:
    return GitHubTools(
        fixture_mode=False,
        token="scripted-test-token",
        transport=transport,
        owner="sandbox-owner",
        repo="sandbox-repo",
    )


def _draft(tools: GitHubTools, *, head: str = "guardops/abc12345", files: dict | None = None, approved: bool = True):
    return tools.create_draft_pr(
        owner="sandbox-owner",
        repo="sandbox-repo",
        title="Pin requests",
        body="Draft opened by the scripted test.",
        head=head,
        base="main",
        files=files if files is not None else {"requirements.txt": "requests==2.32.0\n"},
        approved=approved,
    )


def test_live_draft_sequence_creates_ref_writes_files_and_opens_draft() -> None:
    github = ScriptedGitHub()
    result = _draft(_live(github), files={"Dockerfile": "FROM python:3.11-slim\n", "requirements.txt": "requests==2.32.0\n"})
    assert github.sequence() == [
        ("GET", "/repos/sandbox-owner/sandbox-repo/git/ref/heads/main"),
        ("POST", "/repos/sandbox-owner/sandbox-repo/git/refs"),
        ("GET", "/repos/sandbox-owner/sandbox-repo/contents/Dockerfile?ref=guardops/abc12345"),
        ("PUT", "/repos/sandbox-owner/sandbox-repo/contents/Dockerfile"),
        ("GET", "/repos/sandbox-owner/sandbox-repo/contents/requirements.txt?ref=guardops/abc12345"),
        ("PUT", "/repos/sandbox-owner/sandbox-repo/contents/requirements.txt"),
        ("POST", "/repos/sandbox-owner/sandbox-repo/pulls"),
    ]
    ref_body = github.calls[1][2]
    assert ref_body == {"ref": "refs/heads/guardops/abc12345", "sha": BASE_SHA}
    put_body = github.calls[3][2]
    assert put_body["branch"] == "guardops/abc12345"
    assert base64.b64decode(put_body["content"]).decode() == "FROM python:3.11-slim\n"
    assert "sha" not in put_body
    pull_body = github.calls[-1][2]
    assert pull_body["draft"] is True
    assert pull_body["head"] == "guardops/abc12345"
    assert pull_body["base"] == "main"
    assert result["source"] == "github"
    assert result["draft"] is True
    assert result["url"] == "https://github.com/sandbox-owner/sandbox-repo/pull/7"
    assert result["head"] == "guardops/abc12345"


def test_live_update_of_an_existing_file_sends_its_sha() -> None:
    github = ScriptedGitHub(existing={"requirements.txt": EXISTING_SHA})
    _draft(_live(github))
    put_body = [body for method, path, body in github.calls if method == "PUT"][0]
    assert put_body["sha"] == EXISTING_SHA


@pytest.mark.parametrize("status", [429, 500, 502, 503])
def test_live_draft_retries_429_and_5xx_on_branch_creation(status: int) -> None:
    github = ScriptedGitHub(faults={"POST": [status]})
    result = _draft(_live(github))
    posts = [call for call in github.calls if call[0] == "POST" and call[1].endswith("/git/refs")]
    assert len(posts) == 2
    assert result["draft"] is True


def test_live_draft_retries_5xx_on_file_write_and_pull() -> None:
    github = ScriptedGitHub(faults={("PUT", "/repos/sandbox-owner/sandbox-repo/contents/requirements.txt"): [503]})
    _draft(_live(github))
    puts = [call for call in github.calls if call[0] == "PUT"]
    assert len(puts) == 2

    github = ScriptedGitHub(faults={("POST", "/repos/sandbox-owner/sandbox-repo/pulls"): [429, 502]})
    result = _draft(_live(github))
    pulls = [call for call in github.calls if call[1].endswith("/pulls")]
    assert len(pulls) == 3
    assert result["number"] == 7


def test_live_draft_gives_up_after_three_transient_failures_without_opening_a_pull() -> None:
    github = ScriptedGitHub(faults={("POST", "/repos/sandbox-owner/sandbox-repo/pulls"): [503, 503, 503]})
    with pytest.raises(TransientHTTPError):
        _draft(_live(github))
    assert len([call for call in github.calls if call[1].endswith("/pulls")]) == 3


def test_put_404_on_an_existing_file_is_not_success() -> None:
    github = ScriptedGitHub(
        existing={"requirements.txt": EXISTING_SHA},
        faults={("PUT", "/repos/sandbox-owner/sandbox-repo/contents/requirements.txt"): [404]},
    )
    with pytest.raises(PermanentHTTPError) as caught:
        _draft(_live(github))
    assert caught.value.status == 404
    assert not [call for call in github.calls if call[1].endswith("/pulls")]


def test_lookup_error_other_than_404_stops_the_write() -> None:
    github = ScriptedGitHub(faults={("GET", "/repos/sandbox-owner/sandbox-repo/contents/requirements.txt"): [403]})
    with pytest.raises(PermanentHTTPError) as caught:
        _draft(_live(github))
    assert caught.value.status == 403
    assert not [call for call in github.calls if call[0] == "PUT"]
    assert not [call for call in github.calls if call[1].endswith("/pulls")]


def test_missing_base_sha_stops_before_any_write() -> None:
    github = ScriptedGitHub(faults={("GET", "/repos/sandbox-owner/sandbox-repo/git/ref/heads/main"): [404]})
    with pytest.raises(PermanentHTTPError):
        _draft(_live(github))
    assert github.sequence() == [("GET", "/repos/sandbox-owner/sandbox-repo/git/ref/heads/main")]


@pytest.mark.parametrize("head", ["main", "master", "production", "prod"])
def test_protected_head_is_refused_when_fixture_mode_is_off(head: str) -> None:
    def transport(method, path, body):
        raise AssertionError("a protected head must not reach GitHub")

    with pytest.raises(PermissionError):
        _draft(_live(transport), head=head)


def test_live_write_without_approval_never_reaches_the_transport() -> None:
    def transport(method, path, body):
        raise AssertionError("an unapproved write must not reach GitHub")

    with pytest.raises(PermissionError):
        _draft(_live(transport), approved=False)


def test_mcp_tool_refuses_a_missing_approval_token_with_live_mode_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SECRET_KEY", "unit-test-secret")
    monkeypatch.setenv("FIXTURE_MODE", "false")
    monkeypatch.setenv("GITHUB_TOKEN", "scripted-test-token")

    def no_network(*args, **kwargs):
        raise AssertionError("a refused MCP write must not call GitHub")

    monkeypatch.setattr("httpx.request", no_network)
    with pytest.raises(RuntimeError, match="draft PR refused"):
        mcp_create_draft_pr("")
    with pytest.raises(RuntimeError, match="draft PR refused"):
        mcp_create_draft_pr("not-a-signed-token")


def test_fixture_mode_off_without_token_stays_on_fixtures() -> None:
    def transport(method, path, body):
        raise AssertionError("no token means fixtures")

    tools = GitHubTools(fixture_mode=False, token="", transport=transport)
    assert _draft(tools)["url"].endswith("/pull/synthetic")
