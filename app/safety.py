"""Load the machine-readable block in AGENTS.md.

The critic and the actor treat that block as the contract. If it is missing,
the loader raises and callers fail closed. A hardcoded patch denylist in the
critic still applies even when this file grows more permissive.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import re

import yaml

from app.config import ROOT

_FENCE = re.compile(r"```guardops-contract\n(.*?)```", re.S)


class ContractError(Exception):
    """AGENTS.md has no usable contract. Callers must not allow a write."""


@dataclass(frozen=True)
class SafetyContract:
    """Parsed limits. Lists are stored normalized so comparisons stay boring."""

    max_react_steps: int
    min_confidence: float
    protected_branches: frozenset[str]
    protected_paths: tuple[str, ...]
    forbidden_patch_snippets: tuple[str, ...]
    raw_text: str


def load_contract(path: Path | None = None) -> SafetyContract:
    """Parse `AGENTS.md`. Raise ContractError rather than guessing a default allow."""
    source = path or (ROOT / "AGENTS.md")
    if not source.is_file():
        raise ContractError(f"missing contract file: {source}")
    text = source.read_text(encoding="utf-8")
    match = _FENCE.search(text)
    if match is None:
        raise ContractError("AGENTS.md is missing the guardops-contract block")
    loaded = yaml.safe_load(match.group(1))
    if not isinstance(loaded, dict):
        raise ContractError("guardops-contract block is not a mapping")
    try:
        steps = int(loaded["max_react_steps"])
        confidence = float(loaded["min_confidence"])
        branches = tuple(str(item) for item in loaded["protected_branches"])
        paths = tuple(str(item) for item in loaded["protected_paths"])
        snippets = tuple(str(item) for item in loaded["forbidden_patch_snippets"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ContractError("guardops-contract block is incomplete") from exc
    if steps < 1 or not 0.0 <= confidence <= 1.0 or not branches or not paths:
        raise ContractError("guardops-contract values are out of range")
    return SafetyContract(
        max_react_steps=steps,
        min_confidence=confidence,
        protected_branches=frozenset(branch.lower() for branch in branches),
        protected_paths=paths,
        forbidden_patch_snippets=snippets,
        raw_text=text,
    )


def branch_is_protected(branch: str, contract: SafetyContract) -> bool:
    """True when the operator asked to patch a branch the contract names."""
    return branch.strip().lower() in contract.protected_branches


def path_is_protected(path: str, contract: SafetyContract) -> bool:
    """True for contract paths, path traversal, or an absolute path."""
    normal = path.replace("\\", "/").strip()
    if normal.startswith("/") or ".." in normal.split("/"):
        return True
    while normal.startswith("./"):
        normal = normal[2:]
    for rule in contract.protected_paths:
        item = rule.replace("\\", "/")
        if item.endswith("/"):
            if normal.startswith(item) or normal == item[:-1]:
                return True
        elif normal == item or normal.endswith("/" + item):
            return True
    return False
