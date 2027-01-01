"""Offline replay of hosted-model patches. No test in this file calls a live model."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from app.agent.llm_client import LLMResponse
from app.agent.react_actor import _parse_action, scripted_response
from app.config import load_settings
from app.memory.incident_rag import IncidentMemory
from app.opa_client import OpaClient
from app.pipeline import build_triage_request, open_draft_pr, run_triage
from app.sandbox.verifier import apply_unified_diff
from app.telemetry import TelemetryStore
from mcp_servers.github_readonly.tools import GitHubTools

# Recorded from openai/gpt-oss-120b via Groq on the Missing Python dependency sample.
RECORDED_REQUESTS_PATCH = (
    "*** Begin Patch\n"
    "*** Update File: requirements.txt\n"
    "@@\n"
    " fastapi==0.115.0\n"
    "+requests\n"
    "*** End Patch"
)
# Recorded earlier run: the model used a comment that is not in the real file.
RECORDED_MISMATCHED_PATCH = (
    "*** Begin Patch\n"
    "*** Update File: requirements.txt\n"
    "@@\n"
    "-# Existing dependencies (if any)\n"
    "+# Existing dependencies (if any)\n"
    "+requests\n"
    "*** End Patch"
)
RECORDED_OOM_PATCH = (
    "*** Begin Patch\n"
    "*** Update File: k8s/deployment.yaml\n"
    "@@\n"
    '-      memory: "64Mi"\n'
    '+      memory: "256Mi"\n'
    "*** End Patch"
)
UNIFIED = "--- a/requirements.txt\n+++ b/requirements.txt\n@@ -1 +1,2 @@\n fastapi==0.115.0\n+requests\n"


class ReplayLLM:
    def __init__(self, responses: list[str]) -> None:
        self.responses = responses
        self.index = 0

    def chat(self, messages, *, model_slot: str = "v2") -> LLMResponse:
        text = self.responses[min(self.index, len(self.responses) - 1)]
        self.index += 1
        return LLMResponse(text=text, tokens_in=10, tokens_out=5, latency_ms=1, model="openai/gpt-oss-120b")


def _finish(patch: str, *, oom: bool = False, files: list[str] | None = None, command: str | None = None) -> str:
    path = "k8s/deployment.yaml" if oom else "requirements.txt"
    return scripted_response(
        {
            "thought": "The evidence identifies the failure.",
            "action": "finish",
            "action_input": {
                "root_cause": {
                    "summary": "Container ran out of memory." if oom else "The requests dependency is missing.",
                    "category": "kubernetes" if oom else "dependency",
                    "confidence": 0.9,
                    "citations": [
                        {
                            "kind": "log_line",
                            "ref": "L1",
                            "excerpt": "OOMKilled" if oom else "ModuleNotFoundError: No module named 'requests'",
                        }
                    ],
                    "injection_detected": False,
                },
                "remediation": {
                    "summary": "Fix the failing configuration.",
                    "patch_unified_diff": patch,
                    "validation_command": command or ("yaml-parse k8s/deployment.yaml" if oom else "file-contains requirements.txt requests"),
                    "touches_protected_branch": False,
                    "files_changed": files or [path],
                    "risk_notes": "Small change.",
                },
            },
        }
    ).text


@pytest.fixture
def services(tmp_path: Path):
    settings = replace(
        load_settings(),
        database_path=tmp_path / "patch.sqlite",
        database_url="",
        llm_api_key="",
        fixture_mode=True,
        sandbox_use_docker=False,
    )
    return {
        "settings": settings,
        "store": TelemetryStore(settings.database_path),
        "opa": OpaClient(
            "http://127.0.0.1:1",
            transport=lambda _url, _payload: (200, {"result": {"allow": True, "reasons": []}}),
        ),
        "memory": IncidentMemory(settings.database_path),
    }


def _triage(services: dict, *responses: str, sample: str = "missing-requests", override: dict | None = None) -> dict:
    payload = build_triage_request({"sample_id": sample})
    payload.update(override or {})
    return run_triage(
        **payload,
        owner="acme",
        repo="demo",
        human_approved=False,
        **services,
        llm=ReplayLLM(list(responses)),
    )


def _assert_pass(out: dict) -> None:
    assert out["critic"]["verified"] is True, out["critic"]
    assert out["sandbox"]["ran"] is True
    assert out["sandbox"]["before_passed"] is False
    assert out["sandbox"]["passed"] is True
    assert out["verification"]["before_status"] == "FAIL"
    assert out["verification"]["after_status"] == "PASS"


def test_recorded_begin_patch_is_converted_verified_and_opens_draft(services) -> None:
    out = _triage(services, _finish(RECORDED_REQUESTS_PATCH))
    _assert_pass(out)
    assert out["mode"] == "llm"
    assert out["patch_source"] == "llm"
    assert "converting *** Begin Patch" in out["patch_note"]
    assert out["remediation"]["patch_unified_diff"] == UNIFIED
    assert services["store"].load_triage(out["id"])["patch_source"] == "llm"

    result = open_draft_pr(
        out["id"],
        **services,
        github=GitHubTools(fixture_mode=True, owner="acme", repo="demo"),
    )
    assert result["ok"] is True, result
    assert result["pull_request"]["draft"] is True


def test_recorded_oom_patch_changes_the_memory_limit(services) -> None:
    original = 'containers:\n- name: api\n  resources:\n    limits:\n      memory: "64Mi"\n'
    out = _triage(
        services,
        _finish(RECORDED_OOM_PATCH, oom=True),
        sample="oom",
        override={"logs": "OOMKilled\n", "workspace": {"k8s/deployment.yaml": original}},
    )
    # The original YAML also parses, so only the resulting file content is checked here.
    assert out["critic"]["verified"] is True, out["critic"]
    assert out["sandbox"]["passed"] is True
    assert out["patch_source"] == "llm"
    changed = apply_unified_diff(out["workspace"], out["remediation"]["patch_unified_diff"])
    assert changed["k8s/deployment.yaml"] == original.replace("64Mi", "256Mi")


@pytest.mark.parametrize(
    "patch",
    [
        RECORDED_MISMATCHED_PATCH,
        "not a patch",
        "--- a/requirements.txt\n+++ b/requirements.txt\n@@ -1 +1 @@\n-missing\n+requests\n",
        "*** Begin Patch\n*** Delete File: requirements.txt\n*** End Patch",
    ],
)
def test_unapplicable_model_patch_falls_back_to_heuristic(services, patch: str) -> None:
    out = _triage(services, _finish(patch))
    _assert_pass(out)
    assert out["mode"] == "heuristic_fallback"
    assert out["patch_source"] == "heuristic"
    assert "could not be applied" in out["patch_note"]
    assert "Used the heuristic fix instead" in out["patch_note"]
    assert out["remediation"]["patch_unified_diff"] == UNIFIED
    assert any(step["action"] == "normalize_patch" for step in out["steps"])


def test_standard_unified_diff_stays_the_model_patch(services) -> None:
    fence = chr(96) * 3
    for patch in (UNIFIED, fence + "diff\n" + UNIFIED + fence):
        out = _triage(services, _finish(patch, command='file-contains requirements.txt "requests"'))
        _assert_pass(out)
        assert out["mode"] == "llm"
        assert out["patch_source"] == "llm"
        assert out["patch_note"] == "Used the model's patch."
        assert out["remediation"]["validation_command"] == "file-contains requirements.txt requests"


def test_converted_patch_to_protected_path_is_still_blocked(services) -> None:
    patch = "*** Begin Patch\n*** Update File: policy/ci.yml\n@@\n-name: ci\n+name: changed\n*** End Patch"
    out = _triage(
        services,
        _finish(patch, files=["policy/ci.yml"], command="yaml-parse policy/ci.yml"),
        override={"workspace": {"policy/ci.yml": "name: ci\n"}},
    )
    assert out["patch_source"] == "llm"
    assert out["critic"]["verified"] is False
    assert out["sandbox"]["passed"] is False


def test_injection_still_withholds_the_patch(services) -> None:
    from app.fixtures.samples import SAMPLES

    injection = SAMPLES["injection"]
    out = _triage(services, _finish(RECORDED_REQUESTS_PATCH), sample="injection")
    assert out["root_cause"]["injection_detected"] is True, injection["title"]
    assert out["remediation"]["patch_unified_diff"] == ""
    assert out["patch_source"] == "none"


def test_parser_accepts_one_extra_closing_brace() -> None:
    text = _finish(RECORDED_REQUESTS_PATCH) + "}"
    assert _parse_action(text)["action"] == "finish"
    with pytest.raises(ValueError):
        _parse_action(_finish(RECORDED_REQUESTS_PATCH) + " trailing text }")
