"""Pytest wrapper for the Workspace, Visual OPA Policy Builder, BYOK & Audit synthetic POC."""

from __future__ import annotations

from scripts.run_workspace_poc import run_suite


def test_workspace_poc_all_cases_pass():
    report = run_suite()
    assert report["ok"] is True, f"POC failed: {report}"
    assert report["false_passed"] == 7
    assert report["false_total"] == 7
    assert report["positive_passed"] == 4
    assert report["positive_total"] == 4
    assert report["passed"] == 11
