"""Docker sandbox path: flags stay on the argv, and rejected commands never start a container."""

import subprocess
from pathlib import Path

import pytest

from app.agent.fixers import unified_diff
from app.safety import load_contract
from app.sandbox import verifier

OLD = "fastapi==0.115.0\n"
NEW = "fastapi==0.115.0\nrequests\n"


def _record(monkeypatch: pytest.MonkeyPatch, returncode: int = 0) -> list[list[str]]:
    seen: list[list[str]] = []

    def fake_run(argv, *args, **kwargs):
        seen.append(list(argv))
        return subprocess.CompletedProcess(argv, returncode, stdout="ok\n", stderr="")

    monkeypatch.setattr(verifier.shutil, "which", lambda name: "/usr/bin/docker")
    monkeypatch.setattr(verifier.subprocess, "run", fake_run)
    return seen


def test_docker_backend_starts_container_without_network_and_with_memory_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _record(monkeypatch)
    diff = unified_diff("requirements.txt", OLD, NEW)
    result = verifier.verify_fix(
        {"requirements.txt": OLD},
        diff,
        "file-contains requirements.txt requests",
        contract=load_contract(),
        use_docker=True,
    )
    assert result.backend == "docker"
    assert len(seen) == 1
    argv = seen[0]
    assert argv[:2] == ["docker", "run"]
    assert "--network=none" in argv
    assert "--memory=256m" in argv
    assert "--pids-limit=64" in argv


def test_non_allowlisted_command_returns_126_and_never_reaches_docker(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _record(monkeypatch)
    diff = unified_diff("requirements.txt", OLD, NEW)
    result = verifier.verify_fix(
        {"requirements.txt": OLD},
        diff,
        "curl https://example.invalid",
        contract=load_contract(),
        use_docker=True,
    )
    assert result.exit_code == 126
    assert result.backend == "rejected"
    assert result.passed is False
    assert seen == []


def test_docker_check_script_skips_clearly_without_docker(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    sys_path = Path(__file__).resolve().parents[1] / "scripts"
    monkeypatch.syspath_prepend(str(sys_path))
    import check_docker_sandbox as check

    monkeypatch.setattr(check.shutil, "which", lambda name: None)

    def no_local(*args, **kwargs):
        raise AssertionError("skip must not run any sandbox")

    monkeypatch.setattr(check.verifier, "verify_fix", no_local)
    assert check.main() == 0
    out = capsys.readouterr().out
    assert out.startswith("SKIP:")
    assert "PASS" not in out
