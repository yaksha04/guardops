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

                CREATE TABLE IF NOT EXISTS workspaces (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    slug TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    created_by TEXT NOT NULL,
                    policy_json TEXT NOT NULL,
                    byok_provider TEXT NOT NULL DEFAULT 'none',
                    byok_model TEXT NOT NULL DEFAULT '',
                    byok_api_base TEXT NOT NULL DEFAULT '',
                    byok_key_enc TEXT NOT NULL DEFAULT '',
                    byok_key_hint TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS workspace_members (
                    workspace_id TEXT NOT NULL,
                    username TEXT NOT NULL,
                    role TEXT NOT NULL,
                    added_at TEXT NOT NULL,
                    added_by TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (workspace_id, username)
                );

                CREATE INDEX IF NOT EXISTS idx_ws_members_user ON workspace_members(username);

                CREATE TABLE IF NOT EXISTS user_active_workspace (
                    username TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS workspace_guardrails (
                    workspace_id TEXT PRIMARY KEY,
                    daily_triage_limit INTEGER NOT NULL DEFAULT 50,
                    daily_cost_cap_usd REAL NOT NULL DEFAULT 0.0,
                    enforce_free_tier_only INTEGER NOT NULL DEFAULT 1,
                    circuit_breaker_max_failures INTEGER NOT NULL DEFAULT 5,
                    circuit_breaker_window_sec INTEGER NOT NULL DEFAULT 600,
                    circuit_breaker_open INTEGER NOT NULL DEFAULT 0,
                    circuit_breaker_reason TEXT NOT NULL DEFAULT '',
                    circuit_breaker_tripped_at TEXT NOT NULL DEFAULT '',
                    consecutive_failures INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS flaky_tests (
                    id INTEGER PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    signature TEXT NOT NULL,
                    repo TEXT NOT NULL DEFAULT '',
                    test_name TEXT NOT NULL DEFAULT '',
                    sample_error TEXT NOT NULL DEFAULT '',
                    occurrences INTEGER NOT NULL DEFAULT 1,
                    pass_count INTEGER NOT NULL DEFAULT 0,
                    fail_count INTEGER NOT NULL DEFAULT 1,
                    last_status TEXT NOT NULL DEFAULT 'fail',
                    oscillations INTEGER NOT NULL DEFAULT 0,
                    quarantined INTEGER NOT NULL DEFAULT 0,
                    quarantined_by TEXT NOT NULL DEFAULT '',
                    quarantined_at TEXT NOT NULL DEFAULT '',
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    UNIQUE(workspace_id, signature)
                );

                CREATE INDEX IF NOT EXISTS idx_flaky_ws ON flaky_tests(workspace_id);

                CREATE TABLE IF NOT EXISTS flaky_occurrences (
                    id INTEGER PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    signature TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_flaky_occ_ws_sig ON flaky_occurrences(workspace_id, signature, created_at);

                CREATE TABLE IF NOT EXISTS triage_outcomes (
                    triage_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    repo TEXT NOT NULL DEFAULT '',
                    branch TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT 'dashboard',
                    status TEXT NOT NULL DEFAULT 'proposed',
                    flaky_suppressed INTEGER NOT NULL DEFAULT 0,
                    prompt_tokens INTEGER NOT NULL DEFAULT 0,
                    completion_tokens INTEGER NOT NULL DEFAULT 0,
                    total_tokens INTEGER NOT NULL DEFAULT 0,
                    cost_usd REAL NOT NULL DEFAULT 0.0,
                    mttr_seconds REAL,
                    created_at TEXT NOT NULL,
                    resolved_at TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_outcomes_ws ON triage_outcomes(workspace_id, created_at);
                CREATE INDEX IF NOT EXISTS idx_outcomes_repo ON triage_outcomes(repo, status);
                """
            )
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(audit_events)").fetchall()}
            if "workspace_id" not in cols:
                conn.execute("ALTER TABLE audit_events ADD COLUMN workspace_id TEXT")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_workspace ON audit_events(workspace_id)")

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
        workspace_id: str | None = None,
    ) -> int:
        """Persist an OPA or RBAC audit decision. `redacted_input` must already be scrubbed."""
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO audit_events (created_at, triage_id, workspace_id, action, allow, reasons, input_redacted)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    _utc_now(),
                    triage_id,
                    workspace_id,
                    action,
                    1 if allow else 0,
                    json.dumps(reasons),
                    json.dumps(redacted_input, sort_keys=True),
                ),
            )
            return int(cursor.lastrowid)

    def recent_audit(
        self,
        limit: int = 20,
        triage_id: str | None = None,
        workspace_id: str | None = None,
    ) -> list[dict]:
        query = "SELECT * FROM audit_events"
        clauses: list[str] = []
        args_list: list[object] = []
        if triage_id is not None:
            clauses.append("triage_id = ?")
            args_list.append(triage_id)
        if workspace_id is not None:
            clauses.append("workspace_id = ?")
            args_list.append(workspace_id)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY id DESC LIMIT ?"
        args_list.append(limit)
        with self._connect() as conn:
            rows = conn.execute(query, tuple(args_list)).fetchall()
        return [
            {
                "id": row["id"],
                "created_at": row["created_at"],
                "triage_id": row["triage_id"],
                "workspace_id": row["workspace_id"],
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

    def recent_triages(self, limit: int = 12) -> list[dict]:
        """Recent stored triages, newest first, as short summaries for the portal."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, created_at, payload FROM triages ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        items: list[dict] = []
        for row in rows:
            try:
                payload = json.loads(row["payload"])
            except (TypeError, ValueError):
                payload = {}
            root = payload.get("root_cause") or {}
            draft = payload.get("draft_pr") or None
            decision = payload.get("decision") or ("approved" if draft else "")
            items.append(
                {
                    "id": row["id"],
                    "created_at": row["created_at"],
                    "category": root.get("category") or "Triage",
                    "summary": root.get("summary") or "",
                    "branch": payload.get("branch") or "",
                    "repo": "/".join(x for x in [payload.get("owner"), payload.get("repo")] if x),
                    "decision": decision,
                    "has_draft_pr": bool(draft),
                    "injection_detected": bool(root.get("injection_detected")) or bool(payload.get("injection_rules")),
                    "verification": (payload.get("verification") or {}).get("status") or "",
                    "fix_summary": (payload.get("remediation") or {}).get("summary") or "",
                    "has_fix": bool((payload.get("remediation") or {}).get("patch_unified_diff")),
                    "tests_ran": bool((payload.get("sandbox") or {}).get("tests_ran")),
                    "sandbox_passed": bool((payload.get("sandbox") or {}).get("passed")),
                }
            )
        return items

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

    # ------------------------------------------------------------------
    # Team Workspaces, RBAC, Visual Policy & Encrypted BYOK persistence
    # ------------------------------------------------------------------

    def create_workspace(
        self,
        *,
        workspace_id: str,
        name: str,
        slug: str,
        created_by: str,
        policy: dict,
    ) -> dict:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO workspaces (
                    id, name, slug, created_at, updated_at, created_by, policy_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (workspace_id, name, slug, now, now, created_by, json.dumps(policy, sort_keys=True)),
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO workspace_members (
                    workspace_id, username, role, added_at, added_by
                ) VALUES (?, ?, 'owner', ?, ?)
                """,
                (workspace_id, created_by, now, created_by),
            )
            row = conn.execute("SELECT * FROM workspaces WHERE id = ?", (workspace_id,)).fetchone()
        return self._workspace_row_to_dict(row)

    def find_workspace_for_repo(
        self,
        *,
        owner: str,
        repo: str,
        installation_id: str = "",
    ) -> dict | None:
        """Resolve which workspace owns an incoming repo or GitHub App installation.

        Checks:
        1. Matching GitHub App installation (by external_id or account_name) whose meta has workspace_id.
        2. Workspace whose slug matches owner/repo, repo, or owner, or whose policy lists the repo.
        3. Falls back to the 'default' workspace if present.
        """
        full_lower = f"{owner}/{repo}".strip("/").lower()
        owner_lower = owner.strip().lower()
        repo_lower = repo.strip().lower()
        slug_full = f"{owner_lower}-{repo_lower}".strip("-")

        if installation_id or owner_lower:
            for inst in self.list_installations("github", limit=100):
                ext_match = bool(installation_id and str(inst.get("external_id") or "") == str(installation_id))
                acct_match = bool(owner_lower and str(inst.get("account_name") or "").strip().lower() == owner_lower)
                if ext_match or acct_match:
                    meta = inst.get("meta") if isinstance(inst.get("meta"), dict) else {}
                    ws_id = str(meta.get("workspace_id") or "").strip()
                    if ws_id:
                        ws = self.get_workspace(ws_id)
                        if ws is not None:
                            return ws

        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM workspaces ORDER BY created_at ASC").fetchall()
        workspaces = [self._workspace_row_to_dict(r) for r in rows]

        for ws in workspaces:
            pol = ws.get("policy") or {}
            repos = pol.get("repos")
            if isinstance(repos, list):
                lowered = {str(item).strip().lower() for item in repos}
                if full_lower in lowered or repo_lower in lowered:
                    return ws

        for ws in workspaces:
            slug = str(ws.get("slug") or "").strip().lower()
            name_lower = str(ws.get("name") or "").strip().lower()
            if slug in (slug_full, repo_lower, owner_lower) or name_lower in (full_lower, repo_lower, owner_lower):
                return ws

        for ws in workspaces:
            if ws.get("id") == "default":
                return ws
        return workspaces[0] if workspaces else None

    def get_workspace(self, workspace_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM workspaces WHERE id = ?", (workspace_id,)).fetchone()
        return self._workspace_row_to_dict(row) if row is not None else None

    def list_user_workspaces(self, username: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT w.*, m.role AS member_role
                FROM workspaces w
                JOIN workspace_members m ON m.workspace_id = w.id
                WHERE m.username = ?
                ORDER BY w.created_at ASC, w.id ASC
                """,
                (username,),
            ).fetchall()
        results = []
        for row in rows:
            item = self._workspace_row_to_dict(row)
            item["role"] = row["member_role"]
            results.append(item)
        return results

    def get_member_role(self, workspace_id: str, username: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT role FROM workspace_members WHERE workspace_id = ? AND username = ?",
                (workspace_id, username),
            ).fetchone()
        return str(row["role"]) if row is not None else None

    def upsert_workspace_member(
        self,
        *,
        workspace_id: str,
        username: str,
        role: str,
        added_by: str,
    ) -> dict:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO workspace_members (workspace_id, username, role, added_at, added_by)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(workspace_id, username) DO UPDATE SET
                    role = excluded.role,
                    added_at = excluded.added_at,
                    added_by = excluded.added_by
                """,
                (workspace_id, username, role, now, added_by),
            )
            row = conn.execute(
                "SELECT * FROM workspace_members WHERE workspace_id = ? AND username = ?",
                (workspace_id, username),
            ).fetchone()
        return {
            "workspace_id": row["workspace_id"],
            "username": row["username"],
            "role": row["role"],
            "added_at": row["added_at"],
            "added_by": row["added_by"],
        }

    def list_workspace_members(self, workspace_id: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT workspace_id, username, role, added_at, added_by
                FROM workspace_members
                WHERE workspace_id = ?
                ORDER BY
                    CASE role WHEN 'owner' THEN 0 WHEN 'approver' THEN 1 ELSE 2 END,
                    username ASC
                """,
                (workspace_id,),
            ).fetchall()
        return [
            {
                "workspace_id": row["workspace_id"],
                "username": row["username"],
                "role": row["role"],
                "added_at": row["added_at"],
                "added_by": row["added_by"],
            }
            for row in rows
        ]

    def get_active_workspace_id(self, username: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT workspace_id FROM user_active_workspace WHERE username = ?",
                (username,),
            ).fetchone()
        return str(row["workspace_id"]) if row is not None else None

    def set_active_workspace_id(self, username: str, workspace_id: str) -> None:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO user_active_workspace (username, workspace_id, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(username) DO UPDATE SET
                    workspace_id = excluded.workspace_id,
                    updated_at = excluded.updated_at
                """,
                (username, workspace_id, now),
            )

    def update_workspace_policy(self, workspace_id: str, policy: dict) -> dict | None:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                "UPDATE workspaces SET policy_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(policy, sort_keys=True), now, workspace_id),
            )
            row = conn.execute("SELECT * FROM workspaces WHERE id = ?", (workspace_id,)).fetchone()
        return self._workspace_row_to_dict(row) if row is not None else None

    def update_workspace_byok(
        self,
        workspace_id: str,
        *,
        provider: str,
        model: str,
        api_base: str,
        key_enc: str,
        key_hint: str,
    ) -> dict | None:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE workspaces
                SET byok_provider = ?, byok_model = ?, byok_api_base = ?,
                    byok_key_enc = ?, byok_key_hint = ?, updated_at = ?
                WHERE id = ?
                """,
                (provider, model, api_base, key_enc, key_hint, now, workspace_id),
            )
            row = conn.execute("SELECT * FROM workspaces WHERE id = ?", (workspace_id,)).fetchone()
        return self._workspace_row_to_dict(row) if row is not None else None

    def clear_workspace_byok(self, workspace_id: str) -> dict | None:
        return self.update_workspace_byok(
            workspace_id,
            provider="none",
            model="",
            api_base="",
            key_enc="",
            key_hint="",
        )

    @staticmethod
    def _workspace_row_to_dict(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "name": row["name"],
            "slug": row["slug"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "created_by": row["created_by"],
            "policy": json.loads(row["policy_json"]),
            "byok": {
                "provider": row["byok_provider"],
                "model": row["byok_model"],
                "api_base": row["byok_api_base"],
                "configured": bool(row["byok_key_enc"] and row["byok_provider"] != "none"),
                "key_hint": row["byok_key_hint"],
            },
            "_byok_key_enc": row["byok_key_enc"],
        }

    # ------------------------------------------------------------------
    # Guardrails (budget caps + circuit breaker)
    # ------------------------------------------------------------------

    def get_workspace_guardrails(self, workspace_id: str) -> dict:
        ws_id = workspace_id or "default"
        now = _utc_now()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM workspace_guardrails WHERE workspace_id = ?",
                (ws_id,),
            ).fetchone()
            if row is None:
                conn.execute(
                    """
                    INSERT INTO workspace_guardrails (workspace_id, updated_at)
                    VALUES (?, ?)
                    """,
                    (ws_id, now),
                )
                row = conn.execute(
                    "SELECT * FROM workspace_guardrails WHERE workspace_id = ?",
                    (ws_id,),
                ).fetchone()
        return self._guardrails_row_to_dict(row)

    def update_workspace_guardrails(
        self,
        workspace_id: str,
        *,
        daily_triage_limit: int | None = None,
        daily_cost_cap_usd: float | None = None,
        enforce_free_tier_only: bool | None = None,
        circuit_breaker_max_failures: int | None = None,
        circuit_breaker_window_sec: int | None = None,
    ) -> dict:
        current = self.get_workspace_guardrails(workspace_id)
        now = _utc_now()
        next_limit = current["daily_triage_limit"] if daily_triage_limit is None else int(daily_triage_limit)
        next_cap = current["daily_cost_cap_usd"] if daily_cost_cap_usd is None else float(daily_cost_cap_usd)
        next_free = current["enforce_free_tier_only"] if enforce_free_tier_only is None else bool(enforce_free_tier_only)
        next_max_fail = (
            current["circuit_breaker_max_failures"]
            if circuit_breaker_max_failures is None
            else int(circuit_breaker_max_failures)
        )
        next_win = (
            current["circuit_breaker_window_sec"]
            if circuit_breaker_window_sec is None
            else int(circuit_breaker_window_sec)
        )
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE workspace_guardrails
                SET daily_triage_limit = ?, daily_cost_cap_usd = ?, enforce_free_tier_only = ?,
                    circuit_breaker_max_failures = ?, circuit_breaker_window_sec = ?, updated_at = ?
                WHERE workspace_id = ?
                """,
                (next_limit, next_cap, int(next_free), next_max_fail, next_win, now, workspace_id or "default"),
            )
            row = conn.execute(
                "SELECT * FROM workspace_guardrails WHERE workspace_id = ?",
                (workspace_id or "default",),
            ).fetchone()
        return self._guardrails_row_to_dict(row)

    def trip_circuit_breaker(self, workspace_id: str, reason: str) -> dict:
        ws_id = workspace_id or "default"
        self.get_workspace_guardrails(ws_id)
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE workspace_guardrails
                SET circuit_breaker_open = 1, circuit_breaker_reason = ?,
                    circuit_breaker_tripped_at = ?, updated_at = ?
                WHERE workspace_id = ?
                """,
                (reason[:240], now, now, ws_id),
            )
            row = conn.execute(
                "SELECT * FROM workspace_guardrails WHERE workspace_id = ?",
                (ws_id,),
            ).fetchone()
        return self._guardrails_row_to_dict(row)

    def reset_circuit_breaker(self, workspace_id: str) -> dict:
        ws_id = workspace_id or "default"
        self.get_workspace_guardrails(ws_id)
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE workspace_guardrails
                SET circuit_breaker_open = 0, circuit_breaker_reason = '',
                    circuit_breaker_tripped_at = '', consecutive_failures = 0, updated_at = ?
                WHERE workspace_id = ?
                """,
                (now, ws_id),
            )
            conn.execute("DELETE FROM flaky_occurrences WHERE workspace_id = ?", (ws_id,))
            row = conn.execute(
                "SELECT * FROM workspace_guardrails WHERE workspace_id = ?",
                (ws_id,),
            ).fetchone()
        return self._guardrails_row_to_dict(row)

    def record_guardrail_failure(self, workspace_id: str, reason: str = "consecutive_failures") -> dict:
        ws_id = workspace_id or "default"
        current = self.get_workspace_guardrails(ws_id)
        now = _utc_now()
        new_count = int(current["consecutive_failures"]) + 1
        should_trip = new_count >= int(current["circuit_breaker_max_failures"])
        with self._connect() as conn:
            if should_trip:
                conn.execute(
                    """
                    UPDATE workspace_guardrails
                    SET consecutive_failures = ?, circuit_breaker_open = 1,
                        circuit_breaker_reason = ?, circuit_breaker_tripped_at = ?, updated_at = ?
                    WHERE workspace_id = ?
                    """,
                    (new_count, reason[:240], now, now, ws_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE workspace_guardrails
                    SET consecutive_failures = ?, updated_at = ?
                    WHERE workspace_id = ?
                    """,
                    (new_count, now, ws_id),
                )
            row = conn.execute(
                "SELECT * FROM workspace_guardrails WHERE workspace_id = ?",
                (ws_id,),
            ).fetchone()
        return self._guardrails_row_to_dict(row)

    def reset_consecutive_failures(self, workspace_id: str) -> None:
        ws_id = workspace_id or "default"
        self.get_workspace_guardrails(ws_id)
        with self._connect() as conn:
            conn.execute(
                "UPDATE workspace_guardrails SET consecutive_failures = 0, updated_at = ? WHERE workspace_id = ?",
                (_utc_now(), ws_id),
            )

    def daily_workspace_usage(self, workspace_id: str, day_prefix: str | None = None) -> dict:
        ws_id = workspace_id or "default"
        prefix = day_prefix or _utc_now()[:10]
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS triage_count,
                    COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
                    COALESCE(SUM(completion_tokens), 0) AS completion_tokens,
                    COALESCE(SUM(total_tokens), 0) AS total_tokens,
                    COALESCE(SUM(cost_usd), 0.0) AS cost_usd
                FROM triage_outcomes
                WHERE workspace_id = ? AND created_at LIKE ?
                """,
                (ws_id, f"{prefix}%"),
            ).fetchone()
        return {
            "day": prefix,
            "triage_count": int(row["triage_count"]) if row else 0,
            "prompt_tokens": int(row["prompt_tokens"]) if row else 0,
            "completion_tokens": int(row["completion_tokens"]) if row else 0,
            "total_tokens": int(row["total_tokens"]) if row else 0,
            "cost_usd": round(float(row["cost_usd"]), 6) if row else 0.0,
        }

    @staticmethod
    def _guardrails_row_to_dict(row: sqlite3.Row) -> dict:
        return {
            "workspace_id": row["workspace_id"],
            "daily_triage_limit": int(row["daily_triage_limit"]),
            "daily_cost_cap_usd": float(row["daily_cost_cap_usd"]),
            "enforce_free_tier_only": bool(row["enforce_free_tier_only"]),
            "circuit_breaker_max_failures": int(row["circuit_breaker_max_failures"]),
            "circuit_breaker_window_sec": int(row["circuit_breaker_window_sec"]),
            "circuit_breaker_open": bool(row["circuit_breaker_open"]),
            "circuit_breaker_reason": row["circuit_breaker_reason"],
            "circuit_breaker_tripped_at": row["circuit_breaker_tripped_at"],
            "consecutive_failures": int(row["consecutive_failures"]),
            "updated_at": row["updated_at"],
        }

    # ------------------------------------------------------------------
    # Flaky test detector & quarantine
    # ------------------------------------------------------------------

    def record_flaky_observation(
        self,
        workspace_id: str,
        signature: str,
        *,
        repo: str = "",
        test_name: str = "",
        sample_error: str = "",
        status: str = "fail",
        window_sec: int = 600,
    ) -> dict:
        ws_id = workspace_id or "default"
        now = _utc_now()
        cutoff_ts = datetime.now(timezone.utc).timestamp() - max(10, int(window_sec))
        cutoff = datetime.fromtimestamp(cutoff_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO flaky_occurrences (workspace_id, signature, created_at) VALUES (?, ?, ?)",
                (ws_id, signature, now),
            )
            recent_row = conn.execute(
                """
                SELECT COUNT(*) AS cnt FROM flaky_occurrences
                WHERE workspace_id = ? AND signature = ? AND created_at >= ?
                """,
                (ws_id, signature, cutoff),
            ).fetchone()
            recent_count = int(recent_row["cnt"]) if recent_row else 1

            existing = conn.execute(
                "SELECT * FROM flaky_tests WHERE workspace_id = ? AND signature = ?",
                (ws_id, signature),
            ).fetchone()
            if existing is None:
                is_pass = status == "pass"
                conn.execute(
                    """
                    INSERT INTO flaky_tests (
                        workspace_id, signature, repo, test_name, sample_error,
                        occurrences, pass_count, fail_count, last_status, oscillations,
                        quarantined, first_seen_at, last_seen_at
                    ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, 0, 0, ?, ?)
                    """,
                    (
                        ws_id,
                        signature,
                        repo[:200],
                        test_name[:200],
                        sample_error[:300],
                        1 if is_pass else 0,
                        0 if is_pass else 1,
                        status,
                        now,
                        now,
                    ),
                )
            else:
                oscillations = int(existing["oscillations"]) + (1 if existing["last_status"] != status else 0)
                pass_count = int(existing["pass_count"]) + (1 if status == "pass" else 0)
                fail_count = int(existing["fail_count"]) + (0 if status == "pass" else 1)
                occurrences = int(existing["occurrences"]) + 1
                conn.execute(
                    """
                    UPDATE flaky_tests
                    SET repo = COALESCE(NULLIF(?, ''), repo),
                        test_name = COALESCE(NULLIF(?, ''), test_name),
                        sample_error = COALESCE(NULLIF(?, ''), sample_error),
                        occurrences = ?, pass_count = ?, fail_count = ?,
                        last_status = ?, oscillations = ?, last_seen_at = ?
                    WHERE workspace_id = ? AND signature = ?
                    """,
                    (
                        repo[:200],
                        test_name[:200],
                        sample_error[:300],
                        occurrences,
                        pass_count,
                        fail_count,
                        status,
                        oscillations,
                        now,
                        ws_id,
                        signature,
                    ),
                )
            row = conn.execute(
                "SELECT * FROM flaky_tests WHERE workspace_id = ? AND signature = ?",
                (ws_id, signature),
            ).fetchone()
        item = self._flaky_row_to_dict(row)
        item["recent_window_count"] = recent_count
        return item

    def get_flaky_signature(self, workspace_id: str, signature: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM flaky_tests WHERE workspace_id = ? AND signature = ?",
                (workspace_id or "default", signature),
            ).fetchone()
        return self._flaky_row_to_dict(row) if row is not None else None

    def list_flaky_tests(self, workspace_id: str, limit: int = 100) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM flaky_tests
                WHERE workspace_id = ?
                ORDER BY quarantined DESC, occurrences DESC, last_seen_at DESC
                LIMIT ?
                """,
                (workspace_id or "default", limit),
            ).fetchall()
        return [self._flaky_row_to_dict(r) for r in rows]

    def set_flaky_quarantine(
        self,
        workspace_id: str,
        signature: str,
        *,
        quarantined: bool,
        actor: str = "",
        repo: str = "",
        test_name: str = "",
        sample_error: str = "",
    ) -> dict:
        ws_id = workspace_id or "default"
        now = _utc_now()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM flaky_tests WHERE workspace_id = ? AND signature = ?",
                (ws_id, signature),
            ).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO flaky_tests (
                        workspace_id, signature, repo, test_name, sample_error,
                        occurrences, pass_count, fail_count, last_status, oscillations,
                        quarantined, quarantined_by, quarantined_at, first_seen_at, last_seen_at
                    ) VALUES (?, ?, ?, ?, ?, 1, 0, 1, 'fail', 0, ?, ?, ?, ?, ?)
                    """,
                    (
                        ws_id,
                        signature,
                        repo[:200],
                        test_name[:200],
                        sample_error[:300],
                        int(quarantined),
                        actor if quarantined else "",
                        now if quarantined else "",
                        now,
                        now,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE flaky_tests
                    SET quarantined = ?, quarantined_by = ?, quarantined_at = ?,
                        repo = COALESCE(NULLIF(?, ''), repo),
                        test_name = COALESCE(NULLIF(?, ''), test_name),
                        sample_error = COALESCE(NULLIF(?, ''), sample_error),
                        last_seen_at = ?
                    WHERE workspace_id = ? AND signature = ?
                    """,
                    (
                        int(quarantined),
                        actor if quarantined else "",
                        now if quarantined else "",
                        repo[:200],
                        test_name[:200],
                        sample_error[:300],
                        now,
                        ws_id,
                        signature,
                    ),
                )
            row = conn.execute(
                "SELECT * FROM flaky_tests WHERE workspace_id = ? AND signature = ?",
                (ws_id, signature),
            ).fetchone()
        return self._flaky_row_to_dict(row)

    @staticmethod
    def _flaky_row_to_dict(row: sqlite3.Row) -> dict:
        occurrences = int(row["occurrences"])
        oscillations = int(row["oscillations"])
        is_flaky = bool(row["quarantined"]) or oscillations >= 1 or occurrences >= 3
        return {
            "signature": row["signature"],
            "workspace_id": row["workspace_id"],
            "repo": row["repo"],
            "test_name": row["test_name"],
            "sample_error": row["sample_error"],
            "occurrences": occurrences,
            "pass_count": int(row["pass_count"]),
            "fail_count": int(row["fail_count"]),
            "last_status": row["last_status"],
            "oscillations": oscillations,
            "detected_flaky": is_flaky,
            "quarantined": bool(row["quarantined"]),
            "quarantined_by": row["quarantined_by"],
            "quarantined_at": row["quarantined_at"],
            "first_seen_at": row["first_seen_at"],
            "last_seen_at": row["last_seen_at"],
        }

    # ------------------------------------------------------------------
    # Post-merge outcome & ROI tracking
    # ------------------------------------------------------------------

    def record_triage_outcome(
        self,
        triage_id: str,
        *,
        workspace_id: str,
        repo: str = "",
        branch: str = "",
        source: str = "dashboard",
        status: str = "proposed",
        flaky_suppressed: bool = False,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
        cost_usd: float = 0.0,
        mttr_seconds: float | None = None,
    ) -> dict:
        ws_id = workspace_id or "default"
        now = _utc_now()
        tot = int(total_tokens) if total_tokens else int(prompt_tokens) + int(completion_tokens)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO triage_outcomes (
                    triage_id, workspace_id, repo, branch, source, status,
                    flaky_suppressed, prompt_tokens, completion_tokens, total_tokens,
                    cost_usd, mttr_seconds, created_at, resolved_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(triage_id) DO UPDATE SET
                    status = excluded.status,
                    flaky_suppressed = excluded.flaky_suppressed,
                    prompt_tokens = excluded.prompt_tokens,
                    completion_tokens = excluded.completion_tokens,
                    total_tokens = excluded.total_tokens,
                    cost_usd = excluded.cost_usd,
                    mttr_seconds = COALESCE(excluded.mttr_seconds, triage_outcomes.mttr_seconds),
                    updated_at = excluded.updated_at
                """,
                (
                    triage_id,
                    ws_id,
                    repo[:200],
                    branch[:200],
                    source[:60],
                    status,
                    int(flaky_suppressed),
                    int(prompt_tokens),
                    int(completion_tokens),
                    tot,
                    round(float(cost_usd), 6),
                    mttr_seconds,
                    now,
                    now if status in ("approved", "rejected", "merged", "fix_held", "re_failed") else "",
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM triage_outcomes WHERE triage_id = ?", (triage_id,)).fetchone()
        return self._outcome_row_to_dict(row)

    def update_triage_outcome_status(
        self,
        triage_id: str,
        status: str,
        *,
        mttr_seconds: float | None = None,
    ) -> dict | None:
        now = _utc_now()
        with self._connect() as conn:
            existing = conn.execute("SELECT * FROM triage_outcomes WHERE triage_id = ?", (triage_id,)).fetchone()
            if existing is None:
                return None
            eff_mttr = mttr_seconds
            if eff_mttr is None and status in ("approved", "merged", "fix_held") and existing["mttr_seconds"] is None:
                try:
                    created_dt = datetime.strptime(existing["created_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                    eff_mttr = max(1.0, round((datetime.now(timezone.utc) - created_dt).total_seconds(), 2))
                except ValueError:
                    eff_mttr = None
            resolved_at = now if status in ("approved", "rejected", "merged", "fix_held", "re_failed") else existing["resolved_at"]
            conn.execute(
                """
                UPDATE triage_outcomes
                SET status = ?, mttr_seconds = COALESCE(?, mttr_seconds),
                    resolved_at = ?, updated_at = ?
                WHERE triage_id = ?
                """,
                (status, eff_mttr, resolved_at, now, triage_id),
            )
            row = conn.execute("SELECT * FROM triage_outcomes WHERE triage_id = ?", (triage_id,)).fetchone()
        return self._outcome_row_to_dict(row) if row is not None else None

    def reconcile_repo_outcomes(
        self,
        repo: str,
        *,
        conclusion: str,
        workspace_id: str | None = None,
    ) -> list[dict]:
        """Reconcile approved/merged GuardOps triages when main CI finishes."""
        target_status = "fix_held" if conclusion == "success" else "re_failed"
        now = _utc_now()
        updated: list[dict] = []
        with self._connect() as conn:
            if workspace_id:
                rows = conn.execute(
                    """
                    SELECT * FROM triage_outcomes
                    WHERE repo = ? AND workspace_id = ? AND status IN ('approved', 'merged')
                    """,
                    (repo, workspace_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM triage_outcomes
                    WHERE repo = ? AND status IN ('approved', 'merged')
                    """,
                    (repo,),
                ).fetchall()
            for r in rows:
                conn.execute(
                    "UPDATE triage_outcomes SET status = ?, resolved_at = ?, updated_at = ? WHERE triage_id = ?",
                    (target_status, now, now, r["triage_id"]),
                )
                refreshed = conn.execute(
                    "SELECT * FROM triage_outcomes WHERE triage_id = ?",
                    (r["triage_id"],),
                ).fetchone()
                if refreshed is not None:
                    updated.append(self._outcome_row_to_dict(refreshed))
        return updated

    def get_workspace_roi(self, workspace_id: str) -> dict:
        ws_id = workspace_id or "default"
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM triage_outcomes WHERE workspace_id = ?",
                (ws_id,),
            ).fetchall()
        total = len(rows)
        approved = sum(1 for r in rows if r["status"] in ("approved", "merged", "fix_held", "re_failed"))
        rejected = sum(1 for r in rows if r["status"] == "rejected")
        fix_held = sum(1 for r in rows if r["status"] == "fix_held")
        re_failed = sum(1 for r in rows if r["status"] == "re_failed")
        flaky_suppressed = sum(1 for r in rows if bool(r["flaky_suppressed"]))
        decided = approved + rejected
        acceptance_rate = round((approved / decided) * 100.0, 1) if decided > 0 else 0.0
        reconciled = fix_held + re_failed
        fix_held_rate = round((fix_held / reconciled) * 100.0, 1) if reconciled > 0 else 0.0
        mttrs = [float(r["mttr_seconds"]) for r in rows if r["mttr_seconds"] is not None]
        avg_mttr = round(sum(mttrs) / len(mttrs), 2) if mttrs else 0.0
        prompt_tokens = sum(int(r["prompt_tokens"]) for r in rows)
        completion_tokens = sum(int(r["completion_tokens"]) for r in rows)
        total_tokens = sum(int(r["total_tokens"]) for r in rows)
        total_cost = round(sum(float(r["cost_usd"]) for r in rows), 6)
        # Conservative estimate: 0.35 hrs (21 min) saved per approved triage + 0.15 hrs per flaky suppression
        hours_saved = round(approved * 0.35 + flaky_suppressed * 0.15, 2)
        return {
            "workspace_id": ws_id,
            "total_triages": total,
            "approved_count": approved,
            "rejected_count": rejected,
            "fix_held_count": fix_held,
            "re_failed_count": re_failed,
            "acceptance_rate_pct": acceptance_rate,
            "fix_held_rate_pct": fix_held_rate,
            "avg_mttr_seconds": avg_mttr,
            "flaky_suppressed_count": flaky_suppressed,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "total_cost_usd": total_cost,
            "estimated_hours_saved": hours_saved,
            "hours_saved_is_estimate": True,
            "hours_saved_formula": "approved_count * 0.35h + flaky_suppressed_count * 0.15h",
        }

    @staticmethod
    def _outcome_row_to_dict(row: sqlite3.Row) -> dict:
        return {
            "triage_id": row["triage_id"],
            "workspace_id": row["workspace_id"],
            "repo": row["repo"],
            "branch": row["branch"],
            "source": row["source"],
            "status": row["status"],
            "flaky_suppressed": bool(row["flaky_suppressed"]),
            "prompt_tokens": int(row["prompt_tokens"]),
            "completion_tokens": int(row["completion_tokens"]),
            "total_tokens": int(row["total_tokens"]),
            "cost_usd": float(row["cost_usd"]),
            "mttr_seconds": float(row["mttr_seconds"]) if row["mttr_seconds"] is not None else None,
            "created_at": row["created_at"],
            "resolved_at": row["resolved_at"],
            "updated_at": row["updated_at"],
        }
