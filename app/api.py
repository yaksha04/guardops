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
        if not (passwords_match(username, settings.demo_username) and passwords_match(password, settings.demo_password)):
            return JSONResponse({"error": "Unknown username or password."}, status_code=401)
        token = new_session(settings, settings.demo_username)
        issued = read_session(settings, token)
        response = JSONResponse(
            {"authenticated": True, "user": settings.demo_username, "csrf": issued["csrf"] if issued else ""}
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
        try:
            payload = build_triage_request(body)
            outcome = run_triage(**payload, human_approved=False, **_services(request))
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        return outcome

    @app.post("/api/triage/{triage_id}/approve")
    async def approve(request: Request, triage_id: str):
        current = _session(request)
        body = await _body(request)
        if current is None:
            return JSONResponse({"error": "Sign in required."}, status_code=401)
        if not csrf_ok(current, str(body.get("csrf", ""))):
            return JSONResponse({"error": "CSRF token did not match."}, status_code=400)
        services = _services(request)
        result = open_draft_pr(
            triage_id,
            settings=services["settings"],
            store=services["store"],
            opa=services["opa"],
            memory=services["memory"],
            github=request.app.state.github,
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


