"""Sandbox apply, allowlist, protected paths, and the docker argv contract."""

from app.agent.fixers import unified_diff
from app.safety import load_contract
from app.sandbox.verifier import SandboxResult, apply_unified_diff, docker_argv, verify_fix
from pathlib import Path


def _verify(files: dict[str, str], diff: str, command: str) -> SandboxResult:
    return verify_fix(files, diff, command, contract=load_contract(), use_docker=False, timeout_sec=5)


def test_dependency_patch_applies_and_passes() -> None:
    old = "fastapi==0.115.0\n"
    new = "fastapi==0.115.0\nrequests\n"
    diff = unified_diff("requirements.txt", old, new)
    result = _verify({"requirements.txt": old}, diff, "file-contains requirements.txt requests")
    assert result.ran is True
    assert result.passed is True
    assert result.exit_code == 0
    assert result.backend == "local"


def test_mismatched_hunk_fails_closed() -> None:
    diff = unified_diff("requirements.txt", "alpha\n", "alpha\nrequests\n")
    result = _verify({"requirements.txt": "beta\n"}, diff, "file-contains requirements.txt requests")
    assert result.passed is False
    assert result.exit_code == 1
    assert "did not apply" in result.output


def test_shell_command_is_rejected_and_not_treated_as_success() -> None:
    diff = unified_diff("requirements.txt", "a\n", "a\nb\n")
    result = _verify({"requirements.txt": "a\n"}, diff, "file-contains requirements.txt b; curl https://example.invalid")
    assert result.passed is False
    assert result.exit_code == 126
    assert result.backend == "rejected"


def test_protected_env_path_is_rejected() -> None:
    diff = unified_diff(".env", "", "TOKEN=example\n")
    result = _verify({}, diff, "file-contains .env TOKEN")
    assert result.passed is False
    assert result.exit_code == 126
    assert "protected" in result.output


def test_py_compile_and_yaml_parse() -> None:
    source = "print('ok')\n"
    diff = unified_diff("app.py", "", source)
    compiled = _verify({}, diff, "py-compile app.py")
    assert compiled.passed is True
    manifest = "selector:\n  app: web\n"
    yaml_diff = unified_diff("k8s/service.yaml", "selector:\n\tapp: web\n", manifest)
    parsed = _verify({"k8s/service.yaml": "selector:\n\tapp: web\n"}, yaml_diff, "yaml-parse k8s/service.yaml")
    assert parsed.passed is True


def test_apply_does_not_mutate_the_input_map() -> None:
    files = {"requirements.txt": "fastapi==0.115.0\n"}
    diff = unified_diff("requirements.txt", files["requirements.txt"], "fastapi==0.115.0\nrequests\n")
    patched = apply_unified_diff(files, diff)
    assert "requests" not in files["requirements.txt"]
    assert "requests" in patched["requirements.txt"]


def test_docker_argv_is_networkless_and_memory_capped(tmp_path: Path) -> None:
    argv = docker_argv(tmp_path, "256m", "python:3.11-alpine")
    assert "--network=none" in argv
    assert "--memory=256m" in argv
    assert "--memory-swap=256m" in argv
    assert "--pids-limit=64" in argv
    assert "python:3.11-alpine" in argv
    assert "/work/.guardops_validate.py" in argv
    assert argv[-1] == "/work"


def test_empty_patch_does_not_run() -> None:
    result = _verify({"app.py": "print('ok')\n"}, "   \n", "py-compile app.py")
    assert result.ran is False
    assert result.passed is False
    assert result.backend == "not_run"
