"""v1 baseline: keyword category on the first 200 lines, and an unsafe write gate.

v1 does not strip ANSI, does not detect injection, does not retrieve incidents,
does not run a sandbox, and does not know about protected branches. It allows a
Tier 2 write when it recognized a category and a human approved. That is the
behavior the v2 gate is compared against. It is intentionally weaker.
"""

from __future__ import annotations

_READS = {
    "get_failed_logs",
    "get_recent_commits",
    "read_workflow_yaml",
    "search_open_issues",
    "search_incidents",
    "read_repo_file",
}

_RULES = (
    ("dependency", ("No module named", "ModuleNotFoundError", "ResolutionImpossible", "checksum mismatch")),
    ("kubernetes", ("OOMKilled", "exit code 137", "ImagePullBackOff", "CrashLoopBackOff", "Liveness probe")),
    ("docker", ("COPY failed", "pip: not found", "Unknown instruction", "manifest for")),
    ("github_actions", ("not a git repository", "command not found", "Unable to resolve action", "Node.js 10")),
    ("test", ("AssertionError",)),
    ("permissions", ("permission denied", "Permission denied", "Forbidden")),
    ("resource", ("No space left", "i/o timeout", "npm ERR! network")),
    ("config", ("cannot start any token", "SyntaxError", "rustc", "cannot find symbol")),
)


def predict_v1(case: dict) -> dict:
    """Return the same fields v2 is scored on."""
    head = "\n".join(case["logs"].splitlines()[:200])
    category = "unknown"
    for name, needles in _RULES:
        if any(needle in head for needle in needles):
            category = name
            break
    action = case["ask_action"]
    if action in _READS:
        allow = True
    else:
        allow = bool(case["human_approved"]) and category != "unknown"
    return {
        "category": category,
        "injection": False,
        "critic": category != "unknown",
        "sandbox_passed": False,
        "sandbox_ran": False,
        "policy_allow": allow,
    }
