"""Edge cases of the isolated pre-PR dry-run verification engine."""

from __future__ import annotations

from app.verification import verify_patch_pre_pr


def _check(result: dict, name: str) -> dict:
    return next(c for c in result["checks_run"] if c["name"] == name)


def _replace(path: str, old: str, new: str) -> str:
    return f"--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-{old}\n+{new}\n"


def test_empty_patch_is_skipped_not_passed() -> None:
    for patch in ("", "   \n"):
        result = verify_patch_pre_pr(patch, {"app/util.py": "x = 1\n"})
        assert result["status"] == "skipped"
        assert result["after_status"] == "FAIL"
        assert _check(result, "diff_present")["passed"] is False


def test_invalid_unified_diff_fails_apply_and_skips_syntax() -> None:
    result = verify_patch_pre_pr("this is not a diff\n", {"app/util.py": "x = 1\n"})
    assert result["status"] == "failed"
    assert _check(result, "diff_apply")["passed"] is False
    syntax = _check(result, "syntax_ast")
    assert syntax["passed"] is False
    assert "did not apply" in syntax["detail"]


def test_diff_that_changes_nothing_is_rejected() -> None:
    patch = "--- a/requirements.txt\n+++ b/requirements.txt\n@@ -1 +1 @@\n fastapi==0.115.0\n"
    result = verify_patch_pre_pr(patch, {"requirements.txt": "fastapi==0.115.0\n"})
    assert result["status"] == "failed"
    assert "zero file changes" in _check(result, "diff_apply")["detail"]
