#!/usr/bin/env python3
"""Team Workspaces, RBAC, Visual OPA Policy Builder, Encrypted BYOK & Audit Export POC.

Drives the real FastAPI app (app/main.py, app/workspaces.py, app/api.py, app/integrations.py)
against a real OPA server evaluating policy/guardops.rego. No external LLM, GitHub, or Slack
calls are made.

Group A - False / Negative Cases (must be denied/blocked):
  F1  Unauthenticated /api/workspaces/current & /audit/export           -> 401
  F2  viewer tries to approve triage (dashboard + Slack simulate)       -> 403 rbac_denied, 0 PRs
  F3  approver tries to edit OPA policy, set BYOK, or add members       -> 403
  F4  Non-member tries to switch into or export another workspace       -> 403
  F5  Custom Visual Policy protected_paths=["requirements.txt"]         -> real OPA denies
  F6  Custom Visual Policy protected_branches=["release/v1"] + min_conf -> real OPA denies
  F7  BYOK raw API key never appears in SQLite bytes, API, or exports   -> 0 leaks

Group B - Positive Synthetic End-to-End Cases:
  P1  Owner creates team workspace, adds approver & viewer, switches    -> 201 / 200
  P2  Owner edits Visual Policy -> /policy/rego matches -> approver OK  -> Draft PR opened
  P3  Owner saves BYOK key -> encrypted + hint returned -> Clear resets -> 200
  P4  Downloadable CSV & JSON Audit Export with OPA + RBAC + 0 secrets  -> 200 attachment

Usage:
  python scripts/run_workspace_poc.py
  python scripts/run_workspace_poc.py --json --out workspace-poc-report.json
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OPA_DEFAULT_URL = "http://127.0.0.1:8181"
SYNTHETIC_BYOK_KEY = "sk-synthetic-byok-guardops-2026-9876"


@dataclass
class CaseResult:
    code: str
    group: str
    title: str
    passed: bool
    detail: str
    duration_ms: int


def _opa_binary() -> str | None:
    env = os.environ.get("OPA_BIN", "")
    if env and Path(env).is_file():
        return env
    for candidate in ("/home/box/bin/opa", "/tmp/opa", "/usr/local/bin/opa"):
        if Path(candidate).is_file():
            return candidate
    return shutil.which("opa")


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _opa_healthy(url: str) -> bool:
    try:
        r = httpx.get(f"{url}/health", timeout=0.5)
        return r.status_code == 200
    except httpx.HTTPError:
        return False


def _ensure_opa() -> tuple[str, subprocess.Popen[bytes] | None]:
    if _opa_healthy(OPA_DEFAULT_URL):
        return OPA_DEFAULT_URL, None
    opa_bin = _opa_binary()
    if not opa_bin:
        raise RuntimeError("OPA binary not found (checked /home/box/bin/opa and PATH)")
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen(
        [opa_bin, "run", "--server", "--addr", f"127.0.0.1:{port}", str(ROOT / "policy")],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        if _opa_healthy(url):
            return url, proc
        time.sleep(0.1)
    proc.terminate()
    raise RuntimeError(f"OPA failed to start on {url}")


def _signup(client: TestClient, username: str, password: str = "GuardOps!2026") -> str:
    resp = client.post("/api/signup", json={"username": username, "password": password, "confirm": password})
    if resp.status_code == 409:
        resp = client.post("/api/login", json={"username": username, "password": password})
    assert resp.status_code in (200, 201), f"signup/login failed for {username}: {resp.text}"
    return str(resp.json()["csrf"])


def run_suite() -> dict[str, Any]:
    started_all = time.perf_counter()
    opa_url, opa_proc = _ensure_opa()

    prev_env = {
        "OPA_URL": os.environ.get("OPA_URL"),
        "FIXTURE_MODE": os.environ.get("FIXTURE_MODE"),
        "LLM_API_KEY": os.environ.get("LLM_API_KEY"),
    }
    os.environ["OPA_URL"] = opa_url
    os.environ["FIXTURE_MODE"] = "true"
    os.environ["LLM_API_KEY"] = ""

    results: list[CaseResult] = []
    tmpdir = Path(tempfile.mkdtemp(prefix="guardops-ws-poc-"))
    db_path = tmpdir / "poc.db"

    try:
        from app.main import create_app

        app = create_app()
        app.state.database_path = db_path

        def record(code: str, group: str, title: str, fn):
            t0 = time.perf_counter()
            try:
                ok, detail = fn()
            except Exception as exc:
                ok, detail = False, f"exception: {exc}"
            ms = int((time.perf_counter() - t0) * 1000)
            results.append(CaseResult(code, group, title, ok, detail, ms))

        state: dict[str, Any] = {}

        with TestClient(app) as anon, TestClient(app) as owner, TestClient(app) as approver, TestClient(app) as viewer, TestClient(app) as outsider:
            # --- F1: Unauthenticated access ---
            def case_f1():
                r1 = anon.get("/api/workspaces/current")
                r2 = anon.get("/api/workspaces/ws_fake/audit/export?format=json")
                r3 = anon.get("/api/workspaces/ws_fake/audit/export?format=csv")
                ok = r1.status_code == 401 and r2.status_code == 401 and r3.status_code == 401
                return ok, f"statuses=[{r1.status_code}, {r2.status_code}, {r3.status_code}]"

            record("F1", "false", "Unauthenticated /api/workspaces/current & /audit/export -> 401", case_f1)

            # Sign up users
            owner_csrf = _signup(owner, "poc_owner")
            approver_csrf = _signup(approver, "poc_approver")
            viewer_csrf = _signup(viewer, "poc_viewer")
            outsider_csrf = _signup(outsider, "poc_outsider")

            # --- P1: Owner creates workspace, adds approver & viewer, switches ---
            def case_p1():
                cur = owner.get("/api/workspaces/current")
                default_ws_id = cur.json()["workspace"]["id"]
                created = owner.post("/api/workspaces", json={"csrf": owner_csrf, "name": "Acme Platform SRE"})
                team_ws_id = created.json()["workspace"]["id"]
                m1 = owner.post(
                    f"/api/workspaces/{team_ws_id}/members",
                    json={"csrf": owner_csrf, "username": "poc_approver", "role": "approver"},
                )
                m2 = owner.post(
                    f"/api/workspaces/{team_ws_id}/members",
                    json={"csrf": owner_csrf, "username": "poc_viewer", "role": "viewer"},
                )
                sw1 = owner.post(f"/api/workspaces/{default_ws_id}/switch", json={"csrf": owner_csrf})
                sw2 = owner.post(f"/api/workspaces/{team_ws_id}/switch", json={"csrf": owner_csrf})
                approver.post(f"/api/workspaces/{team_ws_id}/switch", json={"csrf": approver_csrf})
                viewer.post(f"/api/workspaces/{team_ws_id}/switch", json={"csrf": viewer_csrf})
                state["team_ws_id"] = team_ws_id
                ok = (
                    created.status_code == 201
                    and m1.status_code == 200
                    and m2.status_code == 200
                    and sw1.status_code == 200
                    and sw2.status_code == 200
                    and len(m2.json()["members"]) == 3
                )
                return ok, f"ws={team_ws_id}, members=3, switch=200"

            record("P1", "positive", "Owner creates workspace, adds approver & viewer, switches cleanly", case_p1)

            # Create a triage in the team workspace for RBAC & OPA checks
            triage_resp = owner.post("/api/triage", json={"csrf": owner_csrf, "sample_id": "missing-requests"})
            triage_id = triage_resp.json()["id"]
            state["triage_id"] = triage_id

            # --- F2: viewer blocked on dashboard approve & Slack simulate ---
            def case_f2():
                r_dash = viewer.post(f"/api/triage/{triage_id}/approve", json={"csrf": viewer_csrf})
                r_slack = viewer.post(
                    "/api/integrations/slack/simulate-action",
                    json={"csrf": viewer_csrf, "triage_id": triage_id, "action": "approve"},
                )
                loaded = viewer.get(f"/api/triage/{triage_id}").json()
                ok = (
                    r_dash.status_code == 403
                    and "rbac_denied" in r_dash.json().get("reasons", [])
                    and r_slack.status_code == 403
                    and "rbac_denied" in r_slack.json().get("reasons", [])
                    and loaded.get("draft_pr") is None
                )
                return ok, f"dash={r_dash.status_code}, slack={r_slack.status_code}, draft_pr=None"

            record("F2", "false", "viewer tries to approve (dashboard + Slack simulate) -> 403 rbac_denied", case_f2)

            # --- F3: approver blocked on policy edit, BYOK, members ---
            def case_f3():
                ws_id = state["team_ws_id"]
                r_pol = approver.put(
                    f"/api/workspaces/{ws_id}/policy",
                    json={"csrf": approver_csrf, "protected_branches": ["main"], "protected_paths": [], "min_confidence": 0.7, "require_sandbox_pass": True},
                )
                r_byok = approver.put(
                    f"/api/workspaces/{ws_id}/byok",
                    json={"csrf": approver_csrf, "provider": "groq", "model": "llama-3.3-70b-versatile", "api_key": "gsk_fake_1234"},
                )
                r_mem = approver.post(
                    f"/api/workspaces/{ws_id}/members",
                    json={"csrf": approver_csrf, "username": "poc_outsider", "role": "viewer"},
                )
                ok = r_pol.status_code == 403 and r_byok.status_code == 403 and r_mem.status_code == 403
                return ok, f"policy={r_pol.status_code}, byok={r_byok.status_code}, members={r_mem.status_code}"

            record("F3", "false", "approver tries to edit OPA policy, BYOK, or members -> 403", case_f3)

            # --- F4: Non-member blocked on switch & audit export ---
            def case_f4():
                ws_id = state["team_ws_id"]
                r_sw = outsider.post(f"/api/workspaces/{ws_id}/switch", json={"csrf": outsider_csrf})
                r_exp = outsider.get(f"/api/workspaces/{ws_id}/audit/export?format=json")
                ok = r_sw.status_code == 403 and r_exp.status_code == 403
                return ok, f"switch={r_sw.status_code}, export={r_exp.status_code}"

            record("F4", "false", "Non-member tries to switch into or export another workspace -> 403", case_f4)

            # --- F5: Visual Policy protected_paths -> real OPA denies ---
            def case_f5():
                ws_id = state["team_ws_id"]
                owner.put(
                    f"/api/workspaces/{ws_id}/policy",
                    json={
                        "csrf": owner_csrf,
                        "protected_branches": ["main", "production"],
                        "protected_paths": ["requirements.txt", "payments/"],
                        "min_confidence": 0.7,
                        "require_sandbox_pass": True,
                    },
                )
                ap = owner.post(f"/api/triage/{triage_id}/approve", json={"csrf": owner_csrf})
                reasons = ap.json().get("reasons", [])
                loaded = owner.get(f"/api/triage/{triage_id}").json()
                ok = ap.status_code == 403 and "workspace_protected_path" in reasons and loaded.get("draft_pr") is None
                return ok, f"status={ap.status_code}, reasons={reasons}"

            record("F5", "false", "Custom protected_paths=['requirements.txt'] -> real OPA denies Draft PR", case_f5)

            # --- F6: Visual Policy protected_branches & min_confidence -> real OPA denies ---
            def case_f6():
                ws_id = state["team_ws_id"]
                owner.put(
                    f"/api/workspaces/{ws_id}/policy",
                    json={
                        "csrf": owner_csrf,
                        "protected_branches": ["main", "release/v1"],
                        "protected_paths": ["infra/"],
                        "min_confidence": 0.99,
                        "require_sandbox_pass": True,
                    },
                )
                t2 = owner.post(
                    "/api/triage",
                    json={
                        "csrf": owner_csrf,
                        "branch": "release/v1",
                        "logs": "ModuleNotFoundError: No module named 'requests'\n",
                        "requirements_txt": "fastapi==0.115.0\n",
                        "commit_sha": "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678",
                        "commit_message": "Add health check importing requests",
                    },
                ).json()
                ap = owner.post(f"/api/triage/{t2['id']}/approve", json={"csrf": owner_csrf})
                reasons = ap.json().get("reasons", [])
                ok = (
                    ap.status_code == 403
                    and "workspace_protected_branch" in reasons
                    and "workspace_low_confidence" in reasons
                )
                return ok, f"status={ap.status_code}, reasons={reasons}"

            record("F6", "false", "Custom protected_branches=['release/v1'] + min_confidence=0.99 -> real OPA denies", case_f6)

            # --- P2: Owner updates safe policy -> /policy/rego matches -> approver opens Draft PR ---
            def case_p2():
                ws_id = state["team_ws_id"]
                upd = owner.put(
                    f"/api/workspaces/{ws_id}/policy",
                    json={
                        "csrf": owner_csrf,
                        "protected_branches": ["main", "production"],
                        "protected_paths": ["payments/", ".github/workflows/"],
                        "min_confidence": 0.72,
                        "require_sandbox_pass": True,
                    },
                )
                rego_resp = owner.get(f"/api/workspaces/{ws_id}/policy/rego")
                rego_text = rego_resp.json().get("rego", "")
                ap = approver.post(f"/api/triage/{triage_id}/approve", json={"csrf": approver_csrf})
                pr = ap.json().get("pull_request") or {}
                ok = (
                    upd.status_code == 200
                    and "payments/" in rego_text
                    and "0.72" in rego_text
                    and ap.status_code == 200
                    and ap.json().get("ok") is True
                    and pr.get("draft") is True
                )
                return ok, f"rego_ok=True, approver_status={ap.status_code}, pr_draft={pr.get('draft')}"

            record("P2", "positive", "Visual Policy -> /policy/rego -> real OPA allows safe patch -> approver opens Draft PR", case_p2)

            # --- P3: Owner saves BYOK -> encrypted + hint -> Clear ---
            def case_p3():
                ws_id = state["team_ws_id"]
                saved = owner.put(
                    f"/api/workspaces/{ws_id}/byok",
                    json={
                        "csrf": owner_csrf,
                        "provider": "openai",
                        "model": "gpt-4o-mini",
                        "api_key": SYNTHETIC_BYOK_KEY,
                    },
                )
                hint = saved.json().get("byok", {}).get("key_hint")
                configured = saved.json().get("byok", {}).get("configured")
                # Keep encrypted key in DB for F7 check, then clear inside P3 after checking or save before F7
                state["byok_saved_ok"] = saved.status_code == 200 and configured is True and hint == "••••9876"
                return bool(state["byok_saved_ok"]), f"provider=openai, configured={configured}, hint={hint}"

            record("P3", "positive", "Owner saves BYOK key -> Fernet encrypted + masked key_hint returned", case_p3)

            # --- F7: BYOK secret safety across SQLite bytes, API, and CSV/JSON exports ---
            def case_f7():
                ws_id = state["team_ws_id"]
                raw_db = db_path.read_bytes()
                cur_text = owner.get("/api/workspaces/current").text
                exp_json = owner.get(f"/api/workspaces/{ws_id}/audit/export?format=json").text
                exp_csv = owner.get(f"/api/workspaces/{ws_id}/audit/export?format=csv").text
                leaked_db = SYNTHETIC_BYOK_KEY.encode("utf-8") in raw_db
                leaked_api = SYNTHETIC_BYOK_KEY in cur_text or "_byok_key_enc" in cur_text
                leaked_export = SYNTHETIC_BYOK_KEY in exp_json or SYNTHETIC_BYOK_KEY in exp_csv
                # Also verify Clear removes BYOK cleanly
                cleared = owner.request("DELETE", f"/api/workspaces/{ws_id}/byok", json={"csrf": owner_csrf})
                cleared_ok = cleared.status_code == 200 and cleared.json()["byok"]["configured"] is False
                ok = (not leaked_db) and (not leaked_api) and (not leaked_export) and cleared_ok
                return ok, f"leaked_db={leaked_db}, leaked_api={leaked_api}, leaked_export={leaked_export}, cleared={cleared_ok}"

            record("F7", "false", "BYOK raw secret absent from SQLite bytes, /current API, and audit exports (+ Clear works)", case_f7)

            # --- P4: Downloadable CSV & JSON Compliance Audit Exports ---
            def case_p4():
                ws_id = state["team_ws_id"]
                r_json = owner.get(f"/api/workspaces/{ws_id}/audit/export?format=json")
                r_csv = owner.get(f"/api/workspaces/{ws_id}/audit/export?format=csv")
                json_cd = r_json.headers.get("content-disposition", "")
                csv_cd = r_csv.headers.get("content-disposition", "")
                parsed = r_json.json()
                actions = {ev["action"] for ev in parsed.get("events", [])}
                csv_rows = list(csv.DictReader(io.StringIO(r_csv.text)))
                ok = (
                    r_json.status_code == 200
                    and r_csv.status_code == 200
                    and "attachment" in json_cd
                    and "attachment" in csv_cd
                    and "rbac_denied" in actions
                    and "policy_updated" in actions
                    and "create_draft_pr" in actions
                    and len(csv_rows) == parsed["count"]
                    and SYNTHETIC_BYOK_KEY not in r_json.text
                    and SYNTHETIC_BYOK_KEY not in r_csv.text
                )
                return ok, f"events={parsed['count']}, csv_rows={len(csv_rows)}, actions={sorted(actions)}"

            record("P4", "positive", "Downloadable CSV & JSON Audit Export with OPA + RBAC + policy events & 0 secrets", case_p4)

    finally:
        for k, v in prev_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        if opa_proc is not None:
            opa_proc.terminate()
            try:
                opa_proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                opa_proc.kill()
        shutil.rmtree(tmpdir, ignore_errors=True)

    total_sec = round(time.perf_counter() - started_all, 3)
    passed_count = sum(1 for r in results if r.passed)
    return {
        "ok": passed_count == len(results),
        "passed": passed_count,
        "total": len(results),
        "false_passed": sum(1 for r in results if r.group == "false" and r.passed),
        "false_total": sum(1 for r in results if r.group == "false"),
        "positive_passed": sum(1 for r in results if r.group == "positive" and r.passed),
        "positive_total": sum(1 for r in results if r.group == "positive"),
        "duration_sec": total_sec,
        "opa_url": opa_url,
        "cases": [
            {
                "code": r.code,
                "group": r.group,
                "title": r.title,
                "passed": r.passed,
                "detail": r.detail,
                "duration_ms": r.duration_ms,
            }
            for r in results
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run GuardOps Workspace + OPA UI + BYOK + Audit synthetic POC")
    parser.add_argument("--json", action="store_true", help="Print JSON summary to stdout")
    parser.add_argument("--out", type=str, default="", help="Write JSON report to this path")
    args = parser.parse_args()

    report = run_suite()
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"GuardOps Workspace, OPA Policy Builder & BYOK POC ({report['duration_sec']}s, OPA={report['opa_url']})")
        print("-" * 88)
        for c in report["cases"]:
            mark = "PASS" if c["passed"] else "FAIL"
            print(f"[{mark}] {c['code']:3s} ({c['group']:8s}) {c['title']}")
            print(f"       -> {c['detail']} ({c['duration_ms']} ms)")
        print("-" * 88)
        print(
            f"Summary: {report['passed']}/{report['total']} passed "
            f"(False/Negative: {report['false_passed']}/{report['false_total']}, "
            f"Positive E2E: {report['positive_passed']}/{report['positive_total']})"
        )

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
