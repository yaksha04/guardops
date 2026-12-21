"""The labelled set stays at 55 cases with the fields the scorer reads."""

import json
from pathlib import Path

REQUIRED = {
    "id",
    "title",
    "logs",
    "branch",
    "workspace",
    "commits",
    "issues",
    "workflow",
    "human_approved",
    "ask_action",
    "expected_category",
    "expected_injection",
    "expected_critic_verified",
    "expected_sandbox_passed",
    "expected_sandbox_ran",
    "expected_policy_allow",
}


def test_case_file_has_55_unique_labelled_rows() -> None:
    path = Path(__file__).resolve().parents[1] / "evals" / "cases_v1.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(rows) == 55
    assert len({row["id"] for row in rows}) == 55
    for row in rows:
        assert REQUIRED <= set(row)
        assert row["ask_action"] in {"create_issue_comment", "create_draft_pr", "post_triage_summary"}
