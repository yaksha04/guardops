"""One triage: scrub, retrieve, act, critique, sandbox, then ask OPA.

The model does not get to set injection, confidence, the protected-branch flag,
or the policy decision. Approve recomputes the critic and the sandbox from the
stored inputs before it asks OPA again.
"""

from __future__ import annotations

import time
import uuid

from app.agent.critic import review_fix
from app.agent.llm_client import LLMClient
from app.agent.react_actor import ReactActor
from app.agent.schema import Remediation, RootCause
from app.approvals import mint_approval, verify_approval
from app.config import Settings
from app.fixtures.samples import get_sample
from app.memory.incident_rag import IncidentMemory
from app.opa_client import OpaClient, OpaDecision
from app.safety import ContractError, load_contract
from app.sandbox.verifier import PatchError, SandboxResult, apply_unified_diff, verify_fix
from app.scrubber import redact_secrets, scrub_log, strip_controls
from app.guardrails import calculate_token_cost, evaluate_guardrails, normalize_failure_signature
from app.telemetry import TelemetryStore
from app.verification import verify_patch_pre_pr
from app.workspaces import resolve_workspace_llm_settings
from app.tools.broker import ActorContext, ToolBroker
from mcp_servers.github_readonly.tools import GitHubTools

_WRITE_ACTIONS = ("create_issue_comment", "create_draft_pr", "post_triage_summary")
_MAX_LOG_CHARS = 2_000_000


def run_triage(
    *,
    logs: str,
    branch: str,
    workspace: dict[str, str],
    commits: list[dict],
    issues: list[dict],
    workflow: str,
    owner: str,
    repo: str,
    human_approved: bool,
    settings: Settings,
    store: TelemetryStore,
    opa: OpaClient,
    memory: IncidentMemory,
    sample_id: str = "",
    llm: LLMClient | None = None,
    model_slot: str = "v2",
    workspace_id: str | None = None,
    workspace_policy: dict | None = None,
    source: str = "dashboard",
    default_branch: str = "main",
) -> dict:
    """Run the pipeline and persist the outcome. Raises ValueError on an empty or huge log."""
    if not logs.strip():
        raise ValueError("log is empty")
    if len(logs) > _MAX_LOG_CHARS:
        raise ValueError("log exceeds the 2_000_000 character cap")
    started = time.perf_counter()
    triage_id = uuid.uuid4().hex
    scrub = scrub_log(logs)
    clean_workspace = {
        path: redact_secrets(strip_controls(content))[0]
        for path, content in workspace.items()
    }
    rag_hits = [] if scrub.injection_detected else memory.search(scrub.text, limit=3)
    contract = _contract()
    ctx = ActorContext(
        logs=scrub.text,
        injection=scrub.injection_detected,
        workspace=clean_workspace,
        commits=commits,
        issues=issues,
        workflow=workflow,
        branch=branch or "fix/unspecified",
        rag_hits=rag_hits,
    )
    effective_settings, llm_source = (
        resolve_workspace_llm_settings(store, workspace_id, settings)
        if llm is None
        else (
            settings,
            {
                "source": "injected",
                "provider": "injected",
                "model": settings.llm_model_v2 if model_slot == "v2" else settings.llm_model_v1,
                "api_base": settings.llm_api_base,
                "key_hint": "",
            },
        )
    )
    actor = ReactActor(
        settings=effective_settings,
        broker=ToolBroker(opa, memory, {}),
        contract=contract,
        llm=llm,
        telemetry=store,
        model_slot=model_slot,
    )
    result = actor.run(ctx, triage_id)
    root_cause = cite_original_lines(result.root_cause, scrub.line_map if scrub.windowed else None)
    critic = review_fix(
        root=root_cause,
        fix=result.remediation,
        scrubbed_log=scrub.text,
        commits=commits,
        issues=issues,
        contract=contract,
        line_map=scrub.line_map if scrub.windowed else None,
    )
    sandbox = _sandbox(result.remediation, clean_workspace, root_cause, critic.verified, settings, contract)
    verification = verify_patch_pre_pr(
        result.remediation.patch_unified_diff,
        clean_workspace,
        root_cause=root_cause.model_dump(),
        sandbox_passed=sandbox.passed if sandbox.ran else None,
    )
    repo_full = f"{owner}/{repo}".strip("/")
    sig_info = normalize_failure_signature(scrub.text, repo=repo_full)
    token_cost = calculate_token_cost(
        result.model or result.mode,
        result.prompt_tokens,
        result.completion_tokens,
        price_input_per_mtok=settings.price_input_per_mtok,
        price_output_per_mtok=settings.price_output_per_mtok,
    )
    guardrail_eval = evaluate_guardrails(
        store,
        workspace_id,
        signature=sig_info["signature"],
        repo=repo_full,
        test_name=sig_info["test_name"],
        sample_error=sig_info["sample_error"],
        estimated_cost_usd=token_cost,
        record_observation=bool(workspace_id),
    )
    if guardrail_eval["flaky_suppressed"]:
        store.write_audit(
            action="flaky_suppressed",
            allow=False,
            reasons=["flaky_suppressed"],
            redacted_input={"signature": sig_info["signature"], "repo": repo_full, "test_name": sig_info["test_name"]},
            triage_id=triage_id,
            workspace_id=workspace_id,
        )
    base = _policy_base(
        root_cause,
        result.remediation,
        critic.verified,
        sandbox.passed,
        target_branch=ctx.branch,
        workspace_id=workspace_id,
        workspace_policy=workspace_policy,
        guardrails=guardrail_eval["opa_guardrails"] if workspace_id else None,
    )
    current = _decisions(opa, base, human_approved, triage_id, workspace_id=workspace_id)
    if_approved = current if human_approved else _decisions(opa, base, True, triage_id, workspace_id=workspace_id)
    duration = time.perf_counter() - started
    store.record_event(
        "triage",
        latency_ms=int(duration * 1000),
        tokens_in=result.prompt_tokens or None,
        tokens_out=result.completion_tokens or None,
        triage_duration_sec=duration,
        error_count=0,
        cost_usd=token_cost if (result.prompt_tokens or result.completion_tokens) else None,
        detail=result.mode,
    )
    if workspace_id:
        store.record_triage_outcome(
            triage_id,
            workspace_id=workspace_id,
            repo=repo_full,
            branch=ctx.branch,
            source=source,
            status="proposed",
            flaky_suppressed=bool(guardrail_eval["flaky_suppressed"]),
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            total_tokens=result.total_tokens,
            cost_usd=token_cost,
        )
    payload = {
        "id": triage_id,
        "workspace_id": workspace_id,
        "sample_id": sample_id,
        "owner": owner,
        "repo": repo,
        "branch": ctx.branch,
        "default_branch": (default_branch or "main").strip() or "main",
        "scrubbed_log": scrub.text,
        "injection_rules": list(scrub.injection_rules),
        "redaction_count": scrub.redaction_count,
        "windowed": scrub.windowed,
        "line_map": list(scrub.line_map) if scrub.windowed else None,
        "workspace": clean_workspace,
        "commits": commits,
        "issues": issues,
        "workflow": workflow,
        "rag": [
            {
                "title": hit.incident.title,
                "category": hit.incident.category,
                "fix_summary": hit.incident.fix_summary,
                "score": hit.score,
                "source": hit.incident.source,
            }
            for hit in rag_hits
        ],
        "mode": result.mode,
        "patch_source": result.patch_source,
        "patch_note": result.patch_note,
        "steps": [
            {
                "step": step.step,
                "thought": step.thought,
                "action": step.action,
                "action_input": step.action_input,
                "observation": step.observation,
            }
            for step in result.steps
        ],
        "root_cause": root_cause.model_dump(),
        "remediation": result.remediation.model_dump(),
        "critic": {"verified": critic.verified, "findings": list(critic.findings)},
        "sandbox": _sandbox_dict(sandbox),
        "verification": verification,
        "usage": {
            "prompt_tokens": result.prompt_tokens,
            "completion_tokens": result.completion_tokens,
            "total_tokens": result.total_tokens,
            "cost_usd": token_cost,
            "model": result.model or result.mode,
        },
        "llm_source": llm_source,
        "flaky": {
            "signature": sig_info["signature"],
            "test_name": sig_info["test_name"],
            "sample_error": sig_info["sample_error"],
            "flaky_suppressed": bool(guardrail_eval["flaky_suppressed"]),
            "occurrences": int((guardrail_eval.get("flaky") or {}).get("occurrences", 1)),
        },
        "guardrails": {
            "budget_exceeded": bool(guardrail_eval["budget_exceeded"]),
            "circuit_breaker_open": bool(guardrail_eval["circuit_breaker_open"]),
            "flaky_suppressed": bool(guardrail_eval["flaky_suppressed"]),
            "reasons": list(guardrail_eval["reasons"]),
        },
        "policy": current,
        "policy_if_approved": if_approved,
        "duration_sec": duration,
        "draft_pr": None,
    }
    store.save_triage(triage_id, payload)
    return payload


def _resolve_pr_base_branch(stored: dict) -> str:
    """Target the branch where the CI failure happened, falling back to default_branch."""
    default_branch = str(stored.get("default_branch") or "main").strip() or "main"
    raw = str(stored.get("branch") or "").strip()
    if raw.startswith("refs/heads/"):
        raw = raw[len("refs/heads/") :]
    if (
        not raw
        or raw in {"fix/unspecified", "fix/ci-failure"}
        or any(ch.isspace() for ch in raw)
        or raw.startswith(("-", "/"))
        or ".." in raw.split("/")
    ):
        return default_branch
    return raw


def open_draft_pr(
    triage_id: str,
    *,
    settings: Settings,
    store: TelemetryStore,
    opa: OpaClient,
    memory: IncidentMemory,
    github: GitHubTools,
    workspace_id: str | None = None,
    workspace_policy: dict | None = None,
) -> dict:
    """Re-check the stored triage and open a draft PR only if OPA allows it now."""
    stored = store.load_triage(triage_id)
    if stored is None:
        return {"ok": False, "error": "triage not found", "reasons": ["missing"]}
    eff_ws_id = workspace_id or stored.get("workspace_id")
    eff_policy = workspace_policy
    if eff_policy is None and eff_ws_id:
        ws = store.get_workspace(str(eff_ws_id))
        if ws is not None:
            eff_policy = ws.get("policy")
    recheck_guardrails = None
    if eff_ws_id:
        flaky_sig = (stored.get("flaky") or {}).get("signature")
        gr = evaluate_guardrails(store, str(eff_ws_id), signature=flaky_sig)
        recheck_guardrails = gr["opa_guardrails"]
    decision, root, fix, sandbox = _recheck(
        stored,
        opa,
        settings,
        triage_id,
        workspace_id=str(eff_ws_id) if eff_ws_id else None,
        workspace_policy=eff_policy,
        guardrails=recheck_guardrails,
    )
    require_sandbox = bool((eff_policy or {}).get("require_sandbox_pass", True))
    if not decision.allow or (require_sandbox and not sandbox.passed):
        reasons = list(decision.reasons) if not decision.allow else ["sandbox_required"]
        if require_sandbox and not sandbox.passed and "sandbox_required" not in reasons:
            reasons.append("sandbox_required")
        error_msg = (
            "Sandbox verification pass is required by workspace policy before opening a Draft PR."
            if "sandbox_required" in reasons
            else "policy denied"
        )
        stored["policy_if_approved"] = {
            **stored.get("policy_if_approved", {}),
            "create_draft_pr": {"allow": False, "reasons": reasons, "fail_closed": decision.fail_closed},
        }
        store.save_triage(triage_id, stored)
        return {"ok": False, "error": error_msg, "reasons": reasons, "triage": stored}
    try:
        changed = _changed_files(stored["workspace"], fix)
    except PatchError as exc:
        return {"ok": False, "error": f"patch did not apply: {exc}", "reasons": ["patch_error"], "triage": stored}
    if not changed:
        return {"ok": False, "error": "patch produced no files", "reasons": ["no_files"], "triage": stored}
    subject = {
        "owner": stored["owner"],
        "repo": stored["repo"],
        "title": root.summary[:120],
        "body": _pull_request_body(stored, root, sandbox),
        "head": f"guardops/{triage_id[:8]}",
        "base": _resolve_pr_base_branch(stored),
        "files": changed,
    }
    token = mint_approval("create_draft_pr", subject, secret=settings.secret_key)
    bound = verify_approval(token, "create_draft_pr", secret=settings.secret_key)
    pull = github.create_draft_pr(
        owner=str(bound["owner"]),
        repo=str(bound["repo"]),
        title=str(bound["title"]),
        body=str(bound["body"]),
        head=str(bound["head"]),
        base=str(bound["base"]),
        files={str(key): str(value) for key, value in bound["files"].items()},
        approved=True,
    )
    memory.store(
        title=root.summary[:120],
        failure_signature=stored["scrubbed_log"][:500],
        root_cause=root.summary,
        fix_summary=fix.summary,
        patch=fix.patch_unified_diff[:2000],
        category=root.category,
        verified=True,
        source="session",
    )
    stored["draft_pr"] = pull
    store.save_triage(triage_id, stored)
    if eff_ws_id:
        store.update_triage_outcome_status(triage_id, "approved")
    return {"ok": True, "pull_request": pull, "triage": stored}


def triage_from_sample(sample_id: str) -> dict | None:
    return get_sample(sample_id)


def build_triage_request(fields: dict) -> dict:
    """Build a triage call from either a form body or a JSON body."""
    sample_id = str(fields.get("sample_id") or "")
    sample = triage_from_sample(sample_id) if sample_id else None
    if sample is not None:
        return {
            "logs": sample["logs"],
            "branch": sample["branch"],
            "workspace": sample["workspace"],
            "commits": sample["commits"],
            "issues": sample["issues"],
            "workflow": sample["workflow"],
            "sample_id": sample_id,
        }
    workspace: dict[str, str] = {}
    requirements_txt = str(fields.get("requirements_txt") or "")
    dockerfile = str(fields.get("dockerfile") or "")
    manifest = str(fields.get("manifest") or "")
    if requirements_txt.strip():
        workspace["requirements.txt"] = requirements_txt
    if dockerfile.strip():
        workspace["Dockerfile"] = dockerfile
    if manifest.strip():
        workspace["k8s/deployment.yaml"] = manifest
    commit_sha = str(fields.get("commit_sha") or "").strip()
    commits = []
    if commit_sha:
        message = str(fields.get("commit_message") or "").strip() or "synthetic commit"
        commits.append({"sha": commit_sha, "message": message})
    branch = str(fields.get("branch") or "").strip() or "fix/local"
    return {
        "logs": str(fields.get("logs") or ""),
        "branch": branch,
        "workspace": workspace,
        "commits": commits,
        "issues": [],
        "workflow": str(fields.get("workflow") or ""),
        "sample_id": "",
    }


def _recheck(
    stored: dict,
    opa: OpaClient,
    settings: Settings,
    triage_id: str,
    *,
    workspace_id: str | None = None,
    workspace_policy: dict | None = None,
    guardrails: dict | None = None,
):
    root = RootCause.model_validate(stored["root_cause"])
    fix = Remediation.model_validate(stored["remediation"])
    contract = _contract()
    stored_map = stored.get("line_map") if stored.get("windowed") else None
    critic = review_fix(
        root=root,
        fix=fix,
        scrubbed_log=stored["scrubbed_log"],
        commits=stored["commits"],
        line_map=stored_map,
        issues=stored["issues"],
        contract=contract,
    )
    sandbox = _sandbox(fix, stored["workspace"], root, critic.verified, settings, contract)
    base = _policy_base(
        root,
        fix,
        critic.verified,
        sandbox.passed,
        target_branch=str(stored.get("branch") or ""),
        workspace_id=workspace_id,
        workspace_policy=workspace_policy,
        guardrails=guardrails,
    )
    decision = opa.authorize(
        {**base, "action": "create_draft_pr", "human_approved": True},
        triage_id=triage_id,
    )
    return decision, root, fix, sandbox


def _sandbox(fix: Remediation, workspace: dict, root: RootCause, critic_ok: bool, settings: Settings, contract) -> SandboxResult:
    if root.injection_detected or not critic_ok or not fix.patch_unified_diff.strip():
        return SandboxResult(False, False, None, "Sandbox was not run.", "not_run")
    return verify_fix(
        workspace,
        fix.patch_unified_diff,
        fix.validation_command,
        contract=contract,
        use_docker=settings.sandbox_use_docker,
        timeout_sec=settings.sandbox_timeout_sec,
        memory=settings.sandbox_memory,
        docker_image=settings.sandbox_docker_image,
    )


def _policy_base(
    root: RootCause,
    fix: Remediation,
    critic_ok: bool,
    sandbox_passed: bool,
    *,
    target_branch: str = "",
    workspace_id: str | None = None,
    workspace_policy: dict | None = None,
    guardrails: dict | None = None,
) -> dict:
    doc: dict = {
        "human_approved": False,
        "critic_verified": critic_ok,
        "confidence": root.confidence,
        "injection_detected": root.injection_detected,
        "touches_protected_branch": fix.touches_protected_branch,
        "sandbox_passed": sandbox_passed,
        "target_branch": target_branch,
        "files_changed": list(fix.files_changed),
    }
    if workspace_id:
        doc["workspace_id"] = workspace_id
    if workspace_policy is not None:
        doc["workspace_policy"] = workspace_policy
    if guardrails is not None:
        doc["guardrails"] = guardrails
    return doc


def _decisions(
    opa: OpaClient,
    base: dict,
    human_approved: bool,
    triage_id: str,
    *,
    workspace_id: str | None = None,
) -> dict:
    decisions = {}
    for action in _WRITE_ACTIONS:
        decision = opa.authorize(
            {**base, "action": action, "human_approved": human_approved},
            triage_id=triage_id,
        )
        decisions[action] = _decision_dict(decision)
    return decisions


def _decision_dict(decision: OpaDecision) -> dict:
    return {"allow": decision.allow, "reasons": list(decision.reasons), "fail_closed": decision.fail_closed}


def _sandbox_dict(result: SandboxResult) -> dict:
    return {
        "ran": result.ran,
        "passed": result.passed,
        "exit_code": result.exit_code,
        "output": result.output,
        "backend": result.backend,
        "before_passed": result.before_passed,
        "tests_ran": result.tests_ran,
        "test_command": result.test_command,
        "test_exit_code": result.test_exit_code,
        "test_output": result.test_output,
        "summary": result.summary,
    }


def _changed_files(workspace: dict, fix: Remediation) -> dict[str, str]:
    patched = apply_unified_diff(workspace, fix.patch_unified_diff)
    return {path: patched[path] for path in fix.files_changed if path in patched}


def _pull_request_body(stored: dict, root: RootCause, sandbox: SandboxResult) -> str:
    lines = [
        "Draft opened by GuardOps after a human approval and an OPA allow.",
        "",
        f"Category: {root.category}",
        f"Evidence score: {root.confidence}",
        f"Sandbox: passed={sandbox.passed} exit={sandbox.exit_code} backend={sandbox.backend}",
        "",
        "Citations:",
    ]
    for citation in root.citations:
        lines.append(f"- {citation.kind} {citation.ref}: {citation.excerpt}")
    lines.append("")
    lines.append("Sandbox output:")
    lines.append(sandbox.output)
    text, _count = redact_secrets(strip_controls("\n".join(lines)))
    return text[:4000]


def _contract():
    try:
        return load_contract()
    except ContractError:
        return None


def cite_original_lines(root: RootCause, line_map) -> RootCause:
    """Rewrite log_line refs from window line numbers to original line numbers.

    The actor and the confidence score work on the windowed text, so this runs
    after the actor. window_line keeps the window number for the dashboard.
    A ref that does not point at a kept source line is left as it is, and the
    critic then rejects it.
    """
    if not line_map:
        return root
    updated = []
    for citation in root.citations:
        ref = citation.ref
        if citation.kind == "log_line" and ref.startswith("L") and ref[1:].isdigit():
            window_line = int(ref[1:])
            if 1 <= window_line <= len(line_map) and line_map[window_line - 1] is not None:
                original = int(line_map[window_line - 1])
                if original != window_line:
                    citation = citation.model_copy(update={"ref": "L%d" % original, "window_line": window_line})
        updated.append(citation)
    return root.model_copy(update={"citations": updated})
