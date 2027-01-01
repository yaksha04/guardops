"""Tests for webhook real file fetching from GitHub and workspace resolution."""

from __future__ import annotations

import base64
import io
import zipfile
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from app.config import load_settings
from app.memory.incident_rag import IncidentMemory
from app.opa_client import OpaClient
from app.telemetry import TelemetryStore
from app.webhooks import (
    extract_candidate_paths,
    fetch_repo_files_from_github,
    fetch_workflow_logs,
    process_workflow_failure,
)


def _zip_bytes(entries: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, text in entries.items():
            zf.writestr(name, text)
    return buf.getvalue()


def test_extract_candidate_paths_finds_log_files_and_skips_unsafe() -> None:
    logs = (
        'File "app/service.py", line 12, in <module>\n'
        'File "/etc/passwd", line 1\n'
        'File "../secret.py", line 1\n'
        'ModuleNotFoundError: No module named requests in requirements.txt\n'
        'Error in k8s/deployment.yaml\n'
    )
    paths = extract_candidate_paths(logs)
    assert "app/service.py" in paths
    assert "requirements.txt" in paths
    assert "k8s/deployment.yaml" in paths
    assert "/etc/passwd" not in paths
    assert "../secret.py" not in paths


def test_fetch_workflow_logs_fetches_real_github_files_when_token_set(tmp_path: Path) -> None:
    settings = replace(
        load_settings(),
        database_path=tmp_path / "wh.sqlite",
        fixture_mode=False,
        github_token="ghp_test_token_123",
        github_api_base="https://api.github.test",
    )
    zipped = _zip_bytes({"1_test.txt": "File \"src/app.py\", line 4\nModuleNotFoundError: No module named 'requests'\n"})
    requested_urls: list[str] = []

    def fake_get(url: str, *, headers=None, params=None, timeout=10.0, follow_redirects=True):
        requested_urls.append(url)
        if url.endswith("/actions/runs/999/logs"):
            return SimpleNamespace(status_code=200, content=zipped)
        if url.endswith("/contents/src/app.py"):
            content = base64.b64encode(b"import requests\nprint(1)\n").decode("ascii")
            return SimpleNamespace(status_code=200, json=lambda: {"type": "file", "content": content})
        if url.endswith("/contents/requirements.txt"):
            content = base64.b64encode(b"flask==3.0.0\n").decode("ascii")
            return SimpleNamespace(status_code=200, json=lambda: {"type": "file", "content": content})
        return SimpleNamespace(status_code=404, json=lambda: {"message": "Not Found"})

    logs, files, workflow_yaml = fetch_workflow_logs(
        owner="acme",
        repo="billing-api",
        run_id="999",
        workflow_name="CI",
        branch="feat/pay",
        commit_sha="abc1234",
        settings=settings,
        simulated=False,
        http_get=fake_get,
    )
    assert "ModuleNotFoundError" in logs
    assert files["src/app.py"] == "import requests\nprint(1)\n"
    assert files["requirements.txt"] == "flask==3.0.0\n"
    # Must not silently include unrelated sample files
    assert "fastapi==0.115.0" not in files["requirements.txt"]
    assert workflow_yaml == ""


def test_webhook_resolves_workspace_by_installation_or_repo(tmp_path: Path) -> None:
    settings = replace(
        load_settings(),
        database_path=tmp_path / "ws_wh.sqlite",
        fixture_mode=True,
        llm_api_key="",
        sandbox_use_docker=False,
    )
    store = TelemetryStore(settings.database_path)
    ws = store.create_workspace(
        workspace_id="ws-payments",
        name="Payments Team",
        slug="payments-api",
        created_by="alice",
        policy={
            "protected_branches": ["main", "release/prod"],
            "protected_paths": [".github/workflows/"],
            "require_sandbox_pass": True,
            "min_confidence": 0.7,
        },
    )
    store.save_installation(
        provider="github",
        external_id="424242",
        account_name="acme-pay",
        setup_action="install",
        token_present=True,
        meta={"workspace_id": ws["id"]},
    )

    # 1. Resolve via installation_id
    found_inst = store.find_workspace_for_repo(owner="other-org", repo="other-repo", installation_id="424242")
    assert found_inst is not None and found_inst["id"] == "ws-payments"

    # 2. Resolve via repo slug
    found_slug = store.find_workspace_for_repo(owner="acme", repo="payments-api")
    assert found_slug is not None and found_slug["id"] == "ws-payments"

    # 3. End-to-end process_workflow_failure assigns the resolved workspace_id
    ev_id = store.record_webhook_event(
        delivery_id="deliv-ws-1",
        event_type="workflow_run",
        action="completed",
        repo="acme/payments-api",
        workflow_name="CI",
        branch="feat/checkout",
        commit_sha="deadbeef",
        run_id="555",
        run_url="https://github.com/acme/payments-api/actions/runs/555",
        conclusion="failure",
        status="received",
        reason="received",
        simulated=True,
    )
    triage = process_workflow_failure(
        event_id=ev_id,
        owner="acme",
        repo_name="payments-api",
        workflow_name="CI",
        branch="feat/checkout",
        commit_sha="deadbeef",
        run_id="555",
        commit_message="fix checkout",
        installation_id="424242",
        settings=settings,
        store=store,
        opa=OpaClient("http://127.0.0.1:1"),
        memory=IncidentMemory(settings.database_path),
        simulated=True,
    )
    assert triage is not None
    assert triage["workspace_id"] == "ws-payments"
