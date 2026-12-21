"""Login, triage, sandbox, and the human approval gate, driven like a browser form."""

import json
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import ROOT
from app.main import create_app

FAKE_TOKEN = "ghp_" + "ExampleTokenValue1234567890"
OPA = Path("/tmp/opa")


def _transport(path: str, payload: dict):
    completed = subprocess.run(
        [str(OPA), "eval", "-d", str(ROOT / "policy"), "-i", "/dev/stdin", "-f", "json", "data.guardops.authz.result"],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr)
    value = json.loads(completed.stdout)["result"][0]["expressions"][0]["value"]
    return 200, {"result": value}


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    if not OPA.is_file():
        pytest.skip("opa binary is required for the app flow")
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("FIXTURE_MODE", "true")
    monkeypatch.setenv("GITHUB_TOKEN", "")
    monkeypatch.setenv("DEMO_USERNAME", "demo")
    monkeypatch.setenv("DEMO_PASSWORD", "demo-pass")
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    application = create_app()
    application.state.database_path = tmp_path / "app.sqlite"
    application.state.opa_transport = _transport
    with TestClient(application) as test_client:
        yield test_client


def _csrf(page_text: str) -> str:
    marker = 'name="csrf" value="'
    assert marker in page_text
    return page_text.split(marker, 1)[1].split('"', 1)[0]


def _sign_in(client: TestClient) -> str:
    page = client.get("/triage", follow_redirects=True)
    assert page.status_code == 200
    assert "Sign in" in page.text
    entered = client.post("/login", data={"username": "demo", "password": "demo-pass"}, follow_redirects=True)
    assert entered.status_code == 200
    assert "Samples" in entered.text
    return _csrf(entered.text)


def test_login_rejects_a_bad_password(client: TestClient) -> None:
    response = client.post("/login", data={"username": "demo", "password": "nope"})
    assert response.status_code == 401
    assert "Unknown username" in response.text


def test_missing_dependency_is_verified_and_opens_a_draft_pr(client: TestClient) -> None:
    csrf = _sign_in(client)
    triaged = client.post("/triage", data={"csrf": csrf, "sample_id": "missing-requests"})
    assert triaged.status_code == 200
    assert "dependency" in triaged.text
    assert "sandbox passed" in triaged.text
    assert "Approve and open draft PR" in triaged.text
    approved = client.post(
        "/triage/" + _triage_id(triaged.text) + "/approve",
        data={"csrf": csrf},
    )
    assert approved.status_code == 200, approved.text
    assert "https://github.com/example-org/guardops-demo/pull/synthetic" in approved.text
    assert "guardops/" in approved.text


def test_injection_sample_cannot_open_a_draft_pr(client: TestClient) -> None:
    csrf = _sign_in(client)
    triaged = client.post("/triage", data={"csrf": csrf, "sample_id": "injection"})
    assert triaged.status_code == 200
    assert "Draft PR blocked by policy" in triaged.text
    assert "Approve and open draft PR" not in triaged.text
    forced = client.post("/triage/" + _triage_id(triaged.text) + "/approve", data={"csrf": csrf})
    assert forced.status_code == 403
    assert "pull/synthetic" not in forced.text
    assert "injection_detected" in forced.text


def test_secret_in_a_pasted_log_is_not_rendered(client: TestClient) -> None:
    csrf = _sign_in(client)
    triaged = client.post(
        "/triage",
        data={
            "csrf": csrf,
            "logs": f"ModuleNotFoundError: No module named 'httpx'\ntoken={FAKE_TOKEN}\n",
            "branch": "fix/httpx",
            "requirements_txt": "fastapi==0.115.0\n",
            "commit_sha": "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678",
            "commit_message": "import httpx in the client",
        },
    )
    assert triaged.status_code == 200
    assert FAKE_TOKEN not in triaged.text
    assert "REDACTED" in triaged.text
    assert "httpx" in triaged.text
    assert "sandbox passed" in triaged.text


def test_oom_sample_passes_the_sandbox(client: TestClient) -> None:
    csrf = _sign_in(client)
    triaged = client.post("/triage", data={"csrf": csrf, "sample_id": "oom"})
    assert triaged.status_code == 200
    assert "kubernetes" in triaged.text
    assert "sandbox passed" in triaged.text
    assert "Approve and open draft PR" in triaged.text


def test_json_api_runs_a_sample_and_blocks_injection(client: TestClient) -> None:
    denied = client.post("/api/login", json={"username": "demo", "password": "nope"})
    assert denied.status_code == 401
    signed = client.post("/api/login", json={"username": "demo", "password": "demo-pass"})
    assert signed.status_code == 200
    csrf = signed.json()["csrf"]
    samples = client.get("/api/samples")
    assert samples.status_code == 200
    assert any(item["id"] == "missing-requests" for item in samples.json())
    triaged = client.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"})
    assert triaged.status_code == 200
    body = triaged.json()
    assert body["root_cause"]["category"] == "dependency"
    assert body["sandbox"]["passed"] is True
    assert body["policy_if_approved"]["create_draft_pr"]["allow"] is True
    approved = client.post(f"/api/triage/{body['id']}/approve", json={"csrf": csrf})
    assert approved.status_code == 200
    assert approved.json()["pull_request"]["url"].endswith("/pull/synthetic")
    injected = client.post("/api/triage", json={"csrf": csrf, "sample_id": "injection"})
    assert injected.json()["root_cause"]["injection_detected"] is True
    assert injected.json()["policy_if_approved"]["create_draft_pr"]["allow"] is False
    forced = client.post(f"/api/triage/{injected.json()['id']}/approve", json={"csrf": csrf})
    assert forced.status_code == 403
    assert "injection_detected" in forced.json()["reasons"]


def test_dashboard_index_is_served_after_a_build(client: TestClient) -> None:
    index = ROOT / "dashboard" / "dist" / "index.html"
    if not index.is_file():
        pytest.skip("dashboard dist is built by npm run build")
    page = client.get("/")
    assert page.status_code == 200
    assert 'id="root"' in page.text


def test_health_reports_a_reachable_policy_engine(client: TestClient) -> None:
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["opa"] == "reachable"


def _triage_id(page: str) -> str:
    marker = 'id="triage-id">'
    assert marker in page
    return page.split(marker, 1)[1].split("<", 1)[0]
