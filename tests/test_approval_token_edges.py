"""Approval tokens bind one action and one subject, and reject anything else."""

from __future__ import annotations

import pytest

from app.approvals import ApprovalError, mint_approval, verify_approval

SECRET = "unit-test-approval-secret"


def test_round_trip_returns_the_bound_subject() -> None:
    subject = {"repo": "acme/api", "title": "Add requests", "files": ["requirements.txt"]}
    token = mint_approval("create_draft_pr", subject, secret=SECRET)
    assert verify_approval(token, "create_draft_pr", secret=SECRET) == subject


def test_token_for_another_action_is_rejected() -> None:
    token = mint_approval("create_issue_comment", {"repo": "acme/api"}, secret=SECRET)
    with pytest.raises(ApprovalError, match="different action"):
        verify_approval(token, "create_draft_pr", secret=SECRET)


def test_missing_token_is_rejected() -> None:
    with pytest.raises(ApprovalError, match="missing"):
        verify_approval("", "create_draft_pr", secret=SECRET)


def test_garbage_token_is_rejected() -> None:
    with pytest.raises(ApprovalError, match="not valid"):
        verify_approval("not-a-real-token", "create_draft_pr", secret=SECRET)


def test_mint_requires_action_and_dict_subject() -> None:
    with pytest.raises(ApprovalError, match="required"):
        mint_approval("", {"repo": "acme/api"}, secret=SECRET)
    with pytest.raises(ApprovalError, match="required"):
        mint_approval("create_draft_pr", ["not", "a", "dict"], secret=SECRET)  # type: ignore[arg-type]


def test_signed_payload_without_subject_dict_is_rejected() -> None:
    from app.approvals import _serializer

    token = _serializer(SECRET).dumps({"action": "create_draft_pr", "subject": "oops"})
    with pytest.raises(ApprovalError, match="missing a subject"):
        verify_approval(token, "create_draft_pr", secret=SECRET)
