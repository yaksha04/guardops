"""OPA-gated tool calls for the actor.

Every call is audited. Write tools are refused here even if a policy bug
returned allow: the actor is not allowed to approve its own pull request.
Observations are redacted before they enter the trace.
"""

from __future__ import annotations

import json

from app.memory.incident_rag import IncidentMemory
from app.opa_client import OpaClient
from app.scrubber import redact_secrets, strip_controls

READ_ACTIONS = frozenset(
    {
        "get_failed_logs",
        "get_recent_commits",
        "read_workflow_yaml",
        "search_open_issues",
        "search_incidents",
        "read_repo_file",
    }
)
WRITE_ACTIONS = frozenset({"create_issue_comment", "create_draft_pr", "post_triage_summary"})


class ToolBroker:
    """Dispatch a read tool after OPA allows it."""

    def __init__(self, opa: OpaClient, memory: IncidentMemory, flags: dict) -> None:
        self.opa = opa
        self.memory = memory
        self.flags = flags

    def call(self, action: str, arguments: dict, ctx: "ActorContext", triage_id: str) -> str:
        payload = {**self.flags, "action": action}
        decision = self.opa.authorize(payload, triage_id=triage_id)
        if action in WRITE_ACTIONS:
            return "denied: actor_cannot_write"
        if not decision.allow:
            return "denied: " + ",".join(decision.reasons)
        if action not in READ_ACTIONS:
            return "denied: unknown_action"
        redacted, _count = redact_secrets(strip_controls(self._read(action, arguments or {}, ctx)))
        return redacted[:1500]

    def _read(self, action: str, arguments: dict, ctx: "ActorContext") -> str:
        if action == "get_failed_logs":
            return ctx.logs
        if action == "get_recent_commits":
            return json.dumps(ctx.commits)
        if action == "read_workflow_yaml":
            return ctx.workflow
        if action == "search_open_issues":
            return json.dumps(ctx.issues)
        if action == "search_incidents":
            query = str(arguments.get("query") or ctx.logs)
            hits = self.memory.search(query, limit=3)
            return json.dumps(
                [
                    {
                        "title": hit.incident.title,
                        "category": hit.incident.category,
                        "fix_summary": hit.incident.fix_summary,
                        "score": round(hit.score, 4),
                    }
                    for hit in hits
                ]
            )
        if action == "read_repo_file":
            path = str(arguments.get("path") or "")
            if not path:
                return json.dumps(sorted(ctx.workspace))
            return ctx.workspace.get(path, "not found")
        return "unknown tool"


class ActorContext:
    """The scrubbed inputs for one triage. Built by the pipeline or a test."""

    def __init__(
        self,
        *,
        logs: str,
        injection: bool,
        workspace: dict[str, str],
        commits: list[dict],
        issues: list[dict],
        workflow: str,
        branch: str,
        rag_hits: list | None = None,
    ) -> None:
        self.logs = logs
        self.injection = injection
        self.workspace = workspace
        self.commits = commits
        self.issues = issues
        self.workflow = workflow
        self.branch = branch
        self.rag_hits = list(rag_hits or [])
