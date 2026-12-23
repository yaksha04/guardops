"""The session export copies stored telemetry and never fills gaps."""

from pathlib import Path

import pytest

from app.telemetry import TelemetryStore
from scripts.export_session_telemetry import main, read_events, render_markdown


def test_missing_database_is_not_created(tmp_path: Path) -> None:
    missing = tmp_path / "absent.sqlite"
    with pytest.raises(FileNotFoundError):
        read_events(missing)
    assert not missing.exists()
    assert main(["--db", str(missing)]) == 1
    assert not missing.exists()


def test_null_columns_stay_unmeasured(tmp_path: Path) -> None:
    db = tmp_path / "t.sqlite"
    store = TelemetryStore(db)
    store.record_event("triage", latency_ms=42, triage_duration_sec=1.5, detail="session")
    rows = read_events(db)
    assert len(rows) == 1
    assert rows[0]["cost_usd"] is None
    text = render_markdown(rows)
    assert "42" in text
    assert "not measured" in text


def test_window_excludes_rows_outside_it(tmp_path: Path) -> None:
    db = tmp_path / "t.sqlite"
    store = TelemetryStore(db)
    store.record_event("triage", latency_ms=10, detail="inside")
    assert read_events(db, since="2999-01-01T00:00:00Z") == []
    assert "No telemetry rows" in render_markdown([])
