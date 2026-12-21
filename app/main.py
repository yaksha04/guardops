"""FastAPI UI: login, triage, sandbox result, and a human-approved draft PR."""

from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.auth import COOKIE, csrf_ok, new_session, passwords_match, read_session
from app.config import ROOT, load_settings
from app.fixtures.samples import SAMPLES
from app.memory.incident_rag import IncidentMemory
from app.opa_client import OpaClient
from app.pipeline import open_draft_pr, run_triage, triage_from_sample
from app.telemetry import TelemetryStore
from mcp_servers.github_readonly.tools import GitHubTools

TEMPLATES = Jinja2Templates(directory=str(ROOT / "app" / "templates"))
STATIC = ROOT / "app" / "static"


def create_app() -> FastAPI:
    """Build the app. Tests set `database_path` and `opa_transport` before startup."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings = load_settings()
        database = getattr(app.state, "database_path", None)
        if database is not None:
            settings = replace(settings, database_path=Path(database))
        app.state.settings = settings
        app.state.store = TelemetryStore(settings.database_path)
        app.state.memory = IncidentMemory(settings.database_path)
        app.state.opa = OpaClient(
            settings.opa_url,
            telemetry=app.state.store,
            transport=getattr(app.state, "opa_transport", None),
        )
        app.state.github = GitHubTools(
            api_base=settings.github_api_base,
            token=settings.github_token,
            fixture_mode=settings.fixture_mode,
            owner=settings.github_owner,
            repo=settings.github_repo,
        )
        yield

    app = FastAPI(title="GuardOps", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.get("/health")
    def health() -> JSONResponse:
        decision = app.state.opa.authorize({"action": "get_failed_logs", "injection_detected": False})
        return JSONResponse(
            {
                "status": "ok",
                "opa": "unreachable" if decision.fail_closed else "reachable",
            }
        )

    @app.get("/", response_class=HTMLResponse)
    def root(request: Request):
        session = _session(request)
        if session is None:
            return RedirectResponse("/login", status_code=303)
        return RedirectResponse("/triage", status_code=303)

    @app.get("/login", response_class=HTMLResponse)
    def login_form(request: Request):
        return TEMPLATES.TemplateResponse(request, "login.html", {"title": "Sign in", "user": None, "csrf": "", "error": None})

    @app.post("/login")
    def login(request: Request, username: str = Form(...), password: str = Form(...)):
        settings = request.app.state.settings
        if not (
            passwords_match(username, settings.demo_username) and passwords_match(password, settings.demo_password)
        ):
            return TEMPLATES.TemplateResponse(
                request,
                "login.html",
                {"title": "Sign in", "user": None, "csrf": "", "error": "Unknown username or password."},
                status_code=401,
            )
        response = RedirectResponse("/triage", status_code=303)
        response.set_cookie(
            COOKIE,
            new_session(settings, settings.demo_username),
            httponly=True,
            samesite="lax",
            secure=settings.cookie_secure,
            max_age=settings.session_max_age_sec,
        )
        return response

    @app.post("/logout")
    def logout(request: Request, csrf: str = Form("")):
        session = _session(request)
        if not csrf_ok(session, csrf):
            return RedirectResponse("/login", status_code=303)
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(COOKIE)
        return response

    @app.get("/triage", response_class=HTMLResponse)
    def triage_form(request: Request):
        session = _require(request)
        if isinstance(session, RedirectResponse):
            return session
        return _page(request, session, triage=None, error=None)

    @app.post("/triage", response_class=HTMLResponse)
    def triage_submit(
        request: Request,
        csrf: str = Form(...),
        sample_id: str = Form(""),
        logs: str = Form(""),
        branch: str = Form("fix/local"),
        workflow: str = Form(""),
        commit_sha: str = Form(""),
        commit_message: str = Form(""),
        requirements_txt: str = Form(""),
        dockerfile: str = Form(""),
        manifest: str = Form(""),
    ):
        session = _require(request)
        if isinstance(session, RedirectResponse):
            return session
        if not csrf_ok(session, csrf):
            return _page(request, session, triage=None, error="CSRF token did not match.", status_code=400)
        try:
            payload = _build_request(
                sample_id, logs, branch, workflow, commit_sha, commit_message, requirements_txt, dockerfile, manifest
            )
            triage = run_triage(**payload, human_approved=False, **_services(request))
        except ValueError as exc:
            return _page(request, session, triage=None, error=str(exc), status_code=400)
        return _page(request, session, triage=triage, error=None)

    @app.post("/triage/{triage_id}/approve", response_class=HTMLResponse)
    def approve(request: Request, triage_id: str, csrf: str = Form(...)):
        session = _require(request)
        if isinstance(session, RedirectResponse):
            return session
        if not csrf_ok(session, csrf):
            return _page(request, session, triage=None, error="CSRF token did not match.", status_code=400)
        services = _services(request)
        result = open_draft_pr(
            triage_id,
            settings=services["settings"],
            store=services["store"],
            opa=services["opa"],
            memory=services["memory"],
            github=request.app.state.github,
        )
        triage = result.get("triage") or services["store"].load_triage(triage_id)
        error = None if result.get("ok") else "Draft PR denied: " + ", ".join(result.get("reasons", []))
        return _page(request, session, triage=triage, error=error, status_code=200 if result.get("ok") else 403)

    return app


def _services(request: Request) -> dict:
    return {
        "settings": request.app.state.settings,
        "store": request.app.state.store,
        "opa": request.app.state.opa,
        "memory": request.app.state.memory,
        "owner": request.app.state.settings.github_owner,
        "repo": request.app.state.settings.github_repo,
    }


def _build_request(
    sample_id: str,
    logs: str,
    branch: str,
    workflow: str,
    commit_sha: str,
    commit_message: str,
    requirements_txt: str,
    dockerfile: str,
    manifest: str,
) -> dict:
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
    if requirements_txt.strip():
        workspace["requirements.txt"] = requirements_txt
    if dockerfile.strip():
        workspace["Dockerfile"] = dockerfile
    if manifest.strip():
        workspace["k8s/deployment.yaml"] = manifest
    commits = []
    if commit_sha.strip():
        commits.append({"sha": commit_sha.strip(), "message": commit_message.strip() or "synthetic commit"})
    return {
        "logs": logs,
        "branch": branch.strip() or "fix/local",
        "workspace": workspace,
        "commits": commits,
        "issues": [],
        "workflow": workflow,
        "sample_id": "",
    }


def _session(request: Request) -> dict | None:
    return read_session(request.app.state.settings, request.cookies.get(COOKIE))


def _require(request: Request):
    session = _session(request)
    if session is None:
        return RedirectResponse("/login", status_code=303)
    return session


def _page(request: Request, session: dict, *, triage: dict | None, error: str | None, status_code: int = 200):
    context = {
        "title": "Triage",
        "user": session["u"],
        "csrf": session["csrf"],
        "samples": [{"id": key, "title": value["title"]} for key, value in SAMPLES.items()],
        "triage": triage,
        "error": error,
    }
    if request.headers.get("hx-request") == "true":
        return TEMPLATES.TemplateResponse(request, "partials/result.html", context, status_code=status_code)
    return TEMPLATES.TemplateResponse(request, "triage.html", context, status_code=status_code)


app = create_app()
