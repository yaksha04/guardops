"""GitHub Actions workflow_run webhook engine for 24/7 CI failure auto-triage.

Security boundaries:
- POST /api/webhooks/github authenticates via HMAC-SHA256 (X-Hub-Signature-256),
  never session cookies.
- Fail-closed in shared deployments (GUARDOPS_ENV=shared) when
  GITHUB_WEBHOOK_SECRET is unset (HTTP 503).
- Background processing runs the full GuardOps pipeline (scrub -> prompt-injection
  shield -> Incident Memory RAG -> triage -> sandbox verification -> OPA check)
  with human_approved=False.
- STRICT SAFETY BOUNDARY: a webhook NEVER opens a GitHub PR or pushes code.
  It saves the triaged incident for 1-click human approval in the dashboard and
  sends a scrubbed Slack triage alert when SLACK_WEBHOOK_URL is configured.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import re
import time
import uuid
import zipfile
from typing import Any

import httpx
from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.responses import JSONResponse

from app.auth import COOKIE, csrf_ok, read_session
from app.config import Settings
from app.fixtures.samples import SAMPLES, SHA
from app.memory.incident_rag import IncidentMemory
from app.opa_client import OpaClient
from app.pipeline import run_triage
from app.scrubber import redact_secrets, strip_controls
from app.guardrails import evaluate_guardrails, normalize_failure_signature
from app.telemetry import TelemetryStore
from app.workspaces import ensure_active_workspace
from mcp_servers.slack_notifier.tools import SlackNotifier, build_triage_blocks

_MAX_EXTRACTED_LOG_CHARS = 200_000
_LOG_PRIORITY_KEYWORDS = ("traceback", "error", "failed", "modulenotfounderror", "oomkilled", "exception")


def verify_github_signature(raw_body: bytes, signature_header: str | None, secret: str) -> bool:
    """Verify GitHub's X-Hub-Signature-256 header using constant-time comparison."""
    if not secret or not signature_header:
        return False
    provided = signature_header.strip()
    if not provided.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, provided)


def verify_gitlab_token(token_header: str | None, secret: str) -> bool:
    """Validate GitLab X-Gitlab-Token in constant time."""
    if not secret or not token_header:
        return False
    return hmac.compare_digest(secret.strip(), token_header.strip())


def verify_sentry_signature(raw_body: bytes, signature_header: str | None, secret: str) -> bool:
    """Validate Sentry-Hook-Signature (HMAC-SHA256 hex digest) in constant time."""
    if not secret or not signature_header:
        return False
    provided = signature_header.strip()
    if provided.startswith("sha256="):
        provided = provided.split("=", 1)[1].strip()
    if not provided:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, provided)


def verify_alertmanager_auth(
    raw_body: bytes,
    auth_header: str | None,
    sig_header: str | None,
    secret: str,
) -> bool:
    """Validate Prometheus Alertmanager Bearer token or X-Alertmanager-Signature HMAC-SHA256."""
    if not secret:
        return False
    if auth_header:
        parts = auth_header.strip().split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            return hmac.compare_digest(secret.strip(), parts[1].strip())
    if sig_header:
        provided = sig_header.strip()
        if provided.startswith("sha256="):
            provided = provided.split("=", 1)[1].strip()
        if provided:
            expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
            return hmac.compare_digest(expected, provided)
    return False


_MULTI_SOURCE_SAMPLES: dict[str, dict[str, Any]] = {
    "gitlab": {
        "repo": "example-org/guardops-gitlab-demo",
        "branch": "fix/gitlab-ci-deps",
        "workflow_name": "GitLab Pipeline #4812",
        "run_id": "gl-4812",
        "logs": (
            "$ pytest -q\n"
            "tests/test_client.py:4: in <module>\n"
            "    import requests\n"
            "E   ModuleNotFoundError: No module named 'requests'\n"
            "ERROR: Job failed: exit code 1\n"
        ),
        "workspace": {
            "requirements.txt": "fastapi==0.115.0\npytest==8.3.0\n",
            "tests/test_client.py": "import requests\n\ndef test_ok():\n    assert requests is not None\n",
        },
    },
    "sentry": {
        "repo": "example-org/guardops-sentry-demo",
        "branch": "fix/sentry-runtime-err",
        "workflow_name": "Sentry Issue #SENTRY-901",
        "run_id": "sentry-901",
        "logs": (
            "Sentry Alert [production]: ModuleNotFoundError: No module named 'requests'\n"
            "  File \"app/client.py\", line 3, in <module>\n"
            "    import requests\n"
            "ModuleNotFoundError: No module named 'requests'\n"
        ),
        "workspace": {
            "requirements.txt": "fastapi==0.115.0\n",
            "app/client.py": "import requests\n\ndef fetch():\n    return requests\n",
        },
    },
    "alertmanager": {
        "repo": "example-org/guardops-prom-demo",
        "branch": "fix/alertmanager-ci",
        "workflow_name": "Alertmanager: HighErrorRate",
        "run_id": "am-high-error-rate",
        "logs": (
            "Prometheus Alertmanager [FIRING] alertname=HighErrorRate severity=critical\n"
            "summary=API pods crashing on startup with ModuleNotFoundError: No module named 'requests'\n"
            "ModuleNotFoundError: No module named 'requests'\n"
        ),
        "workspace": {
            "requirements.txt": "fastapi==0.115.0\n",
            "app/service.py": "import requests\n",
        },
    },
}


def _run_multi_source_pipeline(
    *,
    source: str,
    repo_full: str,
    branch: str,
    workflow_name: str,
    run_id: str,
    logs: str,
    workspace: dict[str, str],
    settings: Settings,
    store: TelemetryStore,
    opa: OpaClient,
    memory: IncidentMemory,
    workspace_id: str | None = None,
    workspace_policy: dict | None = None,
    simulated: bool = False,
) -> tuple[int, dict[str, Any]]:
    """Run GitLab/Sentry/Alertmanager alert through zero-trust triage + guardrails + OPA."""
    eff_ws_id = workspace_id or "default"
    sig_info = normalize_failure_signature(logs, repo=repo_full)
    gr = evaluate_guardrails(store, eff_ws_id, signature=sig_info["signature"])
    if not gr["allowed"]:
        store.write_audit(
            action=f"webhook_{source}_blocked_guardrail",
            allow=False,
            reasons=gr["reasons"],
            redacted_input={"source": source, "repo": repo_full, "workspace_id": eff_ws_id},
            workspace_id=eff_ws_id,
        )
        return (
            gr["http_status"],
            {
                "ok": False,
                "source": source,
                "status": "blocked_guardrail",
                "reasons": gr["reasons"],
                "guardrails": gr["opa_guardrails"],
            },
        )

    if "/" in repo_full:
        owner, repo_name = repo_full.split("/", 1)
    else:
        owner, repo_name = settings.github_owner, repo_full or settings.github_repo
        repo_full = f"{owner}/{repo_name}"

    event_id = store.record_webhook_event(
        delivery_id=f"{source}-{run_id}-{uuid.uuid4().hex[:6]}",
        event_type=f"{source}_alert",
        action="firing",
        repo=repo_full,
        workflow_name=workflow_name,
        branch=branch,
        commit_sha="",
        run_id=run_id,
        run_url="",
        conclusion="failure",
        status="received",
        reason=f"{source}_webhook",
        simulated=simulated,
    )

    triage = run_triage(
        logs=logs,
        branch=branch or f"fix/{source}-alert",
        workspace=workspace,
        commits=[{"sha": SHA, "message": f"{source} alert: {workflow_name}"}],
        issues=[],
        workflow=workflow_name,
        owner=owner,
        repo=repo_name,
        human_approved=False,
        settings=settings,
        store=store,
        opa=opa,
        memory=memory,
        workspace_id=eff_ws_id,
        workspace_policy=workspace_policy,
        source=source,
    )

    is_blocked = bool(triage.get("injection_rules"))
    flaky_suppressed = bool((triage.get("flaky") or {}).get("flaky_suppressed"))
    ev_status = "blocked" if is_blocked else ("flaky_suppressed" if flaky_suppressed else "triaged")
    store.update_webhook_event(
        event_id,
        status=ev_status,
        reason="prompt_injection_blocked" if is_blocked else ("flaky_suppressed" if flaky_suppressed else "triaged_ok"),
        triage_id=str(triage.get("id") or ""),
        slack_notified=False,
        slack_status="simulated" if simulated else "webhook_not_configured",
    )
    slack_preview = build_slack_alert(
        repo=repo_full,
        workflow_name=workflow_name,
        branch=branch,
        run_id=run_id,
        triage=triage,
        settings=settings,
    )
    return (
        200,
        {
            "ok": True,
            "source": source,
            "status": ev_status,
            "repo": repo_full,
            "branch": branch,
            "workflow_name": workflow_name,
            "triage_id": triage["id"],
            "triage": triage,
            "slack_preview": slack_preview,
            "auto_pr_opened": False,
        },
    )


def extract_logs_from_zip(raw_bytes: bytes) -> str:
    """Extract and concatenate text logs from a GitHub Actions logs zip archive."""
    if not raw_bytes:
        return ""
    if not raw_bytes.startswith(b"PK\x03\x04"):
        return raw_bytes.decode("utf-8", errors="replace")[:_MAX_EXTRACTED_LOG_CHARS]
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as archive:
            entries: list[tuple[int, str, str]] = []
            for name in archive.namelist():
                if name.endswith("/"):
                    continue
                if not (name.endswith(".txt") or name.endswith(".log") or "/" not in name):
                    continue
                text = archive.read(name).decode("utf-8", errors="replace")
                lower = text.lower()
                priority = 0 if any(kw in lower for kw in _LOG_PRIORITY_KEYWORDS) else 1
                entries.append((priority, name, text))
            entries.sort(key=lambda item: (item[0], item[1]))
            parts: list[str] = []
            total = 0
            for _prio, name, text in entries:
                chunk = f"--- {name} ---\n{text.strip()}\n"
                if total + len(chunk) > _MAX_EXTRACTED_LOG_CHARS:
                    remaining = _MAX_EXTRACTED_LOG_CHARS - total
                    if remaining > 0:
                        parts.append(chunk[:remaining])
                    break
                parts.append(chunk)
                total += len(chunk)
            return "\n".join(parts).strip()
    except zipfile.BadZipFile:
        return raw_bytes.decode("utf-8", errors="replace")[:_MAX_EXTRACTED_LOG_CHARS]


_FILE_PATH_RE = re.compile(
    r'(?:File\s+"([^"]+)"|\b([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*\.(?:py|txt|ya?ml|toml|json|cfg|ini))\b|\b(Dockerfile)\b)'
)
_COMMON_REPO_FILES = ("requirements.txt", "pyproject.toml", "Dockerfile")
_MAX_FETCHED_FILES = 8
_MAX_FETCHED_FILE_BYTES = 100_000


def extract_candidate_paths(logs: str) -> list[str]:
    """Extract safe relative file paths referenced in CI logs plus common build files."""
    seen: list[str] = []
    for match in _FILE_PATH_RE.finditer(logs or ""):
        raw = next((g for g in match.groups() if g), "").strip()
        if not raw or raw.startswith("/") or ".." in raw.split("/"):
            continue
        if raw.startswith(".env") or "/.env" in raw:
            continue
        if raw not in seen:
            seen.append(raw)
    for common in _COMMON_REPO_FILES:
        if common not in seen:
            seen.append(common)
    return seen[:_MAX_FETCHED_FILES]


def fetch_repo_files_from_github(
    *,
    owner: str,
    repo: str,
    ref: str,
    paths: list[str],
    settings: Settings,
    http_get: Any = None,
) -> dict[str, str]:
    """Fetch real file contents from GitHub Contents API for the failing branch/commit."""
    token = settings.github_token.strip()
    if not token or not owner or not repo:
        return {}
    getter = http_get or httpx.get
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    files: dict[str, str] = {}
    for path in paths[:_MAX_FETCHED_FILES]:
        clean = path.lstrip("/")
        if not clean or ".." in clean.split("/"):
            continue
        url = f"{settings.github_api_base}/repos/{owner}/{repo}/contents/{clean}"
        params = {"ref": ref} if ref else None
        try:
            resp = getter(url, headers=headers, params=params, timeout=10.0, follow_redirects=True)
        except Exception:
            continue
        if not (200 <= getattr(resp, "status_code", 0) < 300):
            continue
        try:
            data = resp.json()
        except Exception:
            continue
        if not isinstance(data, dict) or data.get("type") != "file":
            continue
        encoded = data.get("content")
        if not isinstance(encoded, str) or not encoded.strip():
            continue
        try:
            raw_bytes = base64.b64decode(encoded)
        except Exception:
            continue
        if len(raw_bytes) > _MAX_FETCHED_FILE_BYTES:
            continue
        files[clean] = raw_bytes.decode("utf-8", errors="replace")
    return files


def fetch_workflow_logs(
    *,
    owner: str,
    repo: str,
    run_id: str,
    workflow_name: str,
    branch: str,
    settings: Settings,
    commit_sha: str = "",
    simulated: bool = False,
    scenario: str = "missing-requests",
    logs_override: str | None = None,
    http_get: Any = None,
) -> tuple[str, dict[str, str], str]:
    """Fetch failed workflow logs and real failing repo files from GitHub when configured.

    Uses sample files only when simulated or in FIXTURE_MODE.
    Returns (logs_text, workspace_files, workflow_yaml).
    """
    sample = SAMPLES.get(scenario) or SAMPLES["missing-requests"]
    fallback_workspace = dict(sample["workspace"])
    fallback_workflow = str(sample["workflow"])

    if logs_override and logs_override.strip():
        return logs_override, fallback_workspace, fallback_workflow

    getter = http_get or httpx.get
    if not simulated and not settings.fixture_mode and settings.github_token.strip():
        headers = {
            "Authorization": f"Bearer {settings.github_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        extracted = ""
        if run_id:
            url = f"{settings.github_api_base}/repos/{owner}/{repo}/actions/runs/{run_id}/logs"
            try:
                response = getter(url, headers=headers, timeout=15.0, follow_redirects=True)
                if 200 <= response.status_code < 300 and response.content:
                    extracted = extract_logs_from_zip(response.content)
            except Exception:
                pass
        if extracted.strip():
            candidate_paths = extract_candidate_paths(extracted)
            real_files = fetch_repo_files_from_github(
                owner=owner,
                repo=repo,
                ref=commit_sha or branch,
                paths=candidate_paths,
                settings=settings,
                http_get=getter,
            )
            return extracted, real_files, ""

    header = f"[CI workflow '{workflow_name}' failed on {owner}/{repo}@{branch} (run {run_id})]\n"
    if simulated or settings.fixture_mode:
        return header + str(sample["logs"]), fallback_workspace, fallback_workflow
    return header + str(sample["logs"]), {}, ""


def build_slack_alert(
    *,
    repo: str,
    workflow_name: str,
    branch: str,
    run_id: str,
    triage: dict,
    settings: Settings,
) -> str:
    """Build a strictly scrubbed Slack triage alert with zero secrets."""
    triage_id = str(triage.get("id", ""))
    root = triage.get("root_cause") or {}
    sandbox = triage.get("sandbox") or {}
    verification = triage.get("verification") or {}
    injection_rules = triage.get("injection_rules") or []

    base_url = settings.guardops_public_url.rstrip("/")
    review_url = f"{base_url}/app?triage={triage_id}" if base_url else f"/app?triage={triage_id}"

    if injection_rules:
        status_line = "BLOCKED (prompt injection detected in CI log)"
        summary_line = "Automated remediation blocked; manual review required."
    elif sandbox.get("passed"):
        status_line = "SANDBOX VERIFIED (awaiting human approval)"
        summary_line = str(root.get("summary") or "Root cause identified and patch verified in sandbox.")
    else:
        status_line = "NEEDS REVIEW (sandbox verification did not pass)"
        summary_line = str(root.get("summary") or "Failure triaged; manual inspection required.")

    lines = [
        f"*GuardOps CI Auto-Triage* | `{repo}` (`{branch}`)",
        f"Workflow: *{workflow_name}* (run `{run_id}`)",
        f"Status: {status_line}",
        f"Root cause ({root.get('category', 'unknown')}): {summary_line}",
        f"Pre-PR Verification: {verification.get('summary') or ('Before: FAIL -> After: PASS' if sandbox.get('passed') else 'Before: FAIL -> After: FAIL')}",
        f"Review & Approve in GuardOps: {review_url}",
        "No PR was opened automatically. Human approval + OPA policy check required.",
    ]
    raw = "\n".join(lines)
    scrubbed, _count = redact_secrets(strip_controls(raw))
    return scrubbed[:2500]


def process_workflow_failure(
    *,
    event_id: int,
    owner: str,
    repo_name: str,
    workflow_name: str,
    branch: str,
    commit_sha: str,
    run_id: str,
    commit_message: str,
    settings: Settings,
    store: TelemetryStore,
    opa: OpaClient,
    memory: IncidentMemory,
    slack_transport: Any = None,
    installation_id: str = "",
    default_branch: str = "main",
    simulated: bool = False,
    scenario: str = "missing-requests",
    logs_override: str | None = None,
) -> dict | None:
    """Run the full GuardOps triage pipeline and send a scrubbed Slack alert.

    NEVER opens a GitHub PR or pushes code automatically.
    """
    full_name = f"{owner}/{repo_name}"
    try:
        ws = store.find_workspace_for_repo(
            owner=owner,
            repo=repo_name,
            installation_id=installation_id,
        )
        resolved_ws_id = str(ws["id"]) if ws else None
        resolved_ws_policy = ws.get("policy") if ws else None

        logs_text, workspace, workflow_yaml = fetch_workflow_logs(
            owner=owner,
            repo=repo_name,
            run_id=run_id,
            workflow_name=workflow_name,
            branch=branch,
            commit_sha=commit_sha,
            settings=settings,
            simulated=simulated,
            scenario=scenario,
            logs_override=logs_override,
        )
        commits = [{"sha": commit_sha or SHA, "message": commit_message or f"CI failure in {workflow_name}"}]
        triage = run_triage(
            logs=logs_text,
            branch=branch or "fix/ci-failure",
            workspace=workspace,
            commits=commits,
            issues=[],
            workflow=workflow_yaml,
            owner=owner,
            repo=repo_name,
            human_approved=False,
            settings=settings,
            store=store,
            opa=opa,
            memory=memory,
            sample_id=f"webhook:{scenario}" if simulated else "webhook:github",
            workspace_id=resolved_ws_id,
            workspace_policy=resolved_ws_policy,
            source="github_webhook",
            default_branch=default_branch,
        )
        triage_id = str(triage["id"])
        if triage.get("injection_rules"):
            status = "blocked"
            reason = "injection_detected"
        elif (triage.get("sandbox") or {}).get("passed"):
            status = "triaged"
            reason = "sandbox_verified_awaiting_approval"
        else:
            status = "blocked"
            reason = "sandbox_not_verified"

        summary = build_slack_alert(
            repo=full_name,
            workflow_name=workflow_name,
            branch=branch,
            run_id=run_id,
            triage=triage,
            settings=settings,
        )
        review_url = (
            f"{settings.guardops_public_url}/app?triage={triage_id}"
            if settings.guardops_public_url
            else ""
        )
        root_cause_obj = triage.get("root_cause") or {}
        card = build_triage_blocks(
            triage_id=triage_id,
            repo=full_name,
            workflow_name=workflow_name,
            branch=branch,
            root_cause=str(root_cause_obj.get("summary") or "Failure triaged"),
            category=str(root_cause_obj.get("category") or "unknown"),
            sandbox_passed=bool((triage.get("sandbox") or {}).get("passed")),
            review_url=review_url,
            injection_blocked=bool(triage.get("injection_rules")),
        )
        notifier = SlackNotifier(settings.slack_webhook_url, transport=slack_transport)
        try:
            slack_result = notifier.post_triage_summary(summary, approved=True, blocks=card["blocks"])
            slack_notified = bool(slack_result.get("delivered"))
            slack_status = str(slack_result.get("reason") or ("sent" if slack_notified else "not_sent"))
        except Exception:
            slack_notified = False
            slack_status = "delivery_failed"

        store.update_webhook_event(
            event_id,
            status=status,
            reason=reason,
            triage_id=triage_id,
            slack_notified=slack_notified,
            slack_status=slack_status,
        )
        return triage
    except Exception as exc:
        store.update_webhook_event(
            event_id,
            status="failed",
            reason=str(exc)[:200],
            triage_id=None,
            slack_notified=False,
            slack_status="skipped",
        )
        return None


def _session(request: Request):
    return read_session(request.app.state.settings, request.cookies.get(COOKIE))


def _webhook_config_payload(settings: Settings) -> dict:
    secret_set = bool(settings.github_webhook_secret.strip())
    return {
        "endpoint_path": "/api/webhooks/github",
        "secret_configured": secret_set,
        "slack_configured": bool(settings.slack_webhook_url.strip()),
        "guardops_env": settings.guardops_env,
        "fail_closed": settings.guardops_env == "shared" and not secret_set,
        "public_url_configured": bool(settings.guardops_public_url.strip()),
    }


def register_webhooks(app: FastAPI) -> None:
    @app.post("/api/webhooks/github")
    async def github_webhook(request: Request, background_tasks: BackgroundTasks):
        settings: Settings = request.app.state.settings
        store: TelemetryStore = request.app.state.store
        raw_body = await request.body()

        secret = settings.github_webhook_secret.strip()
        if secret:
            sig = request.headers.get("X-Hub-Signature-256")
            if not verify_github_signature(raw_body, sig, secret):
                return JSONResponse(
                    {"ok": False, "error": "invalid_signature"},
                    status_code=401,
                )
        elif settings.guardops_env == "shared":
            return JSONResponse(
                {
                    "ok": False,
                    "error": "webhook_secret_not_configured",
                    "detail": "GITHUB_WEBHOOK_SECRET must be set on shared deployments.",
                },
                status_code=503,
            )

        try:
            payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            return JSONResponse({"ok": False, "error": "invalid_json"}, status_code=400)
        if not isinstance(payload, dict):
            return JSONResponse({"ok": False, "error": "invalid_payload"}, status_code=400)

        event_type = (request.headers.get("X-GitHub-Event") or "").strip().lower()
        delivery_id = (request.headers.get("X-GitHub-Delivery") or "").strip()

        if event_type == "ping":
            return JSONResponse(
                {"ok": True, "event": "ping", "zen": str(payload.get("zen") or "")},
                status_code=200,
            )

        if event_type != "workflow_run":
            return JSONResponse(
                {
                    "ok": True,
                    "status": "ignored",
                    "reason": f"unsupported_event:{event_type or 'missing'}",
                    "delivery_id": delivery_id,
                },
                status_code=200,
            )

        action = str(payload.get("action") or "")
        wf = payload.get("workflow_run") if isinstance(payload.get("workflow_run"), dict) else {}
        repo_obj = payload.get("repository") if isinstance(payload.get("repository"), dict) else {}
        workflow_obj = payload.get("workflow") if isinstance(payload.get("workflow"), dict) else {}

        full_name = str(repo_obj.get("full_name") or f"{settings.github_owner}/{settings.github_repo}")
        if "/" in full_name:
            owner, repo_name = full_name.split("/", 1)
        else:
            owner, repo_name = settings.github_owner, full_name or settings.github_repo
            full_name = f"{owner}/{repo_name}"

        workflow_name = str(wf.get("name") or workflow_obj.get("name") or "CI")
        default_branch = str(repo_obj.get("default_branch") or "main").strip() or "main"
        prs = wf.get("pull_requests") if isinstance(wf.get("pull_requests"), list) else []
        pr_head = ""
        if prs and isinstance(prs[0], dict) and isinstance(prs[0].get("head"), dict):
            pr_head = str(prs[0]["head"].get("ref") or "")
        branch = str(wf.get("head_branch") or pr_head or default_branch)
        commit_sha = str(wf.get("head_sha") or "")
        head_commit = wf.get("head_commit") if isinstance(wf.get("head_commit"), dict) else {}
        commit_message = str(head_commit.get("message") or "").split("\n", 1)[0]
        run_id = str(wf.get("id") or "")
        run_url = str(wf.get("html_url") or "")
        conclusion = str(wf.get("conclusion") or "")
        inst_obj = payload.get("installation") if isinstance(payload.get("installation"), dict) else {}
        installation_id = str(inst_obj.get("id") or "")

        if action == "completed" and branch in ("main", "master") and conclusion in ("success", "failure"):
            store.reconcile_repo_outcomes(full_name, conclusion=conclusion)

        if action != "completed" or conclusion != "failure":
            reason = f"action_{action or 'missing'}" if action != "completed" else f"conclusion_{conclusion or 'none'}"
            store.record_webhook_event(
                delivery_id=delivery_id,
                event_type=event_type,
                action=action,
                repo=full_name,
                workflow_name=workflow_name,
                branch=branch,
                commit_sha=commit_sha,
                run_id=run_id,
                run_url=run_url,
                conclusion=conclusion,
                status="ignored",
                reason=reason,
            )
            return JSONResponse(
                {
                    "ok": True,
                    "status": "ignored",
                    "reason": reason,
                    "delivery_id": delivery_id,
                    "run_id": run_id,
                },
                status_code=200,
            )

        existing = store.find_webhook_duplicate(
            delivery_id=delivery_id,
            repo=full_name,
            run_id=run_id,
        )
        if existing is not None:
            return JSONResponse(
                {
                    "ok": True,
                    "status": "duplicate",
                    "delivery_id": delivery_id,
                    "run_id": run_id,
                    "triage_id": existing.get("triage_id"),
                },
                status_code=200,
            )

        event_id = store.record_webhook_event(
            delivery_id=delivery_id,
            event_type=event_type,
            action=action,
            repo=full_name,
            workflow_name=workflow_name,
            branch=branch,
            commit_sha=commit_sha,
            run_id=run_id,
            run_url=run_url,
            conclusion=conclusion,
            status="accepted",
            reason="queued",
        )

        logs_override = payload.get("logs") if isinstance(payload.get("logs"), str) else None
        background_tasks.add_task(
            process_workflow_failure,
            event_id=event_id,
            owner=owner,
            repo_name=repo_name,
            workflow_name=workflow_name,
            branch=branch,
            commit_sha=commit_sha,
            run_id=run_id,
            commit_message=commit_message,
            installation_id=installation_id,
            default_branch=default_branch,
            settings=settings,
            store=store,
            opa=request.app.state.opa,
            memory=request.app.state.memory,
            slack_transport=getattr(request.app.state, "slack_transport", None),
            simulated=False,
            logs_override=logs_override,
        )

        return JSONResponse(
            {
                "ok": True,
                "status": "accepted",
                "delivery_id": delivery_id,
                "run_id": run_id,
                "event_id": event_id,
            },
            status_code=202,
        )

    @app.get("/api/webhooks/github/events")
    def list_webhook_events(request: Request):
        if _session(request) is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        settings: Settings = request.app.state.settings
        events = request.app.state.store.recent_webhook_events(limit=20)
        return {
            "config": _webhook_config_payload(settings),
            "events": events,
        }

    @app.post("/api/webhooks/github/simulate")
    async def simulate_github_webhook(request: Request):
        current = _session(request)
        if current is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                body = {}
        except Exception:
            body = {}
        if not csrf_ok(current, str(body.get("csrf", ""))):
            return JSONResponse({"error": "CSRF token did not match."}, status_code=400)

        settings: Settings = request.app.state.settings
        store: TelemetryStore = request.app.state.store

        scenario = str(body.get("scenario") or "missing-requests").strip()
        if scenario not in SAMPLES:
            scenario = "missing-requests"

        full_name = str(body.get("repo") or f"{settings.github_owner}/{settings.github_repo}").strip()
        if "/" in full_name:
            owner, repo_name = full_name.split("/", 1)
        else:
            owner, repo_name = settings.github_owner, full_name or settings.github_repo
            full_name = f"{owner}/{repo_name}"

        workflow_name = str(body.get("workflow_name") or "CI / pytest").strip() or "CI / pytest"
        branch = str(body.get("branch") or SAMPLES[scenario]["branch"]).strip() or "fix/ci-failure"
        delivery_id = f"sim-{uuid.uuid4().hex[:12]}"
        run_id = str(int(time.time() * 1000))
        run_url = f"https://github.com/{full_name}/actions/runs/{run_id}"

        event_id = store.record_webhook_event(
            delivery_id=delivery_id,
            event_type="workflow_run",
            action="completed",
            repo=full_name,
            workflow_name=workflow_name,
            branch=branch,
            commit_sha=SHA,
            run_id=run_id,
            run_url=run_url,
            conclusion="failure",
            status="accepted",
            reason="simulated",
            simulated=True,
        )

        triage = process_workflow_failure(
            event_id=event_id,
            owner=owner,
            repo_name=repo_name,
            workflow_name=workflow_name,
            branch=branch,
            commit_sha=SHA,
            run_id=run_id,
            commit_message=f"Simulated failed CI run ({SAMPLES[scenario]['title']})",
            settings=settings,
            store=store,
            opa=request.app.state.opa,
            memory=request.app.state.memory,
            slack_transport=getattr(request.app.state, "slack_transport", None),
            simulated=True,
            scenario=scenario,
        )
        event_row = store.get_webhook_event(event_id)
        return {
            "ok": True,
            "event": event_row,
            "triage_id": triage["id"] if triage else None,
            "triage": triage,
        }

    @app.post("/api/webhooks/gitlab")
    async def gitlab_webhook(request: Request):
        settings: Settings = request.app.state.settings
        secret = settings.gitlab_webhook_token.strip()
        if not secret:
            return JSONResponse(
                {"ok": False, "error": "webhook_secret_not_configured", "detail": "GITLAB_WEBHOOK_TOKEN must be set."},
                status_code=503,
            )
        if not verify_gitlab_token(request.headers.get("X-Gitlab-Token"), secret):
            return JSONResponse({"ok": False, "error": "invalid_signature"}, status_code=401)
        try:
            payload = await request.json()
        except Exception:
            return JSONResponse({"ok": False, "error": "invalid_json"}, status_code=400)
        if not isinstance(payload, dict):
            return JSONResponse({"ok": False, "error": "invalid_payload"}, status_code=400)
        attrs = payload.get("object_attributes") if isinstance(payload.get("object_attributes"), dict) else {}
        status_val = str(attrs.get("status") or "").lower()
        if status_val and status_val != "failed":
            return JSONResponse({"ok": True, "status": "ignored", "reason": f"pipeline_{status_val}"}, status_code=200)
        project = payload.get("project") if isinstance(payload.get("project"), dict) else {}
        repo_full = str(project.get("path_with_namespace") or f"{settings.github_owner}/{settings.github_repo}")
        branch = str(attrs.get("ref") or "fix/gitlab-ci")
        run_id = str(attrs.get("id") or uuid.uuid4().hex[:8])
        logs = str(payload.get("logs") or attrs.get("detailed_status") or _MULTI_SOURCE_SAMPLES["gitlab"]["logs"])
        code, resp = _run_multi_source_pipeline(
            source="gitlab",
            repo_full=repo_full,
            branch=branch,
            workflow_name=f"GitLab Pipeline #{run_id}",
            run_id=run_id,
            logs=logs,
            workspace=dict(_MULTI_SOURCE_SAMPLES["gitlab"]["workspace"]),
            settings=settings,
            store=request.app.state.store,
            opa=request.app.state.opa,
            memory=request.app.state.memory,
        )
        return JSONResponse(resp, status_code=code)

    @app.post("/api/webhooks/sentry")
    async def sentry_webhook(request: Request):
        settings: Settings = request.app.state.settings
        secret = settings.sentry_webhook_secret.strip()
        raw_body = await request.body()
        if not secret:
            return JSONResponse(
                {"ok": False, "error": "webhook_secret_not_configured", "detail": "SENTRY_WEBHOOK_SECRET must be set."},
                status_code=503,
            )
        if not verify_sentry_signature(raw_body, request.headers.get("Sentry-Hook-Signature"), secret):
            return JSONResponse({"ok": False, "error": "invalid_signature"}, status_code=401)
        try:
            payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
        except Exception:
            return JSONResponse({"ok": False, "error": "invalid_json"}, status_code=400)
        if not isinstance(payload, dict):
            return JSONResponse({"ok": False, "error": "invalid_payload"}, status_code=400)
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        issue = data.get("issue") if isinstance(data.get("issue"), dict) else data.get("event") if isinstance(data.get("event"), dict) else {}
        title = str(issue.get("title") or payload.get("message") or "ModuleNotFoundError: No module named 'requests'")
        project_slug = str(issue.get("project", {}).get("slug") if isinstance(issue.get("project"), dict) else payload.get("project") or settings.github_repo)
        repo_full = str(payload.get("repo") or f"{settings.github_owner}/{project_slug}")
        run_id = str(issue.get("id") or uuid.uuid4().hex[:8])
        logs = str(payload.get("logs") or f"Sentry Alert: {title}\nModuleNotFoundError: No module named 'requests'\n")
        code, resp = _run_multi_source_pipeline(
            source="sentry",
            repo_full=repo_full,
            branch="fix/sentry-alert",
            workflow_name=f"Sentry: {title[:60]}",
            run_id=run_id,
            logs=logs,
            workspace=dict(_MULTI_SOURCE_SAMPLES["sentry"]["workspace"]),
            settings=settings,
            store=request.app.state.store,
            opa=request.app.state.opa,
            memory=request.app.state.memory,
        )
        return JSONResponse(resp, status_code=code)

    @app.post("/api/webhooks/alertmanager")
    async def alertmanager_webhook(request: Request):
        settings: Settings = request.app.state.settings
        secret = settings.alertmanager_webhook_secret.strip()
        raw_body = await request.body()
        if not secret:
            return JSONResponse(
                {"ok": False, "error": "webhook_secret_not_configured", "detail": "ALERTMANAGER_WEBHOOK_SECRET must be set."},
                status_code=503,
            )
        if not verify_alertmanager_auth(
            raw_body,
            request.headers.get("Authorization"),
            request.headers.get("X-Alertmanager-Signature"),
            secret,
        ):
            return JSONResponse({"ok": False, "error": "invalid_signature"}, status_code=401)
        try:
            payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
        except Exception:
            return JSONResponse({"ok": False, "error": "invalid_json"}, status_code=400)
        if not isinstance(payload, dict):
            return JSONResponse({"ok": False, "error": "invalid_payload"}, status_code=400)
        alerts = payload.get("alerts") if isinstance(payload.get("alerts"), list) else []
        firing = [a for a in alerts if isinstance(a, dict) and str(a.get("status") or "firing").lower() == "firing"]
        if alerts and not firing:
            return JSONResponse({"ok": True, "status": "ignored", "reason": "no_firing_alerts"}, status_code=200)
        first = firing[0] if firing else {}
        labels = first.get("labels") if isinstance(first.get("labels"), dict) else {}
        annotations = first.get("annotations") if isinstance(first.get("annotations"), dict) else {}
        alertname = str(labels.get("alertname") or "PrometheusAlert")
        summary = str(annotations.get("summary") or annotations.get("description") or "ModuleNotFoundError: No module named 'requests'")
        repo_full = str(labels.get("repo") or f"{settings.github_owner}/{settings.github_repo}")
        run_id = str(first.get("fingerprint") or uuid.uuid4().hex[:8])
        logs = f"Prometheus Alertmanager [FIRING] alertname={alertname}\n{summary}\n"
        code, resp = _run_multi_source_pipeline(
            source="alertmanager",
            repo_full=repo_full,
            branch="fix/alertmanager-alert",
            workflow_name=f"Alertmanager: {alertname}",
            run_id=run_id,
            logs=logs,
            workspace=dict(_MULTI_SOURCE_SAMPLES["alertmanager"]["workspace"]),
            settings=settings,
            store=request.app.state.store,
            opa=request.app.state.opa,
            memory=request.app.state.memory,
        )
        return JSONResponse(resp, status_code=code)

    @app.post("/api/webhooks/multi/simulate")
    async def simulate_multi_webhook(request: Request):
        current = _session(request)
        if current is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        if not csrf_ok(current, str(body.get("csrf", ""))):
            return JSONResponse({"error": "CSRF token did not match."}, status_code=400)
        source = str(body.get("source") or "gitlab").strip().lower()
        if source not in _MULTI_SOURCE_SAMPLES:
            return JSONResponse({"error": "source must be gitlab, sentry, or alertmanager."}, status_code=400)
        sample = _MULTI_SOURCE_SAMPLES[source]
        store: TelemetryStore = request.app.state.store
        ws, _role = ensure_active_workspace(store, str(current["u"]))
        code, resp = _run_multi_source_pipeline(
            source=source,
            repo_full=str(body.get("repo") or sample["repo"]),
            branch=str(body.get("branch") or sample["branch"]),
            workflow_name=str(sample["workflow_name"]),
            run_id=f"{sample['run_id']}-{uuid.uuid4().hex[:4]}",
            logs=str(body.get("logs") or sample["logs"]),
            workspace=dict(sample["workspace"]),
            settings=request.app.state.settings,
            store=store,
            opa=request.app.state.opa,
            memory=request.app.state.memory,
            workspace_id=ws["id"],
            workspace_policy=ws["policy"],
            simulated=True,
        )
        return JSONResponse(resp, status_code=code)
