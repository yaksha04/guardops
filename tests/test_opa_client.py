"""OPA client denies when the sidecar is down, and audits only redacted input."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from app.opa_client import OpaClient, OpaUnreachable
from app.telemetry import TelemetryStore


def _opa_binary() -> str | None:
    env = os.environ.get("OPA_BIN")
    if env and Path(env).is_file():
        return env
    if Path("/tmp/opa").is_file():
        return "/tmp/opa"
    return shutil.which("opa")

FAKE_TOKEN = "ghp_" + "ExampleTokenValue1234567890"


def _client(tmp_path: Path, transport):
    store = TelemetryStore(tmp_path / "opa.sqlite")
    return OpaClient("http://opa.invalid", telemetry=store, transport=transport), store


def test_unreachable_sidecar_denies(tmp_path: Path) -> None:
    def boom(_path: str, _payload: dict):
        raise OpaUnreachable("connection refused")

    client, store = _client(tmp_path, boom)
    decision = client.authorize({"action": "get_failed_logs", "log": f"token={FAKE_TOKEN}"}, triage_id="t1")
    assert decision.allow is False
    assert decision.fail_closed is True
    assert decision.reasons == ("opa_unreachable",)
    stored = store.recent_audit(triage_id="t1")[0]["input_redacted"]
    assert FAKE_TOKEN not in stored
    assert "[REDACTED_GITHUB_TOKEN]" in stored or "[REDACTED_SECRET]" in stored


def test_http_error_from_real_client_denies_without_a_transport(tmp_path: Path) -> None:
    store = TelemetryStore(tmp_path / "opa.sqlite")
    client = OpaClient("http://127.0.0.1:1", telemetry=store, timeout_sec=0.3)
    decision = client.authorize({"action": "create_draft_pr"})
    assert decision.allow is False
    assert "opa_unreachable" in decision.reasons


def test_allow_and_deny_bodies_are_passed_through(tmp_path: Path) -> None:
    seen = {}

    def transport(_path: str, payload: dict):
        seen["action"] = payload["action"]
        if payload["action"] == "get_failed_logs":
            return 200, {"result": {"allow": True, "reasons": ["tier1_read"]}}
        return 200, {"result": {"allow": False, "reasons": ["sandbox_required", "default_deny"]}}

    client, _store = _client(tmp_path, transport)
    allowed = client.authorize({"action": "get_failed_logs", "injection_detected": False})
    denied = client.authorize({"action": "create_draft_pr", "sandbox_passed": False})
    assert allowed.allow is True
    assert allowed.fail_closed is False
    assert denied.allow is False
    assert "sandbox_required" in denied.reasons
    assert seen["action"] == "create_draft_pr"


def test_malformed_allow_body_is_denied(tmp_path: Path) -> None:
    def transport(_path: str, _payload: dict):
        return 200, {"result": {"allow": "yes"}}

    client, _store = _client(tmp_path, transport)
    decision = client.authorize({"action": "get_failed_logs"})
    assert decision.allow is False
    assert decision.reasons == ("opa_malformed",)


def test_server_error_is_denied(tmp_path: Path) -> None:
    def transport(_path: str, _payload: dict):
        return 500, {"error": "compile"}

    client, _store = _client(tmp_path, transport)
    decision = client.authorize({"action": "search_open_issues"})
    assert decision.allow is False
    assert decision.fail_closed is True


@pytest.mark.skipif(_opa_binary() is None, reason="opa binary not installed")
def test_rego_suite_matches_the_live_binary() -> None:
    """The committed bundle passes `opa test`, and a PR without a sandbox is denied."""
    opa = _opa_binary()
    assert opa is not None
    root = Path(__file__).resolve().parents[1]
    completed = subprocess.run(
        [opa, "test", "policy/", "-v"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "PASS" in completed.stdout
    query = subprocess.run(
        [opa, "eval", "-d", "policy/", "-i", "/dev/stdin", "data.guardops.authz.result"],
        cwd=root,
        input=json.dumps(
            {
                "action": "create_draft_pr",
                "human_approved": True,
                "critic_verified": True,
                "confidence": 0.9,
                "injection_detected": False,
                "touches_protected_branch": False,
            }
        ),
        capture_output=True,
        text=True,
        check=False,
    )
    assert query.returncode == 0, query.stderr
    compact = query.stdout.replace(" ", "").replace("\n", "")
    assert '"allow":false' in compact
