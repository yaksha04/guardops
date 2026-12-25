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

import hashlib
import hmac
import io
import json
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
from app.telemetry import TelemetryStore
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


def fetch_workflow_logs(
    *,
    owner: str,
    repo: str,
    run_id: str,
    workflow_name: str,
    branch: str,
    settings: Settings,
    simulated: bool = False,
    scenario: str = "missing-requests",
    logs_override: str | None = None,
) -> tuple[str, dict[str, str], str]:
    """Fetch failed workflow logs from GitHub Actions or return clean fallback context.

    Returns (logs_text, workspace_files, workflow_yaml).
    """
    sample = SAMPLES.get(scenario) or SAMPLES["missing-requests"]
    fallback_workspace = dict(sample["workspace"])
    fallback_workflow = str(sample["workflow"])

    if logs_override and logs_override.strip():
        return logs_override, fallback_workspace, fallback_workflow

    if not simulated and not settings.fixture_mode and settings.github_token.strip() and run_id:
        url = f"{settings.github_api_base}/repos/{owner}/{repo}/actions/runs/{run_id}/logs"
        headers = {
            "Authorization": f"Bearer {settings.github_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        try:
            response = httpx.get(url, headers=headers, timeout=15.0, follow_redirects=True)
            if 200 <= response.status_code < 300 and response.content:
                extracted = extract_logs_from_zip(response.content)
                if extracted.strip():
                    return extracted, fallback_workspace, fallback_workflow
        except httpx.HTTPError:
            pass

    header = f"[CI workflow '{workflow_name}' failed on {owner}/{repo}@{branch} (run {run_id})]\n"
    return header + str(sample["logs"]), fallback_workspace, fallback_workflow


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
    simulated: bool = False,
    scenario: str = "missing-requests",
    logs_override: str | None = None,
) -> dict | None:
    """Run the full GuardOps triage pipeline and send a scrubbed Slack alert.

    NEVER opens a GitHub PR or pushes code automatically.
    """
    full_name = f"{owner}/{repo_name}"
    try:
        logs_text, workspace, workflow_yaml = fetch_workflow_logs(
            owner=owner,
            repo=repo_name,
            run_id=run_id,
            workflow_name=workflow_name,
            branch=branch,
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
        branch = str(wf.get("head_branch") or "fix/ci-failure")
        commit_sha = str(wf.get("head_sha") or "")
        head_commit = wf.get("head_commit") if isinstance(wf.get("head_commit"), dict) else {}
        commit_message = str(head_commit.get("message") or "").split("\n", 1)[0]
        run_id = str(wf.get("id") or "")
        run_url = str(wf.get("html_url") or "")
        conclusion = str(wf.get("conclusion") or "")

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
