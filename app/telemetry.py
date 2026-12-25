"""SQLite telemetry and the redacted OPA audit log.

Columns that were not measured stay NULL. In particular `cost_usd` is NULL
unless the operator set both token prices and the provider returned token counts.
This module does not fill those cells with estimates.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def compute_cost_usd(
    tokens_in: int | None,
    tokens_out: int | None,
    price_input_per_mtok: float | None,
    price_output_per_mtok: float | None,
) -> float | None:
    """Return a cost only when every input was actually provided."""
    if tokens_in is None or tokens_out is None:
        return None
    if price_input_per_mtok is None or price_output_per_mtok is None:
        return None
    return (tokens_in * price_input_per_mtok + tokens_out * price_output_per_mtok) / 1_000_000


@dataclass(frozen=True)
class TelemetryRow:
    """One stored measurement. Nullable fields mirror the SQLite columns."""

    id: int
    created_at: str
    kind: str
    latency_ms: int | None
    tokens_in: int | None
    tokens_out: int | None
    cost_usd: float | None
    error_count: int
    triage_duration_sec: float | None
    detail: str


class TelemetryStore:
    """Owns the shared SQLite file: metrics, audit, and saved triage payloads."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS telemetry_events (
                    id INTEGER PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    latency_ms INTEGER,
                    tokens_in INTEGER,
                    tokens_out INTEGER,
                    cost_usd REAL,
                    error_count INTEGER NOT NULL DEFAULT 0,
                    triage_duration_sec REAL,
                    detail TEXT
                );

                CREATE TABLE IF NOT EXISTS audit_events (
                    id INTEGER PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    triage_id TEXT,
                    action TEXT NOT NULL,
                    allow INTEGER NOT NULL,
                    reasons TEXT NOT NULL,
                    input_redacted TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS triages (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS webhook_events (
                    id INTEGER PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    delivery_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    action TEXT NOT NULL,
                    repo TEXT NOT NULL,
                    workflow_name TEXT NOT NULL,
                    branch TEXT NOT NULL,
                    commit_sha TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    run_url TEXT NOT NULL,
                    conclusion TEXT NOT NULL,
                    status TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    triage_id TEXT,
                    slack_notified INTEGER NOT NULL DEFAULT 0,
                    slack_status TEXT NOT NULL DEFAULT '',
                    simulated INTEGER NOT NULL DEFAULT 0
                );

                CREATE INDEX IF NOT EXISTS idx_webhook_delivery ON webhook_events(delivery_id);
                CREATE INDEX IF NOT EXISTS idx_webhook_repo_run ON webhook_events(repo, run_id);

                CREATE TABLE IF NOT EXISTS app_installations (
                    id INTEGER PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    external_id TEXT NOT NULL,
                    account_name TEXT NOT NULL DEFAULT '',
                    setup_action TEXT NOT NULL DEFAULT '',
                    channel TEXT NOT NULL DEFAULT '',
                    token_present INTEGER NOT NULL DEFAULT 0,
                    meta_json TEXT NOT NULL DEFAULT '{}',
                    UNIQUE(provider, external_id)
                );

                CREATE INDEX IF NOT EXISTS idx_installations_provider ON app_installations(provider);
                """
            )

    def record_event(
        self,
        kind: str,
        *,
        latency_ms: int | None = None,
        tokens_in: int | None = None,
        tokens_out: int | None = None,
        cost_usd: float | None = None,
        error_count: int = 0,
        triage_duration_sec: float | None = None,
        detail: str = "",
    ) -> int:
        """Insert one measured event. Pass None for anything that was not observed."""
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO telemetry_events (
                    created_at, kind, latency_ms, tokens_in, tokens_out, cost_usd,
                    error_count, triage_duration_sec, detail
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    _utc_now(),
                    kind,
                    latency_ms,
                    tokens_in,
                    tokens_out,
                    cost_usd,
                    error_count,
                    triage_duration_sec,
                    detail,
                ),
            )
            return int(cursor.lastrowid)

    def recent_events(self, limit: int = 20) -> list[TelemetryRow]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM telemetry_events ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            TelemetryRow(
                id=row["id"],
                created_at=row["created_at"],
                kind=row["kind"],
                latency_ms=row["latency_ms"],
                tokens_in=row["tokens_in"],
                tokens_out=row["tokens_out"],
                cost_usd=row["cost_usd"],
                error_count=row["error_count"],
                triage_duration_sec=row["triage_duration_sec"],
                detail=row["detail"] or "",
            )
            for row in rows
        ]

    def write_audit(
        self,
        *,
        action: str,
        allow: bool,
        reasons: list[str],
        redacted_input: object,
        triage_id: str | None = None,
    ) -> int:
        """Persist an OPA decision. `redacted_input` must already be scrubbed."""
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO audit_events (created_at, triage_id, action, allow, reasons, input_redacted)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    _utc_now(),
                    triage_id,
                    action,
                    1 if allow else 0,
                    json.dumps(reasons),
                    json.dumps(redacted_input, sort_keys=True),
                ),
            )
            return int(cursor.lastrowid)

    def recent_audit(self, limit: int = 20, triage_id: str | None = None) -> list[dict]:
        query = "SELECT * FROM audit_events"
        args: tuple[object, ...]
        if triage_id is None:
            query += " ORDER BY id DESC LIMIT ?"
            args = (limit,)
        else:
            query += " WHERE triage_id = ? ORDER BY id DESC LIMIT ?"
            args = (triage_id, limit)
        with self._connect() as conn:
            rows = conn.execute(query, args).fetchall()
        return [
            {
                "id": row["id"],
                "created_at": row["created_at"],
                "triage_id": row["triage_id"],
                "action": row["action"],
                "allow": bool(row["allow"]),
                "reasons": json.loads(row["reasons"]),
                "input_redacted": row["input_redacted"],
            }
            for row in rows
        ]

    def save_triage(self, triage_id: str, payload: dict) -> None:
        encoded = json.dumps(payload)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO triages (id, created_at, payload) VALUES (?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET payload = excluded.payload
                """,
                (triage_id, _utc_now(), encoded),
            )

    def load_triage(self, triage_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT payload FROM triages WHERE id = ?", (triage_id,)).fetchone()
        if row is None:
            return None
        return json.loads(row["payload"])

    def record_webhook_event(
        self,
        *,
        delivery_id: str,
        event_type: str,
        action: str,
        repo: str,
        workflow_name: str,
        branch: str,
        commit_sha: str,
        run_id: str,
        run_url: str,
        conclusion: str,
        status: str,
        reason: str = "",
        triage_id: str | None = None,
        slack_notified: bool = False,
        slack_status: str = "",
        simulated: bool = False,
    ) -> int:
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO webhook_events (
                    created_at, delivery_id, event_type, action, repo, workflow_name,
                    branch, commit_sha, run_id, run_url, conclusion, status, reason,
                    triage_id, slack_notified, slack_status, simulated
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    _utc_now(),
                    delivery_id,
                    event_type,
                    action,
                    repo,
                    workflow_name,
                    branch,
                    commit_sha,
                    run_id,
                    run_url,
                    conclusion,
                    status,
                    reason,
                    triage_id,
                    1 if slack_notified else 0,
                    slack_status,
                    1 if simulated else 0,
                ),
            )
            return int(cursor.lastrowid)

    def update_webhook_event(
        self,
        event_id: int,
        *,
        status: str,
        reason: str = "",
        triage_id: str | None = None,
        slack_notified: bool = False,
        slack_status: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE webhook_events
                SET status = ?, reason = ?, triage_id = ?, slack_notified = ?, slack_status = ?
                WHERE id = ?
                """,
                (
                    status,
                    reason,
                    triage_id,
                    1 if slack_notified else 0,
                    slack_status,
                    event_id,
                ),
            )

    def find_webhook_duplicate(
        self,
        *,
        delivery_id: str = "",
        repo: str = "",
        run_id: str = "",
    ) -> dict | None:
        with self._connect() as conn:
            row = None
            if delivery_id:
                row = conn.execute(
                    "SELECT * FROM webhook_events WHERE delivery_id = ? ORDER BY id DESC LIMIT 1",
                    (delivery_id,),
                ).fetchone()
            if row is None and repo and run_id:
                row = conn.execute(
                    """
                    SELECT * FROM webhook_events
                    WHERE repo = ? AND run_id = ? AND status IN ('accepted', 'triaged', 'blocked', 'failed')
                    ORDER BY id DESC LIMIT 1
                    """,
                    (repo, run_id),
                ).fetchone()
        return self._webhook_row_to_dict(row) if row is not None else None

    def get_webhook_event(self, event_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM webhook_events WHERE id = ?", (event_id,)).fetchone()
        return self._webhook_row_to_dict(row) if row is not None else None

    def recent_webhook_events(self, limit: int = 20) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM webhook_events ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._webhook_row_to_dict(row) for row in rows]

    @staticmethod
    def _webhook_row_to_dict(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "created_at": row["created_at"],
            "delivery_id": row["delivery_id"],
            "event_type": row["event_type"],
            "action": row["action"],
            "repo": row["repo"],
            "workflow_name": row["workflow_name"],
            "branch": row["branch"],
            "commit_sha": row["commit_sha"],
            "run_id": row["run_id"],
            "run_url": row["run_url"],
            "conclusion": row["conclusion"],
            "status": row["status"],
            "reason": row["reason"],
            "triage_id": row["triage_id"],
            "slack_notified": bool(row["slack_notified"]),
            "slack_status": row["slack_status"],
            "simulated": bool(row["simulated"]),
        }

    def save_installation(
        self,
        *,
        provider: str,
        external_id: str,
        account_name: str = "",
        setup_action: str = "",
        channel: str = "",
        token_present: bool = False,
        meta: dict | None = None,
    ) -> dict:
        """Persist a GitHub App or Slack workspace installation without exposing raw tokens."""
        safe_meta = {
            str(k): v
            for k, v in (meta or {}).items()
            if not any(word in str(k).lower() for word in ("token", "secret", "password", "private_key"))
        }
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO app_installations (
                    created_at, provider, external_id, account_name,
                    setup_action, channel, token_present, meta_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(provider, external_id) DO UPDATE SET
                    created_at = excluded.created_at,
                    account_name = CASE WHEN excluded.account_name != '' THEN excluded.account_name ELSE app_installations.account_name END,
                    setup_action = CASE WHEN excluded.setup_action != '' THEN excluded.setup_action ELSE app_installations.setup_action END,
                    channel = CASE WHEN excluded.channel != '' THEN excluded.channel ELSE app_installations.channel END,
                    token_present = excluded.token_present,
                    meta_json = excluded.meta_json
                """,
                (
                    now,
                    provider,
                    str(external_id),
                    account_name,
                    setup_action,
                    channel,
                    1 if token_present else 0,
                    json.dumps(safe_meta, sort_keys=True),
                ),
            )
            row = conn.execute(
                "SELECT * FROM app_installations WHERE provider = ? AND external_id = ?",
                (provider, str(external_id)),
            ).fetchone()
        return self._installation_row_to_dict(row)

    def list_installations(self, provider: str | None = None, limit: int = 50) -> list[dict]:
        with self._connect() as conn:
            if provider:
                rows = conn.execute(
                    "SELECT * FROM app_installations WHERE provider = ? ORDER BY id DESC LIMIT ?",
                    (provider, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM app_installations ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._installation_row_to_dict(row) for row in rows]

    @staticmethod
    def _installation_row_to_dict(row: sqlite3.Row) -> dict:
        provider = row["provider"]
        base = {
            "id": row["id"],
            "created_at": row["created_at"],
            "provider": provider,
        }
        if provider == "github":
            base.update(
                {
                    "installation_id": row["external_id"],
                    "account_login": row["account_name"],
                    "setup_action": row["setup_action"],
                }
            )
        elif provider == "slack":
            base.update(
                {
                    "team_id": row["external_id"],
                    "team_name": row["account_name"],
                    "channel": row["channel"],
                    "bot_token_present": bool(row["token_present"]),
                }
            )
        else:
            base.update(
                {
                    "external_id": row["external_id"],
                    "account_name": row["account_name"],
                }
            )
        return base
