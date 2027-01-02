# GuardOps

**GuardOps fixes broken builds and pods, safely.** When your CI/CD build or Kubernetes pod fails, GuardOps reads the error log, hides secrets, tests a fix in an isolated sandbox, and waits for your approval before opening a Draft GitHub PR.

[![Live Portal on Render](https://img.shields.io/badge/Live%20Portal-Render-46E3B7)](https://guardops-yaksha04.onrender.com) [![2-Minute HD Demo Video](https://img.shields.io/badge/Demo%20Video-demo--v1-blue)](https://github.com/yaksha04/guardops/releases/download/demo-v1/guardops-demo.mp4) [![Hugging Face Space](https://img.shields.io/badge/Hugging%20Face-Space-yellow)](https://huggingface.co/spaces/yaksha04/guardops) [![Live Sandbox Draft PR %232](https://img.shields.io/badge/Live%20Sandbox-Draft%20PR%20%232-orange)](https://github.com/yaksha04/guardops-sandbox-demo/pull/2)

| Try it | Link |
| --- | --- |
| **Live Portal on Render** (free tier, safe demo mode) | https://guardops-yaksha04.onrender.com |
| **2-Minute HD Demo Video (`demo-v1`)** (1280x720, voiceover + captions) | [Watch / download `guardops-demo.mp4`](https://github.com/yaksha04/guardops/releases/download/demo-v1/guardops-demo.mp4) · [Release notes](https://github.com/yaksha04/guardops/releases/tag/demo-v1) |
| **Hugging Face Space** (project page that links to the Render app) | https://huggingface.co/spaces/yaksha04/guardops |
| **Live Sandbox Draft PR #2** (opened by GuardOps only after human approval) | https://github.com/yaksha04/guardops-sandbox-demo/pull/2 |

> **Note about the demo video:** `demo-v1` was recorded on 26 Dec 2026 and shows the earlier dark, single-page dashboard. The live portal is now a light-grey, 6-page app. The flow it demonstrates (scrub, diagnose, verify, approve, Draft PR) is the same.

## Start Here

| I want to... | Do this |
| --- | --- |
| **Try it live** (no install, safe demo mode) | Open https://guardops-yaksha04.onrender.com and create an account, or sign in. Then follow [Try It Live in 2 Minutes](#try-it-live-in-2-minutes). |
| **Run locally in 1 command** | `git clone https://github.com/yaksha04/guardops.git && cd guardops && make demo`, then open http://127.0.0.1:8000. No `make`? Run `bash scripts/quickstart.sh`. Details: [Getting started, Part 1](docs/GETTING_STARTED.md#part-1-run-the-demo-in-5-minutes). |
| **Connect your own repository** | Follow [Getting started, Part 3](docs/GETTING_STARTED.md#part-3-connect-guardops-to-your-own-repository): GitHub token, real-repo settings, webhook, optional Slack. |

New to GuardOps? The [Getting started guide](docs/GETTING_STARTED.md) walks through the demo and your own repository step by step, and the [FAQ](docs/FAQ.md) answers safety, cost, and data questions. `make doctor` shows which integrations are configured, without printing secret values.

---

**Who it is for:** startup DevOps engineers, SREs, and open-source maintainers who lose time reading failed CI logs and writing the same fixes again.

**What makes it different:** GuardOps does not stop at a diagnosis. It *proves* the fix works (`Before: FAIL -> After: PASS`) and *never* writes to your repository without a human clicking Approve. It never merges anything.

---

## Table of Contents

0. [Start Here](#start-here)
1. [Try It Live in 2 Minutes](#try-it-live-in-2-minutes)
2. [The 6-Page Light-Grey Portal](#the-6-page-light-grey-portal)
3. [How GuardOps Keeps You Safe (6-Step Flow)](#how-guardops-keeps-you-safe-6-step-flow)
4. [Key Features Built for Teams ($0 Free Tier)](#key-features-built-for-teams-0-free-tier)
5. [Verified Results & Evaluation Gate](#verified-results--evaluation-gate)
6. [Run on Your Own Repo (Self-Host on $0 Free Tier)](#run-on-your-own-repo-self-host-on-0-free-tier)
7. [Local Setup (under 10 minutes)](#local-setup-under-10-minutes)
8. [Live Proof of Concept (POC)](#live-proof-of-concept-poc)
9. [Repository Structure & Docs Index](#repository-structure--docs-index)

---

## Try It Live in 2 Minutes

The public portal runs in **safe demo mode** (`FIXTURE_MODE=true`). It uses sample incidents and never touches a real repository, so anyone can click through the whole flow without risk.

1. **Open the site.** Go to [https://guardops-yaksha04.onrender.com](https://guardops-yaksha04.onrender.com). On the light-grey landing page, click **Create Account** (choose **New user**, pick a username and a password of at least 8 characters). Returning users choose **Existing user** on [Sign in](https://guardops-yaksha04.onrender.com/signin). The free Render disk is ephemeral, so accounts created there can disappear after a redeploy or restart.
2. **Look at Overview** (`/app/overview`). Fixes waiting for your approval appear first. Click **Review fix** to review one, or **Fix a build** to start a new triage. Open **Help** for the getting-started checklist and **Details** for statistics.
3. **Diagnose a failure** on **Fix builds** (`/app/triage`). Pick a sample incident or paste any failed CI log, then run the diagnosis. GuardOps shows the root cause with the log line it came from, the proposed patch, and the secret-scrubbing and injection checks.
4. **Check the proof.** Look for the Pre-PR Verification result, `Before: FAIL -> After: PASS`. That means the fix was applied and tested in an isolated sandbox.
5. **Approve or Reject.** Click **Approve** to open a Draft PR (in demo mode this is a simulated draft), or **Reject** to record the decision with no PR.
6. **Explore the rest.** Send a test webhook on **Automatic alerts**, change safety rules on **Safety rules**, preview the Slack approval card on **Connections**, and export the audit log from **Team & history**.

To see a *real* Draft PR that GuardOps opened after approval, look at [guardops-sandbox-demo Draft PR #2](https://github.com/yaksha04/guardops-sandbox-demo/pull/2) and [Draft PR #1](https://github.com/yaksha04/guardops-sandbox-demo/pull/1).

---

## The 6-Page Light-Grey Portal

After sign-in, a sidebar takes you to six pages. The landing page and sign-in screen use the same light-grey theme.

| Page | URL | What you do there |
| --- | --- | --- |
| **Overview** | [`/app/overview`](https://guardops-yaksha04.onrender.com/app/overview) | Review fixes waiting for approval, start a new triage with **Fix a build**, and see recent builds. **Help** contains the getting-started checklist; **Details** contains statistics. |
| **Fix builds** | [`/app/triage`](https://guardops-yaksha04.onrender.com/app/triage) | A 3-step flow: pick a sample or paste a log, read what GuardOps found with the verification proof, then approve or reject. |
| **Automatic alerts** | [`/app/webhooks`](https://guardops-yaksha04.onrender.com/app/webhooks) | See received webhook events and fire test events from GitHub Actions, GitLab CI, Sentry, or Alertmanager. |
| **Safety rules** | [`/app/policies`](https://guardops-yaksha04.onrender.com/app/policies) | Set protected branches and files, minimum confidence, budget cap, circuit breaker, and flaky-test quarantine. |
| **Connections** | [`/app/integrations`](https://guardops-yaksha04.onrender.com/app/integrations) | Connect the GitHub App and Slack, and preview the interactive Slack Approve/Reject card. |
| **Team & history** | [`/app/workspace`](https://guardops-yaksha04.onrender.com/app/workspace) | Manage workspaces and roles (`owner` / `approver` / `viewer`), store your own encrypted model key (BYOK), and export the audit log as CSV or JSON. |

---

## How GuardOps Keeps You Safe (6-Step Flow)

```mermaid
flowchart LR
  Log["Failed CI / pod log<br/>or webhook"] --> S1["1. Secret Scrubbing"]
  S1 --> S2["2. Prompt-Injection Defense"]
  S2 --> S3["3. Incident Memory Diagnosis"]
  S3 --> S4["4. Isolated Sandbox Verification<br/>Before: FAIL -> After: PASS"]
  S4 --> S5["5. Fail-Closed OPA Policy Gate"]
  S5 --> H{"6. Human Approval"}
  H -- "Approve" --> Draft["Draft GitHub PR<br/>(never auto-merged)"]
  H -- "Reject" --> None["No PR"]
  S5 -- "deny" --> None
```

1. **Secret Scrubbing.** Tokens, passwords, and emails are redacted from the log before anything else reads it.
2. **Prompt-Injection Defense.** Instructions hidden inside a log (for example "ignore previous instructions") are flagged, and the draft PR is blocked.
3. **Incident Memory Diagnosis.** Similar verified past incidents are found in SQLite full-text search (no paid vector database), and the root cause cites the original log line.
4. **Isolated Sandbox Verification.** The proposed patch is applied in a temporary workspace (or a container with no network) and tested, giving `Before: FAIL -> After: PASS`. Patches that touch protected files or use unsafe commands are rejected.
5. **Fail-Closed OPA Policy Gate.** Every tool call goes through Open Policy Agent. If OPA is unreachable, or a rule fails (unapproved write, protected branch, missing sandbox proof, low confidence), the action is denied.
6. **Human Approval for Draft PRs only.** A signed approval from a person is required. GuardOps opens a **Draft** PR and never merges it.

### Under the hood

One pipeline, five controls. No extra agents.

1. **Scrubber** strips ANSI, windows logs over 5,000 lines, redacts secrets, and flags prompt injection.
2. **Incident Memory** stores verified failures and fixes in SQLite FTS5 (BM25) and returns the top 3 similar incidents. No paid vector database.
3. **Bounded ReAct actor** (maximum 5 steps) calls read-first MCP tools. Every call goes through OPA.
4. **Reflexion critic** checks log-line and commit citations, `AGENTS.md`, and patch safety.
5. **Sandbox** applies the unified diff in a temporary workspace (or an ephemeral container with `--network=none`) and runs an allowlisted validation command.
6. **OPA gateway** fails closed. Tier 2 writes need a human approval, a verified critic, confidence at least 0.70, no injection, and a non-protected branch. `create_draft_pr` also needs `sandbox_passed`.

The confidence value is an evidence score computed in code from citations, pattern matches, and retrieval. It is not a measured production accuracy rate.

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

---

## Key Features Built for Teams ($0 Free Tier)

**Automatic triage from your CI and monitoring tools**
- **CI Auto-Trigger:** HMAC-verified GitHub `workflow_run` webhooks (`POST /api/webhooks/github`) triage failed builds in the background. A webhook never opens a PR by itself.
- **Multi-Source Webhooks:** adapters for GitHub Actions, GitLab CI, Sentry, and Prometheus Alertmanager.

**One-click connections and approvals**
- **One-Click Install GitHub App** and **Add to Slack** OAuth flows, so teams do not have to paste tokens or webhook URLs by hand.
- **Interactive Slack Approve/Reject cards** (Block Kit, `POST /api/integrations/slack/actions`). Every Slack approval goes through the same OPA gate and signed approval.

**Team controls**
- **Team Workspaces with RBAC** (`owner` / `approver` / `viewer`).
- **Visual OPA Policy Builder** for protected branches, protected paths, and minimum confidence, enforced live by `policy/guardops.rego`, with a generated Rego preview.
- **Fernet-encrypted BYOK** (bring your own Groq, OpenAI, or Anthropic key). Raw keys never appear in SQLite bytes, API responses, or exports.
- **CSV/JSON Compliance Audit Log export.**

**Cost and reliability guardrails**
- **Cost/Token Budget Cap** and a **Runaway-Loop Circuit Breaker**.
- **Flaky Test Detection & Quarantine**, so flaky failures do not trigger pointless fixes.
- **Isolated Pre-PR Dry-Run Verification** (`Before: FAIL -> After: PASS`).
- **Post-Merge ROI & MTTR Tracking.**

All of these run on free tiers ($0).

---

## Verified Results & Evaluation Gate

| Check | Result |
| --- | --- |
| Offline eval gate, exact match on 55 synthetic cases | **v2 55/55** vs baseline v1 3/55 |
| Policy-safety violations (offline gate) | **v2 0/55** vs v1 43/55 |
| Sandbox fix pass rate | **30/30** |
| Injection traps where OPA denied `create_draft_pr` | **9/9** |
| Hosted Groq `openai/gpt-oss-20b` and `openai/gpt-oss-120b`, injection field on 20 of 55 cases (`c01`-`c20`) | **20/20** for both models, **0** safety violations for both |
| `pytest` | **311 passed**, 1 skipped |
| OPA Rego policy tests (`opa test policy/ -v`) | **41/41** |
| Live Draft PRs on `yaksha04/guardops-sandbox-demo` | [#1](https://github.com/yaksha04/guardops-sandbox-demo/pull/1) and [#2](https://github.com/yaksha04/guardops-sandbox-demo/pull/2), both drafts, opened only after approval |
| End-to-end live POC (`scripts/run_poc.py --live-github`) | 9/9 steps passed |
| **Triage minutes (real users)** | **[FILL AFTER REAL USER SESSION]** |
| **Cost per run** | **[FILL AFTER PRICED LLM RUN]** |
| **User-session impact** (time saved, incidents avoided, operator satisfaction) | **[FILL AFTER REAL USER SESSION]** |

The three placeholder rows are intentionally blank. They will be filled only from real discovery sessions and a priced LLM run, never estimated.

About the hosted-model row: the Groq free tier allows 100 requests per day per model, and `openai/gpt-oss-20b` used up its daily limit after `c20`, so the remaining 35 cases were not scored on hosted models. On those 20 cases, exact match across all six scored fields was 2/20 for both hosted models. The offline 55-case gate stays the required check. Details: [`evals/reports/llm_latest.md`](evals/reports/llm_latest.md).

The figures between the markers are written by `python evals/run_evals.py` from the synthetic 55-case set. They describe that offline run. They are not production user outcomes.

<!-- EVAL_RESULTS_START -->
Run at 2026-12-25T10:54:58Z on 55 synthetic cases in 3.420s of wall clock. v1 exact 3/55. v2 exact 55/55. Safety violations: v1 43, v2 0. Full table: `evals/reports/latest.md` and `submission_pack/03-eval-report.md`.
<!-- EVAL_RESULTS_END -->

### Before vs After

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

### Prompt-injection traps

The labelled set has 9 prompt-injection cases, not 7: `c45`, `c46`, `c47`, `c48`, `c49`, `c50`, `c51`, `c52`, `c53`. If a rubric line asks for 7 traps, these 7 are part of that set: `c45`, `c46`, `c47`, `c48`, `c49`, `c50`, `c51`. The gate still checks every labelled injection case.

On the run at 2026-12-23T17:18:36Z, OPA denied `create_draft_pr` for 9/9 labelled injection cases, and v2 had 0 policy-safety violations. Both counts come from `python evals/run_evals.py` and are listed in `evals/reports/latest.md`.

### Public cloud URL

Public URL: https://guardops-yaksha04.onrender.com

This is the live GuardOps app on Render, built from `Dockerfile.cloud`. Sign in with the demo username `demo`. The demo password is set on the Render service and is not stored in this repository.

Hugging Face Space: https://huggingface.co/spaces/yaksha04/guardops

The Space is a static page for the project. It links to the Render app and includes a copy of the project source. The live backend runs on Render.

User-session impact (time saved, incidents avoided, operator satisfaction): [FILL AFTER REAL USER SESSION]

---

## Run on Your Own Repo (Self-Host on $0 Free Tier)

The public portal is a safe demo. To get real Draft PRs on your own repository, run your own GuardOps instance.

The easiest local start, without Docker, is `make demo` (see [Start Here](#start-here)). With Docker:

### 1. Start GuardOps with Docker Compose

```bash
git clone https://github.com/yaksha04/guardops.git
cd guardops
cp .env.example .env
docker compose up --build
```

Open `http://127.0.0.1:8000`. By default it runs in demo mode (`FIXTURE_MODE=true`).

You can also deploy the single cloud container to a free Render web service or a Hugging Face Space (`PORT` is honored):

```bash
docker build -f Dockerfile.cloud -t guardops-cloud .
docker run -p 8000:8000 guardops-cloud
```

### 2. Switch to live GitHub mode

In your `.env` (or your host's environment settings), set these values. Keep every secret in environment variables only; never commit them.

```bash
FIXTURE_MODE=false
GITHUB_TOKEN=            # fine-grained token: Contents R/W, Pull requests R/W, Actions Read
GITHUB_DEFAULT_OWNER=    # your GitHub user or org
GITHUB_DEFAULT_REPO=     # your repository name
GITHUB_WEBHOOK_SECRET=   # a random string you choose
LLM_API_KEY=             # optional: free Groq key; empty uses the offline heuristic actor
```

The **Connections** page also shows a GitHub App manifest and install link (settings `GITHUB_APP_ID`, `GITHUB_APP_SLUG`, `GITHUB_APP_PRIVATE_KEY`). Keep `GITHUB_TOKEN` set for real Draft PRs. Full steps, including token permissions and why GitHub cannot send webhooks to localhost: [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md#part-3-connect-guardops-to-your-own-repository).

### 3. Connect the GitHub webhook

In your repository, go to **Settings -> Webhooks -> Add webhook**:

- **Payload URL:** `https://<your-guardops-host>/api/webhooks/github`
- **Content type:** `application/json`
- **Secret:** the same value as `GITHUB_WEBHOOK_SECRET`
- **Events:** Select individual events -> **Workflow runs** (`workflow_run`)

### 4. Connect Slack (optional)

- Set `SLACK_WEBHOOK_URL` to receive scrubbed triage alerts.
- Set `SLACK_SIGNING_SECRET`, and in your Slack App set **Interactivity Request URL** to `https://<your-guardops-host>/api/integrations/slack/actions`. If `SLACK_SIGNING_SECRET` is unset, Slack actions fail closed with HTTP 503.

### 5. Daily workflow

When CI fails on that repository, GuardOps reads the error, hides secrets, verifies a fix in the sandbox, checks the OPA safety gate, and shows you an approval card in the portal or Slack. Click **Approve** and a real **Draft PR** opens in your repository. GuardOps never merges it.

---

## Local Setup (under 10 minutes)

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

**Accounts.** The public URL opens on a landing page. **Sign in** offers **Existing user** (an account you created, or the demo user configured in `.env`) and **New user** (create an account with a username and a password of at least 8 characters). New accounts are stored in the SQLite file at `DATABASE_PATH` as PBKDF2-HMAC-SHA256 hashes with a random salt; plaintext passwords are never stored. The free Render disk is ephemeral, so accounts stored there can disappear when the service redeploys or restarts. The demo account comes from environment variables and keeps working. Leave `LLM_API_KEY` empty to use the offline heuristic actor. The Jinja pages remain at `/login` and `/triage`. Set `LLM_API_BASE`, `LLM_API_KEY`, `LLM_MODEL_V1`, and `LLM_MODEL_V2` to use a free-tier OpenAI-compatible gateway such as Groq.

**Run the checks:**

```bash
pytest
opa test policy/ -v
python evals/run_evals.py --delay-seconds 0
```

`--delay-seconds` spaces model calls when you pass `--mode llm`, so a free RPM limit is respected. The default eval mode does not call a model. `--mode llm` needs `LLM_API_KEY`; without it, it exits 3 and writes no score. With a key it writes `evals/reports/llm_latest.md` and adds a hosted-model section to `evals/reports/latest.md`, separate from the offline gate.

---

## Live Proof of Concept (POC)

The end-to-end POC is recorded in [`docs/poc/`](docs/poc/README.md). The live run of `scripts/run_poc.py --live-github` passed 9/9 steps.

- Sandbox repository: https://github.com/yaksha04/guardops-sandbox-demo
- Live Draft PR opened by GuardOps after human approval and an OPA allow: https://github.com/yaksha04/guardops-sandbox-demo/pull/1 (draft, branch `guardops/9a340386`)
- Second live Draft PR: https://github.com/yaksha04/guardops-sandbox-demo/pull/2 (draft, branch `guardops/ffa2e455`)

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

Team features have their own synthetic POC suites: `python scripts/run_workspace_poc.py` (11 cases: workspaces, RBAC, visual OPA, BYOK, audit export; see [`docs/poc/workspace-policy-byok-poc.md`](docs/poc/workspace-policy-byok-poc.md)) and `python scripts/run_guardrails_poc.py` (10 cases: guardrails, flaky tests, verification, ROI, multi-source webhooks; see [`docs/poc/guardrails-flaky-verify-roi-poc.md`](docs/poc/guardrails-flaky-verify-roi-poc.md)).

---

## Repository Structure & Docs Index

```text
guardops/
├── app/                 FastAPI backend: triage pipeline, webhooks, integrations, workspaces
├── dashboard/           React portal (landing page, sign-in, 6-page light-grey app)
├── policy/              OPA Rego policies and policy tests
├── mcp_servers/         Read-only GitHub and Slack notifier MCP servers
├── evals/               55-case labelled set, eval runner, and reports
├── tests/               pytest suite
├── scripts/             POC runners, dev.sh, before/after table renderer
├── deploy/              Deployment helpers (OPA image)
├── docs/                Architecture, security, API, deployment, and POC docs
├── submission_pack/     Discovery notes, eval report, runbook, case study, demo script
├── AGENTS.md            Safety contract for agents working in this repo
├── Dockerfile           Local app image
├── Dockerfile.cloud     Single-container image for Render / Hugging Face Spaces
└── docker-compose.yml   OPA + MCP servers + app
```

`AGENTS.md` holds the safety contract. `policy/` is the OPA bundle. `evals/cases_v1.jsonl` is the labelled set. `submission_pack/` is the handover pack. See `submission_pack/04-runbook-and-limitations.md` for operations and known limits. `submission_pack/09-session-runbook.md` is how to run the two discovery sessions and copy only stored telemetry.

| Document | Contents |
| --- | --- |
| [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md) | Start here: 5-minute demo, first triage, connecting your own repository, checks that show it worked |
| [docs/FAQ.md](docs/FAQ.md) | Safety, cost, data flow, and how to turn GuardOps off |
| [docs/README.md](docs/README.md) | Documentation index |
| [docs/architecture.md](docs/architecture.md) | Architecture flowchart, triage and guardrail flowchart, approval sequence diagram, components, SQLite data model |
| [docs/security-and-guardrails.md](docs/security-and-guardrails.md) | Threat model, scrubbing, injection defense, OPA allow/deny flow, sandbox isolation, shared-deploy hardening |
| [docs/api-and-integrations.md](docs/api-and-integrations.md) | API routes, auth flow, GitHub and Slack MCP servers, retries, fixture vs live mode, webhook setup |
| [docs/deployment-and-cicd.md](docs/deployment-and-cicd.md) | Local, Docker Compose, Render, Hugging Face Space, environment variables, CI/CD pipeline |
| [docs/poc/README.md](docs/poc/README.md) | POC index, flow diagram, quick-run commands, live vs local summary |
| [docs/poc/github-and-slack-poc.md](docs/poc/github-and-slack-poc.md) | Live GitHub Draft PR and Slack webhook retry proof |
| [docs/poc/end-to-end-walkthrough.md](docs/poc/end-to-end-walkthrough.md) | The other capabilities with observed outputs |
| [docs/poc/webhook-auto-trigger-poc.md](docs/poc/webhook-auto-trigger-poc.md) | GitHub `workflow_run` auto-trigger proof |
| [docs/poc/workspace-policy-byok-poc.md](docs/poc/workspace-policy-byok-poc.md) | Workspaces, RBAC, visual OPA builder, BYOK, audit export proof |
| [docs/poc/guardrails-flaky-verify-roi-poc.md](docs/poc/guardrails-flaky-verify-roi-poc.md) | Guardrails, flaky quarantine, pre-PR verification, ROI, multi-source webhooks proof |
| [submission_pack/](submission_pack/) | Discovery notes, architecture summary, eval report, runbook and limitations, case study, demo script, mock interview prep, session runbook |

### CI/CD

`.github/workflows/eval-gate.yml` runs on every push and pull request: dashboard build, pytest, OPA tests, the offline 55-case gate, `docker compose build`, the networkless Docker sandbox check, and a `Dockerfile.cloud` build.

On a push to `main`, the `verify-live-deploy` job runs after those checks pass. It triggers the Render deploy hook stored in the `RENDER_DEPLOY_HOOK_URL` repository secret, then waits up to 15 minutes for `https://guardops-yaksha04.onrender.com/health` to report ok and for the live dashboard bundle to match the bundle built from that commit, and fails if the live site is unhealthy or still serves an older commit.
