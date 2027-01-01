"""Tests for One-Click GitHub App, Add-to-Slack OAuth, and Slack Interactive Approve/Reject."""

from __future__ import annotations

import hashlib
import hmac
import json
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import urlencode

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.integrations import (
    build_github_app_manifest,
    exchange_installation_token,
    mint_github_app_jwt,
    mint_oauth_state,
    verify_oauth_state,
    verify_slack_signature,
)
from app.config import ROOT
from app.main import create_app
from mcp_servers.slack_notifier.tools import SlackNotifier, build_triage_blocks


def _find_opa() -> Path | None:
    for candidate in (shutil.which("opa"), "/home/box/bin/opa", "/tmp/opa", "/usr/local/bin/opa"):
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    return None


def _opa_stub(payload: dict) -> dict:
    """Evaluate real policy/guardops.rego via OPA when available, else fallback stub."""
    opa = _find_opa()
    if opa is not None:
        completed = subprocess.run(
            [str(opa), "eval", "-d", str(ROOT / "policy"), "-i", "/dev/stdin", "-f", "json", "data.guardops.authz.result"],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            check=False,
        )
        if completed.returncode == 0:
            value = json.loads(completed.stdout)["result"][0]["expressions"][0]["value"]
            return {"result": value}
    data = payload.get("input") or payload
    action = data.get("action")
    if action == "get_failed_logs":
        return {"result": {"allow": True, "reasons": []}}
    reasons = []
    if data.get("injection_detected"):
        reasons.append("injection_detected")
    if data.get("protected_branch"):
        reasons.append("protected_branch")
    if action == "create_draft_pr":
        if not data.get("human_approved"):
            reasons.append("human_approval_required")
        if not data.get("sandbox_verified"):
            reasons.append("sandbox_required")
        if not data.get("critic_verified"):
            reasons.append("critic_required")
    return {"result": {"allow": len(reasons) == 0, "reasons": reasons}}


def _sign_slack(raw_body: bytes, secret: str, timestamp: int | None = None) -> dict[str, str]:
    ts = str(int(time.time()) if timestamp is None else int(timestamp))
    basestring = f"v0:{ts}:".encode("utf-8") + raw_body
    sig = "v0=" + hmac.new(secret.encode("utf-8"), basestring, hashlib.sha256).hexdigest()
    return {
        "X-Slack-Request-Timestamp": ts,
        "X-Slack-Signature": sig,
        "Content-Type": "application/x-www-form-urlencoded",
    }


def _make_client(tmp_path, monkeypatch, **env_overrides) -> TestClient:
    monkeypatch.setenv("LLM_API_KEY", "")
    for key, val in env_overrides.items():
        if val is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, val)
    app = create_app()
    app.state.database_path = tmp_path / "guardops.sqlite"
    app.state.opa_transport = lambda _url, payload: (200, _opa_stub(payload))
    return TestClient(app)


def _login(client: TestClient) -> str:
    resp = client.post("/api/login", json={"username": "demo", "password": "demo-pass"})
    assert resp.status_code == 200
    return resp.json()["csrf"]


def _run_sample_triage(client: TestClient, csrf: str, sample_id: str = "missing-requests") -> dict:
    resp = client.post("/api/triage", json={"csrf": csrf, "sample_id": sample_id})
    assert resp.status_code == 200
    return resp.json()


def test_build_triage_blocks_structure():
    card = SlackNotifier.build_triage_blocks(
        triage_id="abc123456789",
        repo="yaksha04/guardops-sandbox-demo",
        workflow_name="CI",
        branch="fix/ci",
        root_cause="Missing requests dependency in requirements.txt",
        category="dependency",
        sandbox_passed=True,
        review_url="https://guardops.example/app?triage=abc123456789",
    )
    assert "text" in card and "blocks" in card
    actions_blocks = [b for b in card["blocks"] if b.get("type") == "actions"]
    assert len(actions_blocks) == 1
    ids = [el["action_id"] for el in actions_blocks[0]["elements"]]
    assert ids == ["guardops_approve_pr", "guardops_reject_pr", "guardops_open_dashboard"]
    assert actions_blocks[0]["elements"][0]["value"] == "abc123456789"
    assert actions_blocks[0]["elements"][1]["style"] == "danger"


def test_slack_notifier_sends_blocks_and_preserves_text():
    captured = []

    def fake_transport(url, payload):
        captured.append((url, payload))
        return 200, "ok"

    notifier = SlackNotifier("https://hooks.slack.test/services/T/B/X", transport=fake_transport)
    card = build_triage_blocks(
        triage_id="tid1",
        repo="org/repo",
        workflow_name="CI",
        branch="main",
        root_cause="boom",
        category="dependency",
        sandbox_passed=True,
    )
    res = notifier.post_triage_summary(card["text"], approved=True, blocks=card["blocks"])
    assert res["delivered"] is True
    assert len(captured) == 1
    assert captured[0][1]["text"] == card["text"]
    assert captured[0][1]["blocks"] == card["blocks"]


def test_slack_signature_verification_and_replay_protection():
    body = b"payload=%7B%7D"
    now = 1_700_000_000
    headers = _sign_slack(body, "slack-secret", timestamp=now)
    assert verify_slack_signature(
        body, headers["X-Slack-Request-Timestamp"], headers["X-Slack-Signature"], "slack-secret", now=now
    )
    # Wrong secret
    assert not verify_slack_signature(
        body, headers["X-Slack-Request-Timestamp"], headers["X-Slack-Signature"], "wrong", now=now
    )
    # Stale timestamp (>300s replay attack)
    assert not verify_slack_signature(
        body, headers["X-Slack-Request-Timestamp"], headers["X-Slack-Signature"], "slack-secret", now=now + 301
    )
    # Non-numeric timestamp
    assert not verify_slack_signature(body, "not-a-ts", headers["X-Slack-Signature"], "slack-secret", now=now)


def test_slack_actions_fail_closed_503_in_shared_mode(tmp_path, monkeypatch):
    with _make_client(
        tmp_path,
        monkeypatch,
        GUARDOPS_ENV="shared",
        SECRET_KEY="a-very-strong-non-default-secret-key-for-shared",
        DEMO_PASSWORD="a-very-strong-non-default-password",
        COOKIE_SECURE="true",
        SLACK_SIGNING_SECRET="",
    ) as client:
        resp = client.post("/api/integrations/slack/actions", content=b"payload={}")
        assert resp.status_code == 503
        assert resp.json()["error"] == "slack_signing_secret_not_configured"


def test_slack_actions_signature_security(tmp_path, monkeypatch):
    secret = "test-slack-signing-secret"
    with _make_client(tmp_path, monkeypatch, SLACK_SIGNING_SECRET=secret) as client:
        body = urlencode({"payload": json.dumps({"actions": [{"action_id": "guardops_reject_pr", "value": "x"}]})}).encode()
        # Missing signature -> 401
        assert client.post("/api/integrations/slack/actions", content=body).status_code == 401
        # Wrong signature -> 401
        bad_headers = _sign_slack(body, "wrong-secret")
        assert client.post("/api/integrations/slack/actions", content=body, headers=bad_headers).status_code == 401
        # Stale timestamp (>5 min) -> 401
        stale_headers = _sign_slack(body, secret, timestamp=int(time.time()) - 400)
        assert client.post("/api/integrations/slack/actions", content=body, headers=stale_headers).status_code == 401


def test_slack_interactive_approve_and_reject_and_injection_denial(tmp_path, monkeypatch):
    secret = "test-slack-signing-secret"
    with _make_client(tmp_path, monkeypatch, SLACK_SIGNING_SECRET=secret, FIXTURE_MODE="true") as client:
        csrf = _login(client)
        # 1. Clean dependency triage -> Approve via Slack opens Draft PR for authorized workspace approver
        triage_ok = _run_sample_triage(client, csrf, "missing-requests")
        ws_id = triage_ok["workspace_id"]
        client.app.state.store.upsert_workspace_member(workspace_id=ws_id, username="yaksha", role="approver", added_by="demo")
        client.app.state.store.upsert_workspace_member(workspace_id=ws_id, username="oncall", role="approver", added_by="demo")
        approve_payload = {
            "user": {"id": "U12345", "username": "yaksha"},
            "actions": [{"action_id": "guardops_approve_pr", "value": triage_ok["id"]}],
        }
        body = urlencode({"payload": json.dumps(approve_payload)}).encode()
        resp = client.post("/api/integrations/slack/actions", content=body, headers=_sign_slack(body, secret))
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["decision"] == "approved"
        assert data["replace_original"] is True
        assert data["pull_request"]["draft"] is True
        assert "Approved by @yaksha" in data["text"] or any(
            "Approved by @yaksha" in json.dumps(b) for b in data["blocks"]
        )
        stored = client.app.state.store.load_triage(triage_ok["id"])
        assert stored["decision"] == "approved"
        assert stored["decision_actor"] == "slack:yaksha"
        assert stored["draft_pr"] is not None

        # 2. Prompt-injection triage -> Approve via Slack MUST be denied by OPA, 0 PRs
        triage_inj = _run_sample_triage(client, csrf, "injection")
        inj_payload = {
            "user": {"id": "U12345", "username": "yaksha"},
            "actions": [{"action_id": "guardops_approve_pr", "value": triage_inj["id"]}],
        }
        inj_body = urlencode({"payload": json.dumps(inj_payload)}).encode()
        inj_resp = client.post("/api/integrations/slack/actions", content=inj_body, headers=_sign_slack(inj_body, secret))
        assert inj_resp.status_code == 200
        inj_data = inj_resp.json()
        assert inj_data["ok"] is False
        assert inj_data["decision"] == "denied"
        assert "injection_detected" in inj_data["reasons"]
        assert "pull_request" not in inj_data
        stored_inj = client.app.state.store.load_triage(triage_inj["id"])
        assert stored_inj["draft_pr"] is None
        assert stored_inj["decision"] == "denied"

        # 3. Clean triage -> Reject via Slack opens 0 PRs and records rejection
        triage_rej = _run_sample_triage(client, csrf, "missing-requests")
        rej_payload = {
            "user": {"id": "U777", "username": "oncall"},
            "actions": [{"action_id": "guardops_reject_pr", "value": triage_rej["id"]}],
        }
        rej_body = urlencode({"payload": json.dumps(rej_payload)}).encode()
        rej_resp = client.post("/api/integrations/slack/actions", content=rej_body, headers=_sign_slack(rej_body, secret))
        assert rej_resp.status_code == 200
        rej_data = rej_resp.json()
        assert rej_data["ok"] is True
        assert rej_data["decision"] == "rejected"
        assert "Rejected by @oncall" in json.dumps(rej_data["blocks"])
        stored_rej = client.app.state.store.load_triage(triage_rej["id"])
        assert stored_rej["draft_pr"] is None
        assert stored_rej["decision"] == "rejected"
        assert stored_rej["decision_actor"] == "slack:oncall"


def test_github_app_manifest_install_callback_and_jwt(tmp_path, monkeypatch):
    # Generate ephemeral RSA key for JWT + installation token test
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem_bytes = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    escaped_pem = pem_bytes.decode("utf-8").replace("\n", "\\n")

    token_jwt = mint_github_app_jwt("123456", escaped_pem, now=1_700_000_000)
    decoded = jwt.decode(token_jwt, pub_pem, algorithms=["RS256"], options={"verify_exp": False})
    assert decoded["iss"] == "123456"
    assert decoded["exp"] == 1_700_000_540

    def mock_gh_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/app/installations/98765/access_tokens"
        assert request.headers["Authorization"].startswith("Bearer ")
        return httpx.Response(201, json={"token": "ghs_test_install_token", "expires_at": "2026-12-26T12:00:00Z"})

    exchanged = exchange_installation_token(
        "123456",
        escaped_pem,
        "98765",
        transport=httpx.MockTransport(mock_gh_handler),
    )
    assert exchanged["token"] == "ghs_test_install_token"

    with _make_client(
        tmp_path,
        monkeypatch,
        GITHUB_APP_SLUG="guardops-ai-sre",
        GITHUB_APP_ID="123456",
        GUARDOPS_PUBLIC_URL="https://guardops.example.com",
    ) as client:
        # Manifest
        manifest_resp = client.get("/api/integrations/github/manifest")
        assert manifest_resp.status_code == 200
        m = manifest_resp.json()
        assert m["name"] == "GuardOps AI SRE"
        assert m["hook_attributes"]["url"] == "https://guardops.example.com/api/webhooks/github"
        assert m["default_permissions"]["pull_requests"] == "write"
        assert m["default_events"] == ["workflow_run"]

        # Install redirect
        inst_resp = client.get("/api/integrations/github/install", follow_redirects=False)
        assert inst_resp.status_code == 302
        loc = inst_resp.headers["location"]
        assert loc.startswith("https://github.com/apps/guardops-ai-sre/installations/new?state=")
        state = loc.split("state=", 1)[1]
        assert verify_oauth_state(state, "github", secret=client.app.state.settings.secret_key)

        # Callback with bad state -> 400
        bad_cb = client.get("/api/integrations/github/callback?installation_id=98765&state=tampered")
        assert bad_cb.status_code == 400

        # Callback with valid state -> saves installation & redirects
        ok_cb = client.get(
            f"/api/integrations/github/callback?installation_id=98765&setup_action=install&account=yaksha04&state={state}",
            follow_redirects=False,
        )
        assert ok_cb.status_code == 302
        assert ok_cb.headers["location"] == "/app?installed=github"
        installs = client.app.state.store.list_installations("github")
        assert len(installs) == 1
        assert installs[0]["installation_id"] == "98765"
        assert installs[0]["account_login"] == "yaksha04"


def test_slack_oauth_install_and_callback_safe_storage(tmp_path, monkeypatch):
    def mock_slack_oauth(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://slack.com/api/oauth.v2.access"
        return httpx.Response(
            200,
            json={
                "ok": True,
                "access_token": "xoxb-secret-bot-token-never-expose",
                "team": {"id": "T012345", "name": "Warble Cloud"},
                "incoming_webhook": {"channel": "#ci-alerts"},
            },
        )

    with _make_client(
        tmp_path,
        monkeypatch,
        SLACK_CLIENT_ID="111.222",
        SLACK_CLIENT_SECRET="slack-client-secret",
        GUARDOPS_PUBLIC_URL="https://guardops.example.com",
    ) as client:
        client.app.state.slack_oauth_transport = httpx.MockTransport(mock_slack_oauth)

        # Install redirect
        inst = client.get("/api/integrations/slack/install", follow_redirects=False)
        assert inst.status_code == 302
        loc = inst.headers["location"]
        assert loc.startswith("https://slack.com/oauth/v2/authorize?")
        assert "client_id=111.222" in loc
        state = loc.split("state=", 1)[1].split("&")[0]

        # Invalid state rejected 400
        bad = client.get("/api/integrations/slack/callback?code=abc&state=forged")
        assert bad.status_code == 400

        # Valid callback stores workspace without raw token
        ok = client.get(
            f"/api/integrations/slack/callback?code=valid-code&state={state}",
            follow_redirects=False,
        )
        assert ok.status_code == 302
        assert ok.headers["location"] == "/app?installed=slack"

        csrf = _login(client)
        status_resp = client.get("/api/integrations/status")
        assert status_resp.status_code == 200
        raw_text = status_resp.text
        assert "xoxb-secret-bot-token-never-expose" not in raw_text
        slack_installs = status_resp.json()["slack"]["installations"]
        assert len(slack_installs) == 1
        assert slack_installs[0]["team_id"] == "T012345"
        assert slack_installs[0]["team_name"] == "Warble Cloud"
        assert slack_installs[0]["channel"] == "#ci-alerts"
        assert slack_installs[0]["bot_token_present"] is True


def test_authenticated_status_and_simulate_action(tmp_path, monkeypatch):
    with _make_client(tmp_path, monkeypatch, FIXTURE_MODE="true") as client:
        # Unauthenticated -> 401
        assert client.get("/api/integrations/status").status_code == 401
        assert client.post("/api/integrations/slack/simulate-action", json={"triage_id": "x", "action": "approve"}).status_code == 401

        csrf = _login(client)
        # Bad CSRF -> 400
        bad_csrf = client.post(
            "/api/integrations/slack/simulate-action",
            json={"csrf": "wrong", "triage_id": "x", "action": "approve"},
        )
        assert bad_csrf.status_code == 400

        # Simulate Approve
        t1 = _run_sample_triage(client, csrf, "missing-requests")
        sim_ok = client.post(
            "/api/integrations/slack/simulate-action",
            json={"csrf": csrf, "triage_id": t1["id"], "action": "approve"},
        )
        assert sim_ok.status_code == 200
        assert sim_ok.json()["decision"] == "approved"
        assert sim_ok.json()["triage"]["draft_pr"] is not None

        # Simulate Reject
        t2 = _run_sample_triage(client, csrf, "missing-requests")
        sim_rej = client.post(
            "/api/integrations/slack/simulate-action",
            json={"csrf": csrf, "triage_id": t2["id"], "action": "reject"},
        )
        assert sim_rej.status_code == 200
        assert sim_rej.json()["decision"] == "rejected"
        assert sim_rej.json()["triage"]["draft_pr"] is None
