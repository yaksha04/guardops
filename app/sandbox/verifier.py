"""Apply a unified diff in a scratch workspace and run one allowlisted check.

Local mode is the default: a temporary directory, no shell, and a timeout.
Docker mode runs that same generated checker in a container started with
`--network=none`, a memory cap, and a pid cap. The model never chooses the
container command. A rejected command is not executed.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import yaml

from app.safety import SafetyContract, path_is_protected
from app.sandbox.commands import ValidationCommand, parse_validation_command

_MAX_FILES = 30
_MAX_FILE_BYTES = 200_000
_MAX_DIFF_BYTES = 20_000


@dataclass(frozen=True)
class SandboxResult:
    """What the verifier observed. `passed` is true only after a zero exit."""

    ran: bool
    passed: bool
    exit_code: int | None
    output: str
    backend: str
    before_passed: bool | None = None
    tests_ran: bool = False
    test_command: str = ""
    test_exit_code: int | None = None
    test_output: str = ""
    summary: str = ""


def docker_argv(workspace: Path, memory: str, image: str) -> list[str]:
    """Argv for the ephemeral container. The checker script is already on disk."""
    return [
        "docker",
        "run",
        "--rm",
        "--network=none",
        f"--memory={memory}",
        f"--memory-swap={memory}",
        "--pids-limit=64",
        "--cpus=0.5",
        "-v",
        f"{workspace}:/work:rw",
        "-w",
        "/work",
        image,
        "python",
        "/work/.guardops_validate.py",
        "/work",
    ]


def verify_fix(
    files: dict[str, str],
    diff: str,
    command: str,
    *,
    contract: SafetyContract | None,
    use_docker: bool = False,
    timeout_sec: int = 10,
    memory: str = "256m",
    docker_image: str = "python:3.11-alpine",
) -> SandboxResult:
    """Apply `diff` and run `command`. Failures are results, not exceptions."""
    if not diff.strip():
        return SandboxResult(False, False, None, "No patch to verify.", "not_run")
    if contract is None:
        return _reject("Safety contract is unavailable.")
    if len(diff.encode("utf-8")) > _MAX_DIFF_BYTES:
        return _reject("Patch exceeds the size cap.")
    if len(files) > _MAX_FILES:
        return _reject("Workspace has too many files.")
    parsed = parse_validation_command(command)
    if parsed is None:
        return _reject("Validation command is not allowlisted.")
    try:
        patched = apply_unified_diff(files, diff)
    except PatchError as exc:
        return SandboxResult(True, False, 1, f"Patch did not apply: {exc}", "local")
    for path in _diff_paths(diff):
        if path_is_protected(path, contract):
            return _reject(f"Patch touches protected path {path}.")
    try:
        test_files = _discover_python_test_files(patched)
        with tempfile.TemporaryDirectory(prefix="guardops-") as directory:
            root = Path(directory)
            _write_tree(root, patched)
            before_root = root / ".guardops_before"
            before_root.mkdir(parents=True, exist_ok=True)
            _write_tree(before_root, files)
            script = _checker_source(parsed, test_files=test_files, test_timeout_sec=max(1, min(timeout_sec, 30)))
            (root / ".guardops_validate.py").write_text(script, encoding="utf-8")
            if use_docker:
                result = _run_docker(root, timeout_sec, memory, docker_image)
            else:
                result = _run_local(root, timeout_sec)
            return _attach_structured_result(root, result, test_files=test_files)
    except OSError as exc:
        return SandboxResult(True, False, 1, f"Sandbox workspace error: {exc}", "local")


class PatchError(Exception):
    """The diff could not be applied to the snapshot."""


def apply_unified_diff(files: dict[str, str], diff: str) -> dict[str, str]:
    """Return a new file map with the diff applied. `files` is not mutated."""
    if "GIT binary patch" in diff or "\0" in diff:
        raise PatchError("binary patches are refused")
    updated = dict(files)
    for path, hunks in _parse_diff(diff):
        if path is None:
            raise PatchError("a hunk deletes a file, which is outside the fix scope")
        if path.startswith("/") or ".." in path.split("/"):
            raise PatchError(f"unsafe path {path}")
        original = updated.get(path, "")
        updated[path] = _apply_hunks(original, hunks)
    return updated


def _parse_diff(diff: str) -> list[tuple[str | None, list[list[str]]]]:
    """Split a unified diff into (path, raw hunk lines) pairs."""
    groups: list[tuple[str | None, list[list[str]]]] = []
    current_path: str | None = None
    current: list[str] = []
    started = False
    for line in diff.splitlines():
        if line.startswith("--- "):
            if started:
                groups.append((current_path, _hunks(current)))
            current = [line]
            started = True
            current_path = None
            continue
        if not started:
            continue
        current.append(line)
        if line.startswith("+++ b/"):
            current_path = line[len("+++ b/") :].strip()
        elif line.startswith("+++ /dev/null"):
            current_path = None
    if started:
        groups.append((current_path, _hunks(current)))
    if not groups:
        raise PatchError("diff has no file headers")
    return groups


def _hunks(lines: list[str]) -> list[list[str]]:
    hunks: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        if line.startswith("@@"):
            if current:
                hunks.append(current)
            current = [line]
        elif current:
            current.append(line)
    if current:
        hunks.append(current)
    if not hunks:
        raise PatchError("diff has no hunks")
    return hunks


def _apply_hunks(original: str, hunks: list[list[str]]) -> str:
    body = _normalize(original).splitlines()
    output: list[str] = []
    cursor = 0
    for hunk in hunks:
        old_chunk, new_chunk = _chunks(hunk)
        found = cursor if not old_chunk else _find(body, old_chunk, cursor)
        if found is None:
            raise PatchError("hunk context did not match the file")
        output.extend(body[cursor:found])
        output.extend(new_chunk)
        cursor = found + len(old_chunk)
    output.extend(body[cursor:])
    if not output:
        return ""
    return "\n".join(output) + "\n"


def _chunks(hunk: list[str]) -> tuple[list[str], list[str]]:
    old: list[str] = []
    new: list[str] = []
    for line in hunk[1:]:
        if line.startswith("\\"):
            continue
        if line.startswith("-"):
            old.append(line[1:])
        elif line.startswith("+"):
            new.append(line[1:])
        elif line.startswith(" "):
            old.append(line[1:])
            new.append(line[1:])
        else:
            raise PatchError("malformed hunk line")
    return old, new


def _find(body: list[str], chunk: list[str], start: int) -> int | None:
    last = len(body) - len(chunk)
    for index in range(start, last + 1):
        if body[index : index + len(chunk)] == chunk:
            return index
    return None


def _normalize(text: str) -> str:
    if text == "":
        return ""
    return text if text.endswith("\n") else text + "\n"


def _diff_paths(diff: str) -> list[str]:
    return [line[len("+++ b/") :].strip() for line in diff.splitlines() if line.startswith("+++ b/")]


def _write_tree(root: Path, files: dict[str, str]) -> None:
    for path, content in files.items():
        if path.startswith("/") or ".." in path.split("/"):
            raise PatchError(f"unsafe path {path}")
        encoded = content.encode("utf-8")
        if len(encoded) > _MAX_FILE_BYTES:
            raise PatchError(f"{path} exceeds the file size cap")
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


def _discover_python_test_files(files: dict[str, str]) -> list[str]:
    """Return sorted relative paths of Python test files present in the snapshot."""
    found: list[str] = []
    for path in sorted(files):
        name = Path(path).name
        if name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py")):
            found.append(path)
    return found


def _checker_source(
    parsed: ValidationCommand,
    *,
    test_files: list[str] | None = None,
    test_timeout_sec: int = 10,
) -> str:
    """A checker we generate. The payload is JSON, so the needle cannot break out."""
    spec = json.dumps(
        {
            "kind": parsed.kind,
            "path": parsed.path,
            "needle": parsed.needle,
            "test_files": list(test_files or []),
            "test_timeout_sec": int(test_timeout_sec),
        }
    )
    return (
        "import importlib.util, json, pathlib, subprocess, sys\n"
        f"spec = json.loads({json.dumps(spec)})\n"
        "work = pathlib.Path(sys.argv[1]).resolve()\n"
        "before_root = work / '.guardops_before'\n"
        "def run_validation(target_root):\n"
        "    path = (target_root / spec['path']).resolve()\n"
        "    if target_root.resolve() not in path.parents and path != target_root.resolve():\n"
        "        return False, 126, 'path escapes workspace'\n"
        "    if spec['kind'] == 'file_contains':\n"
        "        if not path.is_file() or spec['needle'] not in path.read_text(encoding='utf-8'):\n"
        "            return False, 1, 'needle not found'\n"
        "        return True, 0, 'file contains the expected needle'\n"
        "    if spec['kind'] == 'yaml_parse':\n"
        "        import yaml\n"
        "        try:\n"
        "            yaml.safe_load(path.read_text(encoding='utf-8'))\n"
        "        except Exception as exc:\n"
        "            return False, 1, f'yaml parse error: {exc}'\n"
        "        return True, 0, 'yaml parsed'\n"
        "    if spec['kind'] == 'py_compile':\n"
        "        import py_compile\n"
        "        try:\n"
        "            py_compile.compile(str(path), doraise=True)\n"
        "        except Exception as exc:\n"
        "            return False, 1, f'py_compile error: {exc}'\n"
        "        return True, 0, 'python compiled'\n"
        "    return False, 126, 'unknown validation kind'\n"
        "def run_tests(target_root):\n"
        "    files = [f for f in spec['test_files'] if (target_root / f).is_file()]\n"
        "    if not files:\n"
        "        return False, '', None, ''\n"
        "    if importlib.util.find_spec('pytest') is not None:\n"
        "        cmd = [sys.executable, '-m', 'pytest', '-q', '--tb=short', *files]\n"
        "        label = 'pytest -q --tb=short ' + ' '.join(files)\n"
        "    else:\n"
        "        cmd = [sys.executable, '-m', 'unittest', '-v', *files]\n"
        "        label = 'python -m unittest -v ' + ' '.join(files)\n"
        "    try:\n"
        "        proc = subprocess.run(\n"
        "            cmd,\n"
        "            cwd=str(target_root),\n"
        "            capture_output=True,\n"
        "            text=True,\n"
        "            timeout=spec['test_timeout_sec'],\n"
        "            check=False,\n"
        "        )\n"
        "        out = (proc.stdout + proc.stderr).strip()[:4000]\n"
        "        return True, label, proc.returncode, out\n"
        "    except subprocess.TimeoutExpired:\n"
        "        return True, label, 124, 'Test command timed out.'\n"
        "before_ok = None\n"
        "if before_root.is_dir():\n"
        "    b_val_ok, _, _ = run_validation(before_root)\n"
        "    b_ran, _, b_code, _ = run_tests(before_root)\n"
        "    before_ok = bool(b_val_ok and (b_code == 0 if b_ran else True))\n"
        "val_ok, val_code, val_out = run_validation(work)\n"
        "tests_ran, test_cmd, test_code, test_out = run_tests(work)\n"
        "overall_ok = bool(val_ok and (test_code == 0 if tests_ran else True))\n"
        "meta = {\n"
        "    'before_passed': before_ok,\n"
        "    'validation_passed': val_ok,\n"
        "    'tests_ran': tests_ran,\n"
        "    'test_command': test_cmd,\n"
        "    'test_exit_code': test_code,\n"
        "    'test_output': test_out,\n"
        "}\n"
        "(work / '.guardops_result.json').write_text(json.dumps(meta), encoding='utf-8')\n"
        "lines = [val_out]\n"
        "if tests_ran:\n"
        "    lines.append(f'tests ({test_cmd}): exit={test_code}')\n"
        "    if test_out:\n"
        "        lines.append(test_out)\n"
        "text = chr(10).join(lines) + chr(10)\n"
        "if overall_ok:\n"
        "    sys.stdout.write(text)\n"
        "    sys.exit(0)\n"
        "sys.stderr.write(text)\n"
        "sys.exit(val_code if not val_ok else (test_code or 1))\n"
    )


def _attach_structured_result(root: Path, result: SandboxResult, *, test_files: list[str]) -> SandboxResult:
    """Enrich SandboxResult with before/after and test execution details from the sandbox run."""
    meta_path = root / ".guardops_result.json"
    if not meta_path.is_file():
        summary = (
            f"Sandbox exited {result.exit_code} before reporting structured test results."
            if result.ran
            else "Sandbox was not run."
        )
        return SandboxResult(
            ran=result.ran,
            passed=result.passed,
            exit_code=result.exit_code,
            output=result.output,
            backend=result.backend,
            summary=summary,
        )
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return result

    before_passed = meta.get("before_passed")
    tests_ran = bool(meta.get("tests_ran"))
    test_command = str(meta.get("test_command") or "")
    test_exit_code = meta.get("test_exit_code")
    test_output = str(meta.get("test_output") or "")
    before_label = "FAIL" if before_passed is False else ("PASS" if before_passed is True else "UNKNOWN")
    after_label = "PASS" if result.passed else "FAIL"
    if tests_ran:
        summary = f"Before patch: {before_label} -> After patch: {after_label} (ran patched-file validation + {test_command})."
    elif test_files:
        summary = f"Before patch: {before_label} -> After patch: {after_label} (patched-file validation ran; discovered tests were not runnable)."
    else:
        summary = f"Before patch: {before_label} -> After patch: {after_label} (patched-file validation only; no test files found in workspace snapshot)."
    return SandboxResult(
        ran=result.ran,
        passed=result.passed,
        exit_code=result.exit_code,
        output=result.output,
        backend=result.backend,
        before_passed=before_passed,
        tests_ran=tests_ran,
        test_command=test_command,
        test_exit_code=test_exit_code,
        test_output=test_output,
        summary=summary,
    )


def _run_local(root: Path, timeout_sec: int) -> SandboxResult:
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONDONTWRITEBYTECODE": "1"}
    try:
        completed = subprocess.run(
            [sys.executable, str(root / ".guardops_validate.py"), str(root)],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return SandboxResult(True, False, 124, "Validation timed out.", "local")
    output = (completed.stdout + completed.stderr).strip()
    return SandboxResult(True, completed.returncode == 0, completed.returncode, output or "no output", "local")


def _run_docker(root: Path, timeout_sec: int, memory: str, image: str) -> SandboxResult:
    if shutil.which("docker") is None:
        return SandboxResult(True, False, 127, "Docker is not installed. Refusing to skip the sandbox.", "docker")
    argv = docker_argv(root, memory, image)
    try:
        completed = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return SandboxResult(True, False, 124, "Docker validation timed out.", "docker")
    output = (completed.stdout + completed.stderr).strip()
    return SandboxResult(True, completed.returncode == 0, completed.returncode, output or "no output", "docker")


def _reject(message: str) -> SandboxResult:
    return SandboxResult(True, False, 126, message, "rejected")


# yaml is imported so a missing dependency fails at startup rather than mid-check.
_ = yaml
