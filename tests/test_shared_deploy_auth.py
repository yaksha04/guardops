"""Demo defaults stay on localhost and refuse to start on a shared deploy."""

import pytest
from fastapi.testclient import TestClient

from app.auth import shared_deploy_problems
from app.config import load_settings
from app.main import create_app

_KEYS = ("GUARDOPS_ENV", "GUARDOPS_BIND_HOST", "SECRET_KEY", "DEMO_PASSWORD", "COOKIE_SECURE", "DEMO_USERNAME")


def _reset(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("LLM_API_KEY", "")


def test_local_defaults_are_allowed_on_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    _reset(monkeypatch)
    assert shared_deploy_problems(load_settings()) == []


def test_default_secret_on_a_non_loopback_bind_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _reset(monkeypatch)
    monkeypatch.setenv("GUARDOPS_BIND_HOST", "0.0.0.0")
    problems = shared_deploy_problems(load_settings())
    assert any("SECRET_KEY" in item for item in problems)
    assert any("DEMO_PASSWORD" in item for item in problems)


def test_shared_env_needs_own_secret_password_and_secure_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    _reset(monkeypatch)
    monkeypatch.setenv("GUARDOPS_ENV", "shared")
    assert len(shared_deploy_problems(load_settings())) == 3
    monkeypatch.setenv("SECRET_KEY", "a-long-random-secret-for-this-test")
    monkeypatch.setenv("DEMO_PASSWORD", "a-different-demo-password")
    monkeypatch.setenv("COOKIE_SECURE", "true")
    assert shared_deploy_problems(load_settings()) == []


def _client(tmp_path):
    application = create_app()
    application.state.database_path = tmp_path / "auth.sqlite"
    return TestClient(application)


def test_local_demo_login_still_works(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    _reset(monkeypatch)
    with _client(tmp_path) as client:
        response = client.post("/api/login", json={"username": "demo", "password": "demo-pass"})
        assert response.status_code == 200


def test_container_with_default_secret_refuses_to_start(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    _reset(monkeypatch)
    monkeypatch.setenv("GUARDOPS_ENV", "shared")
    monkeypatch.setenv("GUARDOPS_BIND_HOST", "0.0.0.0")
    with pytest.raises(RuntimeError, match="Refusing to start a shared deploy"):
        with _client(tmp_path):
            pass


def test_non_loopback_bind_with_defaults_refuses_to_start(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    _reset(monkeypatch)
    monkeypatch.setenv("GUARDOPS_BIND_HOST", "0.0.0.0")
    with pytest.raises(RuntimeError, match="Refusing to start a shared deploy"):
        with _client(tmp_path):
            pass
