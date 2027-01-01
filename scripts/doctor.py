#!/usr/bin/env python3
"""GuardOps setup self-check (make doctor).

Prints which prerequisites and integrations are configured or missing.
It never prints secret values, only "set" or "not set".

Usage:
    python scripts/doctor.py            # prerequisites + configuration
    python scripts/doctor.py --url http://127.0.0.1:8000   # also ping a running GuardOps
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

OK, WARN, BAD = "[ok]  ", "[warn]", "[--]  "


def line(mark: str, text: str) -> None:
    print(f"{mark} {text}")


def check_prereqs() -> int:
    problems = 0
    print("Prerequisites")
    v = sys.version_info
    if v >= (3, 11):
        line(OK, f"Python {v.major}.{v.minor}.{v.micro}")
    else:
        problems += 1
        line(BAD, f"Python {v.major}.{v.minor} found; GuardOps needs Python 3.11 or newer.")
    try:
        import fastapi  # noqa: F401
        line(OK, "Python dependencies installed")
    except ImportError:
        problems += 1
        line(BAD, "Python dependencies missing. Run: pip install -r requirements.txt (or make demo)")

    opa = shutil.which(os.environ.get("OPA_BIN", "opa")) or (
        str(ROOT / ".tools" / "opa") if (ROOT / ".tools" / "opa").is_file() else None
    )
    if opa:
        try:
            out = subprocess.run([opa, "version"], capture_output=True, text=True, timeout=10).stdout
            ver = next((l.split(":", 1)[1].strip() for l in out.splitlines() if l.startswith("Version:")), "?")
        except Exception:
            ver = "?"
        line(OK, f"OPA found (version {ver}). Without OPA every action is denied.")
    else:
        problems += 1
        line(BAD, "OPA not found. Run make demo (downloads it into .tools/) or install OPA 0.70+.")

    node = shutil.which("node")
    if node:
        try:
            nv = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10).stdout.strip()
        except Exception:
            nv = "?"
        line(OK, f"Node.js {nv} (builds the portal)")
    else:
        line(WARN, "Node.js not found. Needed to build the portal; without the build, port 8000 shows the old sign-in page.")
    if (ROOT / "dashboard" / "dist" / "index.html").is_file():
        line(OK, "Portal build present (dashboard/dist)")
    else:
        line(WARN, "Portal not built yet. Run: cd dashboard && npm install && npm run build (or make demo)")
    if shutil.which("docker"):
        line(OK, "Docker found (optional: Docker Compose and the Docker sandbox)")
    else:
        line(WARN, "Docker not found (optional). make demo runs without Docker.")
    return problems


def is_set(value: str | None) -> str:
    return "set" if (value or "").strip() else "not set"


def check_config() -> None:
    from app.config import load_settings

    s = load_settings()
    print()
    print("Configuration" + (" (from .env and environment)" if (ROOT / ".env").is_file() else " (no .env file; defaults and environment)"))

    token = bool(s.github_token.strip())
    if s.fixture_mode:
        line(OK, "Mode: DEMO (FIXTURE_MODE=true). Sample incidents and simulated Draft PRs; GitHub is never touched.")
    elif token:
        line(OK, f"Mode: REAL REPO (FIXTURE_MODE=false). Approved Draft PRs go to {s.github_owner}/{s.github_repo}.")
    else:
        line(WARN, "FIXTURE_MODE=false but GITHUB_TOKEN is not set, so Draft PRs stay simulated. Set GITHUB_TOKEN for real Draft PRs.")

    if (s.github_owner, s.github_repo) == ("example-org", "guardops-demo") and not s.fixture_mode:
        line(WARN, "GITHUB_DEFAULT_OWNER/GITHUB_DEFAULT_REPO are still the example values. Set them to your repository.")

    print()
    print("Integrations (secret values are never shown)")
    line(OK if token else WARN, f"GitHub token (GITHUB_TOKEN): {is_set(s.github_token)}" + ("" if token else "  - needed only for real Draft PRs"))
    line(OK if s.github_webhook_secret else WARN, f"GitHub webhook secret (GITHUB_WEBHOOK_SECRET): {is_set(s.github_webhook_secret)}"
         + ("" if s.github_webhook_secret else "  - required on shared deploys; recommended locally"))
    app_parts = [bool(s.github_app_id), bool(s.github_app_slug), bool(s.github_app_private_key)]
    if all(app_parts):
        line(OK, "GitHub App (GITHUB_APP_ID, GITHUB_APP_SLUG, GITHUB_APP_PRIVATE_KEY): set. Note: Draft PRs still use GITHUB_TOKEN.")
    elif any(app_parts):
        line(WARN, "GitHub App: partly set. All three of GITHUB_APP_ID, GITHUB_APP_SLUG, GITHUB_APP_PRIVATE_KEY are needed.")
    else:
        line(WARN, "GitHub App: not set (optional).")
    line(OK if s.llm_api_key else WARN, f"AI model key (LLM_API_KEY): {is_set(s.llm_api_key)}"
         + ("" if s.llm_api_key else "  - optional; the offline heuristic actor is used"))
    line(OK if s.slack_webhook_url else WARN, f"Slack alerts (SLACK_WEBHOOK_URL): {is_set(s.slack_webhook_url)}" + ("" if s.slack_webhook_url else "  - optional"))
    line(OK if s.slack_signing_secret else WARN, f"Slack button signing (SLACK_SIGNING_SECRET): {is_set(s.slack_signing_secret)}"
         + ("" if s.slack_signing_secret else "  - optional; Slack Approve/Reject stays fail-closed without it"))
    for name in ("GITLAB_WEBHOOK_TOKEN", "SENTRY_WEBHOOK_SECRET", "ALERTMANAGER_WEBHOOK_SECRET"):
        val = os.environ.get(name, "")
        line(OK if val.strip() else WARN, f"{name}: {is_set(val)}" + ("" if val.strip() else "  - optional"))

    print()
    print("Deploy safety")
    if s.guardops_env == "shared":
        line(OK, "GUARDOPS_ENV=shared: demo defaults are refused at startup.")
    else:
        line(OK, f"GUARDOPS_ENV={s.guardops_env}: local development mode.")
    if s.secret_key == "dev-only-change-me":
        line(WARN, "SECRET_KEY is the demo default. Fine locally; change it before sharing the instance.")
    if s.demo_password == "demo-pass":
        line(WARN, "DEMO_PASSWORD is the demo default. Fine locally; change it before sharing the instance.")


def check_running(url: str) -> None:
    print()
    print(f"Running instance at {url}")
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/health", timeout=10) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        line(OK if body.get("status") == "ok" else WARN, f"/health status: {body.get('status')}")
        line(OK if body.get("opa") == "reachable" else BAD, f"OPA from the API: {body.get('opa')}")
    except (urllib.error.URLError, OSError, ValueError) as exc:
        line(WARN, f"Could not reach {url}/health ({exc.__class__.__name__}). Start GuardOps with make demo first.")


def main() -> int:
    parser = argparse.ArgumentParser(description="GuardOps setup self-check. Never prints secret values.")
    parser.add_argument("--url", default="", help="Also check a running GuardOps, e.g. http://127.0.0.1:8000")
    args = parser.parse_args()
    problems = check_prereqs()
    try:
        check_config()
    except Exception as exc:  # pragma: no cover - defensive
        line(BAD, f"Could not read configuration: {exc.__class__.__name__}")
        problems += 1
    if args.url:
        check_running(args.url)
    print()
    print("Next: docs/GETTING_STARTED.md explains demo mode and connecting your own repository.")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
