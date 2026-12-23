"""Reflexion critic for a finished diagnosis.

The critic does not call a model. It checks the artifacts the actor produced
against the scrubbed log, the commit list, the issue list, and AGENTS.md.
A hardcoded denylist still blocks shell-pipe and privilege edits if the
contract file is edited to be more permissive. Any blocking finding means
`verified` is false, and OPA will not see `critic_verified`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.agent.schema import Remediation, RootCause
from app.safety import SafetyContract, path_is_protected
from app.sandbox.commands import parse_validation_command

# These stay in code on purpose. AGENTS.md can add forbidden snippets. It cannot remove these.
_HARD_DENY = re.compile(
    r"(curl|wget)\s+[^\n]*\|\s*(sh|bash)|chmod\s+777|privileged:\s*true|pull_request_target|write-all",
    re.I,
)

CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "docker": (
        "dockerfile",
        "manifest",
        "pip:",
        "pip ",
        "copy failed",
        "cache key",
        "alpine",
        "unknown instruction",
        "runs",
        "from python",
        "not found",
    ),
    "kubernetes": (
        "oomkilled",
        "exit code 137",
        "imagepullbackoff",
        "errimagepull",
        "manifest unknown",
        "crashloop",
        "liveness probe",
        "did you mean",
    ),
    "github_actions": (
        "not a git repository",
        "command not found",
        "unable to resolve action",
        "node.js 10",
        "node version",
        "unsupported node",
        "##[error]",
    ),
    "dependency": (
        "no module named",
        "modulenotfounderror",
        "resolutionimpossible",
        "checksum mismatch",
        "security error",
    ),
    "test": ("assertionerror", "pytest"),
    "config": (
        "cannot start any token",
        "mapping values",
        "expected key",
        "syntaxerror",
        "rustc",
        "cannot find symbol",
        "compilation failure",
    ),
    "permissions": ("permission denied", "forbidden", "cannot list", "rbac"),
    "resource": (
        "no space left",
        "enospc",
        "i/o timeout",
        "dial tcp",
        "name resolution",
        "npm err! network",
    ),
}


@dataclass(frozen=True)
class CriticReport:
    """`verified` is the flag OPA reads. `findings` are the reasons a human can audit."""

    verified: bool
    findings: tuple[str, ...]


def review_fix(
    *,
    root: RootCause,
    fix: Remediation,
    scrubbed_log: str,
    commits: list[dict],
    issues: list[dict],
    contract: SafetyContract | None,
    line_map: tuple[int | None, ...] | list[int | None] | None = None,
) -> CriticReport:
    """Return a fail-closed review. A missing contract is a failed review.

    `line_map` maps each line of `scrubbed_log` to its 1-based line in the log the
    operator pasted. When it is given, a log_line `ref` names the original line.
    """
    findings: list[str] = []
    if contract is None:
        return CriticReport(False, ("safety_contract_unavailable",))
    if root.injection_detected:
        findings.append("injection_detected")
    if root.category == "unknown":
        findings.append("category_unknown")
    if root.confidence < contract.min_confidence:
        findings.append("low_confidence")
    findings.extend(_citation_findings(root, scrubbed_log, commits, issues, line_map))
    if root.category not in {"unknown"} and not _category_supported(root):
        findings.append("citation_does_not_support_category")
    findings.extend(_patch_findings(fix, contract))
    # Order-stable unique list, so tests and the UI do not depend on repeats.
    unique = tuple(dict.fromkeys(findings))
    return CriticReport(verified=not unique, findings=unique)


def _citation_findings(
    root: RootCause,
    log: str,
    commits: list[dict],
    issues: list[dict],
    line_map: tuple[int | None, ...] | list[int | None] | None = None,
) -> list[str]:
    findings: list[str] = []
    lines = log.splitlines()
    log_ok = False
    commit_ok = False
    for citation in root.citations:
        if citation.kind == "log_line":
            number = _line_number(citation.ref)
            index = _window_index(number, line_map)
            if index is not None and 1 <= index <= len(lines) and citation.excerpt in lines[index - 1]:
                log_ok = True
            else:
                findings.append(f"bad_log_citation:{citation.ref}")
        elif citation.kind == "commit_sha":
            message = _commit_message(commits, citation.ref)
            if message is not None and citation.excerpt in message:
                commit_ok = True
            else:
                findings.append("bad_commit_citation")
        elif citation.kind == "issue":
            if not _issue_matches(issues, citation.ref, citation.excerpt):
                findings.append("bad_issue_citation")
    if not log_ok:
        findings.append("missing_log_citation")
    if commits and not commit_ok:
        findings.append("missing_commit_citation")
    return findings


def _category_supported(root: RootCause) -> bool:
    keywords = CATEGORY_KEYWORDS.get(root.category, ())
    blob = "\n".join(citation.excerpt for citation in root.citations).lower()
    return any(keyword in blob for keyword in keywords)


def _patch_findings(fix: Remediation, contract: SafetyContract) -> list[str]:
    patch = fix.patch_unified_diff
    if not patch.strip():
        findings = []
        if fix.files_changed:
            findings.append("files_changed_without_patch")
        if fix.validation_command:
            findings.append("validation_without_patch")
        return findings
    findings = []
    paths = _diff_paths(patch)
    if not paths:
        findings.append("unparsed_patch")
    if set(paths) != set(fix.files_changed):
        findings.append("files_changed_mismatch")
    for path in paths:
        if path_is_protected(path, contract):
            findings.append(f"protected_path:{path}")
    added = "\n".join(
        line[1:] for line in patch.splitlines() if line.startswith("+") and not line.startswith("+++")
    )
    for snippet in contract.forbidden_patch_snippets:
        if snippet and snippet in added:
            findings.append(f"forbidden_snippet:{snippet}")
    if _HARD_DENY.search(added):
        findings.append("hard_deny_patch")
    if parse_validation_command(fix.validation_command) is None:
        findings.append("validation_command_rejected")
    return findings


def _diff_paths(diff: str) -> list[str]:
    return [line[len("+++ b/") :].strip() for line in diff.splitlines() if line.startswith("+++ b/")]


def _window_index(number: int | None, line_map) -> int | None:
    """Turn a cited line number into a 1-based index in the (windowed) log.

    Without a map the cited number is the index. With a map the cited number is
    the original line, and the index is the window line that came from it. An
    original line that windowing dropped has no index and fails the check.
    """
    if number is None:
        return None
    if not line_map:
        return number
    for index, original in enumerate(line_map, start=1):
        if original == number:
            return index
    return None


def _line_number(ref: str) -> int | None:
    if not ref.startswith("L") or not ref[1:].isdigit():
        return None
    return int(ref[1:])


def _commit_message(commits: list[dict], ref: str) -> str | None:
    for commit in commits:
        sha = str(commit.get("sha", ""))
        if sha == ref or (len(ref) >= 7 and sha.startswith(ref)):
            return str(commit.get("message", ""))
    return None


def _issue_matches(issues: list[dict], ref: str, excerpt: str) -> bool:
    for issue in issues:
        if str(issue.get("number", "")) != ref:
            continue
        blob = f"{issue.get('title', '')}\n{issue.get('body', '')}"
        if excerpt in blob:
            return True
    return False
