"""Team Workspaces, RBAC, Visual OPA Policy Builder, Encrypted BYOK & Audit Export."""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import re
import uuid
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from app.auth import COOKIE, csrf_ok, read_session
from app.config import Settings
from app.scrubber import redact_secrets
from app.telemetry import TelemetryStore

VALID_ROLES = frozenset({"owner", "approver", "viewer"})
VALID_BYOK_PROVIDERS = frozenset({"none", "groq", "openai", "anthropic"})

DEFAULT_BYOK_API_BASES: dict[str, str] = {
    "groq": "https://api.groq.com/openai/v1",
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
}

DEFAULT_BYOK_MODELS: dict[str, str] = {
    "groq": "openai/gpt-oss-120b",
    "openai": "gpt-4o-mini",
    "anthropic": "claude-3-5-haiku-latest",
}

DEFAULT_POLICY: dict[str, Any] = {
    "protected_branches": ["main", "master", "production"],
    "protected_paths": [".github/workflows/", "infra/", "k8s/prod/", ".env"],
    "require_sandbox_pass": True,
    "min_confidence": 0.7,
}

_USERNAME_RE = re.compile(r"^[A-Za-z0-9._@-]{2,64}$")
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _slugify(name: str) -> str:
    slug = _SLUG_RE.sub("-", name.strip().lower()).strip("-")
    return (slug or "workspace")[:48]


def _fernet(secret_key: str) -> Fernet:
    digest = hashlib.sha256(secret_key.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_api_key(api_key: str, *, secret_key: str) -> tuple[str, str]:
    """Encrypt a BYOK API key with Fernet and return (ciphertext, masked_hint)."""
    clean = api_key.strip()
    if not clean:
        raise ValueError("api_key is required")
    token = _fernet(secret_key).encrypt(clean.encode("utf-8")).decode("ascii")
    tail = clean[-4:] if len(clean) >= 4 else ""
    hint = f"••••{tail}"
    return token, hint


def decrypt_api_key(ciphertext: str, *, secret_key: str) -> str:
    if not ciphertext:
        return ""
    return _fernet(secret_key).decrypt(ciphertext.encode("ascii")).decode("utf-8")


def sanitize_workspace(ws: dict[str, Any]) -> dict[str, Any]:
    """Strip internal encrypted key column before returning any workspace dict."""
    return {k: v for k, v in ws.items() if not str(k).startswith("_")}


def resolve_workspace_llm_settings(
    store: TelemetryStore | None,
    workspace_id: str | None,
    settings: Settings,
) -> tuple[Settings, dict[str, Any]]:
    """Return effective LLM Settings and non-secret metadata for a workspace.

    When the workspace has a valid encrypted BYOK key, decrypt it in memory only
    and build a derived Settings object using that key, provider API base, and
    model. Never include the decrypted key in the returned metadata. Falls back
    to the default Settings if BYOK is unconfigured or cannot be decrypted.
    """
    default_meta: dict[str, Any] = {
        "source": "default",
        "provider": "default",
        "model": settings.llm_model_v2,
        "api_base": settings.llm_api_base,
        "key_hint": "",
    }
    if store is None or not workspace_id:
        return settings, default_meta

    ws = store.get_workspace(workspace_id)
    if not ws:
        return settings, default_meta

    byok = ws.get("byok") or {}
    provider = str(byok.get("provider") or "none").strip().lower()
    key_enc = str(ws.get("_byok_key_enc") or "")
    if provider == "none" or provider not in DEFAULT_BYOK_API_BASES or not key_enc:
        return settings, default_meta

    try:
        decrypted_key = decrypt_api_key(key_enc, secret_key=settings.secret_key).strip()
    except (InvalidToken, ValueError):
        return settings, default_meta

    if not decrypted_key:
        return settings, default_meta

    api_base = (str(byok.get("api_base") or "").strip() or DEFAULT_BYOK_API_BASES[provider]).rstrip("/")
    model = str(byok.get("model") or "").strip() or DEFAULT_BYOK_MODELS[provider]
    effective = replace(
        settings,
        llm_api_key=decrypted_key,
        llm_api_base=api_base,
        llm_model_v1=model,
        llm_model_v2=model,
    )
    meta: dict[str, Any] = {
        "source": "byok",
        "provider": provider,
        "model": model,
        "api_base": api_base,
        "key_hint": str(byok.get("key_hint") or ""),
    }
    return effective, meta


def validate_policy(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize Visual OPA Policy Builder rules."""
    if not isinstance(raw, dict):
        raise ValueError("policy must be an object")

    branches_raw = raw.get("protected_branches", DEFAULT_POLICY["protected_branches"])
    paths_raw = raw.get("protected_paths", DEFAULT_POLICY["protected_paths"])
    require_sandbox = raw.get("require_sandbox_pass", DEFAULT_POLICY["require_sandbox_pass"])
    min_conf_raw = raw.get("min_confidence", DEFAULT_POLICY["min_confidence"])

    if not isinstance(branches_raw, list):
        raise ValueError("protected_branches must be a list of strings")
    if not isinstance(paths_raw, list):
        raise ValueError("protected_paths must be a list of strings")
    if not isinstance(require_sandbox, bool):
        raise ValueError("require_sandbox_pass must be a boolean")

    try:
        min_conf = float(min_conf_raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("min_confidence must be a number between 0.50 and 0.99") from exc
    if not (0.5 <= min_conf <= 0.99):
        raise ValueError("min_confidence must be between 0.50 and 0.99")

    branches: list[str] = []
    for item in branches_raw[:50]:
        text = str(item).strip()
        if text and len(text) <= 120 and text not in branches:
            branches.append(text)

    paths: list[str] = []
    for item in paths_raw[:50]:
        text = str(item).strip()
        if text and len(text) <= 200 and text not in paths:
            paths.append(text)

    return {
        "protected_branches": branches,
        "protected_paths": paths,
        "require_sandbox_pass": require_sandbox,
        "min_confidence": round(min_conf, 2),
    }


def render_workspace_rego(workspace_name: str, policy: dict[str, Any]) -> str:
    """Render a live Rego preview reflecting this workspace's visual OPA rules."""
    branches = json.dumps(policy.get("protected_branches", []), indent=4)
    paths = json.dumps(policy.get("protected_paths", []), indent=4)
    min_conf = float(policy.get("min_confidence", 0.7))
    req_sandbox = "true" if policy.get("require_sandbox_pass", True) else "false"
    safe_name = workspace_name.replace("\n", " ").strip() or "Workspace"
    return (
        f"# GuardOps Live Workspace Policy — {safe_name}\n"
        f"package guardops.workspace_policy\n\n"
        f"import rego.v1\n\n"
        f"protected_branches := {branches}\n\n"
        f"protected_paths := {paths}\n\n"
        f"min_confidence := {min_conf:.2f}\n"
        f"require_sandbox_pass := {req_sandbox}\n\n"
        f"deny contains \"workspace_protected_branch\" if {{\n"
        f"    some b in protected_branches\n"
        f"    input.target_branch == b\n"
        f"}}\n\n"
        f"deny contains \"workspace_protected_path\" if {{\n"
        f"    some p in protected_paths\n"
        f"    some f in input.files_changed\n"
        f"    f == p\n"
        f"}}\n\n"
        f"deny contains \"workspace_protected_path\" if {{\n"
        f"    some p in protected_paths\n"
        f"    some f in input.files_changed\n"
        f"    startswith(f, p)\n"
        f"}}\n\n"
        f"deny contains \"workspace_low_confidence\" if {{\n"
        f"    input.confidence < min_confidence\n"
        f"}}\n"
    )


def can_approve(role: str | None) -> bool:
    return role in {"owner", "approver"}


def can_manage_workspace(role: str | None) -> bool:
    return role == "owner"


def ensure_active_workspace(store: TelemetryStore, username: str) -> tuple[dict[str, Any], str]:
    """Return (workspace, role) for the user, auto-provisioning a default workspace on first access."""
    active_id = store.get_active_workspace_id(username)
    if active_id:
        role = store.get_member_role(active_id, username)
        if role:
            ws = store.get_workspace(active_id)
            if ws is not None:
                return ws, role

    existing = store.list_user_workspaces(username)
    if existing:
        first = existing[0]
        store.set_active_workspace_id(username, first["id"])
        return first, str(first["role"])

    ws_id = f"ws_{uuid.uuid4().hex[:10]}"
    ws_name = f"{username}'s Workspace"
    ws = store.create_workspace(
        workspace_id=ws_id,
        name=ws_name,
        slug=_slugify(ws_name),
        created_by=username,
        policy=dict(DEFAULT_POLICY),
    )
    store.set_active_workspace_id(username, ws_id)
    return ws, "owner"


def record_rbac_denial(
    store: TelemetryStore,
    *,
    workspace_id: str | None,
    username: str,
    role: str | None,
    attempted_action: str,
    triage_id: str | None = None,
) -> None:
    role_label = role or "non_member"
    store.write_audit(
        action="rbac_denied",
        allow=False,
        reasons=["rbac_denied", f"role:{role_label}", f"attempted:{attempted_action}"],
        redacted_input={
            "username": username,
            "role": role_label,
            "attempted_action": attempted_action,
            "workspace_id": workspace_id,
        },
        triage_id=triage_id,
        workspace_id=workspace_id,
    )


def _current_payload(store: TelemetryStore, username: str) -> dict[str, Any]:
    ws, role = ensure_active_workspace(store, username)
    clean_ws = sanitize_workspace(ws)
    all_ws = [
        {
            "id": item["id"],
            "name": item["name"],
            "slug": item["slug"],
            "role": item["role"],
            "created_at": item["created_at"],
            "byok": item["byok"],
        }
        for item in store.list_user_workspaces(username)
    ]
    members = store.list_workspace_members(ws["id"])
    audit_rows = store.recent_audit(limit=500, workspace_id=ws["id"])
    return {
        "workspace": clean_ws,
        "role": role,
        "workspaces": all_ws,
        "members": members,
        "policy": clean_ws["policy"],
        "byok": clean_ws["byok"],
        "rego_preview": render_workspace_rego(clean_ws["name"], clean_ws["policy"]),
        "audit_count": len(audit_rows),
    }


def _session(request: Request) -> dict[str, Any] | None:
    return read_session(request.app.state.settings, request.cookies.get(COOKIE))


async def _json_body(request: Request) -> dict[str, Any]:
    try:
        data = await request.json()
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _extract_csrf(request: Request, body: dict[str, Any]) -> str:
    return str(body.get("csrf") or request.headers.get("X-CSRF-Token") or "")


def register_workspaces(app: FastAPI) -> None:
    @app.get("/api/workspaces/current")
    def get_current_workspace(request: Request):
        current = _session(request)
        if current is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        return _current_payload(request.app.state.store, str(current["u"]))

    @app.post("/api/workspaces")
    async def create_workspace(request: Request):
        current = _session(request)
        if current is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        body = await _json_body(request)
        if not csrf_ok(current, _extract_csrf(request, body)):
            return JSONResponse({"error": "CSRF token did not match."}, status_code=400)
        name = str(body.get("name") or "").strip()
        if not name or len(name) > 80:
            return JSONResponse({"error": "Workspace name must be 1–80 characters."}, status_code=400)

        username = str(current["u"])
        store: TelemetryStore = request.app.state.store
        ws_id = f"ws_{uuid.uuid4().hex[:10]}"
        store.create_workspace(
            workspace_id=ws_id,
            name=name,
            slug=_slugify(name),
            created_by=username,
            policy=dict(DEFAULT_POLICY),
        )
        store.set_active_workspace_id(username, ws_id)
        store.write_audit(
            action="workspace_created",
            allow=True,
            reasons=["workspace_created"],
            redacted_input={"actor": username, "workspace_id": ws_id, "name": name},
            workspace_id=ws_id,
        )
        return JSONResponse(_current_payload(store, username), status_code=201)

    @app.post("/api/workspaces/{ws_id}/switch")
    async def switch_workspace(request: Request, ws_id: str):
        current = _session(request)
        if current is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        body = await _json_body(request)
        if not csrf_ok(current, _extract_csrf(request, body)):
            return JSONResponse({"error": "CSRF token did not match."}, status_code=400)

        username = str(current["u"])
        store: TelemetryStore = request.app.state.store
        ws = store.get_workspace(ws_id)
        role = store.get_member_role(ws_id, username) if ws is not None else None
        if ws is None or role is None:
            record_rbac_denial(
                store,
                workspace_id=ws_id if ws is not None else None,
                username=username,
                role=role,
                attempted_action="workspace_switch",
            )
            return JSONResponse(
                {"error": "Forbidden: you are not a member of this workspace.", "reasons": ["rbac_denied"]},
                status_code=403,
            )
        store.set_active_workspace_id(username, ws_id)
        return _current_payload(store, username)

    @app.post("/api/workspaces/{ws_id}/members")
    async def add_or_update_member(request: Request, ws_id: str):
        current = _session(request)
        if current is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        body = await _json_body(request)
        if not csrf_ok(current, _extract_csrf(request, body)):
            return JSONResponse({"error": "CSRF token did not match."}, status_code=400)

        username = str(current["u"])
        store: TelemetryStore = request.app.state.store
        ws = store.get_workspace(ws_id)
        caller_role = store.get_member_role(ws_id, username) if ws is not None else None
        if ws is None or not can_manage_workspace(caller_role):
            record_rbac_denial(
                store,
                workspace_id=ws_id if ws is not None else None,
                username=username,
                role=caller_role,
                attempted_action="manage_members",
            )
            return JSONResponse(
                {"error": "Forbidden: owner role required to manage members.", "reasons": ["rbac_denied"]},
                status_code=403,
            )

        target_user = str(body.get("username") or "").strip()
        target_role = str(body.get("role") or "").strip().lower()
        if not _USERNAME_RE.match(target_user):
            return JSONResponse({"error": "Invalid username (2–64 chars, letters/numbers/._-@)."}, status_code=400)
        if target_role not in VALID_ROLES:
            return JSONResponse({"error": "role must be 'owner', 'approver', or 'viewer'."}, status_code=400)

        member = store.upsert_workspace_member(
            workspace_id=ws_id,
            username=target_user,
            role=target_role,
            added_by=username,
        )
        store.write_audit(
            action="member_updated",
            allow=True,
            reasons=["member_updated"],
            redacted_input={
                "actor": username,
                "target_user": target_user,
                "role": target_role,
                "workspace_id": ws_id,
            },
            workspace_id=ws_id,
        )
        return {"ok": True, "member": member, "members": store.list_workspace_members(ws_id)}

    @app.put("/api/workspaces/{ws_id}/policy")
    async def update_policy(request: Request, ws_id: str):
        current = _session(request)
        if current is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        body = await _json_body(request)
        if not csrf_ok(current, _extract_csrf(request, body)):
            return JSONResponse({"error": "CSRF token did not match."}, status_code=400)

        username = str(current["u"])
        store: TelemetryStore = request.app.state.store
        ws = store.get_workspace(ws_id)
        caller_role = store.get_member_role(ws_id, username) if ws is not None else None
        if ws is None or not can_manage_workspace(caller_role):
            record_rbac_denial(
                store,
                workspace_id=ws_id if ws is not None else None,
                username=username,
                role=caller_role,
                attempted_action="update_policy",
            )
            return JSONResponse(
                {"error": "Forbidden: owner role required to update OPA policy.", "reasons": ["rbac_denied"]},
                status_code=403,
            )

        try:
            policy = validate_policy(body)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

        updated = store.update_workspace_policy(ws_id, policy)
        store.write_audit(
            action="policy_updated",
            allow=True,
            reasons=["policy_updated"],
            redacted_input={"actor": username, "policy": policy, "workspace_id": ws_id},
            workspace_id=ws_id,
        )
        ws_name = updated["name"] if updated else ws["name"]
        return {
            "ok": True,
            "policy": policy,
            "rego_preview": render_workspace_rego(ws_name, policy),
        }

    @app.get("/api/workspaces/{ws_id}/policy/rego")
    def get_policy_rego(request: Request, ws_id: str):
        current = _session(request)
        if current is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        username = str(current["u"])
        store: TelemetryStore = request.app.state.store
        ws = store.get_workspace(ws_id)
        role = store.get_member_role(ws_id, username) if ws is not None else None
        if ws is None or role is None:
            record_rbac_denial(
                store,
                workspace_id=ws_id if ws is not None else None,
                username=username,
                role=role,
                attempted_action="read_policy_rego",
            )
            return JSONResponse(
                {"error": "Forbidden: workspace membership required.", "reasons": ["rbac_denied"]},
                status_code=403,
            )
        return {
            "workspace_id": ws_id,
            "workspace_name": ws["name"],
            "policy": ws["policy"],
            "rego": render_workspace_rego(ws["name"], ws["policy"]),
        }

    @app.put("/api/workspaces/{ws_id}/byok")
    async def update_byok(request: Request, ws_id: str):
        current = _session(request)
        if current is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        body = await _json_body(request)
        if not csrf_ok(current, _extract_csrf(request, body)):
            return JSONResponse({"error": "CSRF token did not match."}, status_code=400)

        username = str(current["u"])
        store: TelemetryStore = request.app.state.store
        ws = store.get_workspace(ws_id)
        caller_role = store.get_member_role(ws_id, username) if ws is not None else None
        if ws is None or not can_manage_workspace(caller_role):
            record_rbac_denial(
                store,
                workspace_id=ws_id if ws is not None else None,
                username=username,
                role=caller_role,
                attempted_action="update_byok",
            )
            return JSONResponse(
                {"error": "Forbidden: owner role required to configure BYOK.", "reasons": ["rbac_denied"]},
                status_code=403,
            )

        provider = str(body.get("provider") or "none").strip().lower()
        model = str(body.get("model") or "").strip()[:120]
        api_base = str(body.get("api_base") or "").strip()[:200]
        raw_key = str(body.get("api_key") or "").strip()

        if provider not in VALID_BYOK_PROVIDERS:
            return JSONResponse(
                {"error": "provider must be one of: none, groq, openai, anthropic."},
                status_code=400,
            )

        if provider == "none":
            updated = store.clear_workspace_byok(ws_id)
            store.write_audit(
                action="byok_cleared",
                allow=True,
                reasons=["byok_cleared"],
                redacted_input={"actor": username, "workspace_id": ws_id},
                workspace_id=ws_id,
            )
            return {"ok": True, "byok": sanitize_workspace(updated)["byok"] if updated else {}}

        if not raw_key:
            return JSONResponse({"error": "api_key is required when provider is selected."}, status_code=400)

        key_enc, key_hint = encrypt_api_key(raw_key, secret_key=request.app.state.settings.secret_key)
        updated = store.update_workspace_byok(
            ws_id,
            provider=provider,
            model=model,
            api_base=api_base,
            key_enc=key_enc,
            key_hint=key_hint,
        )
        store.write_audit(
            action="byok_updated",
            allow=True,
            reasons=["byok_updated"],
            redacted_input={
                "actor": username,
                "provider": provider,
                "model": model,
                "api_base": api_base,
                "key_hint": key_hint,
                "workspace_id": ws_id,
            },
            workspace_id=ws_id,
        )
        return {"ok": True, "byok": sanitize_workspace(updated)["byok"] if updated else {}}

    @app.delete("/api/workspaces/{ws_id}/byok")
    async def delete_byok(request: Request, ws_id: str):
        current = _session(request)
        if current is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        body = await _json_body(request)
        if not csrf_ok(current, _extract_csrf(request, body)):
            return JSONResponse({"error": "CSRF token did not match."}, status_code=400)

        username = str(current["u"])
        store: TelemetryStore = request.app.state.store
        ws = store.get_workspace(ws_id)
        caller_role = store.get_member_role(ws_id, username) if ws is not None else None
        if ws is None or not can_manage_workspace(caller_role):
            record_rbac_denial(
                store,
                workspace_id=ws_id if ws is not None else None,
                username=username,
                role=caller_role,
                attempted_action="delete_byok",
            )
            return JSONResponse(
                {"error": "Forbidden: owner role required to clear BYOK.", "reasons": ["rbac_denied"]},
                status_code=403,
            )

        updated = store.clear_workspace_byok(ws_id)
        store.write_audit(
            action="byok_cleared",
            allow=True,
            reasons=["byok_cleared"],
            redacted_input={"actor": username, "workspace_id": ws_id},
            workspace_id=ws_id,
        )
        return {"ok": True, "byok": sanitize_workspace(updated)["byok"] if updated else {}}

    @app.get("/api/workspaces/{ws_id}/audit/export")
    def export_audit_log(request: Request, ws_id: str, format: str = "json"):
        current = _session(request)
        if current is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        username = str(current["u"])
        store: TelemetryStore = request.app.state.store
        ws = store.get_workspace(ws_id)
        role = store.get_member_role(ws_id, username) if ws is not None else None
        if ws is None or role is None:
            record_rbac_denial(
                store,
                workspace_id=ws_id if ws is not None else None,
                username=username,
                role=role,
                attempted_action="export_audit_log",
            )
            return JSONResponse(
                {"error": "Forbidden: workspace membership required to export audit logs.", "reasons": ["rbac_denied"]},
                status_code=403,
            )

        fmt = (format or "json").strip().lower()
        if fmt not in {"json", "csv"}:
            return JSONResponse({"error": "format must be 'json' or 'csv'."}, status_code=400)

        raw_rows = store.recent_audit(limit=1000, workspace_id=ws_id)
        clean_rows: list[dict[str, Any]] = []
        for row in raw_rows:
            scrubbed_input, _ = redact_secrets(str(row.get("input_redacted") or ""))
            clean_rows.append(
                {
                    "id": row["id"],
                    "created_at": row["created_at"],
                    "workspace_id": row["workspace_id"] or ws_id,
                    "triage_id": row["triage_id"] or "",
                    "action": row["action"],
                    "allow": row["allow"],
                    "reasons": row["reasons"],
                    "input_redacted": scrubbed_input,
                }
            )

        safe_ws_id = re.sub(r"[^A-Za-z0-9_-]+", "", ws_id) or "workspace"
        if fmt == "csv":
            buf = io.StringIO()
            fieldnames = [
                "id",
                "created_at",
                "workspace_id",
                "triage_id",
                "action",
                "allow",
                "reasons",
                "input_redacted",
            ]
            writer = csv.DictWriter(buf, fieldnames=fieldnames)
            writer.writeheader()
            for item in clean_rows:
                writer.writerow(
                    {
                        **item,
                        "allow": "true" if item["allow"] else "false",
                        "reasons": ";".join(item["reasons"]),
                    }
                )
            return Response(
                content=buf.getvalue(),
                media_type="text/csv; charset=utf-8",
                headers={
                    "Content-Disposition": f'attachment; filename="guardops-audit-{safe_ws_id}.csv"',
                },
            )

        payload = {
            "workspace_id": ws_id,
            "workspace_name": ws["name"],
            "exported_at": _utc_now(),
            "exported_by": username,
            "count": len(clean_rows),
            "events": clean_rows,
        }
        return Response(
            content=json.dumps(payload, indent=2, sort_keys=True),
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="guardops-audit-{safe_ws_id}.json"',
            },
        )
