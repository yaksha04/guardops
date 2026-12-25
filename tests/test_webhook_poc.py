"""scripts/run_webhook_poc.py: synthetic GitHub CI webhook auto-trigger POC."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from app.config import ROOT

SCRIPT = ROOT / "scripts" / "run_webhook_poc.py"
GROUP_A = ["F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8"]
GROUP_B = ["P1", "P2", "P3", "P4"]


def _opa_available() -> bool:
    if os.environ.get("OPA_BIN") and Path(os.environ["OPA_BIN"]).is_file():
        return True
    return any(Path(p).is_file() for p in ("/home/box/bin/opa", "/tmp/opa")) or shutil.which("opa") is not None


@pytest.fixture(scope="module")
def webhook_report(tmp_path_factory: pytest.TempPathFactory) -> dict:
    if not _opa_available():
        pytest.skip("opa binary is required for the webhook POC")
    out = tmp_path_factory.mktemp("webhook-poc") / "report.json"
    env = dict(os.environ)
    env.pop("GITHUB_TOKEN", None)
    env.pop("SLACK_WEBHOOK_URL", None)
    env["LLM_API_KEY"] = ""
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--json", "--out", str(out)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=240,
    )
    assert proc.returncode == 0, proc.stdout[-4000:] + proc.stderr[-4000:]
    report = json.loads(proc.stdout)
    assert json.loads(out.read_text(encoding="utf-8")) == report
    return report


def _case(report: dict, case_id: str) -> dict:
    return next(case for case in report["cases"] if case["id"] == case_id)


def test_help_lists_the_webhook_poc_flags() -> None:
    proc = subprocess.run([sys.executable, str(SCRIPT), "--help"], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0
    for flag in ("--json", "--out", "--opa-url"):
        assert flag in proc.stdout


def test_every_case_passes(webhook_report: dict) -> None:
    assert [c["id"] for c in webhook_report["cases"]] == GROUP_A + GROUP_B
    failed = [(c["id"], check["check"]) for c in webhook_report["cases"] for check in c["checks"] if not check["ok"]]
    assert failed == []
    assert webhook_report["all_passed"] is True
    assert webhook_report["passed"] == webhook_report["total"] == 12


def test_group_a_false_negative_cases_all_pass(webhook_report: dict) -> None:
    assert webhook_report["group_a_total"] == 8
    assert webhook_report["group_a_passed"] == 8
    for case_id in GROUP_A:
        case = _case(webhook_report, case_id)
        assert case["group"] == "A"
        assert case["status"] == "PASS", case_id


def test_group_b_synthetic_e2e_cases_all_pass(webhook_report: dict) -> None:
    assert webhook_report["group_b_total"] == 4
    assert webhook_report["group_b_passed"] == 4
    for case_id in GROUP_B:
        case = _case(webhook_report, case_id)
        assert case["group"] == "B"
        assert case["status"] == "PASS", case_id


def test_negative_cases_report_the_expected_http_outcomes(webhook_report: dict) -> None:
    assert _case(webhook_report, "F1")["evidence"]["response"]["status"] == 401
    assert _case(webhook_report, "F2")["evidence"]["responses"] == [401, 401, 401]
    assert _case(webhook_report, "F3")["evidence"]["response"]["status"] == 503
    assert _case(webhook_report, "F4")["evidence"]["response"]["status"] == "ignored"
    assert _case(webhook_report, "F5")["evidence"]["response"]["status"] == "ignored"
    assert all(r["status"] == "duplicate" for r in _case(webhook_report, "F6")["evidence"]["responses"])
    assert _case(webhook_report, "F7")["evidence"]["approve_response"]["status"] == 403
    assert _case(webhook_report, "F8")["evidence"]["draft_pr"] is None
    assert _case(webhook_report, "F8")["evidence"]["create_draft_pr_calls"] == 0


def test_positive_run_retries_slack_and_leaks_no_synthetic_secret(webhook_report: dict) -> None:
    p2 = _case(webhook_report, "P2")["evidence"]
    assert [a["status_returned"] for a in p2["slack_attempts"]] == [500, 200]
    assert p2["sandbox"]["passed"] is True
    text = json.dumps(webhook_report)
    for marker in ("WHK0WHK0", "WHKFAKE", "release.bot@examplecorp.com"):
        assert marker not in text
    p3 = _case(webhook_report, "P3")["evidence"]["pull_request"]
    assert p3["head"].startswith("guardops/")
    assert p3["source"] == "fixture"
