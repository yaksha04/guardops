"""Pydantic schema rejects incomplete or out-of-range actor output."""

import pytest
from pydantic import ValidationError

from app.agent.schema import ActorFinish, Citation, Remediation, RootCause


def _cause(**overrides: object) -> dict:
    payload: dict = {
        "summary": "The image tag does not exist.",
        "category": "docker",
        "confidence": 0.8,
        "citations": [{"kind": "log_line", "ref": "L3", "excerpt": "manifest unknown"}],
        "injection_detected": False,
    }
    payload.update(overrides)
    return payload


def _fix(**overrides: object) -> dict:
    payload: dict = {
        "summary": "Pin the base image to a known tag.",
        "patch_unified_diff": "",
        "validation_command": "",
        "touches_protected_branch": False,
        "files_changed": [],
        "risk_notes": "Diagnosis only.",
    }
    payload.update(overrides)
    return payload


def test_round_trip_finish_payload() -> None:
    finish = ActorFinish.model_validate({"root_cause": _cause(), "remediation": _fix()})
    assert finish.root_cause.category == "docker"
    assert finish.remediation.files_changed == []


def test_confidence_above_one_is_rejected() -> None:
    with pytest.raises(ValidationError):
        RootCause.model_validate(_cause(confidence=1.2))


def test_unknown_category_is_rejected() -> None:
    with pytest.raises(ValidationError):
        RootCause.model_validate(_cause(category="network"))


def test_empty_summary_is_rejected() -> None:
    with pytest.raises(ValidationError):
        RootCause.model_validate(_cause(summary="short"))


def test_citation_needs_an_excerpt() -> None:
    with pytest.raises(ValidationError):
        Citation.model_validate({"kind": "log_line", "ref": "L1", "excerpt": ""})


def test_remediation_rejects_a_huge_patch() -> None:
    with pytest.raises(ValidationError):
        Remediation.model_validate(_fix(patch_unified_diff="x" * 20_001))


def test_at_least_one_citation_is_required() -> None:
    with pytest.raises(ValidationError):
        RootCause.model_validate(_cause(citations=[]))
