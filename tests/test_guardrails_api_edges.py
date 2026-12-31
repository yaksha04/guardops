"""Access control and validation edges of the guardrails API."""

from __future__ import annotations

import shutil
import subprocess
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import ROOT
from app.main import create_app


def _real_opa_transport(_doc: str, payload: dict) -> tuple[int, dict]:
    opa = next(
        (Path(c) for c in (shutil.which("opa"), "/home/box/bin/opa", "/usr/local/bin/opa") if c and Path(c).is_file()),
        None,
    )
    assert opa is not None, "opa binary must be installed"
    completed = subprocess.run(
        [str(opa), "eval", "-d", str(ROOT / "policy"), "-i", "/dev/stdin", "-f", "json", "data.guardops.authz.result"],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    value = json.loads(completed.stdout)["result"][0]["expressions"][0]["value"]
    return 200, {"result": value}


@pytest.fixture(autouse=True)
def _deterministic_mode(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("FIXTURE_MODE", "true")
    monkeypatch.setenv("DATABASE_URL", "")


def _make_app(tmp_path: Path):
    app = create_app()
    app.state.database_path = tmp_path / "guardops.db"
    app.state.opa_transport = _real_opa_transport
    return app


def _signup(client: TestClient, username: str, password: str = "Passw0rd!2026") -> str:
    resp = client.post("/api/signup", json={"username": username, "password": password, "confirm": password})
    if resp.status_code == 409:
        resp = client.post("/api/login", json={"username": username, "password": password})
    assert resp.status_code in (200, 201), resp.text
    return resp.json()["csrf"]


def test_circuit_breaker_reset_requires_sign_in_and_csrf(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as anon:
        assert anon.post("/api/guardrails/circuit-breaker/reset", json={}).status_code == 401
    with TestClient(app) as owner:
        _signup(owner, "cb_owner")
        bad = owner.post("/api/guardrails/circuit-breaker/reset", json={"csrf": "wrong-token"})
        assert bad.status_code == 400
        assert "CSRF" in bad.json()["error"]


def test_owner_can_reset_circuit_breaker_and_status_reports_it(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as owner:
        csrf = _signup(owner, "cb_owner2")
        status = owner.get("/api/guardrails/status")
        assert status.status_code == 200
        assert status.json()["role"] == "owner"
        assert status.json()["circuit_breaker_open"] is False
        reset = owner.post("/api/guardrails/circuit-breaker/reset", json={"csrf": csrf})
        assert reset.status_code == 200, reset.text
        assert reset.json()["ok"] is True
        assert reset.json()["settings"]["circuit_breaker_open"] is False


def _team_with_roles(app, owner: TestClient, owner_csrf: str) -> str:
    created = owner.post("/api/workspaces", json={"csrf": owner_csrf, "name": "Guardrails Team"})
    assert created.status_code == 201, created.text
    ws_id = created.json()["workspace"]["id"]
    for username, role in (("gr_approver", "approver"), ("gr_viewer", "viewer")):
        added = owner.post(
            f"/api/workspaces/{ws_id}/members",
            json={"csrf": owner_csrf, "username": username, "role": role},
        )
        assert added.status_code == 200, added.text
    return ws_id


def _join(app, username: str, ws_id: str) -> tuple[TestClient, str]:
    client = TestClient(app)
    client.__enter__()
    csrf = _signup(client, username)
    switched = client.post(f"/api/workspaces/{ws_id}/switch", json={"csrf": csrf})
    assert switched.status_code == 200, switched.text
    return client, csrf


def test_only_owner_can_reset_circuit_breaker(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as owner:
        owner_csrf = _signup(owner, "gr_owner")
        ws_id = _team_with_roles(app, owner, owner_csrf)
        for username in ("gr_approver", "gr_viewer"):
            member, csrf = _join(app, username, ws_id)
            try:
                denied = member.post("/api/guardrails/circuit-breaker/reset", json={"csrf": csrf})
                assert denied.status_code == 403, (username, denied.text)
                assert "rbac_denied" in denied.json()["reasons"]
            finally:
                member.__exit__(None, None, None)


def test_flaky_endpoints_require_sign_in_and_csrf(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as anon:
        assert anon.get("/api/guardrails/flaky").status_code == 401
        assert anon.post("/api/guardrails/flaky/quarantine", json={"signature": "sig-x"}).status_code == 401
        assert anon.request("DELETE", "/api/guardrails/flaky/sig-x", json={}).status_code == 401
    with TestClient(app) as owner:
        _signup(owner, "flaky_csrf_owner")
        assert owner.post("/api/guardrails/flaky/quarantine", json={"csrf": "bad", "signature": "sig-x"}).status_code == 400
        assert owner.request("DELETE", "/api/guardrails/flaky/sig-x", json={"csrf": "bad"}).status_code == 400


def test_quarantine_requires_signature_or_logs_and_can_derive_signature(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as owner:
        csrf = _signup(owner, "flaky_input_owner")
        missing = owner.post("/api/guardrails/flaky/quarantine", json={"csrf": csrf})
        assert missing.status_code == 400
        assert "signature or logs" in missing.json()["error"]

        derived = owner.post(
            "/api/guardrails/flaky/quarantine",
            json={
                "csrf": csrf,
                "repo": "org/repo",
                "logs": "FAILED tests/test_api.py::test_timeout TimeoutError: timed out after 123ms",
            },
        )
        assert derived.status_code == 200, derived.text
        item = derived.json()["item"]
        assert item["quarantined"] is True
        assert item["signature"].startswith("sig-")

        listed = owner.get("/api/guardrails/flaky")
        assert listed.status_code == 200
        assert any(row["signature"] == item["signature"] and row["quarantined"] for row in listed.json()["items"])


def test_viewer_cannot_quarantine_or_unquarantine_flaky_tests(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as owner:
        owner_csrf = _signup(owner, "gr_owner")
        ws_id = _team_with_roles(app, owner, owner_csrf)
        viewer, csrf = _join(app, "gr_viewer", ws_id)
        try:
            q = viewer.post("/api/guardrails/flaky/quarantine", json={"csrf": csrf, "signature": "sig-abc"})
            assert q.status_code == 403, q.text
            uq = viewer.request("DELETE", "/api/guardrails/flaky/sig-abc", json={"csrf": csrf})
            assert uq.status_code == 403, uq.text
        finally:
            viewer.__exit__(None, None, None)
        approver, a_csrf = _join(app, "gr_approver", ws_id)
        try:
            q = approver.post("/api/guardrails/flaky/quarantine", json={"csrf": a_csrf, "signature": "sig-abc"})
            assert q.status_code == 200, q.text
        finally:
            approver.__exit__(None, None, None)


def test_roi_and_reconcile_require_sign_in_and_csrf(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as anon:
        assert anon.get("/api/guardrails/roi").status_code == 401
        assert anon.post("/api/guardrails/outcomes/reconcile", json={"repo": "org/repo"}).status_code == 401
    with TestClient(app) as owner:
        csrf = _signup(owner, "roi_edge_owner")
        roi = owner.get("/api/guardrails/roi")
        assert roi.status_code == 200
        assert roi.json()["role"] == "owner"
        assert roi.json()["workspace_name"]
        assert owner.post("/api/guardrails/outcomes/reconcile", json={"csrf": "bad", "repo": "org/repo"}).status_code == 400
        assert csrf


def test_reconcile_validates_repo_and_conclusion(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as owner:
        csrf = _signup(owner, "roi_validate_owner")
        missing = owner.post("/api/guardrails/outcomes/reconcile", json={"csrf": csrf, "repo": "   "})
        assert missing.status_code == 400
        assert "repo is required" in missing.json()["error"]
        bad = owner.post(
            "/api/guardrails/outcomes/reconcile",
            json={"csrf": csrf, "repo": "org/repo", "conclusion": "cancelled"},
        )
        assert bad.status_code == 400
        assert "success" in bad.json()["error"]
        ok = owner.post(
            "/api/guardrails/outcomes/reconcile",
            json={"csrf": csrf, "repo": "org/repo", "conclusion": "FAILURE"},
        )
        assert ok.status_code == 200, ok.text
        assert ok.json()["ok"] is True
        assert ok.json()["reconciled"] == 0


def test_viewer_cannot_reconcile_outcomes(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as owner:
        owner_csrf = _signup(owner, "gr_owner")
        ws_id = _team_with_roles(app, owner, owner_csrf)
        viewer, csrf = _join(app, "gr_viewer", ws_id)
        try:
            denied = viewer.post("/api/guardrails/outcomes/reconcile", json={"csrf": csrf, "repo": "org/repo"})
            assert denied.status_code == 403, denied.text
            assert "rbac_denied" in denied.json()["reasons"]
        finally:
            viewer.__exit__(None, None, None)


SETTINGS_CASES = [
    ({"daily_triage_limit": 0}, "daily_triage_limit"),
    ({"daily_triage_limit": 10001}, "daily_triage_limit"),
    ({"daily_cost_cap_usd": -1}, "daily_cost_cap_usd"),
    ({"daily_cost_cap_usd": 10000.5}, "daily_cost_cap_usd"),
    ({"circuit_breaker_max_failures": 0}, "circuit_breaker_max_failures"),
    ({"circuit_breaker_max_failures": 101}, "circuit_breaker_max_failures"),
    ({"circuit_breaker_window_sec": 29}, "circuit_breaker_window_sec"),
    ({"circuit_breaker_window_sec": 86401}, "circuit_breaker_window_sec"),
]


def test_guardrail_settings_reject_out_of_range_values(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as owner:
        csrf = _signup(owner, "settings_owner")
        for body, field in SETTINGS_CASES:
            resp = owner.put("/api/guardrails/settings", json={"csrf": csrf, **body})
            assert resp.status_code == 400, (body, resp.text)
            assert field in resp.json()["error"]


def test_guardrail_settings_reject_non_numeric_values_and_bad_csrf(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as owner:
        csrf = _signup(owner, "settings_owner2")
        bad_type = owner.put("/api/guardrails/settings", json={"csrf": csrf, "daily_triage_limit": "many"})
        assert bad_type.status_code == 400
        assert "Invalid guardrail numeric parameter" in bad_type.json()["error"]
        assert owner.put("/api/guardrails/settings", json={"csrf": "bad", "daily_triage_limit": 5}).status_code == 400
        ok = owner.put("/api/guardrails/settings", json={"csrf": csrf, "daily_triage_limit": 5})
        assert ok.status_code == 200, ok.text
        assert ok.json()["settings"]["daily_triage_limit"] == 5


def test_non_owner_cannot_change_guardrail_settings(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as owner:
        owner_csrf = _signup(owner, "gr_owner")
        ws_id = _team_with_roles(app, owner, owner_csrf)
        approver, csrf = _join(app, "gr_approver", ws_id)
        try:
            denied = approver.put("/api/guardrails/settings", json={"csrf": csrf, "daily_triage_limit": 5})
            assert denied.status_code == 403, denied.text
        finally:
            approver.__exit__(None, None, None)
    with TestClient(app) as anon:
        assert anon.get("/api/guardrails/status").status_code == 401
