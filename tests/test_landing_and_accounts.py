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
    # The landing page is the approved kinetic, layman-friendly design with little text.
    assert "Your build broke." in landing and "GuardOps fixes it safely." in landing
    assert "How it works" in landing
    for label in ("Before & After", "Plugins & MCP", "Results", "Auto-play:"):
        assert label in landing
    for step in ("Hide Secrets", "Block Tricks", "Find the Cause", "Test in Safe Box", "Safety Gate", "Your Approval"):
        assert step in landing
    assert "Create Account" in landing
    assert "prefers-reduced-motion" in (SRC / "landing.css").read_text(encoding="utf-8")
    assert "glass-grid" not in landing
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


def _cookie_flags(response) -> str:
    return response.headers.get("set-cookie", "").lower()


def test_new_user_can_sign_up_and_then_sign_in(client: TestClient, tmp_path: Path) -> None:
    created = client.post("/api/signup", json={"username": "alice", "password": "correct-horse", "confirm": "correct-horse"})
    assert created.status_code == 201
    assert created.json()["authenticated"] is True
    assert created.json()["user"] == "alice"
    assert "httponly" in _cookie_flags(created)
    assert "samesite=lax" in _cookie_flags(created)
    session = client.get("/api/session")
    assert session.status_code == 200
    assert session.json()["user"] == "alice"
    assert client.get("/api/samples").status_code == 200

    client.cookies.clear()
    assert client.get("/api/session").status_code == 401
    again = client.post("/api/login", json={"username": "alice", "password": "correct-horse"})
    assert again.status_code == 200
    assert client.get("/api/session").json()["user"] == "alice"

    stored = (tmp_path / "accounts.sqlite").read_bytes()
    assert b"correct-horse" not in stored


def test_demo_account_still_signs_in(client: TestClient) -> None:
    signed = client.post("/api/login", json={"username": "demo", "password": "demo-pass"})
    assert signed.status_code == 200
    assert client.get("/api/session").json()["user"] == "demo"


def test_wrong_password_is_refused(client: TestClient) -> None:
    client.post("/api/signup", json={"username": "bob", "password": "long-enough-pw"})
    client.cookies.clear()
    refused = client.post("/api/login", json={"username": "bob", "password": "wrong-password"})
    assert refused.status_code == 401
    assert client.get("/api/session").status_code == 401
    unknown = client.post("/api/login", json={"username": "nobody", "password": "whatever-pw"})
    assert unknown.status_code == 401


def test_signup_rejects_duplicate_empty_and_short_password(client: TestClient) -> None:
    assert client.post("/api/signup", json={"username": "carol", "password": "long-enough-pw"}).status_code == 201
    duplicate = client.post("/api/signup", json={"username": "carol", "password": "another-long-pw"})
    assert duplicate.status_code == 409
    reserved = client.post("/api/signup", json={"username": "demo", "password": "another-long-pw"})
    assert reserved.status_code == 409
    empty = client.post("/api/signup", json={"username": "   ", "password": "long-enough-pw"})
    assert empty.status_code == 400
    short = client.post("/api/signup", json={"username": "dave", "password": "short"})
    assert short.status_code == 400
    mismatch = client.post("/api/signup", json={"username": "erin", "password": "long-enough-pw", "confirm": "different-pw"})
    assert mismatch.status_code == 400


def test_forged_session_is_rejected(client: TestClient) -> None:
    client.cookies.set("guardops_session", "not-a-signed-token")
    assert client.get("/api/session").status_code == 401


def test_main_page_route_serves_the_dashboard_build_and_api_stays_gated(client: TestClient) -> None:
    index = ROOT / "dashboard" / "dist" / "index.html"
    response = client.get("/app")
    if index.is_file():
        assert response.status_code == 200
    else:
        assert response.status_code == 303
    for path in ("/api/samples", "/api/activity"):
        assert client.get(path).status_code == 401
    assert client.post("/api/triage", json={"sample_id": "missing-requests"}).status_code == 401


def test_dashboard_source_gates_the_main_page_and_signs_out_to_the_landing_page() -> None:
    app = (SRC / "App.jsx").read_text(encoding="utf-8")
    dashboard = (SRC / "components" / "Dashboard.jsx").read_text(encoding="utf-8")
    landing = (SRC / "components" / "LandingPage.jsx").read_text(encoding="utf-8")
    # /app renders the dashboard only when signed in, otherwise it goes to /signin.
    assert "path === APP && signedIn" in app
    assert "path === APP && ready && !signedIn" in app
    assert "go(SIGNIN, true)" in app
    # Login and signup land on the main page.
    assert "setSession(next); go(APP, true);" in app
    # Sign out returns to the landing page.
    assert "setSession(null); go(LANDING, true);" in app
    assert "Sign out" in dashboard
    # A signed-in visitor on the landing page can go back to the main page.
    assert "Open dashboard" in landing
    assert "ops-sidebar" in dashboard
