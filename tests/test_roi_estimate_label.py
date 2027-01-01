"""Tests that ROI hours-saved is explicitly labelled as an estimate with its formula."""

from __future__ import annotations

from pathlib import Path

from app.telemetry import TelemetryStore


def test_roi_summary_labels_hours_saved_as_estimate_with_formula(tmp_path: Path) -> None:
    store = TelemetryStore(tmp_path / "roi_est.sqlite")
    store.record_triage_outcome(
        "t-1",
        workspace_id="ws-1",
        repo="acme/demo",
        branch="feat/a",
        source="dashboard",
        status="approved",
        flaky_suppressed=False,
        prompt_tokens=10,
        completion_tokens=10,
        total_tokens=20,
        cost_usd=0.0,
    )
    store.record_triage_outcome(
        "t-2",
        workspace_id="ws-1",
        repo="acme/demo",
        branch="feat/b",
        source="dashboard",
        status="proposed",
        flaky_suppressed=True,
        prompt_tokens=10,
        completion_tokens=10,
        total_tokens=20,
        cost_usd=0.0,
    )
    roi = store.get_workspace_roi("ws-1")
    assert roi["hours_saved_is_estimate"] is True
    assert roi["hours_saved_formula"] == "approved_count * 0.35h + flaky_suppressed_count * 0.15h"
    assert roi["estimated_hours_saved"] == round(1 * 0.35 + 1 * 0.15, 2)
