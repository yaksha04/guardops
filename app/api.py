"""JSON API for the React dashboard.

The Jinja pages stay on /login and /triage so the existing form tests keep
working. This module is the same pipeline with a JSON body and the session
cookie. Writes still require the CSRF token stored in that cookie.
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.auth import COOKIE, csrf_ok, new_session, passwords_match, read_session
from app.fixtures.samples import SAMPLES
from app.pipeline import build_triage_request, open_draft_pr, run_triage
from app.guardrails import evaluate_guardrails
from app.workspaces import can_approve, ensure_active_workspace, record_rbac_denial


def register_api(app: FastAPI) -> None:
    @app.get("/api/session")
    def session(request: Request):
        current = _session(request)
        if current is None:
            return JSONResponse({"authenticated": False}, status_code=401)
        return {"authenticated": True, "user": current["u"], "csrf": current["csrf"]}

    @app.post("/api/login")
    async def login(request: Request):
        body = await _body(request)
        settings = request.app.state.settings
        username = str(body.get("username", ""))
        password = str(body.get("password", ""))
        username = username.strip()
        demo_ok = passwords_match(username, settings.demo_username) and passwords_match(password, settings.demo_password)
        if not demo_ok and not request.app.state.users.verify(username, password):
            return JSONResponse({"error": "Unknown username or password."}, status_code=401)
        return _issue_session(settings, username if not demo_ok else settings.demo_username)
        response.set_cookie(
            COOKIE,
            token,
            httponly=True,
            samesite="lax",
            secure=settings.cookie_secure,
            max_age=settings.session_max_age_sec,
        )
        return response

    @app.post("/api/signup")
    async def signup(request: Request):
        body = await _body(request)
        settings = request.app.state.settings
        username = str(body.get("username", ""))
        password = str(body.get("password", ""))
        confirm = body.get("confirm")
        if confirm is not None and str(confirm) != password:
            return JSONResponse({"error": "The two passwords do not match."}, status_code=400)
        error = request.app.state.users.create(username, password, reserved=settings.demo_username)
        if error:
            status = 409 if "already taken" in error else 400
            return JSONResponse({"error": error}, status_code=status)
        return _issue_session(settings, username.strip(), status_code=201)

    @app.post("/api/logout")
    async def logout(request: Request):
        current = _session(request)
        body = await _body(request)
        if not csrf_ok(current, str(body.get("csrf", ""))):
            return JSONResponse({"error": "CSRF token did not match."}, status_code=400)
        response = JSONResponse({"authenticated": False})
        response.delete_cookie(COOKIE)
        return response

    @app.get("/api/samples")
    def samples(request: Request):
        if _session(request) is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        return [{"id": key, "title": value["title"]} for key, value in SAMPLES.items()]

    @app.get("/api/activity")
    def activity(request: Request):
        if _session(request) is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        rows = request.app.state.store.recent_events(limit=8)
        return [
            {
                "id": row.id,
                "created_at": row.created_at,
                "kind": row.kind,
                "latency_ms": row.latency_ms,
                "triage_duration_sec": row.triage_duration_sec,
                "error_count": row.error_count,
                "detail": row.detail,
            }
            for row in rows
            if row.kind == "triage"
        ]

    @app.post("/api/triage")
    async def triage(request: Request):
        current = _session(request)
        body = await _body(request)
        if current is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        if not csrf_ok(current, str(body.get("csrf", ""))):
            return JSONResponse({"error": "CSRF token did not match."}, status_code=400)
        store = request.app.state.store
        ws, _role = ensure_active_workspace(store, str(current["u"]))
        gr = evaluate_guardrails(store, ws["id"])
        if not gr["allowed"]:
            store.write_audit(
                action="triage_blocked_guardrail",
                allow=False,
                reasons=gr["reasons"],
                redacted_input={"workspace_id": ws["id"], "actor": str(current["u"])},
                workspace_id=ws["id"],
            )
            msg = (
                "Circuit breaker is open for this workspace. An owner must reset it."
                if gr["circuit_breaker_open"]
                else "Workspace daily triage limit or cost cap exceeded."
            )
            return JSONResponse(
                {"error": msg, "reasons": gr["reasons"], "guardrails": gr["opa_guardrails"]},
                status_code=gr["http_status"],
            )
        try:
            payload = build_triage_request(body)
            outcome = run_triage(
                **payload,
                human_approved=False,
                workspace_id=ws["id"],
                workspace_policy=ws["policy"],
                **_services(request),
            )
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        return outcome

    @app.get("/api/triages")
    def recent_triages(request: Request):
        if _session(request) is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        return request.app.state.store.recent_triages(limit=12)

    @app.get("/api/triage/{triage_id}")
    def get_triage(request: Request, triage_id: str):
        if _session(request) is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        stored = request.app.state.store.load_triage(triage_id)
        if stored is None:
            return JSONResponse({"error": "Triage not found."}, status_code=404)
        return stored

    @app.post("/api/triage/{triage_id}/approve")
    async def approve(request: Request, triage_id: str):
        current = _session(request)
        body = await _body(request)
        if current is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        if not csrf_ok(current, str(body.get("csrf", ""))):
            return JSONResponse({"error": "CSRF token did not match."}, status_code=400)
        services = _services(request)
        username = str(current["u"])
        store = services["store"]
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
                attempted_action="approve_draft_pr",
                triage_id=triage_id,
            )
            return JSONResponse(
                {
                    "ok": False,
                    "error": "Forbidden: approver or owner role required to approve Draft PRs.",
                    "reasons": ["rbac_denied"],
                },
                status_code=403,
            )
        result = open_draft_pr(
            triage_id,
            settings=services["settings"],
            store=store,
            opa=services["opa"],
            memory=services["memory"],
            github=request.app.state.github,
            workspace_id=eff_ws["id"] if eff_ws else None,
            workspace_policy=eff_ws["policy"] if eff_ws else None,
        )
        status = 200 if result.get("ok") else 403
        return JSONResponse(result, status_code=status)


def _session(request: Request):
    return read_session(request.app.state.settings, request.cookies.get(COOKIE))


async def _body(request: Request) -> dict:
    try:
        payload = await request.json()
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _services(request: Request) -> dict:
    settings = request.app.state.settings
    return {
        "settings": settings,
        "store": request.app.state.store,
        "opa": request.app.state.opa,
        "memory": request.app.state.memory,
        "owner": settings.github_owner,
        "repo": settings.github_repo,
    }




def _issue_session(settings, username: str, status_code: int = 200) -> JSONResponse:
    token = new_session(settings, username)
    issued = read_session(settings, token)
    response = JSONResponse(
        {"authenticated": True, "user": username, "csrf": issued["csrf"] if issued else ""},
        status_code=status_code,
    )
    response.set_cookie(
        COOKIE,
        token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=settings.session_max_age_sec,
    )
    return response
