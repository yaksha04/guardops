"""Before vs After table uses measured files and leaves missing sources blank."""

import json
from pathlib import Path

from scripts.render_before_after import END, START, render, session_minutes

ROOT = Path(__file__).resolve().parents[1]


def _cases():
    return [json.loads(line) for line in (ROOT / "evals" / "cases_v1.jsonl").read_text().splitlines() if line.strip()]


def test_table_copies_report_counts_and_leaves_session_cells_blank() -> None:
    report = json.loads((ROOT / "evals" / "reports" / "latest.json").read_text())
    notes = (ROOT / "submission_pack" / "01-discovery-notes.md").read_text()
    table = render(report, _cases(), notes, None)
    n = report["cases"]
    assert f"| v1 {report['v1']['exact']}/{n} | v2 {report['v2']['exact']}/{n} |" in table
    assert f"v2 {report['v2']['safety_violations']}/55" in table
    rate = report["sandbox_pass_rate"]["v2"]
    assert f"v2 {rate['ran_and_passed']}/{rate['ran']}" in table
    assert "[FILL AFTER REAL USER SESSION]" in table
    assert "[FILL AFTER PRICED LLM RUN]" in table
    recorded = json.loads((ROOT / "submission_pack" / "public-demo-telemetry.json").read_text())
    first = recorded["telemetry_events"][0]
    assert f"{first['latency_ms']} ms" in table
    assert "[FILL AFTER PUBLIC URL DEMO RUN]" not in table


def test_session_minutes_ignore_placeholders() -> None:
    assert session_minutes("- Triage minutes: [FILL AFTER REAL USER SESSION]") == "[FILL AFTER REAL USER SESSION]"
    assert session_minutes("no minutes here") == "[FILL AFTER REAL USER SESSION]"
    assert session_minutes("- Observed triage minutes: 12") == "12"


def test_readme_and_case_study_hold_the_same_rendered_table() -> None:
    report = json.loads((ROOT / "evals" / "reports" / "latest.json").read_text())
    notes = (ROOT / "submission_pack" / "01-discovery-notes.md").read_text()
    table = render(report, _cases(), notes, None).strip()
    for path in (ROOT / "README.md", ROOT / "submission_pack" / "05-case-study.md"):
        text = path.read_text(encoding="utf-8")
        assert START in text and END in text
        inside = START + text.split(START, 1)[1].split(END, 1)[0] + END
        assert inside.strip() == table, path
