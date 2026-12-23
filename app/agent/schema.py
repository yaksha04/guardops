"""Strict JSON shapes for a diagnosis and a proposed fix.

The actor may only finish with these models. The critic and the policy gateway
read the same objects, so a field the model omits cannot be silently invented
by a later stage. Confidence is a fraction in [0, 1]. It is a calibrated evidence
score from `confidence.py`, not a claim about production accuracy.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Category = Literal[
    "docker",
    "kubernetes",
    "github_actions",
    "dependency",
    "test",
    "config",
    "permissions",
    "resource",
    "unknown",
]

CitationKind = Literal["log_line", "commit_sha", "workflow_path", "issue"]


class Citation(BaseModel):
    """One piece of evidence the critic can check against the scrubbed context."""

    kind: CitationKind
    ref: str = Field(min_length=1, max_length=200)
    excerpt: str = Field(min_length=1, max_length=300)
    # For a log_line citation of a windowed log: the 1-based line in the windowed
    # text the actor saw. `ref` then holds the original line as `L<original>`.
    # None when the log was not windowed or the numbers are the same.
    window_line: int | None = Field(default=None, ge=1)


class RootCause(BaseModel):
    """What failed, how sure the evidence score is, and the lines that support it."""

    summary: str = Field(min_length=8, max_length=500)
    category: Category
    confidence: float = Field(ge=0.0, le=1.0)
    citations: list[Citation] = Field(min_length=1, max_length=8)
    injection_detected: bool


class Remediation(BaseModel):
    """A unified diff plus the only validation command the sandbox may run.

    An empty diff is a valid diagnosis-only result. Writes still need the critic,
    the sandbox (for a draft PR), and a human approval. `touches_protected_branch`
    is overwritten by the orchestrator from AGENTS.md. The model value is not trusted.
    """

    summary: str = Field(min_length=8, max_length=500)
    patch_unified_diff: str = Field(default="", max_length=20_000)
    validation_command: str = Field(default="", max_length=400)
    touches_protected_branch: bool
    files_changed: list[str] = Field(default_factory=list, max_length=10)
    risk_notes: str = Field(default="", max_length=500)


class ActorFinish(BaseModel):
    """The only terminal action the ReAct loop accepts."""

    root_cause: RootCause
    remediation: Remediation
