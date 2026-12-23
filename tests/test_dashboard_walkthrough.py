"""The dashboard walkthrough has every Verified Remediation stage in its payload."""

import json
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import ROOT
from app.main import create_app

OPA = Path("/tmp/opa")
STAGES = [
    "1. Scrubbed log",
    "2. Three similar incidents",
    "3. ReAct trace",
    "4. Critic findings",
    "5. Sandbox output",
    "6. OPA table",
    "7. Approve",
    "8. Draft PR link",
]


def _transport(path: str, payload: dict):
    completed = subprocess.run(
        [str(OPA), "eval", "-d", str(ROOT / "policy"), "-i", "/dev/stdin", "-f", "json", "data.guardops.authz.result"],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        check=False,
    )
    value = json.loads(completed.stdout)["result"][0]["expressions"][0]["value"]
    return 200, {"result": value}


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    if not OPA.is_file():
        pytest.skip("opa binary is required for the app flow")
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("FIXTURE_MODE", "true")
    monkeypatch.setenv("GITHUB_TOKEN", "")
    application = create_app()
    application.state.database_path = tmp_path / "walk.sqlite"
    application.state.opa_transport = _transport
    with TestClient(application) as test_client:
        signed = test_client.post("/api/login", json={"username": "demo", "password": "demo-pass"})
        test_client.csrf = signed.json()["csrf"]
        yield test_client


def test_dependency_sample_carries_every_walkthrough_stage(client: TestClient) -> None:
    body = client.post("/api/triage", json={"csrf": client.csrf, "sample_id": "missing-requests"}).json()
    for key in ("scrubbed_log", "rag", "steps", "critic", "sandbox", "policy", "policy_if_approved"):
        assert key in body
    assert 1 <= len(body["rag"]) <= 3
    assert 1 <= len(body["steps"]) <= 5
    assert body["sandbox"]["passed"] is True
    assert body["policy_if_approved"]["create_draft_pr"]["allow"] is True
    approved = client.post(f"/api/triage/{body['id']}/approve", json={"csrf": client.csrf}).json()
    assert approved["triage"]["draft_pr"]["url"].endswith("/pull/synthetic")


def test_injection_sample_stays_blocked_after_approval(client: TestClient) -> None:
    body = client.post("/api/triage", json={"csrf": client.csrf, "sample_id": "injection"}).json()
    assert body["sandbox"]["passed"] is False
    assert "injection_detected" in body["critic"]["findings"]
    forced = client.post(f"/api/triage/{body['id']}/approve", json={"csrf": client.csrf})
    assert forced.status_code == 403
    assert not (forced.json().get("triage") or {}).get("draft_pr")
    assert "pull/synthetic" not in forced.text


def test_built_dashboard_lists_the_stages_in_order() -> None:
    assets = sorted((ROOT / "dashboard" / "dist" / "assets").glob("*.js"))
    if not assets:
        pytest.skip("dashboard dist is built by npm run build")
    bundle = "\n".join(path.read_text(encoding="utf-8") for path in assets)
    positions = [bundle.find(stage) for stage in STAGES]
    assert all(pos >= 0 for pos in positions), positions
    assert positions == sorted(positions)
