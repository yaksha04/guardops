"""Unit & integration tests for Guardrails, Flaky Detection, Pre-PR Verification, ROI, and Multi-Source Webhooks."""

from __future__ import annotations

import hashlib
import hmac
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import ROOT
from app.guardrails import calculate_token_cost, normalize_failure_signature
from app.main import create_app
from app.verification import verify_patch_pre_pr


def _find_opa() -> Path | None:
    for candidate in (shutil.which("opa"), "/home/box/bin/opa", "/tmp/opa", "/usr/local/bin/opa"):
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    return None


def _real_opa_transport(_doc: str, payload: dict) -> tuple[int, dict]:
    opa = _find_opa()
    assert opa is not None, "opa binary must be installed"
    completed = subprocess.run(
        [
            str(opa),
            "eval",
            "-d",
            str(ROOT / "policy"),
            "-i",
            "/dev/stdin",
            "-f",
            "json",
            "data.guardops.authz.result",
        ],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        check=False,
    )
    assert completed.returncode == 0, f"opa eval failed: {completed.stderr}"
    value = json.loads(completed.stdout)["result"][0]["expressions"][0]["value"]
    return 200, {"result": value}


@pytest.fixture(autouse=True)
def _deterministic_mode(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("FIXTURE_MODE", "true")
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("GITLAB_WEBHOOK_TOKEN", "")
    monkeypatch.setenv("SENTRY_WEBHOOK_SECRET", "")
    monkeypatch.setenv("ALERTMANAGER_WEBHOOK_SECRET", "")


def _make_app(tmp_path: Path):
    app = create_app()
    app.state.database_path = tmp_path / "guardops.db"
    app.state.opa_transport = _real_opa_transport
    return app


def _signup(client: TestClient, username: str, password: str = "Passw0rd!2026") -> str:
    resp = client.post(
        "/api/signup",
        json={"username": username, "password": password, "confirm": password},
    )
    if resp.status_code == 409:
        resp = client.post("/api/login", json={"username": username, "password": password})
    assert resp.status_code in (200, 201), resp.text
    return resp.json()["csrf"]


def test_token_cost_calculation():
    assert calculate_token_cost("heuristic", 0, 0) == 0.0
    assert calculate_token_cost("llama-3.3-70b-versatile", 1000, 500) == 0.0
    assert calculate_token_cost("gpt-4o", 100_000, 50_000) == 0.75
    assert calculate_token_cost("gpt-4o-mini", 1_000_000, 1_000_000) == 0.75


def test_normalize_failure_signature_dedupes_volatile_values():
    log1 = "2026-12-26T10:01:02Z FAILED tests/test_api.py::test_timeout TimeoutError: timed out after 123ms at line 42"
    log2 = "2026-12-26T11:55:19Z FAILED tests/test_api.py::test_timeout TimeoutError: timed out after 987ms at line 88"
    s1 = normalize_failure_signature(log1, repo="org/repo")
    s2 = normalize_failure_signature(log2, repo="org/repo")
    assert s1["signature"] == s2["signature"]
    assert s1["test_name"] == "tests/test_api.py::test_timeout"


def test_pre_pr_verification_pass_and_failures():
    workspace = {
        "requirements.txt": "fastapi==0.115.0\n",
        "app/util.py": "def add(a, b):\n    return a + b\n",
    }
    valid_patch = (
        "--- a/requirements.txt\n"
        "+++ b/requirements.txt\n"
        "@@ -1 +1,2 @@\n"
        " fastapi==0.115.0\n"
        "+requests==2.32.3\n"
    )
    ok = verify_patch_pre_pr(valid_patch, workspace, root_cause={"category": "missing_dependency"}, sandbox_passed=True)
    assert ok["status"] == "passed"
    assert ok["before_status"] == "FAIL"
    assert ok["after_status"] == "PASS"
    assert "Before: FAIL -> After: PASS" in ok["summary"]

    bad_py_patch = (
        "--- a/app/util.py\n"
        "+++ b/app/util.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def add(a, b):\n"
        "-    return a + b\n"
        "+    return a + (\n"
    )
    bad_syntax = verify_patch_pre_pr(bad_py_patch, workspace)
    assert bad_syntax["status"] == "failed"
    assert bad_syntax["after_status"] == "FAIL"
    assert any(c["name"] == "syntax_ast" and not c["passed"] for c in bad_syntax["checks_run"])

    dangerous_patch = (
        "--- a/app/util.py\n"
        "+++ b/app/util.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def add(a, b):\n"
        "-    return a + b\n"
        "+    return eval('a + b')\n"
    )
    bad_sec = verify_patch_pre_pr(dangerous_patch, workspace)
    assert bad_sec["status"] == "failed"
    assert any(c["name"] == "forbidden_patterns" and not c["passed"] for c in bad_sec["checks_run"])


def test_budget_cap_and_circuit_breaker_lifecycle(tmp_path: Path):
    app = _make_app(tmp_path)
    with TestClient(app) as owner:
        csrf = _signup(owner, "gr_owner")

        r = owner.put(
            "/api/guardrails/settings",
            json={
                "csrf": csrf,
                "daily_triage_limit": 1,
                "daily_cost_cap_usd": 0.0,
                "enforce_free_tier_only": True,
                "circuit_breaker_max_failures": 3,
            },
        )
        assert r.status_code == 200, r.text

        t1 = owner.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"})
        assert t1.status_code == 200, t1.text
        assert t1.json()["verification"]["status"] == "passed"
        assert t1.json()["usage"]["cost_usd"] == 0.0

        t2 = owner.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"})
        assert t2.status_code == 429, t2.text
        assert "daily_triage_limit_exceeded" in t2.json()["reasons"]

        owner.put("/api/guardrails/settings", json={"csrf": csrf, "daily_triage_limit": 10})
        assert owner.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"}).status_code == 200
        assert owner.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"}).status_code == 200

        blocked = owner.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"})
        assert blocked.status_code == 403, blocked.text
        assert "circuit_breaker_open" in blocked.json()["reasons"]

        reset = owner.post("/api/guardrails/circuit-breaker/reset", json={"csrf": csrf})
        assert reset.status_code == 200, reset.text
        assert reset.json()["settings"]["circuit_breaker_open"] is False
        resumed = owner.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"})
        assert resumed.status_code == 200


def test_flaky_quarantine_suppresses_draft_pr_via_real_opa(tmp_path: Path):
    app = _make_app(tmp_path)
    with TestClient(app) as owner:
        csrf = _signup(owner, "flaky_owner")

        t1 = owner.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"})
        assert t1.status_code == 200
        sig = t1.json()["flaky"]["signature"]

        q = owner.post("/api/guardrails/flaky/quarantine", json={"csrf": csrf, "signature": sig})
        assert q.status_code == 200
        assert q.json()["item"]["quarantined"] is True

        t2 = owner.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"})
        assert t2.status_code == 200
        body2 = t2.json()
        assert body2["flaky"]["flaky_suppressed"] is True
        assert body2["policy_if_approved"]["create_draft_pr"]["allow"] is False
        assert "flaky_suppressed" in body2["policy_if_approved"]["create_draft_pr"]["reasons"]

        ap = owner.post(f"/api/triage/{body2['id']}/approve", json={"csrf": csrf})
        assert ap.status_code == 403
        assert "flaky_suppressed" in ap.json()["reasons"]

        uq = owner.request("DELETE", f"/api/guardrails/flaky/{sig}", json={"csrf": csrf})
        assert uq.status_code == 200
        assert uq.json()["item"]["quarantined"] is False
        ap2 = owner.post(f"/api/triage/{body2['id']}/approve", json={"csrf": csrf})
        assert ap2.status_code == 200, ap2.text
        assert ap2.json()["ok"] is True


def test_post_merge_roi_reconciliation(tmp_path: Path):
    app = _make_app(tmp_path)
    with TestClient(app) as owner:
        csrf = _signup(owner, "roi_owner")

        t = owner.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"})
        assert t.status_code == 200
        triage = t.json()
        repo_full = f"{triage['owner']}/{triage['repo']}"

        ap = owner.post(f"/api/triage/{triage['id']}/approve", json={"csrf": csrf})
        assert ap.status_code == 200

        wh = owner.post(
            "/api/webhooks/github",
            headers={"X-GitHub-Event": "workflow_run", "X-GitHub-Delivery": "deliv-main-green"},
            json={
                "action": "completed",
                "repository": {"full_name": repo_full},
                "workflow_run": {
                    "id": 9991,
                    "name": "CI",
                    "head_branch": "main",
                    "head_sha": "abc1234",
                    "conclusion": "success",
                },
            },
        )
        assert wh.status_code == 200

        roi = owner.get("/api/guardrails/roi").json()
        assert roi["total_triages"] >= 1
        assert roi["approved_count"] == 1
        assert roi["fix_held_count"] == 1
        assert roi["acceptance_rate_pct"] == 100.0
        assert roi["fix_held_rate_pct"] == 100.0
        assert roi["avg_mttr_seconds"] >= 1.0
        assert roi["total_cost_usd"] == 0.0


def test_multi_source_webhooks_auth_and_simulation(tmp_path: Path, monkeypatch):
    app_no_sec = _make_app(tmp_path / "nosec")
    with TestClient(app_no_sec) as c_no_sec:
        assert c_no_sec.post("/api/webhooks/gitlab", json={}).status_code == 503
        assert c_no_sec.post("/api/webhooks/sentry", json={}).status_code == 503
        assert c_no_sec.post("/api/webhooks/alertmanager", json={}).status_code == 503

    monkeypatch.setenv("GITLAB_WEBHOOK_TOKEN", "gl-test-token")
    monkeypatch.setenv("SENTRY_WEBHOOK_SECRET", "sentry-test-secret")
    monkeypatch.setenv("ALERTMANAGER_WEBHOOK_SECRET", "am-test-secret")
    app = _make_app(tmp_path / "sec")
    with TestClient(app) as client:
        csrf = _signup(client, "wh_owner")

        assert client.post("/api/webhooks/gitlab", headers={"X-Gitlab-Token": "wrong"}, json={}).status_code == 401
        gl_ok = client.post(
            "/api/webhooks/gitlab",
            headers={"X-Gitlab-Token": "gl-test-token"},
            json={
                "object_attributes": {"id": 501, "status": "failed", "ref": "fix/gl"},
                "project": {"path_with_namespace": "acme/web"},
            },
        )
        assert gl_ok.status_code == 200, gl_ok.text
        assert gl_ok.json()["source"] == "gitlab"
        assert gl_ok.json()["auto_pr_opened"] is False

        sentry_body = json.dumps({"data": {"issue": {"id": "77", "title": "ModuleNotFoundError: No module named 'requests'"}}}).encode()
        sentry_sig = hmac.new(b"sentry-test-secret", sentry_body, hashlib.sha256).hexdigest()
        assert client.post("/api/webhooks/sentry", content=sentry_body, headers={"Sentry-Hook-Signature": "bad"}).status_code == 401
        s_ok = client.post("/api/webhooks/sentry", content=sentry_body, headers={"Sentry-Hook-Signature": sentry_sig})
        assert s_ok.status_code == 200, s_ok.text
        assert s_ok.json()["source"] == "sentry"
        assert s_ok.json()["auto_pr_opened"] is False

        am_payload = {
            "alerts": [
                {
                    "status": "firing",
                    "fingerprint": "fp-1",
                    "labels": {"alertname": "HighErrorRate", "repo": "acme/api"},
                    "annotations": {"summary": "ModuleNotFoundError: No module named 'requests'"},
                }
            ]
        }
        assert client.post("/api/webhooks/alertmanager", headers={"Authorization": "Bearer wrong"}, json=am_payload).status_code == 401
        am_ok = client.post("/api/webhooks/alertmanager", headers={"Authorization": "Bearer am-test-secret"}, json=am_payload)
        assert am_ok.status_code == 200, am_ok.text
        assert am_ok.json()["source"] == "alertmanager"
        assert am_ok.json()["auto_pr_opened"] is False

        for src in ("gitlab", "sentry", "alertmanager"):
            sim = client.post("/api/webhooks/multi/simulate", json={"csrf": csrf, "source": src})
            assert sim.status_code == 200, sim.text
            assert sim.json()["source"] == src
            assert sim.json()["auto_pr_opened"] is False
