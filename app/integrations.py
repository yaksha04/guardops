"""One-click GitHub App, Add-to-Slack OAuth, and Slack Interactive Approve/Reject.

Security boundaries:
- POST /api/integrations/slack/actions authenticates exclusively via Slack's
  HMAC-SHA256 signing secret (X-Slack-Signature + X-Slack-Request-Timestamp
  with a 5-minute replay window), never session cookies.
- Fail-closed: when SLACK_SIGNING_SECRET is unset (especially in
  GUARDOPS_ENV=shared), POST /api/integrations/slack/actions returns HTTP 503.
- Every Slack approval re-evaluates OPA fail-closed and mints a signed approval
  token before opening a Draft PR. Rejected or OPA-denied actions open ZERO PRs.
- OAuth callbacks verify signed, timed state tokens and never expose raw tokens.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qs, urlencode

import httpx
import jwt
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.auth import COOKIE, csrf_ok, read_session
from app.config import Settings
from app.memory.incident_rag import IncidentMemory
from app.opa_client import OpaClient
from app.pipeline import open_draft_pr
from app.scrubber import redact_secrets
from app.telemetry import TelemetryStore
from app.workspaces import can_approve, ensure_active_workspace, record_rbac_denial
from mcp_servers.github_readonly.tools import GitHubTools

_OAUTH_STATE_SALT = "guardops-oauth-state-v1"
_OAUTH_STATE_MAX_AGE_SEC = 600
_SLACK_REPLAY_WINDOW_SEC = 300


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _state_serializer(secret: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(secret, salt=_OAUTH_STATE_SALT)


def mint_oauth_state(provider: str, *, secret: str) -> str:
    return _state_serializer(secret).dumps({"provider": provider, "ts": int(time.time())})


def verify_oauth_state(state: str | None, provider: str, *, secret: str) -> bool:
    if not state:
        return False
    try:
        data = _state_serializer(secret).loads(state, max_age=_OAUTH_STATE_MAX_AGE_SEC)
    except (BadSignature, SignatureExpired):
        return False
    return isinstance(data, dict) and data.get("provider") == provider


def _public_base_url(request: Request, settings: Settings) -> str:
    if settings.guardops_public_url:
        return settings.guardops_public_url.rstrip("/")
    return str(request.base_url).rstrip("/")


def build_github_app_manifest(public_url: str) -> dict[str, Any]:
    """Build a ready-to-use GitHub App Manifest JSON for one-click app creation."""
    base = public_url.rstrip("/")
    return {
        "name": "GuardOps AI SRE",
        "url": base,
        "hook_attributes": {
            "url": f"{base}/api/webhooks/github",
            "active": True,
        },
        "redirect_url": f"{base}/api/integrations/github/callback",
        "setup_url": f"{base}/api/integrations/github/callback",
        "public": False,
        "default_permissions": {
            "actions": "read",
            "contents": "write",
            "pull_requests": "write",
            "metadata": "read",
        },
        "default_events": ["workflow_run"],
    }


def mint_github_app_jwt(app_id: str, private_key_pem: str, *, now: int | None = None) -> str:
    """Mint a short-lived RS256 JWT for authenticating as a GitHub App."""
    if not app_id or not private_key_pem:
        raise ValueError("GITHUB_APP_ID and GITHUB_APP_PRIVATE_KEY are required")
    pem = private_key_pem.replace("\\n", "\n").strip()
    issued_at = int(time.time()) if now is None else int(now)
    payload = {
        "iat": issued_at - 60,
        "exp": issued_at + 540,
        "iss": str(app_id),
    }
    token = jwt.encode(payload, pem, algorithm="RS256")
    return token if isinstance(token, str) else token.decode("utf-8")


def exchange_installation_token(
    app_id: str,
    private_key_pem: str,
    installation_id: str,
    *,
    api_base: str = "https://api.github.com",
    transport: httpx.BaseTransport | None = None,
    timeout_sec: float = 10.0,
) -> dict[str, Any]:
    """Exchange a GitHub App JWT for a scoped installation access token."""
    app_jwt = mint_github_app_jwt(app_id, private_key_pem)
    url = f"{api_base.rstrip('/')}/app/installations/{installation_id}/access_tokens"
    headers = {
        "Authorization": f"Bearer {app_jwt}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    with httpx.Client(transport=transport, timeout=timeout_sec) as client:
        response = client.post(url, headers=headers)
    if response.status_code >= 400:
        raise RuntimeError(f"github installation token exchange failed ({response.status_code})")
    data = response.json()
    return {
        "token": str(data.get("token") or ""),
        "expires_at": str(data.get("expires_at") or ""),
    }


def verify_slack_signature(
    raw_body: bytes,
    timestamp_header: str | None,
    signature_header: str | None,
    secret: str,
    *,
    now: int | None = None,
    max_drift_sec: int = _SLACK_REPLAY_WINDOW_SEC,
) -> bool:
    """Verify Slack X-Slack-Signature (v0=HMAC-SHA256) with 5-minute replay protection."""
    if not secret or not timestamp_header or not signature_header:
        return False
    ts_str = timestamp_header.strip()
    try:
        ts_int = int(ts_str)
    except ValueError:
        return False
    current = int(time.time()) if now is None else int(now)
    if abs(current - ts_int) > max_drift_sec:
        return False
    provided = signature_header.strip()
    if not provided.startswith("v0="):
        return False
    basestring = f"v0:{ts_str}:".encode("utf-8") + raw_body
    expected = "v0=" + hmac.new(secret.encode("utf-8"), basestring, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, provided)


def _is_synthetic_pr(pull: dict[str, Any]) -> bool:
    url = str(pull.get("url") or "")
    return (
        pull.get("source") != "github"
        or "/pull/synthetic" in url
        or "example-org/guardops-demo" in url
    )


def _decision_blocks(
    *,
    status_header: str,
    summary_line: str,
    detail_line: str,
    triage_id: str,
    repo: str,
    review_url: str = "",
) -> dict[str, Any]:
    blocks: list[dict[str, Any]] = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": status_header[:150], "emoji": True},
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"{summary_line}\n{detail_line}"},
        },
        {
            "type": "context",
            "elements": [
                {"type": "mrkdwn", "text": f"Repo: `{repo}` | Triage: `{triage_id[:12]}`"},
            ],
        },
    ]
    if review_url:
        blocks.append(
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Open in Dashboard", "emoji": True},
                        "action_id": "guardops_open_dashboard",
                        "url": review_url,
                    }
                ],
            }
        )
    return {
        "replace_original": True,
        "text": f"{status_header} — {summary_line}",
        "blocks": blocks,
    }


def handle_slack_action(
    *,
    action_id: str,
    triage_id: str,
    actor: str,
    settings: Settings,
    store: TelemetryStore,
    opa: OpaClient,
    memory: IncidentMemory,
    github: GitHubTools,
    channel: str = "slack",
    workspace_id: str | None = None,
    workspace_policy: dict | None = None,
) -> dict[str, Any]:
    """Execute a Slack interactive Approve or Reject action behind OPA fail-closed checks."""
    clean_actor = (actor or "unknown").strip().lstrip("@") or "unknown"
    actor_tag = clean_actor if clean_actor.startswith("slack:") else f"slack:{clean_actor}"
    review_url = (
        f"{settings.guardops_public_url}/app?triage={triage_id}"
        if settings.guardops_public_url
        else ""
    )

    stored = store.load_triage(triage_id)
    if stored is None:
        slack_resp = {
            "replace_original": False,
            "text": f"GuardOps: triage `{triage_id}` was not found.",
            "blocks": [
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": f"*Triage not found:* `{triage_id}`"},
                }
            ],
        }
        return {
            "ok": False,
            "status_code": 404,
            "decision": "not_found",
            "error": "triage not found",
            "reasons": ["missing"],
            "slack_response": slack_resp,
        }

    repo_full = f"{stored.get('owner', '')}/{stored.get('repo', '')}".strip("/") or "repository"

    if action_id == "guardops_approve_pr":
        result = open_draft_pr(
            triage_id,
            settings=settings,
            store=store,
            opa=opa,
            memory=memory,
            github=github,
            workspace_id=workspace_id,
            workspace_policy=workspace_policy,
        )
        updated = result.get("triage") or store.load_triage(triage_id) or stored
        if not result.get("ok"):
            reasons = list(result.get("reasons") or [])
            updated["decision"] = "denied"
            updated["decision_actor"] = actor_tag
            updated["decision_channel"] = channel
            updated["decision_at"] = _utc_now()
            updated["decision_reasons"] = reasons
            store.save_triage(triage_id, updated)
            store.write_audit(
                action="slack_approve_pr",
                allow=False,
                reasons=reasons,
                redacted_input={"actor": actor_tag, "channel": channel, "triage_id": triage_id},
                triage_id=triage_id,
            )
            reason_text = ", ".join(reasons) if reasons else str(result.get("error") or "policy_denied")
            slack_resp = _decision_blocks(
                status_header="GuardOps — Draft PR Blocked by OPA",
                summary_line=f"*Approval by @{clean_actor} was denied by OPA policy — zero PRs opened.*",
                detail_line=f"*Reasons:* `{reason_text}`",
                triage_id=triage_id,
                repo=repo_full,
                review_url=review_url,
            )
            return {
                "ok": False,
                "status_code": 403,
                "decision": "denied",
                "error": result.get("error") or "policy denied",
                "reasons": reasons,
                "triage": updated,
                "slack_response": slack_resp,
            }

        pull = result["pull_request"]
        updated["decision"] = "approved"
        updated["decision_actor"] = actor_tag
        updated["decision_channel"] = channel
        updated["decision_at"] = _utc_now()
        updated["decision_reasons"] = []
        store.save_triage(triage_id, updated)
        store.write_audit(
            action="slack_approve_pr",
            allow=True,
            reasons=[],
            redacted_input={
                "actor": actor_tag,
                "channel": channel,
                "triage_id": triage_id,
                "pr_head": pull.get("head", ""),
                "synthetic": _is_synthetic_pr(pull),
            },
            triage_id=triage_id,
        )
        pr_url = str(pull.get("url") or "")
        if _is_synthetic_pr(pull):
            pr_line = f"*Demo Mode — Synthetic PR:* `{pr_url}` on `{pull.get('head', '')}`"
        else:
            pr_line = f"*Live GitHub Draft PR:* <{pr_url}|{pr_url}> on `{pull.get('head', '')}`"
        slack_resp = _decision_blocks(
            status_header="GuardOps — Approved & Draft PR Opened",
            summary_line=f"*Approved by @{clean_actor}* via Slack (OPA verified + signed approval token).",
            detail_line=pr_line,
            triage_id=triage_id,
            repo=repo_full,
            review_url=review_url,
        )
        return {
            "ok": True,
            "status_code": 200,
            "decision": "approved",
            "pull_request": pull,
            "reasons": [],
            "triage": updated,
            "slack_response": slack_resp,
        }

    if action_id == "guardops_reject_pr":
        stored["decision"] = "rejected"
        stored["decision_actor"] = actor_tag
        stored["decision_channel"] = channel
        stored["decision_at"] = _utc_now()
        stored["decision_reasons"] = ["human_rejected"]
        store.save_triage(triage_id, stored)
        store.update_triage_outcome_status(triage_id, "rejected")
        store.write_audit(
            action="slack_reject_pr",
            allow=False,
            reasons=["human_rejected"],
            redacted_input={"actor": actor_tag, "channel": channel, "triage_id": triage_id},
            triage_id=triage_id,
        )
        slack_resp = _decision_blocks(
            status_header="GuardOps — Triage Rejected",
            summary_line=f"*Rejected by @{clean_actor} — no PR opened.*",
            detail_line="This incident was closed without modifying the repository.",
            triage_id=triage_id,
            repo=repo_full,
            review_url=review_url,
        )
        return {
            "ok": True,
            "status_code": 200,
            "decision": "rejected",
            "reasons": ["human_rejected"],
            "triage": stored,
            "slack_response": slack_resp,
        }

    return {
        "ok": False,
        "status_code": 400,
        "decision": "invalid_action",
        "error": f"unsupported action_id: {action_id}",
        "reasons": ["invalid_action"],
        "slack_response": {"replace_original": False, "text": "Unsupported GuardOps action."},
    }


def _session(request: Request):
    return read_session(request.app.state.settings, request.cookies.get(COOKIE))


def _wants_json(request: Request) -> bool:
    accept = (request.headers.get("accept") or "").lower()
    return "application/json" in accept and "text/html" not in accept


async def _json_body(request: Request) -> dict[str, Any]:
    try:
        payload = await request.json()
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def register_integrations(app: FastAPI) -> None:
    @app.get("/api/integrations/github/manifest")
    def github_manifest(request: Request):
        settings: Settings = request.app.state.settings
        base = _public_base_url(request, settings)
        return JSONResponse(build_github_app_manifest(base))

    @app.get("/api/integrations/github/install")
    def github_install(request: Request):
        settings: Settings = request.app.state.settings
        base = _public_base_url(request, settings)
        if settings.github_app_slug:
            state = mint_oauth_state("github", secret=settings.secret_key)
            install_url = (
                f"https://github.com/apps/{settings.github_app_slug}/installations/new"
                f"?{urlencode({'state': state})}"
            )
            return RedirectResponse(install_url, status_code=302)
        return JSONResponse(
            {
                "configured": False,
                "provider": "github",
                "manifest_url": f"{base}/api/integrations/github/manifest",
                "callback_url": f"{base}/api/integrations/github/callback",
                "setup_steps": [
                    "Create a GitHub App using the manifest at /api/integrations/github/manifest.",
                    "Set GITHUB_APP_ID, GITHUB_APP_SLUG, and GITHUB_APP_PRIVATE_KEY on your GuardOps host.",
                    "Click Install GitHub App to connect repositories with one click.",
                ],
            }
        )

    @app.get("/api/integrations/github/callback")
    def github_callback(
        request: Request,
        installation_id: str = "",
        setup_action: str = "install",
        state: str = "",
        account: str = "",
    ):
        settings: Settings = request.app.state.settings
        store: TelemetryStore = request.app.state.store
        if not installation_id.strip():
            return JSONResponse({"ok": False, "error": "missing installation_id"}, status_code=400)
        if state and not verify_oauth_state(state, "github", secret=settings.secret_key):
            return JSONResponse({"ok": False, "error": "invalid or expired oauth state"}, status_code=400)
        record = store.save_installation(
            provider="github",
            external_id=installation_id.strip(),
            account_name=account.strip() or settings.github_owner,
            setup_action=setup_action.strip() or "install",
            token_present=bool(settings.github_app_id and settings.github_app_private_key),
        )
        if _wants_json(request):
            return JSONResponse({"ok": True, "installation": record})
        return RedirectResponse("/app?installed=github", status_code=302)

    @app.get("/api/integrations/slack/install")
    def slack_install(request: Request):
        settings: Settings = request.app.state.settings
        base = _public_base_url(request, settings)
        if settings.slack_client_id:
            state = mint_oauth_state("slack", secret=settings.secret_key)
            params = urlencode(
                {
                    "client_id": settings.slack_client_id,
                    "scope": "chat:write,incoming-webhook",
                    "redirect_uri": f"{base}/api/integrations/slack/callback",
                    "state": state,
                }
            )
            return RedirectResponse(f"https://slack.com/oauth/v2/authorize?{params}", status_code=302)
        return JSONResponse(
            {
                "configured": False,
                "provider": "slack",
                "actions_url": f"{base}/api/integrations/slack/actions",
                "callback_url": f"{base}/api/integrations/slack/callback",
                "setup_steps": [
                    "Create a Slack App with scopes chat:write and incoming-webhook.",
                    "Enable Interactivity and point Request URL to /api/integrations/slack/actions.",
                    "Set SLACK_CLIENT_ID, SLACK_CLIENT_SECRET, and SLACK_SIGNING_SECRET on GuardOps.",
                ],
            }
        )

    @app.get("/api/integrations/slack/callback")
    def slack_callback(
        request: Request,
        code: str = "",
        state: str = "",
        error: str = "",
    ):
        settings: Settings = request.app.state.settings
        store: TelemetryStore = request.app.state.store
        if error:
            return JSONResponse({"ok": False, "error": f"slack oauth error: {error}"}, status_code=400)
        if not verify_oauth_state(state, "slack", secret=settings.secret_key):
            return JSONResponse({"ok": False, "error": "invalid or expired oauth state"}, status_code=400)
        if not code.strip():
            return JSONResponse({"ok": False, "error": "missing oauth code"}, status_code=400)
        if not settings.slack_client_id or not settings.slack_client_secret:
            return JSONResponse({"ok": False, "error": "slack oauth not configured"}, status_code=503)

        base = _public_base_url(request, settings)
        transport = getattr(request.app.state, "slack_oauth_transport", None)
        try:
            with httpx.Client(transport=transport, timeout=10.0) as client:
                resp = client.post(
                    "https://slack.com/api/oauth.v2.access",
                    data={
                        "client_id": settings.slack_client_id,
                        "client_secret": settings.slack_client_secret,
                        "code": code.strip(),
                        "redirect_uri": f"{base}/api/integrations/slack/callback",
                    },
                )
            data = resp.json()
        except Exception:
            return JSONResponse({"ok": False, "error": "slack oauth exchange failed"}, status_code=502)

        if not data.get("ok"):
            return JSONResponse(
                {"ok": False, "error": str(data.get("error") or "slack oauth failed")},
                status_code=400,
            )

        team = data.get("team") or {}
        incoming = data.get("incoming_webhook") or {}
        team_id = str(team.get("id") or "unknown-team")
        team_name = str(team.get("name") or "")
        channel = str(incoming.get("channel") or "")
        bot_token_present = bool(data.get("access_token"))
        record = store.save_installation(
            provider="slack",
            external_id=team_id,
            account_name=team_name,
            channel=channel,
            token_present=bot_token_present,
        )
        if _wants_json(request):
            return JSONResponse({"ok": True, "installation": record})
        return RedirectResponse("/app?installed=slack", status_code=302)

    @app.post("/api/integrations/slack/actions")
    async def slack_actions(request: Request):
        settings: Settings = request.app.state.settings
        signing_secret = settings.slack_signing_secret.strip()
        if not signing_secret:
            return JSONResponse(
                {"ok": False, "error": "slack_signing_secret_not_configured"},
                status_code=503,
            )

        raw_body = await request.body()
        ts_header = request.headers.get("x-slack-request-timestamp")
        sig_header = request.headers.get("x-slack-signature")
        if not verify_slack_signature(raw_body, ts_header, sig_header, signing_secret):
            return JSONResponse({"ok": False, "error": "invalid slack signature"}, status_code=401)

        content_type = (request.headers.get("content-type") or "").lower()
        payload_dict: dict[str, Any] = {}
        if "application/json" in content_type:
            try:
                parsed = json.loads(raw_body.decode("utf-8"))
                payload_dict = parsed if isinstance(parsed, dict) else {}
            except Exception:
                return JSONResponse({"ok": False, "error": "invalid json payload"}, status_code=400)
        else:
            parsed_form = parse_qs(raw_body.decode("utf-8", errors="replace"), keep_blank_values=False)
            raw_payload = (parsed_form.get("payload") or [""])[0]
            if not raw_payload:
                return JSONResponse({"ok": False, "error": "missing payload field"}, status_code=400)
            try:
                parsed = json.loads(raw_payload)
                payload_dict = parsed if isinstance(parsed, dict) else {}
            except Exception:
                return JSONResponse({"ok": False, "error": "invalid payload json"}, status_code=400)

        actions = payload_dict.get("actions") or []
        if not isinstance(actions, list) or not actions:
            return JSONResponse({"ok": False, "error": "missing actions"}, status_code=400)
        first = actions[0] if isinstance(actions[0], dict) else {}
        action_id = str(first.get("action_id") or "")
        triage_id = str(first.get("value") or "")
        user_obj = payload_dict.get("user") or {}
        actor = str(user_obj.get("username") or user_obj.get("id") or "slack-user")
        actor, _ = redact_secrets(actor)
        slack_user_id = str(user_obj.get("id") or "").strip()

        store = request.app.state.store
        eff_ws = None
        if action_id in ("guardops_approve_pr", "guardops_reject_pr") and triage_id:
            stored = store.load_triage(triage_id)
            if stored is not None:
                triage_ws_id = stored.get("workspace_id")
                if triage_ws_id:
                    eff_ws = store.get_workspace(str(triage_ws_id))
                else:
                    eff_ws = store.find_workspace_for_repo(
                        owner=str(stored.get("owner") or ""),
                        repo=str(stored.get("repo") or ""),
                    )
                caller_role = None
                if eff_ws is not None:
                    caller_role = store.get_member_role(eff_ws["id"], actor)
                    if caller_role is None and slack_user_id:
                        caller_role = store.get_member_role(eff_ws["id"], slack_user_id)
                if not can_approve(caller_role):
                    record_rbac_denial(
                        store,
                        workspace_id=eff_ws["id"] if eff_ws else None,
                        username=actor,
                        role=caller_role,
                        attempted_action=f"slack_{action_id}",
                        triage_id=triage_id,
                    )
                    denial_text = (
                        f"GuardOps RBAC denied: @{actor} does not have approver or owner permissions "
                        "for this workspace. Ask a workspace owner to grant the approver role."
                    )
                    return JSONResponse(
                        {
                            "ok": False,
                            "decision": "rbac_denied",
                            "error": "Forbidden: approver or owner role required for Slack approve/reject actions.",
                            "reasons": ["rbac_denied"],
                            "replace_original": False,
                            "text": denial_text,
                        },
                        status_code=403,
                    )

        outcome = handle_slack_action(
            action_id=action_id,
            triage_id=triage_id,
            actor=actor,
            settings=settings,
            store=store,
            opa=request.app.state.opa,
            memory=request.app.state.memory,
            github=request.app.state.github,
            channel="slack",
            workspace_id=eff_ws["id"] if eff_ws else None,
            workspace_policy=eff_ws["policy"] if eff_ws else None,
        )
        slack_resp = dict(outcome["slack_response"])
        slack_resp["ok"] = outcome["ok"]
        slack_resp["decision"] = outcome["decision"]
        if outcome.get("reasons"):
            slack_resp["reasons"] = outcome["reasons"]
        if outcome.get("pull_request"):
            slack_resp["pull_request"] = outcome["pull_request"]
        status_code = 404 if outcome["status_code"] == 404 else (400 if outcome["status_code"] == 400 else 200)
        return JSONResponse(slack_resp, status_code=status_code)

    @app.get("/api/integrations/status")
    def integrations_status(request: Request):
        if _session(request) is None:
            return JSONResponse({"error": "sign in first"}, status_code=401)
        settings: Settings = request.app.state.settings
        store: TelemetryStore = request.app.state.store
        base = _public_base_url(request, settings)
        gh_installs = store.list_installations("github")
        slack_installs = store.list_installations("slack")
        return JSONResponse(
            {
                "github": {
                    "configured": bool(settings.github_app_slug),
                    "app_id_configured": bool(settings.github_app_id),
                    "private_key_configured": bool(settings.github_app_private_key),
                    "slug": settings.github_app_slug,
                    "install_url": f"{base}/api/integrations/github/install",
                    "manifest_url": f"{base}/api/integrations/github/manifest",
                    "callback_url": f"{base}/api/integrations/github/callback",
                    "webhook_url": f"{base}/api/webhooks/github",
                    "installations": gh_installs,
                },
                "slack": {
                    "configured": bool(settings.slack_client_id and settings.slack_client_secret),
                    "signing_configured": bool(settings.slack_signing_secret),
                    "webhook_configured": bool(settings.slack_webhook_url),
                    "install_url": f"{base}/api/integrations/slack/install",
                    "actions_url": f"{base}/api/integrations/slack/actions",
                    "callback_url": f"{base}/api/integrations/slack/callback",
                    "installations": slack_installs,
                },
            }
        )

    @app.post("/api/integrations/slack/simulate-action")
    async def slack_simulate_action(request: Request):
        session = _session(request)
        if session is None:
            return JSONResponse({"error": "sign in first"}, status_code=401)
        body = await _json_body(request)
        if not csrf_ok(session, str(body.get("csrf") or "")):
            return JSONResponse({"error": "CSRF token did not match."}, status_code=400)
        triage_id = str(body.get("triage_id") or "").strip()
        action = str(body.get("action") or "").strip().lower()
        if not triage_id:
            return JSONResponse({"error": "triage_id is required"}, status_code=400)
        action_map = {
            "approve": "guardops_approve_pr",
            "guardops_approve_pr": "guardops_approve_pr",
            "reject": "guardops_reject_pr",
            "guardops_reject_pr": "guardops_reject_pr",
        }
        action_id = action_map.get(action)
        if not action_id:
            return JSONResponse({"error": "action must be 'approve' or 'reject'"}, status_code=400)

        username = str(session.get("u") or session.get("user") or "demo")
        store = request.app.state.store
        stored = store.load_triage(triage_id)
        triage_ws_id = stored.get("workspace_id") if isinstance(stored, dict) else None
        if triage_ws_id:
            eff_ws = store.get_workspace(str(triage_ws_id))
            caller_role = store.get_member_role(str(triage_ws_id), username) if eff_ws else None
        else:
            eff_ws, caller_role = ensure_active_workspace(store, username)
        if not can_approve(caller_role):
            record_rbac_denial(
                store,
                workspace_id=eff_ws["id"] if eff_ws else None,
                username=username,
                role=caller_role,
                attempted_action=f"slack_{action}",
                triage_id=triage_id,
            )
            return JSONResponse(
                {
                    "ok": False,
                    "decision": "rbac_denied",
                    "error": "Forbidden: approver or owner role required for Slack approve/reject actions.",
                    "reasons": ["rbac_denied"],
                },
                status_code=403,
            )

        outcome = handle_slack_action(
            action_id=action_id,
            triage_id=triage_id,
            actor=username,
            settings=request.app.state.settings,
            store=store,
            opa=request.app.state.opa,
            memory=request.app.state.memory,
            github=request.app.state.github,
            channel="slack",
            workspace_id=eff_ws["id"] if eff_ws else None,
            workspace_policy=eff_ws["policy"] if eff_ws else None,
        )
        return JSONResponse(
            {
                "ok": outcome["ok"],
                "decision": outcome["decision"],
                "error": outcome.get("error"),
                "reasons": outcome.get("reasons", []),
                "pull_request": outcome.get("pull_request"),
                "slack_response": outcome["slack_response"],
                "triage": outcome.get("triage"),
            },
            status_code=outcome["status_code"],
        )
