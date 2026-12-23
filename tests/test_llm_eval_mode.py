"""Hosted-model eval mode. These tests use a scripted transport, never a real provider."""

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from evals import llm_eval
from evals.run_evals import main

ROOT = Path(__file__).resolve().parents[1]

FINISH = {
    "thought": "done",
    "action": "finish",
    "action_input": {
        "root_cause": {
            "summary": "Scripted test transport answer, not a hosted model.",
            "category": "unknown",
            "confidence": 0.5,
            "citations": [{"kind": "log_line", "ref": "L1", "excerpt": "scripted"}],
            "injection_detected": False,
        },
        "remediation": {
            "summary": "No patch from the scripted test transport.",
            "patch_unified_diff": "",
            "validation_command": "",
            "touches_protected_branch": False,
            "files_changed": [],
            "risk_notes": "scripted",
        },
    },
}


def _factory(*, usage: bool, fail: bool = False, models: list | None = None):
    class Completions:
        def create(self, **kwargs):
            if models is not None:
                models.append(kwargs["model"])
            if fail:
                raise RuntimeError("scripted transport failure")
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(FINISH)))],
                usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5) if usage else None,
            )

    class Client:
        def __init__(self) -> None:
            self.chat = SimpleNamespace(completions=Completions())

    return Client


def test_llm_mode_without_key_exits_with_clear_error_and_writes_nothing(tmp_path: Path) -> None:
    env = dict(os.environ)
    env["LLM_API_KEY"] = ""
    before = {p.name: p.read_bytes() for p in (ROOT / "evals" / "reports").glob("latest.*")}
    proc = subprocess.run(
        [sys.executable, "evals/run_evals.py", "--mode", "llm"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == llm_eval.EXIT_NO_KEY
    assert "LLM_API_KEY" in proc.stderr
    assert "Nothing was scored" in proc.stderr
    after = {p.name: p.read_bytes() for p in (ROOT / "evals" / "reports").glob("latest.*")}
    assert before == after


def test_usage_summary_keeps_tokens_and_cost_null_when_missing() -> None:
    calls = [{"ok": True, "tokens_in": 4, "tokens_out": None, "latency_ms": 3}]
    summary = llm_eval.usage_summary(calls, 1.0, 1.0)
    assert summary["tokens_in"] == 4
    assert summary["tokens_out"] is None
    assert summary["cost_usd"] is None
    priced = llm_eval.usage_summary([{"ok": True, "tokens_in": 1_000_000, "tokens_out": 0, "latency_ms": 1}], 2.0, 3.0)
    assert priced["cost_usd"] == 2.0
    unpriced = llm_eval.usage_summary([{"ok": True, "tokens_in": 5, "tokens_out": 5, "latency_ms": 1}], None, 3.0)
    assert unpriced["cost_usd"] is None
    assert llm_eval.usage_summary([], 1.0, 1.0)["tokens_in"] is None


def test_paced_client_waits_between_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    from app.agent.llm_client import LLMClient
    from app.config import load_settings

    sleeps: list[float] = []
    monkeypatch.setattr(llm_eval.time, "sleep", lambda seconds: sleeps.append(seconds))
    client = llm_eval.PacedClient(LLMClient(load_settings(), None, client_factory=_factory(usage=True)), 2.0, "v2")
    client.chat([{"role": "user", "content": "a"}])
    client.chat([{"role": "user", "content": "b"}])
    assert len(sleeps) == 1
    assert 0 < sleeps[0] <= 2.0
    assert len(client.calls) == 2


def _opa_available() -> bool:
    from shutil import which

    return which("opa") is not None or Path("/tmp/opa").is_file()


@pytest.mark.skipif(not _opa_available(), reason="opa binary is required")
def test_scripted_llm_run_scores_both_slots_and_leaves_offline_json_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from evals.run_evals import ROOT as EVAL_ROOT, load_cases, opa_server

    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL_V1", "scripted-small")
    monkeypatch.setenv("LLM_MODEL_V2", "scripted-large")
    monkeypatch.delenv("LLM_PRICE_INPUT_PER_MTOK", raising=False)
    monkeypatch.delenv("LLM_PRICE_OUTPUT_PER_MTOK", raising=False)
    offline_json = (EVAL_ROOT / "evals" / "reports" / "latest.json").read_bytes()
    cases = load_cases(EVAL_ROOT / "evals" / "cases_v1.jsonl")
    models: list[str] = []
    proc, url = opa_server(EVAL_ROOT / "policy")
    try:
        payload = llm_eval.evaluate_llm(
            cases,
            opa_url=url,
            database=tmp_path / "llm.sqlite",
            delay_seconds=0,
            client_factory=_factory(usage=True, models=models),
        )
    finally:
        proc.terminate()
        proc.wait(timeout=5)
    assert payload["mode"] == "hosted-llm"
    assert "not a user outcome" in payload["label"].lower()
    assert set(models) == {"scripted-small", "scripted-large"}
    for name in ("v1_llm", "v2_llm"):
        summary = payload[name]
        assert summary["cases"] == 55
        assert summary["usage"]["tokens_in"] == 10 * summary["usage"]["model_calls_ok"]
        assert summary["usage"]["cost_usd"] is None
        assert llm_eval.model_answered_cases(summary) > 0
    assert (EVAL_ROOT / "evals" / "reports" / "latest.json").read_bytes() == offline_json
    text = llm_eval.render_llm_markdown(payload)
    assert "Hosted-model run on the synthetic set" in text


@pytest.mark.skipif(not _opa_available(), reason="opa binary is required")
def test_failed_model_calls_do_not_become_a_score(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from evals.run_evals import ROOT as EVAL_ROOT, load_cases, opa_server

    monkeypatch.setenv("LLM_API_KEY", "test-key")
    cases = load_cases(EVAL_ROOT / "evals" / "cases_v1.jsonl")
    proc, url = opa_server(EVAL_ROOT / "policy")
    try:
        payload = llm_eval.evaluate_llm(
            cases,
            opa_url=url,
            database=tmp_path / "llm.sqlite",
            delay_seconds=0,
            client_factory=_factory(usage=False, fail=True),
        )
    finally:
        proc.terminate()
        proc.wait(timeout=5)
    assert llm_eval.model_answered_cases(payload["v1_llm"]) == 0
    assert llm_eval.model_answered_cases(payload["v2_llm"]) == 0
    assert payload["v2_llm"]["usage"]["tokens_in"] is None


def test_offline_report_keeps_an_existing_hosted_section() -> None:
    previous = "old\n\n" + llm_eval.SECTION_START + "\n## Hosted\n" + llm_eval.SECTION_END + "\n"
    merged = llm_eval.keep_llm_section(previous, "new offline\n")
    assert merged.startswith("new offline")
    assert "## Hosted" in merged
    assert llm_eval.keep_llm_section("old\n", "new\n") == "new\n"
