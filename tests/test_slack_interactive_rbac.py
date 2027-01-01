"""Tests that the real Slack interactive Approve/Reject endpoint enforces GuardOps RBAC."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from pathlib import Path
from urllib.parse import urlencode

from fastapi.testclient import TestClient

from app.main import create_app


def _sign_slack(raw_body: bytes, secret: str) -> dict[str, str]:
    ts = str(int(time.time()))
    basestring = f"v0:{ts}:".encode("utf-8") + raw_body
    sig = "v0=" + hmac.new(secret.encode("utf-8"), basestring, hashlib.sha256).hexdigest()
    return {
        "X-Slack-Request-Timestamp": ts,
        "X-Slack-Signature": sig,
        "Content-Type": "application/x-www-form-urlencoded",
    }


def _make_client(tmp_path: Path, monkeypatch, secret: str) -> TestClient:
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("FIXTURE_MODE", "true")
    monkeypatch.setenv("SLACK_SIGNING_SECRET", secret)
    app = create_app()
    app.state.database_path = tmp_path / "slack_rbac.sqlite"
    app.state.opa_transport = lambda _url, _payload: (200, {"result": {"allow": True, "reasons": ["tier2_draft_pr_sandbox"]}})
    return TestClient(app)


def test_slack_interactive_denies_unknown_and_viewer_users_and_audits(tmp_path: Path, monkeypatch) -> None:
    secret = "slack-rbac-test-secret"
    with _make_client(tmp_path, monkeypatch, secret) as client:
        login = client.post("/api/login", json={"username": "demo", "password": "demo-pass"})
        csrf = login.json()["csrf"]
        triage = client.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"}).json()
        ws_id = triage["workspace_id"]
        store = client.app.state.store
        store.upsert_workspace_member(workspace_id=ws_id, username="bob-viewer", role="viewer", added_by="demo")
        store.upsert_workspace_member(workspace_id=ws_id, username="U_APPROVER", role="approver", added_by="demo")

        # 1. Unknown Slack user -> 403 rbac_denied + audit log + 0 PRs
        unknown_body = urlencode(
            {
                "payload": json.dumps(
                    {
                        "user": {"id": "U_UNKNOWN", "username": "stranger"},
                        "actions": [{"action_id": "guardops_approve_pr", "value": triage["id"]}],
                    }
                )
            }
        ).encode()
        r_unk = client.post("/api/integrations/slack/actions", content=unknown_body, headers=_sign_slack(unknown_body, secret))
        assert r_unk.status_code == 403
        d_unk = r_unk.json()
        assert d_unk["ok"] is False
        assert d_unk["decision"] == "rbac_denied"
        assert "rbac_denied" in d_unk["reasons"]
        assert "stranger" in d_unk["text"]
        assert store.load_triage(triage["id"])["draft_pr"] is None

        # 2. Viewer role Slack user -> 403 rbac_denied on reject too
        viewer_body = urlencode(
            {
                "payload": json.dumps(
                    {
                        "user": {"id": "U_VIEW", "username": "bob-viewer"},
                        "actions": [{"action_id": "guardops_reject_pr", "value": triage["id"]}],
                    }
                )
            }
        ).encode()
        r_view = client.post("/api/integrations/slack/actions", content=viewer_body, headers=_sign_slack(viewer_body, secret))
        assert r_view.status_code == 403
        assert r_view.json()["decision"] == "rbac_denied"

        # Verify both RBAC denials were written to the audit log
        audits = store.recent_audit(limit=30)
        rbac_audits = [a for a in audits if a.get("action") == "rbac_denied"]
        assert len(rbac_audits) >= 2

        # 3. Authorized approver (matched by Slack user ID) -> 200 approved + Draft PR opened
        ok_body = urlencode(
            {
                "payload": json.dumps(
                    {
                        "user": {"id": "U_APPROVER", "username": "alice-slack"},
                        "actions": [{"action_id": "guardops_approve_pr", "value": triage["id"]}],
                    }
                )
            }
        ).encode()
        r_ok = client.post("/api/integrations/slack/actions", content=ok_body, headers=_sign_slack(ok_body, secret))
        assert r_ok.status_code == 200
        assert r_ok.json()["ok"] is True
        assert r_ok.json()["decision"] == "approved"
        assert r_ok.json()["pull_request"]["draft"] is True
