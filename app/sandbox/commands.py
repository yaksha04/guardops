"""Allowlist for sandbox validation commands.

The heuristic and the model may only emit three commands. Anything with shell
metacharacters or a network utility is rejected, including a command that
starts with an allowed verb and then chains something else.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

_META = re.compile(r"[;|&`$<>]")
_DENY_WORDS = re.compile(
    r"\b(curl|wget|nc|ssh|sudo|rm|docker|kubectl|git|eval|exec|socket|chmod|chown)\b",
    re.I,
)
_PATH = re.compile(r"^[A-Za-z0-9_./-]+$")

Kind = Literal["file_contains", "py_compile", "yaml_parse"]


@dataclass(frozen=True)
class ValidationCommand:
    """A parsed command the sandbox can run without a shell."""

    kind: Kind
    path: str
    needle: str = ""


def parse_validation_command(command: str) -> ValidationCommand | None:
    """Return a command the sandbox can execute, or None when it must refuse."""
    if not command or command != command.strip() or "\n" in command or "\r" in command:
        return None
    if _META.search(command) or _DENY_WORDS.search(command):
        return None
    if command.startswith("file-contains "):
        body = command[len("file-contains ") :]
        path, separator, needle = body.partition(" ")
        if not separator or not _safe_path(path) or not needle.strip():
            return None
        return ValidationCommand("file_contains", path, needle)
    if command.startswith("py-compile "):
        path = command[len("py-compile ") :]
        if _safe_path(path):
            return ValidationCommand("py_compile", path)
        return None
    if command.startswith("yaml-parse "):
        path = command[len("yaml-parse ") :]
        if _safe_path(path):
            return ValidationCommand("yaml_parse", path)
        return None
    return None


def _safe_path(path: str) -> bool:
    return bool(_PATH.fullmatch(path)) and ".." not in path.split("/")
