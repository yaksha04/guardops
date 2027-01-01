"""Tests that the sandbox re-runs discovered repo tests and reports Before FAIL -> After PASS."""

from __future__ import annotations

from app.agent.fixers import unified_diff
from app.safety import load_contract
from app.sandbox.verifier import verify_fix


def test_sandbox_reruns_python_tests_before_fail_after_pass() -> None:
    broken_code = "def add(a, b):\n    return a - b\n"
    fixed_code = "def add(a, b):\n    return a + b\n"
    test_file = (
        "from calc import add\n\n"
        "def test_add():\n"
        "    assert add(2, 3) == 5\n"
    )
    diff = unified_diff("calc.py", broken_code, fixed_code)
    result = verify_fix(
        {"calc.py": broken_code, "test_calc.py": test_file},
        diff,
        "py-compile calc.py",
        contract=load_contract(),
        use_docker=False,
        timeout_sec=10,
    )
    assert result.ran is True
    assert result.before_passed is False
    assert result.passed is True
    assert result.tests_ran is True
    assert "test_calc.py" in result.test_command
    assert result.test_exit_code == 0
    assert "Before patch: FAIL -> After patch: PASS" in result.summary


def test_sandbox_fails_when_patched_code_still_fails_tests() -> None:
    broken_code = "def add(a, b):\n    return a - b\n"
    still_broken = "def add(a, b):\n    return a * b\n"
    test_file = (
        "from calc import add\n\n"
        "def test_add():\n"
        "    assert add(2, 3) == 5\n"
    )
    diff = unified_diff("calc.py", broken_code, still_broken)
    result = verify_fix(
        {"calc.py": broken_code, "test_calc.py": test_file},
        diff,
        "py-compile calc.py",
        contract=load_contract(),
        use_docker=False,
        timeout_sec=10,
    )
    assert result.ran is True
    assert result.before_passed is False
    assert result.passed is False
    assert result.tests_ran is True
    assert result.test_exit_code != 0
    assert "Before patch: FAIL -> After patch: FAIL" in result.summary


def test_sandbox_reports_honestly_when_no_tests_in_workspace() -> None:
    old = "fastapi==0.115.0\n"
    new = "fastapi==0.115.0\nrequests\n"
    diff = unified_diff("requirements.txt", old, new)
    result = verify_fix(
        {"requirements.txt": old},
        diff,
        "file-contains requirements.txt requests",
        contract=load_contract(),
        use_docker=False,
        timeout_sec=5,
    )
    assert result.ran is True
    assert result.before_passed is False
    assert result.passed is True
    assert result.tests_ran is False
    assert result.test_command == ""
    assert "no test files found" in result.summary.lower()
