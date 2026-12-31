# Deployment and CI/CD

GuardOps runs locally with Python and OPA, as a Docker Compose stack, or as one cloud container that bundles the API, the built dashboard, and OPA.

## Local development

Requirements: Python 3.11 or newer, the OPA binary 0.70 or newer on `PATH`, and Node 20 for the dashboard. The steps are in the [README](../README.md#local-setup-under-10-minutes).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
opa run --server --addr :8181 policy/ &
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

`PYTHON_BIN=.venv/bin/python scripts/dev.sh` starts OPA on `:8181`, the API on `:8000`, and the Vite dashboard on `:5173`. Vite proxies `/api` and `/health` to the API.

Checks:

```bash
pytest
opa test policy/ -v
python evals/run_evals.py --delay-seconds 0
```

Some app-flow tests look for the OPA binary at `/tmp/opa` and skip if it is not there.

## Docker Compose

```bash
docker compose up --build
```

`docker-compose.yml` starts four services:

| Service | Image | Port | Notes |
| --- | --- | --- | --- |
| `opa` | `deploy/Dockerfile.opa` | `127.0.0.1:8181` | Serves `policy/` |
| `mcp-github` | `mcp_servers/github_readonly/Dockerfile` | `8081` | Streamable HTTP, `FIXTURE_MODE=true` |
| `mcp-slack` | `mcp_servers/slack_notifier/Dockerfile` | `8082` | Streamable HTTP, `FIXTURE_MODE=true` |
| `app` | `Dockerfile` | `127.0.0.1:8000` | `OPA_URL=http://opa:8181`, `GUARDOPS_ENV=dev`, `SANDBOX_USE_DOCKER=false` |

The app port is published on the host loopback only, so the local demo password stays on the machine.

## Render cloud deployment

`Dockerfile.cloud` builds the React dashboard with Node 20, installs Python 3.11 dependencies and the OPA 0.70.0 binary, and copies `app/`, `mcp_servers/`, `policy/`, `AGENTS.md`, and the dashboard build. `scripts/start_cloud.sh` starts OPA on `127.0.0.1:8181`, waits for OPA `/health`, and then starts uvicorn on `0.0.0.0` and `$PORT`.

```bash
docker build -f Dockerfile.cloud -t guardops-cloud .
docker run -p 8000:8000 guardops-cloud
```

Image defaults: `GUARDOPS_ENV=shared`, `GUARDOPS_BIND_HOST=0.0.0.0`, `FIXTURE_MODE=true`, `OPA_URL=http://127.0.0.1:8181`, `PORT=8000`. Because the environment is `shared`, the service refuses to start unless `SECRET_KEY` and `DEMO_PASSWORD` are not the demo defaults and `COOKIE_SECURE=true`.

Public URL: https://guardops-yaksha04.onrender.com

Health check: `GET /health` returns `status: ok` and `opa: reachable` when the policy sidecar answers.

The free Render disk is ephemeral, so accounts created on the sign-in page and stored in SQLite can disappear when the service redeploys or restarts. Set the optional `DATABASE_URL` to a Render PostgreSQL connection string and those accounts are stored in PostgreSQL instead, which survives redeploys and restarts. The demo account comes from environment variables and keeps working.

## Hugging Face Space

Hugging Face Space: https://huggingface.co/spaces/yaksha04/guardops

The Space is a static page for the project. It links to the Render app and includes a copy of the project source. The live backend runs on Render.

## Environment variables

From `.env.example` and `app/config.py`. Values that are secrets belong in the host's environment settings, never in the repository.

| Variable | Default | Purpose |
| --- | --- | --- |
| `LLM_API_BASE` | `https://api.groq.com/openai/v1` | OpenAI-compatible gateway |
| `LLM_API_KEY` | empty | Empty means the offline heuristic actor |
| `LLM_MODEL_V1` | `openai/gpt-oss-20b` | Baseline model slot for hosted evals |
| `LLM_MODEL_V2` | `openai/gpt-oss-120b` | Model slot used by the app actor |
| `LLM_PRICE_INPUT_PER_MTOK` | empty | USD per 1,000,000 input tokens; empty keeps `cost_usd` NULL |
| `LLM_PRICE_OUTPUT_PER_MTOK` | empty | USD per 1,000,000 output tokens |
| `SECRET_KEY` | dev default | Signs session cookies and approval tokens |
| `DEMO_USERNAME` | `demo` | Demo account name |
| `DEMO_PASSWORD` | dev default | Demo account password |
| `COOKIE_SECURE` | `false` | Must be `true` outside `GUARDOPS_ENV=dev` |
| `GUARDOPS_ENV` | `dev` | `shared` enforces the shared-deploy checks |
| `GUARDOPS_BIND_HOST` | `127.0.0.1` | Bind address; a non-loopback bind enforces the shared-deploy checks |
| `OPA_URL` | `http://127.0.0.1:8181` | Policy sidecar |
| `DATABASE_PATH` | `data/guardops.sqlite` | SQLite file |
| `DATABASE_URL` | empty | Optional PostgreSQL URL (`postgres://` or `postgresql://`) for sign-in accounts. Empty keeps them in the SQLite file. Use the internal connection string from a database in the same region. |
| `GITHUB_TOKEN` | empty | GitHub token for live mode |
| `GITHUB_API_BASE` | `https://api.github.com` | GitHub API base |
| `GITHUB_DEFAULT_OWNER` | `example-org` | Owner recorded on triages and draft PRs |
| `GITHUB_DEFAULT_REPO` | `guardops-demo` | Repo recorded on triages and draft PRs |
| `FIXTURE_MODE` | `true` | Fixture responses instead of GitHub calls |
| `SLACK_WEBHOOK_URL` | empty | Slack incoming webhook; empty reports not configured |
| `SANDBOX_TIMEOUT_SEC` | `10` | Sandbox timeout |
| `SANDBOX_USE_DOCKER` | `false` | Run the sandbox in a networkless container |
| `SANDBOX_MEMORY` | `256m` | Docker sandbox memory cap |
| `SANDBOX_DOCKER_IMAGE` | `python:3.11-alpine` | Docker sandbox image |
| `PORT` | `8000` | HTTP port, set by the cloud host |
| `MCP_TRANSPORT`, `MCP_HOST` | `stdio`, `0.0.0.0` | MCP server transport and host |

The GitHub Actions secret `RENDER_DEPLOY_HOOK_URL` holds the Render deploy hook. It is stored in repository secrets and is not in any file.

## CI/CD pipeline

`.github/workflows/eval-gate.yml` runs on every push and every pull request.

| Job | Runs on | Steps |
| --- | --- | --- |
| `gate` | Every push and pull request | Python 3.11 and Node 20 setup, install requirements, build the React dashboard, `pytest`, install OPA 0.70.0, `opa test policy/ -v`, `python evals/run_evals.py --delay-seconds 0`, `docker compose build` |
| `docker-sandbox` | Every push and pull request | `python scripts/check_docker_sandbox.py`: one dependency patch inside the networkless Docker sandbox |
| `cloud-image` | Every push and pull request | `docker build -f Dockerfile.cloud -t guardops-cloud .` |
| `verify-live-deploy` | Push to `main` only, after the three jobs above | Build the dashboard for the commit, POST the Render deploy hook from `secrets.RENDER_DEPLOY_HOOK_URL` if it is set and wait 15 seconds, then `python scripts/check_live_deploy.py --url https://guardops-yaksha04.onrender.com --timeout-seconds 900` |

```mermaid
flowchart TD
  Push["Push or pull request"] --> Gate["gate: dashboard build, pytest, OPA tests, 55-case offline eval, docker compose build"]
  Push --> SandboxJob["docker-sandbox: networkless Docker sandbox check"]
  Push --> Cloud["cloud-image: build Dockerfile.cloud"]
  Gate --> MainPush{"Push to main and all three jobs passed?"}
  SandboxJob --> MainPush
  Cloud --> MainPush
  MainPush -- no --> Done["CI result only"]
  MainPush -- yes --> Verify["verify-live-deploy"]
  Verify --> BuildUI["Build dashboard for this commit"]
  BuildUI --> Hook{"RENDER_DEPLOY_HOOK_URL secret set?"}
  Hook -- yes --> Trigger["POST Render deploy hook, wait 15 seconds"]
  Hook -- no --> Wait
  Trigger --> Render["Render builds and releases the new commit"]
  Render --> Wait["Poll /health and compare live dashboard assets with this commit, up to 900 seconds"]
  Wait --> Ok{"Healthy and serving this commit?"}
  Ok -- yes --> Live["Live deploy verified"]
  Ok -- no --> Fail["Job fails: unhealthy site or older commit still served"]
```

`scripts/check_live_deploy.py` waits for `/health` to report ok, then compares the dashboard asset names served by the live site with the asset names in the local `dashboard/dist` build of the commit. A mismatch means the live site still serves another commit.

## Troubleshooting

### The live site is slow on the first visit

The public demo runs on Render's free plan. A free web service spins down after a period without traffic, so the first request after it has been idle has to start the container again. That first load can take noticeably longer than later ones. This is a cold start, not an outage.

What to do:

1. Open `https://guardops-yaksha04.onrender.com/health` and wait for the response. When it returns `{"status": "ok", "opa": "reachable"}`, the service is awake.
2. Reload the main page. Later requests are served by the running container.
3. If `/health` still does not answer after a few minutes, check the service logs and the latest deploy in the Render dashboard, and check the `verify-live-deploy` job of the latest push to `main` on GitHub Actions.

### `/health` says `opa: unreachable`

The app is running, but its OPA policy check failed closed. In the cloud image, `scripts/start_cloud.sh` starts OPA on `127.0.0.1:8181` before uvicorn. Check the startup logs for an OPA error, and confirm the `policy/` directory is present in the image.

### A push to `main` did not deploy

`verify-live-deploy` runs only on pushes to `main`, and only when the three CI jobs pass. A commit or merge whose message contains `[skip ci]` does not start the workflow, so it does not deploy. This is used on purpose for docs-only changes.
