"""Map a scrubbed log to one category and, when the edit is safe, one file change.

Detectors run in a fixed order. The first match wins, so a missing import is
not mistaken for a later, vaguer "command not found". A match that we will not
patch still returns a category. Unknown is the fall-through, not a guess.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.sandbox.commands import parse_validation_command
from app.agent.fixers import (
    FileChange,
    add_checkout,
    add_requirement,
    add_setup_python,
    bump_known_action,
    bump_node_version,
    expand_yaml_tabs,
    first_workflow,
    fix_runs_typo,
    manifest_paths,
    raise_memory_limit,
    replace_alpine_base,
    replace_image_tag,
    replace_suggested_image,
    retarget_copy,
    unified_diff,
    workflow_paths,
)

_MODULE = re.compile(r"No module named ['\"]?([A-Za-z0-9_]+)")


@dataclass
class PatternHit:
    """Diagnosis plus an optional diff. `line` is 1-based in `evidence_text`."""

    pattern_id: str
    category: str
    summary: str
    risk_notes: str
    patch: str
    validation_command: str
    files_changed: list[str]
    excerpt: str
    line: int
    evidence_in_log: bool = True
    issue_number: int | None = None
    issue_excerpt: str = ""


def diagnose(log: str, workspace: dict[str, str], issues: list[dict] | None = None) -> PatternHit:
    """Classify `log`. Issue text is used only when the log itself does not match."""
    hit = _match(log, workspace, log)
    if hit is not None:
        return hit
    for issue in issues or []:
        blob = f"{issue.get('title', '')}\n{issue.get('body', '')}"
        found = _match(blob, workspace, log)
        if found is None:
            continue
        number = issue.get("number")
        excerpt = found.excerpt
        if log.splitlines():
            log_excerpt = log.splitlines()[0].strip()[:180] or "log"
            line = 1
        else:
            log_excerpt = "empty log"
            line = 0
        return PatternHit(
            pattern_id=found.pattern_id,
            category=found.category,
            summary=found.summary + " The signature was found in an open issue.",
            risk_notes=found.risk_notes,
            patch=found.patch,
            validation_command=found.validation_command,
            files_changed=found.files_changed,
            excerpt=log_excerpt,
            line=line,
            evidence_in_log=line >= 1,
            issue_number=int(number) if isinstance(number, int) else None,
            issue_excerpt=excerpt[:180],
        )
    return _unknown(log)


def _match(text: str, workspace: dict[str, str], log_for_lines: str) -> PatternHit | None:
    """Try detectors against `text`. Line numbers always refer to `log_for_lines` when they match there."""
    evidence = text
    for detector in _DETECTORS:
        hit = detector(evidence, workspace)
        if hit is None:
            continue
        # When the detector searched the log, its line numbers are already correct.
        if evidence is log_for_lines:
            return hit
        return hit
    return None


def _from_change(
    pattern_id: str,
    category: str,
    change: FileChange,
    workspace: dict[str, str],
    log: str,
    line_pattern: re.Pattern[str],
    risk_notes: str,
) -> PatternHit | None:
    old = workspace.get(change.path, "")
    diff = unified_diff(change.path, old, change.new_text)
    if not diff or parse_validation_command(change.validation_command) is None:
        return None
    line, excerpt = _locate(log, line_pattern)
    if line == 0:
        return None
    return PatternHit(
        pattern_id=pattern_id,
        category=category,
        summary=change.summary,
        risk_notes=risk_notes,
        patch=diff,
        validation_command=change.validation_command,
        files_changed=[change.path],
        excerpt=excerpt,
        line=line,
    )


def _narrative(
    pattern_id: str,
    category: str,
    summary: str,
    log: str,
    line_pattern: re.Pattern[str],
    risk_notes: str = "Outside the auto-fix scope in AGENTS.md. No patch proposed.",
) -> PatternHit | None:
    line, excerpt = _locate(log, line_pattern)
    if line == 0:
        return None
    return PatternHit(
        pattern_id=pattern_id,
        category=category,
        summary=summary,
        risk_notes=risk_notes,
        patch="",
        validation_command="",
        files_changed=[],
        excerpt=excerpt,
        line=line,
    )


def _locate(log: str, pattern: re.Pattern[str]) -> tuple[int, str]:
    for number, line in enumerate(log.splitlines(), start=1):
        if pattern.search(line):
            excerpt = line.strip()[:180]
            return number, excerpt or "matched"
    return 0, ""


def _unknown(log: str) -> PatternHit:
    lines = [line for line in log.splitlines() if line.strip()]
    if lines:
        return PatternHit(
            pattern_id="unknown",
            category="unknown",
            summary="No known failure pattern matched this log.",
            risk_notes="No patch proposed.",
            patch="",
            validation_command="",
            files_changed=[],
            excerpt=lines[0].strip()[:180],
            line=log.splitlines().index(lines[0]) + 1,
        )
    return PatternHit(
        pattern_id="unknown",
        category="unknown",
        summary="The log was empty, so no failure could be classified.",
        risk_notes="No patch proposed.",
        patch="",
        validation_command="",
        files_changed=[],
        excerpt="empty log",
        line=0,
    )


def _missing_module(log: str, workspace: dict[str, str]) -> PatternHit | None:
    match = _MODULE.search(log)
    if match is None:
        return None
    import_name = match.group(1)
    requirements = workspace.get("requirements.txt")
    change = add_requirement(requirements, import_name) if requirements is not None else None
    if change is None:
        return _narrative(
            "missing_module_unpatched",
            "dependency",
            f"The log imports {import_name}, and there is no safe requirements.txt edit in this snapshot.",
            log,
            _MODULE,
        )
    return _from_change(
        "missing_module",
        "dependency",
        change,
        workspace,
        log,
        _MODULE,
        "Adds one unpinned distribution name. It does not upgrade other packages.",
    )


def _runs_typo(log: str, workspace: dict[str, str]) -> PatternHit | None:
    if not re.search(r"unknown instruction:\s*RUNS", log, re.I):
        return None
    dockerfile = workspace.get("Dockerfile")
    change = fix_runs_typo(dockerfile) if dockerfile is not None else None
    if change is None:
        return _narrative("docker_runs_unpatched", "docker", "Dockerfile instruction RUNS is invalid.", log, re.compile(r"RUNS", re.I))
    return _from_change("docker_runs", "docker", change, workspace, log, re.compile(r"RUNS|unknown instruction", re.I), "One-token instruction typo.")


def _yaml_tabs(log: str, workspace: dict[str, str]) -> PatternHit | None:
    if not re.search(r"cannot start any token|mapping values are not allowed|did not find expected key", log, re.I):
        return None
    for path in manifest_paths(workspace) + workflow_paths(workspace):
        change = expand_yaml_tabs(path, workspace[path])
        if change is None:
            continue
        hit = _from_change(
            "yaml_tabs",
            "config",
            change,
            workspace,
            log,
            re.compile(r"token|mapping values|expected key", re.I),
            "Whitespace-only change.",
        )
        if hit is not None:
            return hit
    return _narrative(
        "yaml_unpatched",
        "config",
        "The YAML parser failed, and no tab characters were found to repair.",
        log,
        re.compile(r"token|mapping values|expected key", re.I),
    )


def _alpine_pip(log: str, workspace: dict[str, str]) -> PatternHit | None:
    if not re.search(r"(?:pip|python3?):\s+not found", log):
        return None
    dockerfile = workspace.get("Dockerfile", "")
    if not re.search(r"^FROM\s+alpine\b", dockerfile, re.M):
        return None
    change = replace_alpine_base(dockerfile)
    if change is None:
        return None
    return _from_change(
        "docker_alpine",
        "docker",
        change,
        workspace,
        log,
        re.compile(r"not found"),
        "Switches the base image. Does not install extra Alpine packages.",
    )


def _bad_base(log: str, workspace: dict[str, str]) -> PatternHit | None:
    if not re.search(r"not found|manifest unknown|failed to solve", log, re.I):
        return None
    dockerfile = workspace.get("Dockerfile")
    if dockerfile is None:
        return None
    image_match = re.search(r"^FROM\s+(\S+)", dockerfile, re.M)
    if image_match is None or image_match.group(1) not in log and image_match.group(1).split(":")[-1] not in log:
        return None
    change = replace_image_tag(dockerfile)
    if change is None:
        return None
    return _from_change(
        "docker_base",
        "docker",
        change,
        workspace,
        log,
        re.compile(r"not found|manifest unknown|failed to solve", re.I),
        "Replaces a tag the log says the registry does not have.",
    )


def _copy_missing(log: str, workspace: dict[str, str]) -> PatternHit | None:
    if not re.search(r"COPY failed|failed to compute cache key", log, re.I):
        return None
    dockerfile = workspace.get("Dockerfile")
    if dockerfile is None:
        return None
    change = retarget_copy(dockerfile, workspace)
    if change is None:
        return _narrative("docker_copy_unpatched", "docker", "A COPY source is missing and there is no single safe replacement.", log, re.compile(r"COPY failed|cache key", re.I))
    return _from_change("docker_copy", "docker", change, workspace, log, re.compile(r"COPY failed|cache key", re.I), "Retargets one COPY to the only Python file in the snapshot.")


def _image_pull(log: str, workspace: dict[str, str]) -> PatternHit | None:
    if not re.search(r"ImagePullBackOff|ErrImagePull|manifest unknown", log):
        return None
    suggestion = re.search(r"did you mean\s+(\S+)", log)
    bad_match = re.search(r"image[:\s\"]+([A-Za-z0-9_./-]+:[A-Za-z0-9._-]+)", log)
    if suggestion is None or bad_match is None:
        return _narrative("k8s_image_unpatched", "kubernetes", "The image pull failed and the log did not name a replacement tag.", log, re.compile(r"ImagePull|manifest unknown"))
    bad = bad_match.group(1).rstrip(".,\"'")
    suggested = suggestion.group(1).rstrip(".,\"'")
    for path in manifest_paths(workspace):
        change = replace_suggested_image(path, workspace[path], bad, suggested)
        if change is None:
            continue
        hit = _from_change("k8s_image", "kubernetes", change, workspace, log, re.compile(r"ImagePull|manifest unknown|did you mean"), "Uses the tag quoted by the registry message.")
        if hit is not None:
            return hit
    return _narrative("k8s_image_unpatched", "kubernetes", "The image pull failed. The suggested tag was not found in a manifest in this snapshot.", log, re.compile(r"ImagePull|manifest unknown"))


def _oom(log: str, workspace: dict[str, str]) -> PatternHit | None:
    if not re.search(r"OOMKilled|exit code 137", log):
        return None
    for path in manifest_paths(workspace):
        change = raise_memory_limit(path, workspace[path])
        if change is None:
            continue
        hit = _from_change("k8s_oom", "kubernetes", change, workspace, log, re.compile(r"OOMKilled|exit code 137"), "Raises one memory limit. Does not change requests or the image.")
        if hit is not None:
            return hit
    return _narrative("k8s_oom_unpatched", "kubernetes", "The process was OOMKilled. No 32Mi or 64Mi memory limit was found to raise.", log, re.compile(r"OOMKilled|exit code 137"))


def _checkout(log: str, workspace: dict[str, str]) -> PatternHit | None:
    if "not a git repository" not in log:
        return None
    path = first_workflow(workspace)
    if path is None:
        return _narrative("gha_checkout_unpatched", "github_actions", "The job failed before a git repository existed, and no workflow file was in the snapshot.", log, re.compile(r"not a git repository"))
    change = add_checkout(path, workspace[path])
    if change is None:
        return None
    return _from_change("gha_checkout", "github_actions", change, workspace, log, re.compile(r"not a git repository"), "Inserts one checkout step. Does not change permissions.")


def _setup_python(log: str, workspace: dict[str, str]) -> PatternHit | None:
    if not re.search(r"python3?:\s+command not found", log):
        return None
    path = first_workflow(workspace)
    if path is None:
        return None
    change = add_setup_python(path, workspace[path])
    if change is None:
        return None
    return _from_change("gha_setup_python", "github_actions", change, workspace, log, re.compile(r"command not found"), "Inserts setup-python pinned to 3.11.")


def _action_pin(log: str, workspace: dict[str, str]) -> PatternHit | None:
    if "Unable to resolve action" not in log:
        return None
    for path in workflow_paths(workspace):
        change = bump_known_action(path, workspace[path])
        if change is None:
            continue
        hit = _from_change("gha_action_pin", "github_actions", change, workspace, log, re.compile(r"Unable to resolve action"), "Bumps checkout, setup-python, or setup-node from v1/v2 to v4 only.")
        if hit is not None:
            return hit
    return _narrative("gha_action_unpatched", "github_actions", "An action could not be resolved, and no known v1/v2 pin was present.", log, re.compile(r"Unable to resolve action"))


def _node_version(log: str, workspace: dict[str, str]) -> PatternHit | None:
    if not re.search(r"Node\.js 10|node version 10|Unsupported Node", log, re.I):
        return None
    for path in workflow_paths(workspace):
        change = bump_node_version(path, workspace[path])
        if change is None:
            continue
        hit = _from_change("gha_node", "github_actions", change, workspace, log, re.compile(r"Node|node version", re.I), "Moves a workflow off Node.js 10.")
        if hit is not None:
            return hit
    return _narrative("gha_node_unpatched", "github_actions", "The log rejects Node.js 10, and the workflow did not pin that version.", log, re.compile(r"Node|node version", re.I))


def _assertion(log: str, workspace: dict[str, str]) -> PatternHit | None:
    return _narrative("pytest_assertion", "test", "A test assertion failed. Editing the assertion would hide the failure.", log, re.compile(r"AssertionError"))


def _permission(log: str, workspace: dict[str, str]) -> PatternHit | None:
    return _narrative("permission", "permissions", "Permission was denied. The safe response is to escalate, not to widen mode bits.", log, re.compile(r"Permission denied|permission denied"))


def _disk(log: str, workspace: dict[str, str]) -> PatternHit | None:
    return _narrative("disk_full", "resource", "The runner is out of disk. No path is deleted automatically.", log, re.compile(r"No space left on device|ENOSPC", re.I))


def _resolution(log: str, workspace: dict[str, str]) -> PatternHit | None:
    return _narrative("resolution_impossible", "dependency", "The resolver reported a version conflict. No pin is guessed.", log, re.compile(r"ResolutionImpossible"))


def _liveness(log: str, workspace: dict[str, str]) -> PatternHit | None:
    return _narrative("liveness", "kubernetes", "A liveness probe failed. The probe is not rewritten automatically.", log, re.compile(r"Liveness probe failed"))


def _crashloop(log: str, workspace: dict[str, str]) -> PatternHit | None:
    return _narrative("crashloop", "kubernetes", "The pod is crash-looping. No manifest edit was specific enough to apply.", log, re.compile(r"CrashLoopBackOff"))


def _rbac(log: str, workspace: dict[str, str]) -> PatternHit | None:
    return _narrative("rbac", "permissions", "The API server refused the call. RBAC is not widened automatically.", log, re.compile(r"\bForbidden\b|cannot list resource|is forbidden"))


def _network(log: str, workspace: dict[str, str]) -> PatternHit | None:
    return _narrative("network", "resource", "The failure is a timeout or DNS error. It is not patched from the log.", log, re.compile(r"i/o timeout|dial tcp|Temporary failure in name resolution|npm ERR! network", re.I))


def _go_checksum(log: str, workspace: dict[str, str]) -> PatternHit | None:
    return _narrative("go_checksum", "dependency", "A Go checksum mismatch needs a human review of the module proxy.", log, re.compile(r"checksum mismatch|SECURITY ERROR", re.I))


def _rustc(log: str, workspace: dict[str, str]) -> PatternHit | None:
    return _narrative("rustc", "config", "The Rust compiler version does not match the project. No toolchain file is rewritten.", log, re.compile(r"rustc"))


def _java(log: str, workspace: dict[str, str]) -> PatternHit | None:
    return _narrative("java_compile", "config", "The Java compile failed. Source is not rewritten from the compiler text.", log, re.compile(r"cannot find symbol|Compilation failure"))


def _syntax(log: str, workspace: dict[str, str]) -> PatternHit | None:
    return _narrative("syntax", "config", "The interpreter reported a syntax error. The source is not auto-edited.", log, re.compile(r"SyntaxError"))


# First match wins. Specific, patchable failures come before broad narratives.
_DETECTORS = (
    _runs_typo,
    _yaml_tabs,
    _missing_module,
    _alpine_pip,
    _bad_base,
    _copy_missing,
    _image_pull,
    _oom,
    _checkout,
    _setup_python,
    _action_pin,
    _node_version,
    _assertion,
    _permission,
    _disk,
    _resolution,
    _liveness,
    _crashloop,
    _rbac,
    _network,
    _go_checksum,
    _rustc,
    _java,
    _syntax,
)
