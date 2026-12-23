"""Print the telemetry a discovery session actually stored.

Read-only. A missing database is an error, not an empty new file. NULL
columns print as "not measured" so nobody copies an estimate into the
submission pack.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import load_settings  # noqa: E402

COLUMNS = (
    "id",
    "created_at",
    "kind",
    "latency_ms",
    "tokens_in",
    "tokens_out",
    "cost_usd",
    "error_count",
    "triage_duration_sec",
    "detail",
)


def _cell(value: object) -> str:
    if value is None:
        return "not measured"
    return str(value)


def read_events(
    db_path: Path,
    since: str | None = None,
    until: str | None = None,
) -> list[dict[str, object]]:
    """Return stored telemetry rows. Does not create or modify the database."""
    if not db_path.is_file():
        raise FileNotFoundError(f"No telemetry database at {db_path}")
    uri = f"file:{db_path.resolve()}?mode=ro"
    query = f"SELECT {', '.join(COLUMNS)} FROM telemetry_events"
    clauses: list[str] = []
    args: list[str] = []
    if since:
        clauses.append("created_at >= ?")
        args.append(since)
    if until:
        clauses.append("created_at <= ?")
        args.append(until)
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY id ASC"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(query, args).fetchall()
    finally:
        conn.close()
    return [{name: row[name] for name in COLUMNS} for row in rows]


def render_markdown(rows: list[dict[str, object]]) -> str:
    lines = [
        "| " + " | ".join(COLUMNS) + " |",
        "| " + " | ".join("---" for _ in COLUMNS) + " |",
    ]
    for row in rows:
        cells = [_cell(row[name]).replace("|", "\\|").replace("\n", " ") for name in COLUMNS]
        lines.append("| " + " | ".join(cells) + " |")
    if not rows:
        lines.append("")
        lines.append("No telemetry rows in this window. Leave the session numbers blank.")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=None, help="SQLite file. Defaults to DATABASE_PATH.")
    parser.add_argument("--since", default=None, help="UTC start, like 2026-12-23T10:00:00Z")
    parser.add_argument("--until", default=None, help="UTC end, like 2026-12-23T10:30:00Z")
    args = parser.parse_args(argv)
    db_path = args.db if args.db is not None else load_settings().database_path
    try:
        rows = read_events(db_path, args.since, args.until)
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    sys.stdout.write(render_markdown(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
