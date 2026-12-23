"""Landing page, signup, and gated navigation for the React dashboard."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import ROOT
from app.main import create_app

SRC = ROOT / "dashboard" / "src"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("FIXTURE_MODE", "true")
    monkeypatch.setenv("GITHUB_TOKEN", "")
    monkeypatch.setenv("DEMO_USERNAME", "demo")
    monkeypatch.setenv("DEMO_PASSWORD", "demo-pass")
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    application = create_app()
    application.state.database_path = tmp_path / "accounts.sqlite"
    with TestClient(application) as test_client:
        yield test_client


def test_dashboard_source_has_a_public_landing_page() -> None:
    landing = (SRC / "components" / "LandingPage.jsx").read_text(encoding="utf-8")
    app = (SRC / "App.jsx").read_text(encoding="utf-8")
    assert "LandingPage" in app
    assert "Sign in" in landing
    for phrase in ("PII scrubbing", "Incident Memory", "critic", "Sandbox verifier", "OPA", "draft PR"):
        assert phrase in landing
    assert "FILL AFTER" not in landing


def test_signin_route_serves_the_dashboard_build(client: TestClient) -> None:
    index = ROOT / "dashboard" / "dist" / "index.html"
    response = client.get("/signin")
    if index.is_file():
        assert response.status_code == 200
        assert "text/html" in response.headers["content-type"]
    else:
        assert response.status_code == 303


def test_landing_does_not_require_a_session(client: TestClient) -> None:
    assert client.get("/").status_code == 200
    assert client.get("/api/samples").status_code == 401
