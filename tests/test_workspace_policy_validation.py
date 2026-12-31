"""Visual OPA Policy Builder validation and role permissions."""

from __future__ import annotations

import pytest

from app.workspaces import can_approve, can_manage_workspace, validate_policy


def test_validate_policy_dedupes_and_strips_entries() -> None:
    policy = validate_policy(
        {
            "protected_branches": [" main ", "main", "", "release"],
            "protected_paths": ["infra/", "infra/"],
            "require_sandbox_pass": False,
            "min_confidence": 0.856,
        }
    )
    assert policy["protected_branches"] == ["main", "release"]
    assert policy["protected_paths"] == ["infra/"]
    assert policy["require_sandbox_pass"] is False
    assert policy["min_confidence"] == 0.86


@pytest.mark.parametrize(
    "raw, message",
    [
        ({"protected_branches": "main"}, "must be a list"),
        ({"protected_paths": "infra/"}, "must be a list"),
        ({"require_sandbox_pass": "yes"}, "must be a boolean"),
        ({"min_confidence": "high"}, "must be a number"),
        ({"min_confidence": 0.2}, "between 0.50 and 0.99"),
        ({"min_confidence": 1.0}, "between 0.50 and 0.99"),
    ],
)
def test_validate_policy_rejects_bad_input(raw, message) -> None:
    with pytest.raises(ValueError, match=message):
        validate_policy(raw)


def test_role_permissions() -> None:
    assert can_approve("owner") and can_approve("approver")
    assert not can_approve("viewer") and not can_approve(None)
    assert can_manage_workspace("owner")
    assert not can_manage_workspace("approver")
