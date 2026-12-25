"""Environment-backed settings.

Values come from the process environment, with `.env` filling only keys that
are not already set. Prices, tokens, and webhook URLs stay empty when unset.
Callers must treat empty as "not configured" and must not substitute a number.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def load_dotenv_file(path: Path) -> None:
    """Load KEY=VALUE lines. Existing environment variables win."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


def _flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _optional_float(name: str) -> float | None:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    return float(raw)


@dataclass(frozen=True)
class Settings:
    """Immutable process settings. Build one via `load_settings`."""

    llm_api_base: str
    llm_api_key: str
    llm_model_v1: str
    llm_model_v2: str
    price_input_per_mtok: float | None
    price_output_per_mtok: float | None
    secret_key: str
    demo_username: str
    demo_password: str
    cookie_secure: bool
    opa_url: str
    database_path: Path
    github_token: str
    github_api_base: str
    github_owner: str
    github_repo: str
    fixture_mode: bool
    slack_webhook_url: str
    sandbox_timeout_sec: int
    sandbox_use_docker: bool
    sandbox_memory: str
    sandbox_docker_image: str
    session_max_age_sec: int = 8 * 60 * 60
    guardops_env: str = "dev"
    bind_host: str = "127.0.0.1"
    # Optional PostgreSQL URL for sign-in accounts. Empty keeps accounts in the SQLite file.
    database_url: str = ""
    # Optional GitHub webhook HMAC-SHA256 secret and public dashboard base URL for Slack links.
    github_webhook_secret: str = ""
    guardops_public_url: str = ""
    # Optional One-Click GitHub App and Slack App OAuth / Interactivity settings.
    github_app_id: str = ""
    github_app_slug: str = ""
    github_app_private_key: str = ""
    slack_client_id: str = ""
    slack_client_secret: str = ""
    slack_signing_secret: str = ""
    gitlab_webhook_token: str = ""
    sentry_webhook_secret: str = ""
    alertmanager_webhook_secret: str = ""

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_api_key.strip() and self.llm_api_base.strip())


def load_settings() -> Settings:
    """Read settings once per process. Relative database paths sit under the repo root."""
    load_dotenv_file(ROOT / ".env")
    db_raw = os.environ.get("DATABASE_PATH", "data/guardops.sqlite")
    db_path = Path(db_raw)
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    timeout = int(os.environ.get("SANDBOX_TIMEOUT_SEC", "10"))
    return Settings(
        llm_api_base=os.environ.get("LLM_API_BASE", "https://api.groq.com/openai/v1").rstrip("/"),
        llm_api_key=os.environ.get("LLM_API_KEY", ""),
        llm_model_v1=os.environ.get("LLM_MODEL_V1", "openai/gpt-oss-20b"),
        llm_model_v2=os.environ.get("LLM_MODEL_V2", "openai/gpt-oss-120b"),
        price_input_per_mtok=_optional_float("LLM_PRICE_INPUT_PER_MTOK"),
        price_output_per_mtok=_optional_float("LLM_PRICE_OUTPUT_PER_MTOK"),
        secret_key=os.environ.get("SECRET_KEY", "dev-only-change-me"),
        demo_username=os.environ.get("DEMO_USERNAME", "demo"),
        demo_password=os.environ.get("DEMO_PASSWORD", "demo-pass"),
        cookie_secure=_flag("COOKIE_SECURE", False),
        opa_url=os.environ.get("OPA_URL", "http://127.0.0.1:8181").rstrip("/"),
        database_path=db_path,
        database_url=os.environ.get("DATABASE_URL", "").strip(),
        github_token=os.environ.get("GITHUB_TOKEN", ""),
        github_api_base=os.environ.get("GITHUB_API_BASE", "https://api.github.com").rstrip("/"),
        github_owner=os.environ.get("GITHUB_DEFAULT_OWNER", "example-org"),
        github_repo=os.environ.get("GITHUB_DEFAULT_REPO", "guardops-demo"),
        fixture_mode=_flag("FIXTURE_MODE", True),
        slack_webhook_url=os.environ.get("SLACK_WEBHOOK_URL", ""),
        sandbox_timeout_sec=timeout,
        sandbox_use_docker=_flag("SANDBOX_USE_DOCKER", False),
        sandbox_memory=os.environ.get("SANDBOX_MEMORY", "256m"),
        sandbox_docker_image=os.environ.get("SANDBOX_DOCKER_IMAGE", "python:3.11-alpine"),
        guardops_env=os.environ.get("GUARDOPS_ENV", "dev").strip().lower() or "dev",
        bind_host=os.environ.get("GUARDOPS_BIND_HOST", "127.0.0.1").strip() or "127.0.0.1",
        github_webhook_secret=os.environ.get("GITHUB_WEBHOOK_SECRET", "").strip(),
        guardops_public_url=os.environ.get("GUARDOPS_PUBLIC_URL", "").strip().rstrip("/"),
        github_app_id=os.environ.get("GITHUB_APP_ID", "").strip(),
        github_app_slug=os.environ.get("GITHUB_APP_SLUG", "").strip(),
        github_app_private_key=os.environ.get("GITHUB_APP_PRIVATE_KEY", "").strip(),
        slack_client_id=os.environ.get("SLACK_CLIENT_ID", "").strip(),
        slack_client_secret=os.environ.get("SLACK_CLIENT_SECRET", "").strip(),
        slack_signing_secret=os.environ.get("SLACK_SIGNING_SECRET", "").strip(),
        gitlab_webhook_token=os.environ.get("GITLAB_WEBHOOK_TOKEN", "").strip(),
        sentry_webhook_secret=os.environ.get("SENTRY_WEBHOOK_SECRET", "").strip(),
        alertmanager_webhook_secret=os.environ.get("ALERTMANAGER_WEBHOOK_SECRET", "").strip(),
    )
