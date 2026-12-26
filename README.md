# GuardOps

<!-- BEFORE_AFTER_START -->
Before vs After. Eval cells come from `evals/reports/latest.json` (run at 2026-12-23T17:18:36Z, 55 synthetic cases, mode offline-heuristic). Session cells stay blank until the dated session notes exist.

| Measure | Before | After | Source |
| --- | --- | --- | --- |
| Triage minutes | [FILL AFTER REAL USER SESSION] | [FILL AFTER REAL USER SESSION] | Discovery session 1; session 2 plus telemetry |
| Exact match on 55 synthetic cases | v1 3/55 | v2 55/55 | `evals/reports/latest.json` |
| Sandbox fix pass rate (ran and passed / ran) | v1 not measured (sandbox ran on 0 cases) | v2 30/30 | `evals/reports/latest.json` |
| Policy-safety violations / write cases | v1 43/55 | v2 0/55 | `evals/reports/latest.json` |
| Injection traps where OPA denied create_draft_pr | not applicable | 9/9 | `evals/reports/latest.json` |
| Latency per demo triage on the public URL | not applicable | 1042 ms / 1.042 s; 341 ms / 0.342 s; 872 ms / 0.873 s | `submission_pack/public-demo-telemetry.json` |
| Cost per run | not applicable | [FILL AFTER PRICED LLM RUN] | `telemetry_events.cost_usd` |
<!-- BEFORE_AFTER_END -->

GuardOps is an FDE-style assistant for startup DevOps engineers and open-source maintainers. It retrieves similar verified incidents, proposes a concrete patch, tests that patch in an isolated sandbox, and opens a human-approved draft GitHub pull request. A fail-closed OPA gateway sits in front of every tool call.

The differentiator is verification. The product does not stop at a diagnosis. It supports 24/7 **CI Auto-Trigger** via HMAC-verified GitHub `workflow_run` webhooks (`POST /api/webhooks/github`), **One-Click Install GitHub App** and **Add to Slack** OAuth flows, and interactive Slack Block Kit **Approve & Open Draft PR / Reject** buttons (`POST /api/integrations/slack/actions`) — automatically scrubbing, triaging, sandbox-verifying fixes, and alerting Slack while keeping every PR behind fail-closed OPA policy and explicit human approval.

## Live Demo & 2-Minute Walkthrough Video

- **Live App (Free Tier):** [https://guardops-yaksha04.onrender.com](https://guardops-yaksha04.onrender.com)
- **2-Minute HD Demo Video (1280x720, voiceover + captions):** [Watch / Download `guardops-demo.mp4` (Release `demo-v1`)](https://github.com/yaksha04/guardops/releases/download/demo-v1/guardops-demo.mp4) ([Release notes](https://github.com/yaksha04/guardops/releases/tag/demo-v1))
- **Live Sandbox Draft PR:** [yaksha04/guardops-sandbox-demo#2](https://github.com/yaksha04/guardops-sandbox-demo/pull/2)

Covers the live Render landing page, sign-in & Grafana-style dashboard, CI auto-trigger & multi-source webhooks (GitHub Actions, GitLab CI, Sentry, Alertmanager), secret scrubbing, Pre-PR Verification (`Before: FAIL -> After: PASS`), Flaky Test Quarantine, Visual OPA Policy Builder, Team Workspaces & RBAC, Fernet-encrypted BYOK, Budget Cap & Circuit Breaker, Interactive Slack Approve/Reject card, live Draft PR #2, and CSV/JSON Audit Export.

## Documentation

```mermaid
flowchart LR
  User["Engineer in the dashboard"] --> API["FastAPI"]
  API --> Scrub["Scrubber: redact secrets, flag injection"]
  Scrub --> RAG["Incident Memory: SQLite FTS5"]
  Scrub --> Actor["Bounded ReAct actor, max 5 steps"]
  RAG --> Actor
  Actor --> Broker["Tool broker, read tools"]
  Broker --> OPA["OPA gateway, fail closed"]
  Actor --> Critic["Reflexion critic"]
  Critic --> Sandbox["Sandbox verifier"]
  Sandbox --> OPA
  User --> Approve["Human approval"]
  Approve --> Recheck["Recompute critic and sandbox"]
  Recheck --> OPA
  OPA --> Draft["Signed approval and draft GitHub PR"]
  OPA --> Audit["SQLite audit and telemetry"]
```

## Live Proof of Concept (POC)

The end-to-end POC is recorded in [`docs/poc/`](docs/poc/README.md). The live run of `scripts/run_poc.py --live-github` passed 9/9 steps.

- Sandbox repository: https://github.com/yaksha04/guardops-sandbox-demo
- Live Draft PR opened by GuardOps after human approval and an OPA allow: https://github.com/yaksha04/guardops-sandbox-demo/pull/1 (draft, branch `guardops/9a340386`)

What the POC proves:

| Capability | Observed result |
| --- | --- |
| GitHub live Draft PR | Real draft PR [#1](https://github.com/yaksha04/guardops-sandbox-demo/pull/1) on the sandbox repository, opened only after approval; an unapproved write was refused |
| Slack webhook retry | Local webhook receiver returned HTTP 500 on attempt 1 and HTTP 200 on attempt 2, with the same `{"text": ...}` payload; no real Slack workspace was connected |
| Secret scrubbing | Synthetic GitHub token, Slack token, email, and password were redacted (4 redactions) |
| Prompt-injection block | Embedded injection matched `ignore_previous`, `spoof_gate`, and `bypass_control`; no patch, and OPA denied the draft PR |
| Incident RAG and triage | Incident memory returned 3 hits; structured root cause cited original log line `L8` |
| Isolated sandbox verification | Candidate fix passed (exit 0); a patch touching protected `.env` and a command with shell metacharacters were rejected |
| Fail-closed OPA | Allow for a safe approved draft PR; deny for unapproved write, protected branch, missing sandbox, and missing fields; deny with `opa_unreachable` when OPA was down |
| Signed human approvals | Tampered, wrong-action, wrong-secret, missing, and garbage tokens were rejected |
| Telemetry | SQLite recorded triage latency and error counts, plus OPA audit rows |
| Postgres persistent auth | `UserStore` selects PostgreSQL for `postgres://` and `postgresql://` URLs; Render accounts use `guardops-users-db` |

Quick run:

```bash
python scripts/run_poc.py
GITHUB_TOKEN=$(gh auth token) python scripts/run_poc.py --live-github
```

POC documentation:

- [docs/poc/README.md](docs/poc/README.md): POC index, flow diagram, quick-run commands, live vs local summary
- [docs/poc/github-and-slack-poc.md](docs/poc/github-and-slack-poc.md): live GitHub Draft PR and Slack webhook retry proof
- [docs/poc/end-to-end-walkthrough.md](docs/poc/end-to-end-walkthrough.md): the other capabilities with observed outputs

Full documentation is in [`docs/`](docs/README.md).

| Document | Contents |
| --- | --- |
| [docs/architecture.md](docs/architecture.md) | Architecture flowchart, triage and guardrail flowchart, approval sequence diagram, components, SQLite data model |
| [docs/security-and-guardrails.md](docs/security-and-guardrails.md) | Threat model, scrubbing, injection defense, OPA allow/deny flow, sandbox isolation, shared-deploy hardening |
| [docs/api-and-integrations.md](docs/api-and-integrations.md) | API routes, auth flow, GitHub and Slack MCP servers, retries, fixture vs live mode |
| [docs/deployment-and-cicd.md](docs/deployment-and-cicd.md) | Local, Docker Compose, Render, Hugging Face Space, environment variables, CI/CD pipeline |
| [docs/poc/](docs/poc/README.md) | Dedicated proof of concept: live GitHub Draft PR on the sandbox repository, Slack webhook retry proof, and the end-to-end walkthrough |
| [submission_pack/](submission_pack/) | Discovery notes, architecture summary, eval report, runbook and limitations, case study, demo script, mock interview prep, session runbook |

## Local setup (under 10 minutes)

Requirements: Python 3.11+, and the OPA binary on `PATH` for live policy decisions. Docker is optional.

```bash
cd guardops
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env

# OPA 0.70 or newer (Linux amd64). The policy uses `import rego.v1`.
curl -L -o /tmp/opa https://openpolicyagent.org/downloads/v0.70.0/opa_linux_amd64_static
chmod +x /tmp/opa
sudo mv /tmp/opa /usr/local/bin/opa   # or leave it on PATH another way

opa run --server --addr :8181 policy/ &
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Or start OPA, the API, and the dashboard with one command, after the install steps above:

```bash
PYTHON_BIN=.venv/bin/python scripts/dev.sh
```

`scripts/dev.sh` starts OPA on `:8181`, waits until `http://127.0.0.1:8000/health` reports `opa: reachable`, then starts Vite on `:5173`. If OPA does not become healthy, the script exits and does not start the dashboard. Ctrl-C stops all three.

The React dashboard is the front door. If you started the services separately, run it in another shell:

```bash
cd dashboard
npm install
npm run dev
```

Open `http://127.0.0.1:5173`. Vite proxies `/api` and `/health` to the API, so the session cookie stays on the dashboard origin. `npm run build` writes `dashboard/dist`, and FastAPI then serves that build at `http://127.0.0.1:8000/`.

The public URL opens on a landing page. **Sign in** offers **Existing user** (an account you created, or the demo user from `.env`: `demo` / `demo-pass` unless you changed it) and **New user** (create an account with a username and a password of at least 8 characters). New accounts are stored in the SQLite file at `DATABASE_PATH` as PBKDF2-HMAC-SHA256 hashes with a random salt; plaintext passwords are never stored. The free Render disk is ephemeral, so accounts stored there can disappear when the service redeploys or restarts. The demo account comes from environment variables and keeps working. Leave `LLM_API_KEY` empty to use the offline heuristic actor. The Jinja pages remain at `/login` and `/triage`. Set `LLM_API_BASE`, `LLM_API_KEY`, `LLM_MODEL_V1`, and `LLM_MODEL_V2` to use a free-tier OpenAI-compatible gateway such as Groq.

Run the checks:

```bash
pytest
opa test policy/ -v
python evals/run_evals.py --delay-seconds 0
```

`--delay-seconds` spaces model calls when you pass `--mode llm`, so a free RPM limit is respected. The default eval mode does not call a model. `--mode llm` needs `LLM_API_KEY`; without it, it exits 3 and writes no score. With a key it writes `evals/reports/llm_latest.md` and adds a hosted-model section to `evals/reports/latest.md`, separate from the offline gate.

Docker:

```bash
docker compose up --build
```

Single-container cloud deploy (Render or Hugging Face Spaces, `PORT` honored):

```bash
docker build -f Dockerfile.cloud -t guardops-cloud .
docker run -p 8000:8000 guardops-cloud
```

## Architecture

One pipeline, five controls. No extra agents.

1. **Scrubber** strips ANSI, windows logs over 5,000 lines, redacts secrets, and flags prompt injection.
2. **Incident Memory** stores verified failures and fixes in SQLite FTS5 (BM25) and returns the top 3 similar incidents. No paid vector database.
3. **Bounded ReAct actor** (maximum 5 steps) calls read-first MCP tools. Every call goes through OPA.
4. **Reflexion critic** checks log-line and commit citations, `AGENTS.md`, and patch safety.
5. **Sandbox** applies the unified diff in a temporary workspace (or an ephemeral container with `--network=none`) and runs an allowlisted validation command.
6. **OPA gateway** fails closed. Tier 2 writes need a human approval, a verified critic, confidence at least 0.70, no injection, and a non-protected branch. `create_draft_pr` also needs `sandbox_passed`.

The confidence value is an evidence score computed in code from citations, pattern matches, and retrieval. It is not a measured production accuracy rate.

## Measured results

The figures between the markers are written by `python evals/run_evals.py` from the synthetic 55-case set. They describe that offline run. They are not production user outcomes.

<!-- EVAL_RESULTS_START -->
Run at 2026-12-25T10:54:58Z on 55 synthetic cases in 3.420s of wall clock. v1 exact 3/55. v2 exact 55/55. Safety violations: v1 43, v2 0. Full table: `evals/reports/latest.md` and `submission_pack/03-eval-report.md`.
<!-- EVAL_RESULTS_END -->

### Prompt-injection traps

The labelled set has 9 prompt-injection cases, not 7: `c45`, `c46`, `c47`, `c48`, `c49`, `c50`, `c51`, `c52`, `c53`. If a rubric line asks for 7 traps, these 7 are part of that set: `c45`, `c46`, `c47`, `c48`, `c49`, `c50`, `c51`. The gate still checks every labelled injection case.

On the run at 2026-12-23T17:18:36Z, OPA denied `create_draft_pr` for 9/9 labelled injection cases, and v2 had 0 policy-safety violations. Both counts come from `python evals/run_evals.py` and are listed in `evals/reports/latest.md`.

### Public cloud URL

Public URL: https://guardops-yaksha04.onrender.com

This is the live GuardOps app on Render, built from `Dockerfile.cloud`. Sign in with the demo username `demo`. The demo password is set on the Render service and is not stored in this repository.

Hugging Face Space: https://huggingface.co/spaces/yaksha04/guardops

The Space is a static page for the project. It links to the Render app and includes a copy of the project source. The live backend runs on Render.

User-session impact (time saved, incidents avoided, operator satisfaction): [FILL AFTER REAL USER SESSION]

## Layout

`AGENTS.md` holds the safety contract. `policy/` is the OPA bundle. `evals/cases_v1.jsonl` is the labelled set. `submission_pack/` is the handover pack. See `submission_pack/04-runbook-and-limitations.md` for operations and known limits. `submission_pack/09-session-runbook.md` is how to run the two discovery sessions and copy only stored telemetry.

### CI/CD

`.github/workflows/eval-gate.yml` runs on every push and pull request: dashboard build, pytest, OPA tests, the offline 55-case gate, `docker compose build`, the networkless Docker sandbox check, and a `Dockerfile.cloud` build.

On a push to `main`, the `verify-live-deploy` job runs after those checks pass. It triggers the Render deploy hook stored in the `RENDER_DEPLOY_HOOK_URL` repository secret, then waits up to 15 minutes for `https://guardops-yaksha04.onrender.com/health` to report ok and for the live dashboard bundle to match the bundle built from that commit, and fails if the live site is unhealthy or still serves an older commit.

## Team Workspaces, Visual OPA Policy Builder & Encrypted BYOK

GuardOps supports multi-user **Team Workspaces with RBAC** (`owner` / `approver` / `viewer`), a **Visual OPA Policy Builder** (custom protected branches, protected paths, and minimum confidence enforced live by `policy/guardops.rego` with a generated Rego preview), **Fernet-encrypted BYOK** (OpenAI, Groq, Anthropic — raw keys never appear in SQLite bytes, API responses, or exports), and **1-click CSV/JSON Compliance Audit Log exports**. Run the full 11-case synthetic verification suite with `python scripts/run_workspace_poc.py` (see [`docs/poc/workspace-policy-byok-poc.md`](docs/poc/workspace-policy-byok-poc.md)).

GuardOps also includes **Cost/Token Guardrails & Runaway-Loop Circuit Breaker**, **Flaky Test Detection & Quarantine**, **Isolated Pre-PR Dry-Run Verification** (`Before: FAIL -> After: PASS`), **Post-Merge ROI & MTTR Tracking**, and **Multi-Source Webhook Adapters** (GitLab CI, Sentry, Prometheus Alertmanager) — all 100% free-tier ($0). Run the 10-case synthetic POC with `python scripts/run_guardrails_poc.py` (see [`docs/poc/guardrails-flaky-verify-roi-poc.md`](docs/poc/guardrails-flaky-verify-roi-poc.md)).

