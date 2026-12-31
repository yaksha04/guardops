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


def test_json_syntax_is_checked_after_the_patch() -> None:
    ws = {"config.json": '{"a": 1}\n'}
    ok = verify_patch_pre_pr(_replace("config.json", '{"a": 1}', '{"a": 2}'), ws)
    assert ok["status"] == "passed"
    assert "JSON valid" in _check(ok, "syntax_ast")["detail"]
    bad = verify_patch_pre_pr(_replace("config.json", '{"a": 1}', '{"a": }'), ws)
    assert bad["status"] == "failed"
    assert "JSON error" in _check(bad, "syntax_ast")["detail"]


def test_yaml_syntax_is_checked_for_yml_and_yaml() -> None:
    ok = verify_patch_pre_pr(_replace("ci.yml", "a: 1", "b: 2"), {"ci.yml": "a: 1\n"})
    assert ok["status"] == "passed"
    assert "YAML valid" in _check(ok, "syntax_ast")["detail"]
    bad = verify_patch_pre_pr(_replace("ci.yaml", "a: 1", "a: [1"), {"ci.yaml": "a: 1\n"})
    assert bad["status"] == "failed"
    assert "YAML error" in _check(bad, "syntax_ast")["detail"]


def test_js_and_ts_bracket_balance_is_checked() -> None:
    ok = verify_patch_pre_pr(
        _replace("index.ts", 'const a = "(";', 'const a = "("; const b = [1];'),
        {"index.ts": 'const a = "(";\n'},
    )
    assert ok["status"] == "passed"
    bad = verify_patch_pre_pr(_replace("index.js", "f()", "f("), {"index.js": "f()\n"})
    assert bad["status"] == "failed"
    assert "unclosed '('" in _check(bad, "syntax_ast")["detail"]


def test_empty_requirements_and_plain_text_files() -> None:
    emptied = verify_patch_pre_pr(
        "--- a/requirements.txt\n+++ b/requirements.txt\n@@ -1 +0,0 @@\n-fastapi==0.115.0\n",
        {"requirements.txt": "fastapi==0.115.0\n"},
    )
    assert emptied["status"] == "failed"
    assert "file became empty" in _check(emptied, "syntax_ast")["detail"]
    text = verify_patch_pre_pr(_replace("README.md", "hello", "hello world"), {"README.md": "hello\n"})
    assert text["status"] == "passed"
    assert "text file valid" in _check(text, "syntax_ast")["detail"]
