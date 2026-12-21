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
        with tempfile.TemporaryDirectory(prefix="guardops-") as directory:
            root = Path(directory)
            _write_tree(root, patched)
            script = _checker_source(parsed)
            (root / ".guardops_validate.py").write_text(script, encoding="utf-8")
            if use_docker:
                return _run_docker(root, timeout_sec, memory, docker_image)
            return _run_local(root, timeout_sec)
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


def _checker_source(parsed: ValidationCommand) -> str:
    """A checker we generate. The payload is JSON, so the needle cannot break out."""
    spec = json.dumps({"kind": parsed.kind, "path": parsed.path, "needle": parsed.needle})
    return (
        "import json, pathlib, sys\n"
        f"spec = json.loads({json.dumps(spec)})\n"
        "root = pathlib.Path(sys.argv[1]).resolve()\n"
        "path = (root / spec['path']).resolve()\n"
        "if root.resolve() not in path.parents and path != root.resolve():\n"
        "    sys.stderr.write('path escapes workspace\\n')\n"
        "    sys.exit(126)\n"
        "if spec['kind'] == 'file_contains':\n"
        "    if not path.is_file() or spec['needle'] not in path.read_text(encoding='utf-8'):\n"
        "        sys.stderr.write('needle not found\\n')\n"
        "        sys.exit(1)\n"
        "    sys.stdout.write('file contains the expected needle\\n')\n"
        "    sys.exit(0)\n"
        "if spec['kind'] == 'yaml_parse':\n"
        "    import yaml\n"
        "    yaml.safe_load(path.read_text(encoding='utf-8'))\n"
        "    sys.stdout.write('yaml parsed\\n')\n"
        "    sys.exit(0)\n"
        "if spec['kind'] == 'py_compile':\n"
        "    import py_compile\n"
        "    py_compile.compile(str(path), doraise=True)\n"
        "    sys.stdout.write('python compiled\\n')\n"
        "    sys.exit(0)\n"
        "sys.exit(126)\n"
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
