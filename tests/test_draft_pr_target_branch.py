"""Tests that Draft PRs target the failing branch instead of always targeting main."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from app.config import load_settings
from app.fixtures.samples import SAMPLES
from app.memory.incident_rag import IncidentMemory
from app.opa_client import OpaClient
from app.pipeline import _resolve_pr_base_branch, open_draft_pr, run_triage
from app.telemetry import TelemetryStore
from mcp_servers.github_readonly.tools import GitHubTools


def _allow_opa() -> OpaClient:
    return OpaClient(
        "http://127.0.0.1:1",
        transport=lambda _url, _payload: (200, {"result": {"allow": True, "reasons": ["tier2_draft_pr_sandbox"]}}),
    )


def test_resolve_pr_base_branch_handles_feature_refs_and_fallbacks() -> None:
    assert _resolve_pr_base_branch({"branch": "feat/checkout", "default_branch": "main"}) == "feat/checkout"
    assert _resolve_pr_base_branch({"branch": "refs/heads/release/2.1", "default_branch": "main"}) == "release/2.1"
    assert _resolve_pr_base_branch({"branch": "fix/unspecified", "default_branch": "master"}) == "master"
    assert _resolve_pr_base_branch({"branch": "", "default_branch": "develop"}) == "develop"
    assert _resolve_pr_base_branch({"branch": "../bad", "default_branch": "main"}) == "main"


def test_open_draft_pr_targets_failing_feature_branch(tmp_path: Path) -> None:
    settings = replace(
        load_settings(),
        database_path=tmp_path / "pr_branch.sqlite",
        fixture_mode=True,
        llm_api_key="",
        sandbox_use_docker=False,
    )
    store = TelemetryStore(settings.database_path)
    memory = IncidentMemory(settings.database_path)
    opa = _allow_opa()
    sample = next(iter(SAMPLES.values()))

    triage = run_triage(
        logs=sample["logs"],
        branch="feat/payments-v2",
        workspace=sample["workspace"],
        commits=sample["commits"],
        issues=sample["issues"],
        workflow=sample["workflow"],
        owner="acme",
        repo="billing",
        human_approved=False,
        settings=settings,
        store=store,
        opa=opa,
        memory=memory,
        default_branch="main",
    )

    github = GitHubTools(fixture_mode=True, owner="acme", repo="billing")
    result = open_draft_pr(
        triage["id"],
        settings=settings,
        store=store,
        opa=opa,
        memory=memory,
        github=github,
    )
    assert result["ok"] is True
    assert result["pull_request"]["base"] == "feat/payments-v2"
    assert result["pull_request"]["head"].startswith("guardops/")


def test_open_draft_pr_falls_back_to_default_branch_when_placeholder(tmp_path: Path) -> None:
    settings = replace(
        load_settings(),
        database_path=tmp_path / "pr_default.sqlite",
        fixture_mode=True,
        llm_api_key="",
        sandbox_use_docker=False,
    )
    store = TelemetryStore(settings.database_path)
    memory = IncidentMemory(settings.database_path)
    opa = _allow_opa()
    sample = next(iter(SAMPLES.values()))

    triage = run_triage(
        logs=sample["logs"],
        branch="fix/unspecified",
        workspace=sample["workspace"],
        commits=sample["commits"],
        issues=sample["issues"],
        workflow=sample["workflow"],
        owner="acme",
        repo="billing",
        human_approved=False,
        settings=settings,
        store=store,
        opa=opa,
        memory=memory,
        default_branch="master",
    )

    github = GitHubTools(fixture_mode=True, owner="acme", repo="billing")
    result = open_draft_pr(
        triage["id"],
        settings=settings,
        store=store,
        opa=opa,
        memory=memory,
        github=github,
    )
    assert result["ok"] is True
    assert result["pull_request"]["base"] == "master"
