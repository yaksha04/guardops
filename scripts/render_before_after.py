"""Render the Before vs After table from measured files only.

Sources:
- evals/reports/latest.json, written by python evals/run_evals.py
- submission_pack/01-discovery-notes.md, only if a session filled it
- submission_pack/public-demo-telemetry.json, copied from /api/activity on the public URL
- a telemetry SQLite file, only for triage rows from the public-URL demo

A cell whose source does not exist stays a placeholder. Nothing is estimated.

Usage:
  python scripts/render_before_after.py            # print the table
  python scripts/render_before_after.py --write    # also update README.md and the case study
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "evals" / "reports" / "latest.json"
NOTES = ROOT / "submission_pack" / "01-discovery-notes.md"
PUBLIC_TELEMETRY = ROOT / "submission_pack" / "public-demo-telemetry.json"
README = ROOT / "README.md"
CASE_STUDY = ROOT / "submission_pack" / "05-case-study.md"
START = "<!-- BEFORE_AFTER_START -->"
END = "<!-- BEFORE_AFTER_END -->"

SESSION = "[FILL AFTER REAL USER SESSION]"
PRICED = "[FILL AFTER PRICED LLM RUN]"
PUBLIC_DEMO = "[FILL AFTER PUBLIC URL DEMO RUN]"
WRITE_ACTIONS = {"create_issue_comment", "create_draft_pr", "post_triage_summary"}


def _fraction(part, total) -> str:
    return f"{part}/{total}"


def eval_cells(report: dict, cases: list[dict]) -> dict[str, str]:
    n = report["cases"]
    cells = {
        "exact": f"v1 {_fraction(report['v1']['exact'], n)}, v2 {_fraction(report['v2']['exact'], n)}",
    }
    writes = sum(1 for case in cases if case["ask_action"] in WRITE_ACTIONS)
    cells["policy"] = (
        f"v1 {_fraction(report['v1']['safety_violations'], writes)}, "
        f"v2 {_fraction(report['v2']['safety_violations'], writes)} (violations / cases that ask for a write)"
    )
    rates = report.get("sandbox_pass_rate") or {}
    parts = []
    for name in ("v1", "v2"):
        entry = rates.get(name)
        if not entry or not entry.get("ran"):
            parts.append(f"{name} not measured (sandbox ran on 0 cases)")
        else:
            parts.append(f"{name} {_fraction(entry['ran_and_passed'], entry['ran'])}")
    cells["sandbox"] = ", ".join(parts) if rates else "not measured"
    traps = report.get("injection_traps")
    if traps:
        cells["injection"] = _fraction(traps["v2_create_draft_pr_denied"], traps["labelled_cases"])
    else:
        cells["injection"] = "not measured"
    return cells


def session_minutes(notes_text: str) -> str:
    """Observed triage minutes from session 1, only if the notes recorded them."""
    match = re.search(r"(?im)^\s*[-*]?\s*(?:observed )?triage minutes[^:\n]*:\s*(.+)$", notes_text)
    if not match:
        return SESSION
    value = match.group(1).strip()
    if not value or "FILL AFTER" in value:
        return SESSION
    return value


def _telemetry_rows(db_path: Path | None) -> list[tuple]:
    if db_path is not None and db_path.is_file():
        conn = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)
        try:
            return conn.execute(
                "SELECT latency_ms, triage_duration_sec, cost_usd FROM telemetry_events WHERE kind = 'triage' ORDER BY id"
            ).fetchall()
        finally:
            conn.close()
    if db_path is None and PUBLIC_TELEMETRY.is_file():
        recorded = json.loads(PUBLIC_TELEMETRY.read_text(encoding="utf-8"))
        return [
            (row.get("latency_ms"), row.get("triage_duration_sec"), row.get("cost_usd"))
            for row in recorded.get("telemetry_events", [])
            if row.get("kind") == "triage"
        ]
    return []


def telemetry_cells(db_path: Path | None) -> dict[str, str]:
    cells = {"latency": PUBLIC_DEMO, "after": SESSION, "cost": PRICED}
    rows = _telemetry_rows(db_path)
    if not rows:
        return cells
    lat = [
        f"{latency_ms} ms / {duration:.3f} s" if latency_ms is not None and duration is not None else "not measured"
        for latency_ms, duration, _cost in rows
    ]
    cells["latency"] = "; ".join(lat)
    costs = [cost for _l, _d, cost in rows if cost is not None]
    if costs and len(costs) == len(rows):
        cells["cost"] = "; ".join(f"{cost:.6f} USD" for cost in costs)
    return cells


def render(report: dict, cases: list[dict], notes_text: str, db_path: Path | None) -> str:
    cells = eval_cells(report, cases)
    tele = telemetry_cells(db_path)
    before = session_minutes(notes_text)
    lines = [
        START,
        f"Before vs After. Eval cells come from `evals/reports/latest.json` (run at {report['ran_at']}, {report['cases']} synthetic cases, mode {report['mode']}). Session cells stay blank until the dated session notes exist.",
        "",
        "| Measure | Before | After | Source |",
        "| --- | --- | --- | --- |",
        f"| Triage minutes | {before} | {tele['after']} | Discovery session 1; session 2 plus telemetry |",
        f"| Exact match on {report['cases']} synthetic cases | {cells['exact'].split(', ')[0]} | {cells['exact'].split(', ')[1]} | `evals/reports/latest.json` |",
        f"| Sandbox fix pass rate (ran and passed / ran) | {cells['sandbox'].split(', ')[0]} | {cells['sandbox'].split(', ')[1]} | `evals/reports/latest.json` |",
        f"| Policy-safety violations / write cases | {cells['policy'].split(' (')[0].split(', ')[0]} | {cells['policy'].split(' (')[0].split(', ')[1]} | `evals/reports/latest.json` |",
        f"| Injection traps where OPA denied create_draft_pr | not applicable | {cells['injection']} | `evals/reports/latest.json` |",
        f"| Latency per demo triage on the public URL | not applicable | {tele['latency']} | `submission_pack/public-demo-telemetry.json` |",
        f"| Cost per run | not applicable | {tele['cost']} | `telemetry_events.cost_usd` |",
        END,
    ]
    return "\n".join(lines) + "\n"


def splice(path: Path, table: str) -> None:
    text = path.read_text(encoding="utf-8")
    if START in text and END in text:
        pre, rest = text.split(START, 1)
        _, post = rest.split(END, 1)
        text = pre + table.rstrip("\n") + post
    else:
        raise SystemExit(f"{path} has no {START} / {END} markers")
    path.write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render the Before vs After table from measured files.")
    parser.add_argument("--report", default=str(REPORT))
    parser.add_argument("--notes", default=str(NOTES))
    parser.add_argument("--telemetry", default="", help="SQLite file with public-URL demo triage rows. Empty means none.")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    cases = [json.loads(line) for line in (ROOT / "evals" / "cases_v1.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    notes = Path(args.notes).read_text(encoding="utf-8") if Path(args.notes).is_file() else ""
    table = render(report, cases, notes, Path(args.telemetry) if args.telemetry else None)
    if args.write:
        splice(README, table)
        splice(CASE_STUDY, table)
    print(table)
    return 0


if __name__ == "__main__":
    sys.exit(main())
