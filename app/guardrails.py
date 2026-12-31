"""Cost/token telemetry, per-workspace budget caps, circuit breaker, flaky detector, and ROI API."""

from __future__ import annotations

import hashlib
import re
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.auth import COOKIE, csrf_ok, read_session
from app.telemetry import TelemetryStore
from app.workspaces import can_approve, can_manage_workspace, ensure_active_workspace, record_rbac_denial

# USD per 1M tokens: (input_per_mtok, output_per_mtok).
# Free-tier, fixture, heuristic, and local models default to (0.0, 0.0).
MODEL_PRICING_PER_MTOK: dict[str, tuple[float, float]] = {
    "heuristic": (0.0, 0.0),
    "fixture": (0.0, 0.0),
    "llama-3.1-8b-instant": (0.0, 0.0),
    "llama-3.3-70b-versatile": (0.0, 0.0),
    "llama-3.3-70b-paid": (0.59, 0.79),
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "o3-mini": (1.10, 4.40),
    "claude-3-5-sonnet": (3.00, 15.00),
    "claude-3-7-sonnet": (3.00, 15.00),
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-2.5-flash": (0.0, 0.0),
}

_PYTEST_FAILED_RE = re.compile(r"FAILED\s+([\w./-]+::[\w./:\[\]-]+)")
_JS_FAILED_RE = re.compile(r"FAIL\s+([\w./-]+\.(?:test|spec)\.[jt]sx?)")
_GO_FAILED_RE = re.compile(r"---\s+FAIL:\s+([\w./-]+)")
_EXC_RE = re.compile(
    r"\b([A-Za-z_][A-Za-z0-9_]*(?:Error|Exception|Failure))\s*:\s*([^\n]{3,160})"
)
_VOLATILE_RE = re.compile(
    r"\b(?:0x[0-9a-fA-F]+|[0-9a-f]{7,40}|\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}Z?|line \d+|\d+(?:\.\d+)?(?:ms|s))\b"
)


def calculate_token_cost(
    model: str,
    prompt_tokens: int | None,
    completion_tokens: int | None,
    *,
    price_input_per_mtok: float | None = None,
    price_output_per_mtok: float | None = None,
) -> float:
    """Compute USD cost from token counts and model pricing table (defaults to $0.0 for free-tier)."""
    p_tok = max(0, int(prompt_tokens or 0))
    c_tok = max(0, int(completion_tokens or 0))
    if p_tok == 0 and c_tok == 0:
        return 0.0
    if price_input_per_mtok is not None and price_output_per_mtok is not None:
        in_price, out_price = float(price_input_per_mtok), float(price_output_per_mtok)
    else:
        key = (model or "").strip().lower()
        in_price, out_price = MODEL_PRICING_PER_MTOK.get(key, (0.0, 0.0))
        if in_price == 0.0 and out_price == 0.0 and key:
            # Prefer the longest matching prefix so a dated "gpt-4o-mini-..."
            # variant is priced as gpt-4o-mini, not as the shorter "gpt-4o".
            best = ""
            for prefix, prices in MODEL_PRICING_PER_MTOK.items():
                if (
                    key.startswith(prefix)
                    and len(prefix) > len(best)
                    and (prices[0] > 0.0 or prices[1] > 0.0)
                ):
                    best = prefix
                    in_price, out_price = prices
    cost = (p_tok * in_price + c_tok * out_price) / 1_000_000.0
    return round(cost, 6)


def normalize_failure_signature(logs: str, repo: str = "") -> dict[str, str]:
    """Extract a deterministic normalized failure signature for flaky detection & deduplication."""
    text = logs or ""
    test_name = ""
    sample_error = ""

    m_py = _PYTEST_FAILED_RE.search(text)
    m_js = _JS_FAILED_RE.search(text)
    m_go = _GO_FAILED_RE.search(text)
    if m_py:
        test_name = m_py.group(1).strip()
    elif m_js:
        test_name = m_js.group(1).strip()
    elif m_go:
        test_name = m_go.group(1).strip()

    m_exc = _EXC_RE.search(text)
    if m_exc:
        sample_error = f"{m_exc.group(1)}: {m_exc.group(2).strip()}"
    else:
        for line in text.splitlines():
            clean = line.strip()
            if clean and any(k in clean.lower() for k in ("error", "failed", "exception", "panic", "fatal")):
                sample_error = clean[:180]
                break
        if not sample_error:
            first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "ci-failure")
            sample_error = first[:180]

    normalized_err = _VOLATILE_RE.sub("<N>", sample_error).lower().strip()
    normalized_err = re.sub(r"\s+", " ", normalized_err)
    norm_repo = (repo or "default").strip().lower()
    norm_test = test_name.lower().strip()
    raw_key = f"{norm_repo}|{norm_test}|{normalized_err}"
    digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:16]
    return {
        "signature": f"sig-{digest}",
        "repo": repo or "",
        "test_name": test_name or (m_exc.group(1) if m_exc else "ci_failure"),
        "sample_error": sample_error[:240],
    }


def evaluate_guardrails(
    store: TelemetryStore,
    workspace_id: str | None,
    *,
    signature: str | None = None,
    repo: str = "",
    test_name: str = "",
    sample_error: str = "",
    estimated_cost_usd: float = 0.0,
    record_observation: bool = False,
) -> dict[str, Any]:
    """Evaluate workspace budget caps, circuit breaker, and flaky quarantine status."""
    ws_id = workspace_id or "default"
    cfg = store.get_workspace_guardrails(ws_id)
    usage = store.daily_workspace_usage(ws_id)

    flaky_row: dict[str, Any] | None = None
    if signature:
        if record_observation:
            flaky_row = store.record_flaky_observation(
                ws_id,
                signature,
                repo=repo,
                test_name=test_name,
                sample_error=sample_error,
                status="fail",
                window_sec=int(cfg["circuit_breaker_window_sec"]),
            )
            recent_cnt = int(flaky_row.get("recent_window_count", 0))
            if not cfg["circuit_breaker_open"] and recent_cnt >= int(cfg["circuit_breaker_max_failures"]):
                cfg = store.trip_circuit_breaker(
                    ws_id,
                    f"runaway_loop: identical failure {signature} triggered {recent_cnt}x in {cfg['circuit_breaker_window_sec']}s",
                )
        else:
            flaky_row = store.get_flaky_signature(ws_id, signature)

    projected_cost = round(float(usage["cost_usd"]) + max(0.0, float(estimated_cost_usd)), 6)
    daily_limit_hit = int(usage["triage_count"]) >= int(cfg["daily_triage_limit"])
    free_tier_violation = bool(cfg["enforce_free_tier_only"]) and projected_cost > 0.0
    cost_cap_hit = projected_cost > float(cfg["daily_cost_cap_usd"])
    budget_exceeded = daily_limit_hit or free_tier_violation or cost_cap_hit
    breaker_open = bool(cfg["circuit_breaker_open"])
    flaky_suppressed = bool(flaky_row and flaky_row.get("quarantined"))

    reasons: list[str] = []
    if breaker_open:
        reasons.append("circuit_breaker_open")
    if daily_limit_hit:
        reasons.append("daily_triage_limit_exceeded")
    if free_tier_violation:
        reasons.append("free_tier_only_violation")
    if cost_cap_hit:
        reasons.append("daily_cost_cap_exceeded")
    if budget_exceeded and "budget_exceeded" not in reasons:
        reasons.append("budget_exceeded")
    if flaky_suppressed:
        reasons.append("flaky_suppressed")

    allowed = (not breaker_open) and (not budget_exceeded)
    if breaker_open:
        http_status = 403
    elif budget_exceeded:
        http_status = 429
    else:
        http_status = 200

    return {
        "allowed": allowed,
        "http_status": http_status,
        "reasons": reasons,
        "budget_exceeded": budget_exceeded,
        "circuit_breaker_open": breaker_open,
        "flaky_suppressed": flaky_suppressed,
        "opa_guardrails": {
            "budget_exceeded": budget_exceeded,
            "circuit_breaker_open": breaker_open,
            "flaky_suppressed": flaky_suppressed,
        },
        "settings": cfg,
        "usage": usage,
        "flaky": flaky_row,
    }


def _session(request: Request) -> dict[str, Any] | None:
    return read_session(request.app.state.settings, request.cookies.get(COOKIE))


async def _json_body(request: Request) -> dict[str, Any]:
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _csrf_token(request: Request, body: dict[str, Any]) -> str:
    return str(body.get("csrf") or request.headers.get("x-csrf-token") or "")


def register_guardrails(app: FastAPI) -> None:
    """Attach guardrail, flaky-test, and ROI routes."""

    @app.get("/api/guardrails/status")
    def get_guardrails_status(request: Request):
        current = _session(request)
        if current is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        store: TelemetryStore = request.app.state.store
        ws, role = ensure_active_workspace(store, str(current["u"]))
        status = evaluate_guardrails(store, ws["id"])
        return {
            "workspace_id": ws["id"],
            "workspace_name": ws["name"],
            "role": role,
            "settings": status["settings"],
            "usage": status["usage"],
            "budget_exceeded": status["budget_exceeded"],
            "circuit_breaker_open": status["circuit_breaker_open"],
            "reasons": status["reasons"],
        }

    @app.put("/api/guardrails/settings")
    async def update_guardrails_settings(request: Request):
        current = _session(request)
        if current is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        body = await _json_body(request)
        if not csrf_ok(current, _csrf_token(request, body)):
            return JSONResponse({"error": "CSRF token did not match."}, status_code=400)
        store: TelemetryStore = request.app.state.store
        username = str(current["u"])
        ws, role = ensure_active_workspace(store, username)
        if not can_manage_workspace(role):
            record_rbac_denial(
                store,
                workspace_id=ws["id"],
                username=username,
                role=role,
                attempted_action="update_guardrails_settings",
            )
            return JSONResponse(
                {"error": "Forbidden: workspace owner role required.", "reasons": ["rbac_denied"]},
                status_code=403,
            )

        try:
            daily_limit = (
                int(body["daily_triage_limit"]) if "daily_triage_limit" in body else None
            )
            daily_cap = (
                float(body["daily_cost_cap_usd"]) if "daily_cost_cap_usd" in body else None
            )
            free_only = (
                bool(body["enforce_free_tier_only"]) if "enforce_free_tier_only" in body else None
            )
            cb_max = (
                int(body["circuit_breaker_max_failures"])
                if "circuit_breaker_max_failures" in body
                else None
            )
            cb_win = (
                int(body["circuit_breaker_window_sec"])
                if "circuit_breaker_window_sec" in body
                else None
            )
        except (TypeError, ValueError):
            return JSONResponse({"error": "Invalid guardrail numeric parameter."}, status_code=400)

        if daily_limit is not None and not (1 <= daily_limit <= 10000):
            return JSONResponse({"error": "daily_triage_limit must be between 1 and 10000."}, status_code=400)
        if daily_cap is not None and not (0.0 <= daily_cap <= 10000.0):
            return JSONResponse({"error": "daily_cost_cap_usd must be between 0.0 and 10000.0."}, status_code=400)
        if cb_max is not None and not (1 <= cb_max <= 100):
            return JSONResponse({"error": "circuit_breaker_max_failures must be between 1 and 100."}, status_code=400)
        if cb_win is not None and not (30 <= cb_win <= 86400):
            return JSONResponse({"error": "circuit_breaker_window_sec must be between 30 and 86400."}, status_code=400)

        updated = store.update_workspace_guardrails(
            ws["id"],
            daily_triage_limit=daily_limit,
            daily_cost_cap_usd=daily_cap,
            enforce_free_tier_only=free_only,
            circuit_breaker_max_failures=cb_max,
            circuit_breaker_window_sec=cb_win,
        )
        store.write_audit(
            action="guardrails_settings_updated",
            allow=True,
            reasons=["owner_updated_guardrails"],
            redacted_input={"workspace_id": ws["id"], "actor": username, "settings": updated},
            workspace_id=ws["id"],
        )
        return {"ok": True, "settings": updated}

    @app.post("/api/guardrails/circuit-breaker/reset")
    async def reset_breaker(request: Request):
        current = _session(request)
        if current is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        body = await _json_body(request)
        if not csrf_ok(current, _csrf_token(request, body)):
            return JSONResponse({"error": "CSRF token did not match."}, status_code=400)
        store: TelemetryStore = request.app.state.store
        username = str(current["u"])
        ws, role = ensure_active_workspace(store, username)
        if not can_manage_workspace(role):
            record_rbac_denial(
                store,
                workspace_id=ws["id"],
                username=username,
                role=role,
                attempted_action="reset_circuit_breaker",
            )
            return JSONResponse(
                {"error": "Forbidden: workspace owner role required.", "reasons": ["rbac_denied"]},
                status_code=403,
            )
        updated = store.reset_circuit_breaker(ws["id"])
        store.write_audit(
            action="circuit_breaker_reset",
            allow=True,
            reasons=["owner_reset_circuit_breaker"],
            redacted_input={"workspace_id": ws["id"], "actor": username},
            workspace_id=ws["id"],
        )
        return {"ok": True, "settings": updated}

    @app.get("/api/guardrails/flaky")
    def list_flaky(request: Request):
        current = _session(request)
        if current is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        store: TelemetryStore = request.app.state.store
        ws, role = ensure_active_workspace(store, str(current["u"]))
        items = store.list_flaky_tests(ws["id"])
        return {"workspace_id": ws["id"], "role": role, "items": items}

    @app.post("/api/guardrails/flaky/quarantine")
    async def quarantine_flaky(request: Request):
        current = _session(request)
        if current is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        body = await _json_body(request)
        if not csrf_ok(current, _csrf_token(request, body)):
            return JSONResponse({"error": "CSRF token did not match."}, status_code=400)
        store: TelemetryStore = request.app.state.store
        username = str(current["u"])
        ws, role = ensure_active_workspace(store, username)
        if not can_approve(role):
            record_rbac_denial(
                store,
                workspace_id=ws["id"],
                username=username,
                role=role,
                attempted_action="quarantine_flaky_test",
            )
            return JSONResponse(
                {"error": "Forbidden: approver or owner role required.", "reasons": ["rbac_denied"]},
                status_code=403,
            )
        signature = str(body.get("signature") or "").strip()
        if not signature:
            logs = str(body.get("logs") or "").strip()
            repo = str(body.get("repo") or "").strip()
            if logs:
                sig_info = normalize_failure_signature(logs, repo=repo)
                signature = sig_info["signature"]
                body.setdefault("test_name", sig_info["test_name"])
                body.setdefault("sample_error", sig_info["sample_error"])
            else:
                return JSONResponse({"error": "signature or logs is required."}, status_code=400)
        item = store.set_flaky_quarantine(
            ws["id"],
            signature,
            quarantined=True,
            actor=username,
            repo=str(body.get("repo") or ""),
            test_name=str(body.get("test_name") or ""),
            sample_error=str(body.get("sample_error") or ""),
        )
        store.write_audit(
            action="flaky_quarantined",
            allow=True,
            reasons=["flaky_quarantined"],
            redacted_input={"workspace_id": ws["id"], "actor": username, "signature": signature},
            workspace_id=ws["id"],
        )
        return {"ok": True, "item": item}

    @app.delete("/api/guardrails/flaky/{signature}")
    async def unquarantine_flaky(request: Request, signature: str):
        current = _session(request)
        if current is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        body = await _json_body(request)
        if not csrf_ok(current, _csrf_token(request, body)):
            return JSONResponse({"error": "CSRF token did not match."}, status_code=400)
        store: TelemetryStore = request.app.state.store
        username = str(current["u"])
        ws, role = ensure_active_workspace(store, username)
        if not can_approve(role):
            record_rbac_denial(
                store,
                workspace_id=ws["id"],
                username=username,
                role=role,
                attempted_action="unquarantine_flaky_test",
            )
            return JSONResponse(
                {"error": "Forbidden: approver or owner role required.", "reasons": ["rbac_denied"]},
                status_code=403,
            )
        item = store.set_flaky_quarantine(ws["id"], signature, quarantined=False, actor=username)
        store.write_audit(
            action="flaky_unquarantined",
            allow=True,
            reasons=["flaky_unquarantined"],
            redacted_input={"workspace_id": ws["id"], "actor": username, "signature": signature},
            workspace_id=ws["id"],
        )
        return {"ok": True, "item": item}

    @app.get("/api/guardrails/roi")
    def get_guardrails_roi(request: Request):
        current = _session(request)
        if current is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        store: TelemetryStore = request.app.state.store
        ws, role = ensure_active_workspace(store, str(current["u"]))
        roi = store.get_workspace_roi(ws["id"])
        roi["workspace_name"] = ws["name"]
        roi["role"] = role
        return roi

    @app.post("/api/guardrails/outcomes/reconcile")
    async def reconcile_outcomes(request: Request):
        current = _session(request)
        if current is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        body = await _json_body(request)
        if not csrf_ok(current, _csrf_token(request, body)):
            return JSONResponse({"error": "CSRF token did not match."}, status_code=400)
        store: TelemetryStore = request.app.state.store
        username = str(current["u"])
        ws, role = ensure_active_workspace(store, username)
        if not can_approve(role):
            record_rbac_denial(
                store,
                workspace_id=ws["id"],
                username=username,
                role=role,
                attempted_action="reconcile_outcomes",
            )
            return JSONResponse(
                {"error": "Forbidden: approver or owner role required.", "reasons": ["rbac_denied"]},
                status_code=403,
            )
        repo = str(body.get("repo") or "").strip()
        conclusion = str(body.get("conclusion") or "success").strip().lower()
        if not repo:
            return JSONResponse({"error": "repo is required."}, status_code=400)
        if conclusion not in ("success", "failure"):
            return JSONResponse({"error": "conclusion must be 'success' or 'failure'."}, status_code=400)
        updated = store.reconcile_repo_outcomes(repo, conclusion=conclusion, workspace_id=ws["id"])
        return {"ok": True, "reconciled": len(updated), "outcomes": updated, "roi": store.get_workspace_roi(ws["id"])}
