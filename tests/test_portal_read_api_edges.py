"""Access control and validation edges of the portal read API."""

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


def test_health_reports_ok_and_opa_reachable(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok", "opa": "reachable"}


def test_health_reports_opa_unreachable_when_policy_check_fails_closed(tmp_path: Path) -> None:
    app = _make_app(tmp_path)

    def broken_transport(_doc: str, _payload: dict) -> tuple[int, dict]:
        raise ConnectionError("opa is down")

    app.state.opa_transport = broken_transport
    with TestClient(app) as client:
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json()["opa"] == "unreachable"


def test_responses_carry_security_headers(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        headers = client.get("/health").headers
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["x-frame-options"] == "DENY"
        assert headers["referrer-policy"] == "no-referrer"


def test_samples_require_sign_in_and_list_demo_incidents(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as anon:
        assert anon.get("/api/samples").status_code == 401
    with TestClient(app) as user:
        _signup(user, "samples_user")
        resp = user.get("/api/samples")
        assert resp.status_code == 200
        samples = resp.json()
        assert samples and all(set(item) == {"id", "title"} for item in samples)
        assert "missing-requests" in {item["id"] for item in samples}


def test_recent_triages_require_sign_in_and_include_new_triage(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as anon:
        assert anon.get("/api/triages").status_code == 401
        assert anon.get("/api/activity").status_code == 401
    with TestClient(app) as user:
        csrf = _signup(user, "recent_user")
        assert user.get("/api/triages").json() == []
        created = user.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"})
        assert created.status_code == 200, created.text
        recent = user.get("/api/triages").json()
        assert [row["id"] for row in recent] == [created.json()["id"]]
        activity = user.get("/api/activity").json()
        assert activity and all(row["kind"] == "triage" for row in activity)


def test_api_logout_rejects_bad_csrf_and_clears_session(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as user:
        csrf = _signup(user, "logout_user")
        bad = user.post("/api/logout", json={"csrf": "wrong"})
        assert bad.status_code == 400
        assert user.get("/api/session").json()["authenticated"] is True
        ok = user.post("/api/logout", json={"csrf": csrf})
        assert ok.status_code == 200
        assert ok.json() == {"authenticated": False}
        assert user.get("/api/session").status_code == 401
        assert user.get("/api/samples").status_code == 401


def test_unknown_triage_returns_404_and_known_triage_loads(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as anon:
        assert anon.get("/api/triage/does-not-exist").status_code == 401
    with TestClient(app) as user:
        csrf = _signup(user, "lookup_user")
        missing = user.get("/api/triage/does-not-exist")
        assert missing.status_code == 404
        assert "not found" in missing.json()["error"].lower()
        created = user.post("/api/triage", json={"csrf": csrf, "sample_id": "missing-requests"})
        assert created.status_code == 200, created.text
        loaded = user.get(f"/api/triage/{created.json()['id']}")
        assert loaded.status_code == 200
        assert loaded.json()["id"] == created.json()["id"]
