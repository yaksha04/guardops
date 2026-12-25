"""Tests for Team Workspaces, RBAC, Visual OPA Policy Builder, Encrypted BYOK & Audit Export."""

from __future__ import annotations

import csv
import io
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import ROOT
from app.main import create_app


def _find_opa() -> Path | None:
    for candidate in (shutil.which("opa"), "/home/box/bin/opa", "/tmp/opa", "/usr/local/bin/opa"):
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    return None


def _real_opa_transport(_doc: str, payload: dict) -> tuple[int, dict]:
    """Evaluate real policy/guardops.rego via OPA CLI."""
    opa = _find_opa()
    assert opa is not None, "opa binary must be installed to run workspace policy tests"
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


def _make_app(tmp_path: Path):
    app = create_app()
    app.state.database_path = tmp_path / "guardops.db"
    app.state.opa_transport = _real_opa_transport
    return app


def _signup_and_login(app, username: str, password: str = "Passw0rd!2026") -> tuple[TestClient, str]:
    client = TestClient(app)
    resp = client.post(
        "/api/signup",
        json={"username": username, "password": password, "confirm": password},
    )
    if resp.status_code == 409:
        resp = client.post("/api/login", json={"username": username, "password": password})
    assert resp.status_code in (200, 201), resp.text
    csrf = resp.json()["csrf"]
    return client, csrf


def test_unauthenticated_workspace_and_audit_return_401(tmp_path: Path):
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        assert client.get("/api/workspaces/current").status_code == 401
        assert client.get("/api/workspaces/ws_any/policy/rego").status_code == 401
        assert client.get("/api/workspaces/ws_any/audit/export?format=json").status_code == 401
        assert client.get("/api/workspaces/ws_any/audit/export?format=csv").status_code == 401


def test_workspace_lifecycle_rbac_and_non_member_isolation(tmp_path: Path):
    app = _make_app(tmp_path)
    with TestClient(app) as owner:
        r = owner.post("/api/signup", json={"username": "alice_owner", "password": "Passw0rd!2026", "confirm": "Passw0rd!2026"})
        assert r.status_code == 201
        owner_csrf = r.json()["csrf"]

        # Auto-provisioned default workspace
        cur = owner.get("/api/workspaces/current")
        assert cur.status_code == 200
        default_ws_id = cur.json()["workspace"]["id"]
        assert cur.json()["role"] == "owner"

        # Create team workspace
        created = owner.post("/api/workspaces", json={"csrf": owner_csrf, "name": "Platform SRE"})
        assert created.status_code == 201
        team_ws_id = created.json()["workspace"]["id"]
        assert team_ws_id != default_ws_id
        assert created.json()["workspace"]["name"] == "Platform SRE"

        # Add approver and viewer
        m1 = owner.post(
            f"/api/workspaces/{team_ws_id}/members",
            json={"csrf": owner_csrf, "username": "bob_approver", "role": "approver"},
        )
        assert m1.status_code == 200
        m2 = owner.post(
            f"/api/workspaces/{team_ws_id}/members",
            json={"csrf": owner_csrf, "username": "carol_viewer", "role": "viewer"},
        )
        assert m2.status_code == 200

        # Owner runs a safe triage in team workspace
        triage_resp = owner.post("/api/triage", json={"csrf": owner_csrf, "sample_id": "missing-requests"})
        assert triage_resp.status_code == 200
        triage_id = triage_resp.json()["id"]
        assert triage_resp.json()["workspace_id"] == team_ws_id

        # Switch back to default and back to team
        assert owner.post(f"/api/workspaces/{default_ws_id}/switch", json={"csrf": owner_csrf}).status_code == 200
        assert owner.post(f"/api/workspaces/{team_ws_id}/switch", json={"csrf": owner_csrf}).status_code == 200

    # Sign in as viewer: blocked on approve, slack simulate, policy, byok, members
    with TestClient(app) as viewer:
        rv = viewer.post("/api/signup", json={"username": "carol_viewer", "password": "Passw0rd!2026", "confirm": "Passw0rd!2026"})
        v_csrf = rv.json()["csrf"]
        assert viewer.post(f"/api/workspaces/{team_ws_id}/switch", json={"csrf": v_csrf}).status_code == 200

        ap = viewer.post(f"/api/triage/{triage_id}/approve", json={"csrf": v_csrf})
        assert ap.status_code == 403
        assert "rbac_denied" in ap.json()["reasons"]

        sl = viewer.post(
            "/api/integrations/slack/simulate-action",
            json={"csrf": v_csrf, "triage_id": triage_id, "action": "approve"},
        )
        assert sl.status_code == 403
        assert "rbac_denied" in sl.json()["reasons"]

        pol = viewer.put(
            f"/api/workspaces/{team_ws_id}/policy",
            json={"csrf": v_csrf, "protected_branches": ["main"], "protected_paths": [], "min_confidence": 0.7, "require_sandbox_pass": True},
        )
        assert pol.status_code == 403

        # Ensure 0 PRs opened
        loaded = viewer.get(f"/api/triage/{triage_id}").json()
        assert loaded["draft_pr"] is None

    # Sign in as approver: blocked on policy/byok/members, ALLOWED to approve
    with TestClient(app) as approver:
        ra = approver.post("/api/signup", json={"username": "bob_approver", "password": "Passw0rd!2026", "confirm": "Passw0rd!2026"})
        a_csrf = ra.json()["csrf"]
        assert approver.post(f"/api/workspaces/{team_ws_id}/switch", json={"csrf": a_csrf}).status_code == 200

        assert approver.put(
            f"/api/workspaces/{team_ws_id}/policy",
            json={"csrf": a_csrf, "protected_branches": ["main"], "protected_paths": [], "min_confidence": 0.7, "require_sandbox_pass": True},
        ).status_code == 403
        assert approver.put(
            f"/api/workspaces/{team_ws_id}/byok",
            json={"csrf": a_csrf, "provider": "groq", "model": "llama-3.3-70b-versatile", "api_key": "gsk_test_123456"},
        ).status_code == 403
        assert approver.post(
            f"/api/workspaces/{team_ws_id}/members",
            json={"csrf": a_csrf, "username": "eve_outsider", "role": "viewer"},
        ).status_code == 403

        # Approver CAN approve the safe triage
        ok_ap = approver.post(f"/api/triage/{triage_id}/approve", json={"csrf": a_csrf})
        assert ok_ap.status_code == 200, ok_ap.text
        assert ok_ap.json()["ok"] is True
        assert ok_ap.json()["pull_request"]["draft"] is True

    # Non-member cannot switch into or export audit logs of team workspace
    with TestClient(app) as outsider:
        ro = outsider.post("/api/signup", json={"username": "eve_outsider", "password": "Passw0rd!2026", "confirm": "Passw0rd!2026"})
        o_csrf = ro.json()["csrf"]
        assert outsider.post(f"/api/workspaces/{team_ws_id}/switch", json={"csrf": o_csrf}).status_code == 403
        assert outsider.get(f"/api/workspaces/{team_ws_id}/audit/export?format=json").status_code == 403


def test_visual_opa_policy_rules_enforced_by_real_opa(tmp_path: Path):
    app = _make_app(tmp_path)
    with TestClient(app) as owner:
        r = owner.post("/api/signup", json={"username": "policy_owner", "password": "Passw0rd!2026", "confirm": "Passw0rd!2026"})
        csrf = r.json()["csrf"]
        ws_id = owner.get("/api/workspaces/current").json()["workspace"]["id"]

        # 1. Protect requirements.txt -> real OPA must deny missing-requests
        p1 = owner.put(
            f"/api/workspaces/{ws_id}/policy",
            json={
                "csrf": csrf,
                "protected_branches": ["main", "production"],
                "protected_paths": ["requirements.txt", "payments/"],
                "min_confidence": 0.7,
                "require_sandbox_pass": True,
            },
        )
        assert p1.status_code == 200
        rego = owner.get(f"/api/workspaces/{ws_id}/policy/rego").json()["rego"]
        assert "requirements.txt" in rego and "payments/" in rego

        t1 = owner.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"}).json()
        ap1 = owner.post(f"/api/triage/{t1['id']}/approve", json={"csrf": csrf})
        assert ap1.status_code == 403
        assert "workspace_protected_path" in ap1.json()["reasons"]

        # 2. Protect custom branch release/v1 + high min_confidence
        p2 = owner.put(
            f"/api/workspaces/{ws_id}/policy",
            json={
                "csrf": csrf,
                "protected_branches": ["main", "release/v1"],
                "protected_paths": ["infra/"],
                "min_confidence": 0.99,
                "require_sandbox_pass": True,
            },
        )
        assert p2.status_code == 200

        t2 = owner.post(
            "/api/triage",
            json={
                "csrf": csrf,
                "branch": "release/v1",
                "logs": "Traceback (most recent call last):\n  File \"app/main.py\", line 4, in <module>\n    import httpx\nModuleNotFoundError: No module named 'httpx'",
                "requirements_txt": "fastapi==0.115.0\n",
            },
        ).json()
        ap2 = owner.post(f"/api/triage/{t2['id']}/approve", json={"csrf": csrf})
        assert ap2.status_code == 403
        reasons2 = ap2.json()["reasons"]
        assert "workspace_protected_branch" in reasons2 or "workspace_low_confidence" in reasons2


def test_byok_fernet_encryption_and_audit_export_zero_secrets(tmp_path: Path):
    app = _make_app(tmp_path)
    db_file = tmp_path / "guardops.db"
    synthetic_secret = "sk-synthetic-byok-guardops-secret-9876"

    with TestClient(app) as owner:
        r = owner.post("/api/signup", json={"username": "byok_owner", "password": "Passw0rd!2026", "confirm": "Passw0rd!2026"})
        csrf = r.json()["csrf"]
        ws_id = owner.get("/api/workspaces/current").json()["workspace"]["id"]

        saved = owner.put(
            f"/api/workspaces/{ws_id}/byok",
            json={
                "csrf": csrf,
                "provider": "openai",
                "model": "gpt-4o-mini",
                "api_key": synthetic_secret,
            },
        )
        assert saved.status_code == 200
        body = saved.json()
        assert body["byok"]["configured"] is True
        assert body["byok"]["key_hint"] == "••••9876"
        assert synthetic_secret not in json.dumps(body)

        # GET /current must never leak raw key or ciphertext
        cur = owner.get("/api/workspaces/current").json()
        assert synthetic_secret not in json.dumps(cur)
        assert "_byok_key_enc" not in json.dumps(cur)

        # Raw SQLite file bytes must NOT contain plaintext key
        raw_db_bytes = db_file.read_bytes()
        assert synthetic_secret.encode("utf-8") not in raw_db_bytes

        # Export JSON & CSV audit logs -> valid headers + events + zero secrets
        exp_json = owner.get(f"/api/workspaces/{ws_id}/audit/export?format=json")
        assert exp_json.status_code == 200
        assert f'filename="guardops-audit-{ws_id}.json"' in exp_json.headers.get("content-disposition", "")
        assert synthetic_secret not in exp_json.text
        parsed_json = exp_json.json()
        assert parsed_json["count"] >= 1
        assert any(ev["action"] == "byok_updated" for ev in parsed_json["events"])

        exp_csv = owner.get(f"/api/workspaces/{ws_id}/audit/export?format=csv")
        assert exp_csv.status_code == 200
        assert f'filename="guardops-audit-{ws_id}.csv"' in exp_csv.headers.get("content-disposition", "")
        assert synthetic_secret not in exp_csv.text
        rows = list(csv.DictReader(io.StringIO(exp_csv.text)))
        assert len(rows) >= 1

        # Clear BYOK cleanly
        cleared = owner.request("DELETE", f"/api/workspaces/{ws_id}/byok", json={"csrf": csrf})
        assert cleared.status_code == 200
        assert cleared.json()["byok"]["configured"] is False
        assert cleared.json()["byok"]["provider"] == "none"
