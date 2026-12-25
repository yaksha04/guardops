#!/usr/bin/env python3
"""Guardrails, Flaky Test Quarantine, Pre-PR Verification, ROI & Multi-Source Webhooks POC.

Drives the real FastAPI app against a real OPA server evaluating policy/guardops.rego.
No external paid APIs, GitHub, or Slack calls are made ($0 free-tier).
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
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


@dataclass
class CaseResult:
    code: str
    group: str
    title: str
    passed: bool
    detail: str
    duration_ms: int


def _opa_binary() -> str | None:
    for candidate in (shutil.which("opa"), "/home/box/bin/opa", "/tmp/opa", "/usr/local/bin/opa"):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _start_opa() -> tuple[subprocess.Popen[str], str]:
    binary = _opa_binary()
    if not binary:
        raise RuntimeError("opa binary not found")
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen(
        [binary, "run", "--server", "--addr", f"127.0.0.1:{port}", str(ROOT / "policy")],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    deadline = time.time() + 10.0
    while time.time() < deadline:
        try:
            r = httpx.get(f"{url}/health", timeout=0.5)
            if r.status_code == 200:
                return proc, url
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    proc.terminate()
    raise RuntimeError("OPA server did not become healthy in time")


def _signup(client: TestClient, username: str) -> str:
    pw = "PocPass!2026"
    r = client.post("/api/signup", json={"username": username, "password": pw, "confirm": pw})
    if r.status_code == 409:
        r = client.post("/api/login", json={"username": username, "password": pw})
    assert r.status_code in (200, 201), r.text
    return r.json()["csrf"]


def run_suite() -> dict[str, Any]:
    from app.guardrails import calculate_token_cost
    from app.main import create_app
    from app.verification import verify_patch_pre_pr

    suite_started = time.perf_counter()
    results: list[CaseResult] = []
    proc, opa_url = _start_opa()

    saved_env = {
        k: os.environ.get(k)
        for k in (
            "OPA_URL",
            "LLM_API_KEY",
            "FIXTURE_MODE",
            "DATABASE_URL",
            "GITLAB_WEBHOOK_TOKEN",
            "SENTRY_WEBHOOK_SECRET",
            "ALERTMANAGER_WEBHOOK_SECRET",
        )
    }

    def record(code: str, group: str, title: str, fn) -> None:
        t0 = time.perf_counter()
        try:
            detail = fn()
            results.append(CaseResult(code, group, title, True, str(detail), int((time.perf_counter() - t0) * 1000)))
        except Exception as exc:
            results.append(CaseResult(code, group, title, False, f"{type(exc).__name__}: {exc}", int((time.perf_counter() - t0) * 1000)))

    try:
        os.environ["OPA_URL"] = opa_url
        os.environ["LLM_API_KEY"] = ""
        os.environ["FIXTURE_MODE"] = "true"
        os.environ["DATABASE_URL"] = ""
        os.environ["GITLAB_WEBHOOK_TOKEN"] = ""
        os.environ["SENTRY_WEBHOOK_SECRET"] = ""
        os.environ["ALERTMANAGER_WEBHOOK_SECRET"] = ""

        with tempfile.TemporaryDirectory(prefix="guardops-gr-poc-") as tmp:
            tmp_path = Path(tmp)

            def case_f5() -> str:
                app = create_app()
                app.state.database_path = tmp_path / "f5.db"
                with TestClient(app) as c:
                    s_gl = c.post("/api/webhooks/gitlab", json={}).status_code
                    s_sn = c.post("/api/webhooks/sentry", json={}).status_code
                    s_am = c.post("/api/webhooks/alertmanager", json={}).status_code
                    assert (s_gl, s_sn, s_am) == (503, 503, 503), f"got {(s_gl, s_sn, s_am)}"
                return "gitlab=503, sentry=503, alertmanager=503 (fail-closed)"

            record("F5", "false", "Multi-source webhooks with unset secrets fail closed (503)", case_f5)

            os.environ["GITLAB_WEBHOOK_TOKEN"] = "poc-gitlab-token"
            os.environ["SENTRY_WEBHOOK_SECRET"] = "poc-sentry-secret"
            os.environ["ALERTMANAGER_WEBHOOK_SECRET"] = "poc-am-secret"

            app = create_app()
            app.state.database_path = tmp_path / "main.db"

            with TestClient(app) as owner:
                csrf = _signup(owner, "poc_owner")

                def case_f1() -> str:
                    r = owner.put(
                        "/api/guardrails/settings",
                        json={"csrf": csrf, "daily_triage_limit": 1, "daily_cost_cap_usd": 0.0, "enforce_free_tier_only": True, "circuit_breaker_max_failures": 3},
                    )
                    assert r.status_code == 200
                    t1 = owner.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"})
                    assert t1.status_code == 200
                    t2 = owner.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"})
                    assert t2.status_code == 429, f"expected 429 got {t2.status_code}"
                    assert "daily_triage_limit_exceeded" in t2.json()["reasons"]
                    return "HTTP 429 reasons=" + str(t2.json()["reasons"])

                record("F1", "false", "Daily triage budget cap exceeded -> blocked (429)", case_f1)

                def case_f2() -> str:
                    owner.put("/api/guardrails/settings", json={"csrf": csrf, "daily_triage_limit": 50})
                    assert owner.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"}).status_code == 200
                    assert owner.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"}).status_code == 200
                    blocked = owner.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"})
                    assert blocked.status_code == 403, f"expected 403 got {blocked.status_code}"
                    assert "circuit_breaker_open" in blocked.json()["reasons"]
                    reset = owner.post("/api/guardrails/circuit-breaker/reset", json={"csrf": csrf})
                    assert reset.status_code == 200 and reset.json()["settings"]["circuit_breaker_open"] is False
                    owner.put("/api/guardrails/settings", json={"csrf": csrf, "circuit_breaker_max_failures": 10})
                    return "Auto-tripped at 3 identical failures -> 403 circuit_breaker_open -> owner reset OK"

                record("F2", "false", "Runaway-loop circuit breaker trips and pauses auto-triage (403)", case_f2)

                def case_f3() -> str:
                    t = owner.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"}).json()
                    sig = t["flaky"]["signature"]
                    q = owner.post("/api/guardrails/flaky/quarantine", json={"csrf": csrf, "signature": sig})
                    assert q.status_code == 200
                    t_sup = owner.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"}).json()
                    assert t_sup["flaky"]["flaky_suppressed"] is True
                    ap = owner.post(f"/api/triage/{t_sup['id']}/approve", json={"csrf": csrf})
                    assert ap.status_code == 403 and "flaky_suppressed" in ap.json()["reasons"]
                    owner.request("DELETE", f"/api/guardrails/flaky/{sig}", json={"csrf": csrf})
                    return f"Quarantined {sig} -> real OPA denied Draft PR (403 flaky_suppressed, 0 PRs)"

                record("F3", "false", "Quarantined flaky test suppresses duplicate Draft PR via real OPA", case_f3)

                def case_f4() -> str:
                    ws = {"app/calc.py": "def f(x):\n    return x + 1\n"}
                    bad_syn = "--- a/app/calc.py\n+++ b/app/calc.py\n@@ -1,2 +1,2 @@\n def f(x):\n-    return x + 1\n+    return x + (\n"
                    bad_eval = "--- a/app/calc.py\n+++ b/app/calc.py\n@@ -1,2 +1,2 @@\n def f(x):\n-    return x + 1\n+    return eval('x + 1')\n"
                    r1 = verify_patch_pre_pr(bad_syn, ws)
                    r2 = verify_patch_pre_pr(bad_eval, ws)
                    assert r1["status"] == "failed" and r1["after_status"] == "FAIL"
                    assert r2["status"] == "failed" and r2["after_status"] == "FAIL"
                    return f"syntax={r1['after_status']}, forbidden_eval={r2['after_status']}"

                record("F4", "false", "Invalid Python syntax & dangerous eval() patch -> Pre-PR FAIL", case_f4)

                def case_f6() -> str:
                    s_gl = owner.post("/api/webhooks/gitlab", headers={"X-Gitlab-Token": "bad"}, json={}).status_code
                    s_sn = owner.post("/api/webhooks/sentry", headers={"Sentry-Hook-Signature": "bad"}, content=b"{}").status_code
                    s_am = owner.post("/api/webhooks/alertmanager", headers={"Authorization": "Bearer bad"}, json={}).status_code
                    assert (s_gl, s_sn, s_am) == (401, 401, 401), f"got {(s_gl, s_sn, s_am)}"
                    return "gitlab=401, sentry=401, alertmanager=401"

                record("F6", "false", "Invalid signatures on GitLab/Sentry/Alertmanager webhooks -> 401", case_f6)

                def case_p1() -> str:
                    free_c = calculate_token_cost("llama-3.3-70b-versatile", 1200, 300)
                    paid_c = calculate_token_cost("gpt-4o", 100_000, 50_000)
                    assert free_c == 0.0 and paid_c == 0.75
                    st = owner.get("/api/guardrails/status").json()
                    assert st["usage"]["cost_usd"] == 0.0
                    return "free_tier=$0.0, gpt-4o(100k/50k)=$%.2f, live_spend=$%.4f" % (paid_c, st["usage"]["cost_usd"])

                record("P1", "positive", "Real token/cost telemetry ($0 free-tier + accurate priced model calc)", case_p1)

                def case_p2() -> str:
                    t = owner.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"})
                    assert t.status_code == 200
                    ver = t.json()["verification"]
                    assert ver["status"] == "passed" and ver["before_status"] == "FAIL" and ver["after_status"] == "PASS"
                    return ver["summary"]

                record("P2", "positive", "Valid patch passes Pre-PR Verification (Before: FAIL -> After: PASS)", case_p2)

                def case_p3() -> str:
                    gl = owner.post(
                        "/api/webhooks/gitlab",
                        headers={"X-Gitlab-Token": "poc-gitlab-token"},
                        json={"object_attributes": {"id": 901, "status": "failed", "ref": "fix/gl"}, "project": {"path_with_namespace": "acme/web"}},
                    )
                    sn_body = json.dumps({"data": {"issue": {"id": "902", "title": "ModuleNotFoundError: No module named 'requests'"}}}).encode()
                    sn_sig = hmac.new(b"poc-sentry-secret", sn_body, hashlib.sha256).hexdigest()
                    sn = owner.post("/api/webhooks/sentry", content=sn_body, headers={"Sentry-Hook-Signature": sn_sig})
                    am = owner.post(
                        "/api/webhooks/alertmanager",
                        headers={"Authorization": "Bearer poc-am-secret"},
                        json={"alerts": [{"status": "firing", "fingerprint": "fp-903", "labels": {"alertname": "CrashLoop", "repo": "acme/api"}, "annotations": {"summary": "ModuleNotFoundError: No module named 'requests'"}}]},
                    )
                    for name, resp in (("gitlab", gl), ("sentry", sn), ("alertmanager", am)):
                        assert resp.status_code == 200, f"{name}: {resp.status_code} {resp.text}"
                        assert resp.json()["auto_pr_opened"] is False
                    return "gitlab=200, sentry=200, alertmanager=200 (all normalized, 0 auto-PRs)"

                record("P3", "positive", "GitLab CI, Sentry & Alertmanager webhooks normalize through OPA safely", case_p3)

                def case_p4() -> str:
                    t = owner.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"}).json()
                    repo_full = f"{t['owner']}/{t['repo']}"
                    ap = owner.post(f"/api/triage/{t['id']}/approve", json={"csrf": csrf})
                    assert ap.status_code == 200, ap.text
                    wh = owner.post(
                        "/api/webhooks/github",
                        headers={"X-GitHub-Event": "workflow_run", "X-GitHub-Delivery": "poc-main-green"},
                        json={
                            "action": "completed",
                            "repository": {"full_name": repo_full},
                            "workflow_run": {"id": 8801, "name": "CI", "head_branch": "main", "head_sha": "deadbeef", "conclusion": "success"},
                        },
                    )
                    assert wh.status_code == 200
                    roi = owner.get("/api/guardrails/roi").json()
                    assert roi["fix_held_rate_pct"] == 100.0
                    assert roi["acceptance_rate_pct"] == 100.0
                    assert roi["avg_mttr_seconds"] >= 1.0
                    return "acceptance=%.1f%%, fix_held=%.1f%%, avg_mttr=%.2fs, cost=$%.4f" % (
                        roi["acceptance_rate_pct"],
                        roi["fix_held_rate_pct"],
                        roi["avg_mttr_seconds"],
                        roi["total_cost_usd"],
                    )

                record("P4", "positive", "Post-merge main CI green updates ROI (Fix-Held %, Acceptance %, MTTR)", case_p4)

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    false_cases = [r for r in results if r.group == "false"]
    pos_cases = [r for r in results if r.group == "positive"]
    passed = sum(1 for r in results if r.passed)
    return {
        "ok": passed == len(results),
        "passed": passed,
        "total": len(results),
        "false_passed": sum(1 for r in false_cases if r.passed),
        "false_total": len(false_cases),
        "positive_passed": sum(1 for r in pos_cases if r.passed),
        "positive_total": len(pos_cases),
        "duration_sec": round(time.perf_counter() - suite_started, 3),
        "cases": [r.__dict__ for r in results],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run GuardOps Guardrails/Flaky/Verification/ROI/Webhooks POC")
    parser.add_argument("--json", action="store_true", help="Print JSON report")
    args = parser.parse_args()
    report = run_suite()
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"GuardOps Guardrails/Flaky/Verification/ROI/Multi-Webhook POC ({report['duration_sec']}s)")
        for c in report["cases"]:
            mark = "PASS" if c["passed"] else "FAIL"
            print(f"  [{mark}] {c['code']} ({c['group']}) {c['title']} -> {c['detail']} ({c['duration_ms']}ms)")
        print(
            f"Summary: {report['passed']}/{report['total']} passed "
            f"(False: {report['false_passed']}/{report['false_total']}, "
            f"Positive: {report['positive_passed']}/{report['positive_total']})"
        )
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
