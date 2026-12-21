"""Telemetry stores measured values and leaves unmeasured costs as NULL."""

from pathlib import Path

from app.telemetry import TelemetryStore, compute_cost_usd


def test_cost_is_null_until_prices_and_tokens_both_exist() -> None:
    assert compute_cost_usd(100, 50, None, None) is None
    assert compute_cost_usd(None, 50, 0.1, 0.2) is None
    assert compute_cost_usd(1_000_000, 0, 0.5, 1.5) == 0.5


def test_event_persists_null_cost_and_measured_latency(tmp_path: Path) -> None:
    store = TelemetryStore(tmp_path / "t.sqlite")
    store.record_event(
        "triage",
        latency_ms=42,
        tokens_in=None,
        tokens_out=None,
        cost_usd=None,
        error_count=0,
        triage_duration_sec=0.25,
        detail="heuristic",
    )
    row = store.recent_events(limit=1)[0]
    assert row.latency_ms == 42
    assert row.tokens_in is None
    assert row.cost_usd is None
    assert row.triage_duration_sec == 0.25
    assert row.error_count == 0


def test_audit_and_triage_round_trip(tmp_path: Path) -> None:
    store = TelemetryStore(tmp_path / "t.sqlite")
    store.write_audit(
        action="create_draft_pr",
        allow=False,
        reasons=["opa_unreachable"],
        redacted_input={"action": "create_draft_pr", "log": "[REDACTED_GITHUB_TOKEN]"},
        triage_id="t-1",
    )
    audit = store.recent_audit(triage_id="t-1")
    assert audit[0]["allow"] is False
    assert "opa_unreachable" in audit[0]["reasons"]
    store.save_triage("t-1", {"status": "stored"})
    assert store.load_triage("t-1") == {"status": "stored"}
    assert store.load_triage("missing") is None
