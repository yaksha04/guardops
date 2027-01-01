"""Tests that workspace BYOK keys are actually used during diagnosis without leaking."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from app.agent.llm_client import LLMClient
from app.config import load_settings
from app.fixtures.samples import SAMPLES
from app.memory.incident_rag import IncidentMemory
from app.opa_client import OpaClient
from app.pipeline import run_triage
from app.telemetry import TelemetryStore
from app.workspaces import (
    DEFAULT_BYOK_API_BASES,
    DEFAULT_BYOK_MODELS,
    encrypt_api_key,
    ensure_active_workspace,
    resolve_workspace_llm_settings,
)


def _make_settings(tmp_path: Path):
    return replace(
        load_settings(),
        database_path=tmp_path / "byok.sqlite",
        secret_key="test-byok-secret-key",
        llm_api_key="",
        llm_api_base="https://api.groq.com/openai/v1",
        llm_model_v2="default-model-v2",
        fixture_mode=True,
        sandbox_use_docker=False,
    )


def test_resolve_workspace_llm_settings_uses_byok_and_defaults(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    store = TelemetryStore(settings.database_path)
    ws, _ = ensure_active_workspace(store, "alice")

    # Unconfigured workspace falls back to default
    eff, meta = resolve_workspace_llm_settings(store, ws["id"], settings)
    assert eff == settings
    assert meta["source"] == "default"

    # Configure OpenAI BYOK with blank api_base and model -> provider defaults apply
    secret_key_val = "sk-proj-TestByokKeyValue987654321"
    enc, hint = encrypt_api_key(secret_key_val, secret_key=settings.secret_key)
    store.update_workspace_byok(
        ws["id"],
        provider="openai",
        model="",
        api_base="",
        key_enc=enc,
        key_hint=hint,
    )
    eff, meta = resolve_workspace_llm_settings(store, ws["id"], settings)
    assert eff.llm_api_key == secret_key_val
    assert eff.llm_api_base == DEFAULT_BYOK_API_BASES["openai"]
    assert eff.llm_model_v2 == DEFAULT_BYOK_MODELS["openai"]
    assert meta["source"] == "byok"
    assert meta["provider"] == "openai"
    assert meta["model"] == DEFAULT_BYOK_MODELS["openai"]
    assert secret_key_val not in json.dumps(meta)

    # Custom api_base and model for Anthropic
    store.update_workspace_byok(
        ws["id"],
        provider="anthropic",
        model="claude-sonnet-4-20250514",
        api_base="https://custom.anthropic.example/v1/",
        key_enc=enc,
        key_hint=hint,
    )
    eff, meta = resolve_workspace_llm_settings(store, ws["id"], settings)
    assert eff.llm_api_base == "https://custom.anthropic.example/v1"
    assert eff.llm_model_v2 == "claude-sonnet-4-20250514"
    assert meta["provider"] == "anthropic"

    # Corrupt ciphertext safely falls back to default without raising
    store.update_workspace_byok(
        ws["id"],
        provider="groq",
        model="llama-3.3-70b",
        api_base="",
        key_enc="not-valid-fernet-token",
        key_hint="••••0000",
    )
    eff, meta = resolve_workspace_llm_settings(store, ws["id"], settings)
    assert eff == settings
    assert meta["source"] == "default"


def test_run_triage_uses_workspace_byok_key_and_never_logs_it(tmp_path: Path, monkeypatch) -> None:
    settings = _make_settings(tmp_path)
    store = TelemetryStore(settings.database_path)
    ws, _ = ensure_active_workspace(store, "alice")
    byok_key = "sk-byok-live-secret-should-never-leak-4321"
    enc, hint = encrypt_api_key(byok_key, secret_key=settings.secret_key)
    store.update_workspace_byok(
        ws["id"],
        provider="openai",
        model="gpt-4o-mini",
        api_base="https://api.openai.com/v1",
        key_enc=enc,
        key_hint=hint,
    )

    captured: list[dict[str, str]] = []

    def fake_default_client(self: LLMClient):
        captured.append(
            {
                "api_key": self.settings.llm_api_key,
                "api_base": self.settings.llm_api_base,
                "model": self.settings.llm_model_v2,
            }
        )

        class _FakeCompletions:
            def create(self, *, model, temperature, messages):
                content = json.dumps(
                    {
                        "thought": "finish",
                        "action": "finish",
                        "action_input": {
                            "summary": "Pinned package missing",
                            "category": "dependency",
                            "evidence_lines": [1],
                            "confidence": 0.9,
                        },
                    }
                )
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=[]))],
                    usage=SimpleNamespace(prompt_tokens=12, completion_tokens=8),
                )

        return SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))

    monkeypatch.setattr(LLMClient, "_default_client", fake_default_client)

    sample = next(iter(SAMPLES.values()))
    outcome = run_triage(
        logs=sample["logs"],
        branch="fix/byok-check",
        workspace=sample["workspace"],
        commits=sample["commits"],
        issues=sample["issues"],
        workflow=sample["workflow"],
        owner="acme",
        repo="demo",
        human_approved=False,
        settings=settings,
        store=store,
        opa=OpaClient("http://127.0.0.1:1"),
        memory=IncidentMemory(settings.database_path),
        workspace_id=ws["id"],
        workspace_policy=ws["policy"],
    )

    assert len(captured) >= 1
    assert captured[0]["api_key"] == byok_key
    assert captured[0]["api_base"] == "https://api.openai.com/v1"
    assert captured[0]["model"] == "gpt-4o-mini"
    assert outcome["llm_source"]["source"] == "byok"
    assert outcome["llm_source"]["provider"] == "openai"
    assert outcome["llm_source"]["model"] == "gpt-4o-mini"
    assert outcome["llm_source"]["key_hint"] == hint

    # Verify secret never leaked into payload, audit log, or telemetry events
    assert byok_key not in json.dumps(outcome)
    assert byok_key not in json.dumps(store.recent_audit(limit=50))
    assert byok_key not in json.dumps([e.__dict__ for e in store.recent_events(limit=50)])


def test_run_triage_falls_back_to_default_when_byok_cleared(tmp_path: Path, monkeypatch) -> None:
    settings = replace(_make_settings(tmp_path), llm_api_key="default-env-key")
    store = TelemetryStore(settings.database_path)
    ws, _ = ensure_active_workspace(store, "alice")

    captured: list[str] = []

    def fake_default_client(self: LLMClient):
        captured.append(self.settings.llm_api_key)
        raise RuntimeError("network disabled in test")

    monkeypatch.setattr(LLMClient, "_default_client", fake_default_client)

    sample = next(iter(SAMPLES.values()))
    outcome = run_triage(
        logs=sample["logs"],
        branch="fix/default-check",
        workspace=sample["workspace"],
        commits=sample["commits"],
        issues=sample["issues"],
        workflow=sample["workflow"],
        owner="acme",
        repo="demo",
        human_approved=False,
        settings=settings,
        store=store,
        opa=OpaClient("http://127.0.0.1:1"),
        memory=IncidentMemory(settings.database_path),
        workspace_id=ws["id"],
        workspace_policy=ws["policy"],
    )

    assert captured == ["default-env-key"]
    assert outcome["llm_source"]["source"] == "default"
