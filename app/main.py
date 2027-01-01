"""FastAPI UI: login, triage, sandbox result, and a human-approved draft PR."""

from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.api import register_api
from app.integrations import register_integrations
from app.webhooks import register_webhooks
from app.guardrails import register_guardrails
from app.workspaces import ensure_active_workspace, register_workspaces
from app.auth import COOKIE, csrf_ok, new_session, passwords_match, read_session, shared_deploy_problems
from app.config import ROOT, load_settings
from app.fixtures.samples import SAMPLES
from app.memory.incident_rag import IncidentMemory
from app.opa_client import OpaClient
from app.pipeline import build_triage_request, open_draft_pr, run_triage
from app.telemetry import TelemetryStore
from app.users import UserStore
from mcp_servers.github_readonly.tools import GitHubTools

TEMPLATES = Jinja2Templates(directory=str(ROOT / "app" / "templates"))
STATIC = ROOT / "app" / "static"


def create_app() -> FastAPI:
    """Build the app. Tests set `database_path` and `opa_transport` before startup."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings = load_settings()
        problems = shared_deploy_problems(settings)
        if problems:
            raise RuntimeError(
                "Refusing to start a shared deploy with demo defaults: "
                + "; ".join(problems)
                + ". Set SECRET_KEY and DEMO_PASSWORD, and COOKIE_SECURE=true, "
                "or run with GUARDOPS_ENV=dev on 127.0.0.1 only."
            )
        database = getattr(app.state, "database_path", None)
        if database is not None:
            settings = replace(settings, database_path=Path(database))
        app.state.settings = settings
        app.state.store = TelemetryStore(settings.database_path)
        # Tests pin a temporary SQLite file through app.state.database_path; keep them on SQLite.
        users_url = "" if database is not None else settings.database_url
        app.state.users = UserStore(settings.database_path, users_url)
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
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")
    dashboard_dist = ROOT / "dashboard" / "dist"
    assets = dashboard_dist / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets)), name="dashboard-assets")
    register_api(app)
    register_webhooks(app)
    register_integrations(app)
    register_workspaces(app)
    register_guardrails(app)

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

    @app.get("/")
    def root(request: Request):
        index = dashboard_dist / "index.html"
        if index.is_file():
            return FileResponse(index)
        session = _session(request)
        if session is None:
            return RedirectResponse("/login", status_code=303)
        return RedirectResponse("/triage", status_code=303)

    @app.get("/signin")
    @app.get("/app")
    @app.get("/app/{page}")
    def dashboard_route(page: str = ""):
        """Client-side routes of the React dashboard. The page itself decides what to show."""
        index = dashboard_dist / "index.html"
        if index.is_file():
            return FileResponse(index)
        return RedirectResponse("/", status_code=303)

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
            payload = build_triage_request(
                {
                    "sample_id": sample_id,
                    "logs": logs,
                    "branch": branch,
                    "workflow": workflow,
                    "commit_sha": commit_sha,
                    "commit_message": commit_message,
                    "requirements_txt": requirements_txt,
                    "dockerfile": dockerfile,
                    "manifest": manifest,
                }
            )
            services = _services(request)
            ws, _role = ensure_active_workspace(services["store"], str(session["u"]))
            triage = run_triage(
                **payload,
                human_approved=False,
                workspace_id=ws["id"],
                workspace_policy=ws["policy"],
                **services,
            )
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
