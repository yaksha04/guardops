"""Pytest wrapper for the Guardrails, Flaky, Verification, ROI & Multi-Source Webhook synthetic POC."""

from __future__ import annotations

from scripts.run_guardrails_poc import run_suite


def test_guardrails_poc_all_cases_pass():
    report = run_suite()
    assert report["ok"] is True, f"POC failed: {report}"
    assert report["false_passed"] == 6
    assert report["false_total"] == 6
    assert report["positive_passed"] == 4
    assert report["positive_total"] == 4
    assert report["passed"] == 10
