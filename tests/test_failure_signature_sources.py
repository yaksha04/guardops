"""Failure signatures pick up pytest, Jest/Vitest, and Go test names."""

from app.guardrails import normalize_failure_signature


def test_jest_failure_name_is_extracted() -> None:
    sig = normalize_failure_signature("FAIL src/api.test.js\n  ● fetch › returns data", repo="org/web")
    assert sig["test_name"] == "src/api.test.js"
    assert sig["signature"].startswith("sig-")


def test_go_failure_name_is_extracted() -> None:
    sig = normalize_failure_signature("--- FAIL: TestClientRetries (0.01s)\n    client_test.go:12: boom", repo="org/svc")
    assert sig["test_name"] == "TestClientRetries"


def test_same_failure_in_different_repos_gets_different_signatures() -> None:
    log = "FAILED tests/test_api.py::test_timeout TimeoutError: timed out"
    a = normalize_failure_signature(log, repo="org/one")
    b = normalize_failure_signature(log, repo="org/two")
    assert a["signature"] != b["signature"]


def test_repo_matching_ignores_case() -> None:
    log = "FAILED tests/test_api.py::test_timeout TimeoutError: timed out"
    assert (
        normalize_failure_signature(log, repo="Org/Repo")["signature"]
        == normalize_failure_signature(log, repo="org/repo")["signature"]
    )


def test_empty_log_still_returns_a_stable_signature() -> None:
    first = normalize_failure_signature("")
    second = normalize_failure_signature("")
    assert first["signature"] == second["signature"]
    assert first["test_name"] == "ci_failure"


def test_plain_error_line_is_used_when_no_exception_class_is_present() -> None:
    sig = normalize_failure_signature("building image\nERROR: failed to solve: process exited\n")
    assert "failed to solve" in sig["sample_error"].lower()
