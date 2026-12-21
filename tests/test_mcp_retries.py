"""GitHub and Slack retries, plus the approval gate on write tools."""

import pytest

from app.approvals import ApprovalError, mint_approval, verify_approval
from mcp_servers.github_readonly.server import create_draft_pr as mcp_create_draft_pr
from mcp_servers.github_readonly.tools import GitHubTools
from mcp_servers.http_retry import PermanentHTTPError, TransientHTTPError
from mcp_servers.slack_notifier.tools import SlackNotifier


def _flaky(statuses: list[int]):
    calls = {"n": 0}

    def transport(method: str, path: str, body: dict | None):
        status = statuses[min(calls["n"], len(statuses) - 1)]
        calls["n"] += 1
        if status == 200:
            return status, {"ok": True, "method": method, "path": path}
        return status, {"message": "nope"}

    return transport, calls


def test_github_retries_503_then_succeeds() -> None:
    transport, calls = _flaky([503, 503, 200])
    tools = GitHubTools(fixture_mode=False, token="test-token", transport=transport)
    body = tools._request("GET", "/repos/example-org/guardops-demo")
    assert body["ok"] is True
    assert calls["n"] == 3


def test_github_retries_429() -> None:
    transport, calls = _flaky([429, 200])
    tools = GitHubTools(fixture_mode=False, token="test-token", transport=transport)
    assert tools._request("GET", "/x")["ok"] is True
    assert calls["n"] == 2


def test_github_does_not_retry_404() -> None:
    transport, calls = _flaky([404])
    tools = GitHubTools(fixture_mode=False, token="test-token", transport=transport)
    with pytest.raises(PermanentHTTPError) as caught:
        tools._request("GET", "/missing")
    assert caught.value.status == 404
    assert calls["n"] == 1


def test_github_gives_up_after_three_transient_failures() -> None:
    transport, calls = _flaky([500, 500, 502])
    tools = GitHubTools(fixture_mode=False, token="test-token", transport=transport)
    with pytest.raises(TransientHTTPError):
        tools._request("GET", "/down")
    assert calls["n"] == 3


def test_fixture_draft_pr_does_not_call_the_network() -> None:
    def transport(method: str, path: str, body: dict | None):
        raise AssertionError("fixture mode must not call the transport")

    tools = GitHubTools(fixture_mode=True, transport=transport)
    result = tools.create_draft_pr(
        owner="example-org",
        repo="guardops-demo",
        title="Fix missing requests",
        body="Synthetic draft.",
        head="guardops/fix-requests",
        base="main",
        files={"requirements.txt": "requests\n"},
        approved=True,
    )
    assert result["draft"] is True
    assert result["url"] == "https://github.com/example-org/guardops-demo/pull/synthetic"
    assert result["head"] == "guardops/fix-requests"


def test_write_without_approval_is_refused_even_in_fixture_mode() -> None:
    tools = GitHubTools(fixture_mode=True)
    with pytest.raises(PermissionError):
        tools.create_issue_comment(owner="example-org", repo="guardops-demo", issue_number=1, body="hi")
    with pytest.raises(PermissionError):
        tools.create_draft_pr(
            owner="example-org",
            repo="guardops-demo",
            title="t",
            body="b",
            head="guardops/x",
            base="main",
            files={},
        )


def test_protected_head_branch_is_refused() -> None:
    tools = GitHubTools(fixture_mode=True)
    with pytest.raises(PermissionError):
        tools.create_draft_pr(
            owner="example-org",
            repo="guardops-demo",
            title="t",
            body="b",
            head="main",
            base="main",
            files={},
            approved=True,
        )


def test_slack_retries_429_and_reports_missing_webhook() -> None:
    calls = {"n": 0}

    def transport(url: str, payload: dict):
        calls["n"] += 1
        if calls["n"] == 1:
            return 429, "slow down"
        return 200, "ok"

    notifier = SlackNotifier("https://hooks.example.test/synthetic", transport=transport)
    assert notifier.post_triage_summary("triage ok", approved=True)["delivered"] is True
    assert calls["n"] == 2
    assert SlackNotifier("").post_triage_summary("triage ok", approved=True) == {
        "delivered": False,
        "reason": "webhook_not_configured",
    }
    with pytest.raises(PermissionError):
        SlackNotifier("https://hooks.example.test/synthetic").post_triage_summary("x")


def test_mcp_draft_pr_rejects_a_missing_or_mismatched_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SECRET_KEY", "unit-test-secret")
    monkeypatch.setenv("FIXTURE_MODE", "true")
    with pytest.raises(RuntimeError):
        mcp_create_draft_pr("")
    comment = mint_approval(
        "create_issue_comment",
        {"owner": "example-org", "repo": "guardops-demo", "issue_number": 1, "body": "hi"},
        secret="unit-test-secret",
    )
    with pytest.raises(RuntimeError):
        mcp_create_draft_pr(comment)


def test_mcp_draft_pr_accepts_a_token_for_that_action(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SECRET_KEY", "unit-test-secret")
    monkeypatch.setenv("FIXTURE_MODE", "true")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    token = mint_approval(
        "create_draft_pr",
        {
            "owner": "example-org",
            "repo": "guardops-demo",
            "title": "Pin the base image",
            "body": "Opened by the unit test.",
            "head": "guardops/fix-base",
            "base": "main",
            "files": {"Dockerfile": "FROM python:3.11-slim\n"},
        },
        secret="unit-test-secret",
    )
    raw = mcp_create_draft_pr(token)
    assert "guardops-demo/pull/synthetic" in raw
    subject = verify_approval(token, "create_draft_pr", secret="unit-test-secret")
    assert subject["head"] == "guardops/fix-base"


def test_tampered_token_is_rejected() -> None:
    token = mint_approval("create_draft_pr", {"title": "x"}, secret="one-secret")
    with pytest.raises(ApprovalError):
        verify_approval(token, "create_draft_pr", secret="other-secret")
