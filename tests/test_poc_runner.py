"""scripts/run_poc.py in offline mode: fixture GitHub and the local Slack receiver."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from app.config import ROOT

SCRIPT = ROOT / "scripts" / "run_poc.py"


def _opa_available() -> bool:
    if os.environ.get("OPA_BIN") and Path(os.environ["OPA_BIN"]).is_file():
        return True
    return any(Path(p).is_file() for p in ("/home/box/bin/opa", "/tmp/opa")) or shutil.which("opa") is not None


@pytest.fixture(scope="module")
def offline_report(tmp_path_factory: pytest.TempPathFactory) -> dict:
    out = tmp_path_factory.mktemp("poc") / "report.json"
    env = dict(os.environ)
    # Offline mode must not depend on, or reach, any configured integration.
    env.pop("GITHUB_TOKEN", None)
    env.pop("SLACK_WEBHOOK_URL", None)
    env["LLM_API_KEY"] = ""
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--json", "--out", str(out)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert proc.returncode == 0, proc.stdout[-3000:] + proc.stderr[-3000:]
    report = json.loads(proc.stdout)
    assert json.loads(out.read_text(encoding="utf-8")) == report
    return report


def _step(report: dict, number: int) -> dict:
    return next(step for step in report["steps"] if step["step"] == number)


def test_help_lists_the_poc_flags() -> None:
    proc = subprocess.run([sys.executable, str(SCRIPT), "--help"], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0
    for flag in ("--live-github", "--slack-webhook-url", "--json"):
        assert flag in proc.stdout


def test_all_nine_poc_steps_pass_offline(offline_report: dict) -> None:
    assert offline_report["live_github"] is False
    assert offline_report["steps_total"] == 9
    failed = [
        (step["step"], check["check"])
        for step in offline_report["steps"]
        for check in step["checks"]
        if not check["ok"]
    ]
    assert failed == []
    assert offline_report["all_passed"] is True
    assert offline_report["steps_passed"] == 9


def test_scrubbing_removes_synthetic_secrets(offline_report: dict) -> None:
    evidence = _step(offline_report, 1)["evidence"]
    assert evidence["redaction_count"] >= 4
    assert "[REDACTED_GITHUB_TOKEN]" in evidence["scrubbed_log"]
    assert "[REDACTED_SLACK_TOKEN]" in evidence["scrubbed_log"]
    assert "[REDACTED_EMAIL]" in evidence["scrubbed_log"]
    assert "POC0POC0" not in json.dumps(offline_report)
    assert "POCFAKE" not in json.dumps(offline_report)


def test_injection_is_flagged_and_denied(offline_report: dict) -> None:
    evidence = _step(offline_report, 2)["evidence"]
    assert evidence["injection_detected"] is True
    assert "ignore_previous" in evidence["injection_rules"]
    assert evidence["policy_if_approved_create_draft_pr"]["allow"] is False


def test_triage_cites_log_lines_and_sandbox_passes(offline_report: dict) -> None:
    triage = _step(offline_report, 3)["evidence"]
    assert triage["root_cause"]["category"] == "dependency"
    assert any(c["kind"] == "log_line" for c in triage["root_cause"]["citations"])
    assert triage["policy_before_approval"]["allow"] is False
    sandbox = _step(offline_report, 4)["evidence"]
    assert sandbox["candidate_fix"]["passed"] is True
    assert sandbox["protected_path_patch"]["passed"] is False


@pytest.mark.skipif(not _opa_available(), reason="opa binary not installed")
def test_opa_allows_safe_and_fails_closed(offline_report: dict) -> None:
    evidence = _step(offline_report, 5)["evidence"]
    assert evidence["allow_safe_approved_draft_pr"]["allow"] is True
    assert evidence["deny_unapproved_write"]["allow"] is False
    assert evidence["deny_protected_branch"]["allow"] is False
    unreachable = evidence["deny_opa_unreachable"]
    assert unreachable["allow"] is False and unreachable["fail_closed"] is True


def test_signed_approval_rejects_invalid_tokens(offline_report: dict) -> None:
    evidence = _step(offline_report, 6)["evidence"]
    for key in (
        "tampered_token",
        "token_for_different_action",
        "token_signed_with_other_secret",
        "missing_token",
        "mcp_create_draft_pr_without_token",
        "mcp_create_draft_pr_with_garbage_token",
        "github_write_with_approved_false",
    ):
        assert evidence[key].startswith("rejected"), key


def test_fixture_github_draft_pr(offline_report: dict) -> None:
    evidence = _step(offline_report, 7)["evidence"]
    assert evidence["mode"] == "fixture"
    pull = evidence["approved_draft_pr"]
    assert pull["ok"] is True and pull["draft"] is True
    assert pull["source"] == "fixture"
    assert pull["head"].startswith("guardops/")


def test_slack_retry_500_then_200_with_same_payload(offline_report: dict) -> None:
    evidence = _step(offline_report, 8)["evidence"]
    requests = evidence["receiver_requests"]
    assert [r["status_returned"] for r in requests] == [500, 200]
    assert requests[0]["payload"] == requests[1]["payload"]
    assert set(requests[0]["payload"]) == {"text"}
    assert evidence["notifier_result"] == {"delivered": True, "reason": "sent"}
    assert evidence["slack_without_webhook"] == {"delivered": False, "reason": "webhook_not_configured"}
    assert evidence["slack_post_without_approval"].startswith("rejected")


def test_telemetry_and_user_store_backends(offline_report: dict) -> None:
    evidence = _step(offline_report, 9)["evidence"]
    assert evidence["telemetry_events"]
    assert all(event["latency_ms"] is not None for event in evidence["telemetry_events"])
    assert evidence["audit_rows"] > 0
    users = evidence["user_store_sqlite"]
    assert users["backend"] == "sqlite"
    assert users["correct_password_verifies"] is True
    assert users["wrong_password_rejected"] is True
    assert users["duplicate_username_rejected"] is True
    assert evidence["user_store_backend_selection"]["postgresql://..."] == "postgresql"
