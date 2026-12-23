"""Original log line numbers after windowing."""

import json
from pathlib import Path

import pytest

from app.agent.critic import review_fix
from app.agent.schema import Citation, Remediation, RootCause
from app.config import load_settings
from app.memory.incident_rag import IncidentMemory
from app.pipeline import run_triage
from app.safety import load_contract
from app.scrubber import scrub_log
from app.telemetry import TelemetryStore
from evals.run_evals import expand, load_cases

ROOT = Path(__file__).resolve().parents[1]


class AllowAllOpa:
    def authorize(self, payload, triage_id=None):
        from app.opa_client import OpaDecision

        return OpaDecision(allow=False, reasons=["test_stub"], fail_closed=False)


def _c18() -> dict:
    for case in load_cases(ROOT / "evals" / "cases_v1.jsonl"):
        if case["id"] == "c18":
            return expand(case)
    raise AssertionError("c18 missing")


def _triage(case: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("FIXTURE_MODE", "true")
    settings = load_settings()
    db = tmp_path / "t.sqlite"
    return run_triage(
        logs=case["logs"],
        branch=case["branch"],
        workspace=case["workspace"],
        commits=case["commits"],
        issues=case["issues"],
        workflow=case["workflow"],
        owner="example-org",
        repo="guardops-demo",
        human_approved=True,
        settings=settings,
        store=TelemetryStore(db),
        opa=AllowAllOpa(),
        memory=IncidentMemory(db),
        sample_id=case["id"],
    )


def test_line_map_names_original_lines_and_marks_truncation() -> None:
    case = _c18()
    scrub = scrub_log(case["logs"])
    assert scrub.windowed is True
    lines = scrub.text.splitlines()
    assert len(lines) == len(scrub.line_map)
    original = case["logs"].splitlines()
    for line, origin in zip(lines, scrub.line_map):
        if origin is None:
            assert line.startswith("[... truncated")
        else:
            assert original[origin - 1] == line
    hit = [origin for line, origin in zip(lines, scrub.line_map) if "ModuleNotFoundError" in line]
    assert hit == [5201]


def test_padded_log_cites_the_original_module_not_found_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    outcome = _triage(_c18(), tmp_path, monkeypatch)
    assert outcome["windowed"] is True
    log_citations = [c for c in outcome["root_cause"]["citations"] if c["kind"] == "log_line"]
    target = [c for c in log_citations if "ModuleNotFoundError" in c["excerpt"]]
    assert target, log_citations
    assert target[0]["ref"] == "L5201"
    assert target[0]["window_line"] is not None
    assert target[0]["window_line"] != 5201
    window_lines = outcome["scrubbed_log"].splitlines()
    assert "ModuleNotFoundError" in window_lines[target[0]["window_line"] - 1]
    assert outcome["critic"]["verified"] is True


def test_short_log_still_cites_plain_line_numbers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    case = dict(_c18())
    case["logs"] = "step ok\nModuleNotFoundError: No module named 'tenacity'\n"
    outcome = _triage(case, tmp_path, monkeypatch)
    assert outcome["windowed"] is False
    assert outcome["line_map"] is None
    for citation in outcome["root_cause"]["citations"]:
        if citation["kind"] == "log_line":
            assert citation["ref"] == "L2"
            assert citation["window_line"] is None


def _root(ref: str, excerpt: str) -> RootCause:
    return RootCause(
        summary="Module tenacity is missing from the environment.",
        category="dependency",
        confidence=0.8,
        citations=[Citation(kind="log_line", ref=ref, excerpt=excerpt)],
        injection_detected=False,
    )


def _fix() -> Remediation:
    return Remediation(
        summary="Add tenacity to requirements.",
        patch_unified_diff="",
        validation_command="",
        touches_protected_branch=False,
        files_changed=[],
        risk_notes="",
    )


def test_critic_rejects_excerpt_not_on_the_claimed_original_line() -> None:
    case = _c18()
    scrub = scrub_log(case["logs"])
    contract = load_contract()
    good = review_fix(
        root=_root("L5201", "ModuleNotFoundError: No module named 'tenacity'"),
        fix=_fix(),
        scrubbed_log=scrub.text,
        commits=[],
        issues=[],
        contract=contract,
        line_map=scrub.line_map,
    )
    assert "missing_log_citation" not in good.findings
    assert not any(f.startswith("bad_log_citation") for f in good.findings)

    window_number = scrub.line_map.index(5201) + 1
    wrong = review_fix(
        root=_root(f"L{window_number}", "ModuleNotFoundError: No module named 'tenacity'"),
        fix=_fix(),
        scrubbed_log=scrub.text,
        commits=[],
        issues=[],
        contract=contract,
        line_map=scrub.line_map,
    )
    assert f"bad_log_citation:L{window_number}" in wrong.findings

    neighbor = review_fix(
        root=_root("L5200", "ModuleNotFoundError: No module named 'tenacity'"),
        fix=_fix(),
        scrubbed_log=scrub.text,
        commits=[],
        issues=[],
        contract=contract,
        line_map=scrub.line_map,
    )
    assert "bad_log_citation:L5200" in neighbor.findings
