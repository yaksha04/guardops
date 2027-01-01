"""Tests that workspace require_sandbox_pass policy actually controls Draft PR approval."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

from app.config import ROOT, load_settings
from app.fixtures.samples import SAMPLES
from app.memory.incident_rag import IncidentMemory
from app.opa_client import OpaClient
from app.pipeline import open_draft_pr, run_triage
from app.sandbox.verifier import SandboxResult
from app.telemetry import TelemetryStore
from mcp_servers.github_readonly.tools import GitHubTools


def _real_opa() -> OpaClient:
    opa_bin = shutil.which("opa") or "/home/box/bin/opa"

    def transport(_url: str, payload: dict):
        proc = subprocess.run(
            [opa_bin, "eval", "-d", str(ROOT / "policy"), "-i", "/dev/stdin", "-f", "json", "data.guardops.authz.result"],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            check=True,
        )
        value = json.loads(proc.stdout)["result"][0]["expressions"][0]["value"]
        return 200, {"result": value}

    return OpaClient("http://127.0.0.1:1", transport=transport)


def test_require_sandbox_pass_blocks_when_true_and_allows_when_false(tmp_path: Path, monkeypatch) -> None:
    settings = replace(
        load_settings(),
        database_path=tmp_path / "req_sb.sqlite",
        fixture_mode=True,
        llm_api_key="",
        sandbox_use_docker=False,
    )
    store = TelemetryStore(settings.database_path)
    memory = IncidentMemory(settings.database_path)
    opa = _real_opa()
    sample = next(iter(SAMPLES.values()))

    # Force sandbox verification to fail so we can test the policy toggle directly
    monkeypatch.setattr(
        "app.pipeline._sandbox",
        lambda *_args, **_kwargs: SandboxResult(True, False, 1, "simulated sandbox failure", "local"),
    )

    triage = run_triage(
        logs=sample["logs"],
        branch="feat/sandbox-toggle",
        workspace=sample["workspace"],
        commits=sample["commits"],
        issues=sample["issues"],
        workflow=sample["workflow"],
        owner="acme",
        repo="demo",
        human_approved=False,
        settings=settings,
        store=store,
        opa=opa,
        memory=memory,
    )

    github = GitHubTools(fixture_mode=True, owner="acme", repo="demo")

    # 1. With require_sandbox_pass=True -> Draft PR MUST be blocked with sandbox_required
    blocked = open_draft_pr(
        triage["id"],
        settings=settings,
        store=store,
        opa=opa,
        memory=memory,
        github=github,
        workspace_policy={
            "protected_branches": ["main"],
            "protected_paths": [],
            "require_sandbox_pass": True,
            "min_confidence": 0.7,
        },
    )
    assert blocked["ok"] is False
    assert "sandbox_required" in blocked["reasons"]
    assert "Sandbox verification pass is required" in blocked["error"]

    # 2. With require_sandbox_pass=False -> Draft PR is allowed when other gates pass
    allowed = open_draft_pr(
        triage["id"],
        settings=settings,
        store=store,
        opa=opa,
        memory=memory,
        github=github,
        workspace_policy={
            "protected_branches": ["main"],
            "protected_paths": [],
            "require_sandbox_pass": False,
            "min_confidence": 0.7,
        },
    )
    assert allowed["ok"] is True
    assert allowed["pull_request"]["draft"] is True
