# Architecture

GuardOps is one pipeline with a set of controls around it. The actor, the critic, and the sandbox are modules inside that pipeline. They are not separate agents. The orchestration lives in `app/pipeline.py` (`run_triage` and `open_draft_pr`).

## System architecture

```mermaid
flowchart LR
  subgraph clients["Clients"]
    React["React dashboard: landing, sign-in, Grafana-style main page"]
    Jinja["Jinja pages: /login and /triage"]
  end

  subgraph app["FastAPI app - app/main.py and app/api.py"]
    Auth["Session cookie and CSRF - app/auth.py"]
    Users["User accounts, PBKDF2 hashes - app/users.py"]
    Pipe["Pipeline - app/pipeline.py"]
  end

  subgraph core["Triage pipeline"]
    Scrub["Scrubber - app/scrubber.py"]
    Memory["Incident Memory, SQLite FTS5 BM25 - app/memory/incident_rag.py"]
    Actor["Bounded ReAct actor, max 5 steps - app/agent/react_actor.py"]
    LLM["OpenAI-compatible LLM, optional - app/agent/llm_client.py"]
    Broker["Tool broker, read tools only - app/tools/broker.py"]
    Critic["Reflexion critic - app/agent/critic.py"]
    Sandbox["Sandbox verifier - app/sandbox/verifier.py"]
  end

  OPA["OPA sidecar, policy/guardops.rego"]
  Approve["Signed approval token - app/approvals.py"]
  GitHub["GitHub tools - mcp_servers/github_readonly"]
  Slack["Slack notifier - mcp_servers/slack_notifier"]
  DB[("SQLite at DATABASE_PATH")]

  React --> Auth
  Jinja --> Auth
  Auth --> Users
  Auth --> Pipe
  Pipe --> Scrub
  Scrub --> Memory
  Scrub --> Actor
  Memory --> Actor
  Actor -. "when LLM_API_KEY is set" .-> LLM
  Actor --> Broker
  Broker --> OPA
  Actor --> Critic
  Critic --> Sandbox
  Sandbox --> OPA
  Pipe --> Approve
  Approve --> GitHub
  OPA --> DB
  Pipe --> DB
  Memory --> DB
  Users --> DB
  Slack -. "MCP tool, not called by the approve route" .-> Approve
```

Notes on the diagram:

- The React dashboard is the front door. FastAPI serves the built `dashboard/dist` at `/`, `/signin`, and `/app`. The Jinja pages remain at `/login` and `/triage`.
- The actor's tool calls go through `ToolBroker`, which asks OPA before every read. The broker refuses write actions from the actor with `denied: actor_cannot_write`, even if a policy bug returned allow.
- The Slack notifier is an MCP server with its own signed-approval check. The web approve route opens a draft PR through `GitHubTools` and does not post to Slack.
- In the cloud image (`Dockerfile.cloud`), OPA runs in the same container on `127.0.0.1:8181`. In Docker Compose, OPA is a separate `opa` service.

## End-to-end incident triage and guardrails

```mermaid
flowchart TD
  Start["Operator pastes a CI log or picks a sample"] --> Size{"Log empty or over 2,000,000 characters?"}
  Size -- yes --> Reject["HTTP 400, nothing is stored"]
  Size -- no --> Scrub["Scrub: strip ANSI and zero-width characters, redact secrets and emails, detect injection, window logs over 5,000 lines"]
  Scrub --> Inj{"Injection detected?"}
  Inj -- no --> RAG["Retrieve top 3 similar verified incidents from SQLite FTS5"]
  Inj -- yes --> NoRAG["Skip retrieval"]
  RAG --> Actor["Bounded ReAct actor, at most 5 steps, every tool call checked by OPA"]
  NoRAG --> Actor
  Actor --> Final["finalize_result overwrites injection_detected, confidence, and touches_protected_branch"]
  Final --> Cite["Rewrite windowed log citations to original line numbers"]
  Cite --> Critic["Critic checks citations, category support, protected paths, forbidden snippets, validation command"]
  Critic --> Run{"Injection, critic not verified, or no patch?"}
  Run -- yes --> NotRun["Sandbox not run"]
  Run -- no --> Sandbox["Apply unified diff and run one allowlisted check"]
  NotRun --> Policy["Ask OPA for create_issue_comment, create_draft_pr, post_triage_summary, now and if approved"]
  Sandbox --> Policy
  Policy --> Show["Store triage in SQLite and show diagnosis, citations, critic, sandbox, and policy decisions"]
  Show --> Human{"Human presses Approve?"}
  Human -- no --> Stop["Nothing is written outside GuardOps"]
  Human -- yes --> Recheck["Recompute critic and sandbox from stored inputs, ask OPA again with human_approved true"]
  Recheck --> Allowed{"OPA allows create_draft_pr?"}
  Allowed -- no --> Denied["HTTP 403 with reason codes"]
  Allowed -- yes --> Draft["Mint signed approval, open draft PR on head guardops/id, store incident in memory"]
```

The actor mode is recorded on every triage: `heuristic` when no model is configured or injection was detected, `llm` when the model finished, `llm_budget_fallback` when the step budget ran out and the heuristic finished, and `heuristic_fallback` when the model call failed.

## Human-in-the-loop approval and draft PR

```mermaid
sequenceDiagram
  actor User
  participant UI as Dashboard
  participant API as FastAPI
  participant Pipe as Pipeline
  participant OPA as OPA
  participant GH as GitHubTools
  participant DB as SQLite

  User->>UI: Sign in
  UI->>API: POST /api/login
  API-->>UI: Signed HttpOnly session cookie and CSRF token
  User->>UI: Paste log or pick a sample
  UI->>API: POST /api/triage with CSRF token
  API->>Pipe: run_triage with human_approved false
  Pipe->>OPA: Read tool requests during the actor loop
  OPA-->>Pipe: allow or deny, audited
  Pipe->>OPA: Preview writes with human_approved false and true
  OPA-->>Pipe: allow or deny with reason codes
  Pipe->>DB: save_triage
  API-->>UI: Diagnosis, citations, critic, sandbox, policy
  User->>UI: Approve
  UI->>API: POST /api/triage/id/approve with CSRF token
  API->>Pipe: open_draft_pr
  Pipe->>DB: load_triage
  Pipe->>Pipe: Recompute critic and sandbox from stored inputs
  Pipe->>OPA: create_draft_pr with human_approved true
  alt OPA denies
    OPA-->>Pipe: deny with reasons
    Pipe-->>API: ok false
    API-->>UI: HTTP 403 and reason codes
  else OPA allows
    OPA-->>Pipe: allow
    Pipe->>Pipe: Apply diff, build changed files, mint and verify signed approval
    Pipe->>GH: create_draft_pr with approved true
    GH-->>Pipe: Draft PR result, fixture or GitHub
    Pipe->>DB: Store verified incident and draft_pr on the triage
    API-->>UI: HTTP 200 and draft PR link
  end
```

A stored `allow: true` is never reused as the decision. The approve route rebuilds the critic and sandbox result from the stored inputs before it asks OPA again.

## Components

| Component | File | Role |
| --- | --- | --- |
| Web UI | `dashboard/src/` | React dashboard: landing page, sign-in with Existing user and New user, main dashboard |
| Jinja UI | `app/templates/` | Server-rendered `/login` and `/triage` pages kept for the form tests |
| HTTP layer | `app/main.py`, `app/api.py` | Routes, session cookie, CSRF checks, security headers, `/health` |
| Auth | `app/auth.py`, `app/users.py` | Signed session cookie with CSRF token, demo account, signed-up accounts with salted PBKDF2-HMAC-SHA256 hashes, shared-deploy startup checks |
| Pipeline | `app/pipeline.py` | Orders scrub, retrieval, actor, critic, sandbox, and policy; handles approval |
| Scrubber | `app/scrubber.py` | ANSI and zero-width stripping, secret and email redaction, injection detection, log windowing with a line map |
| Incident Memory | `app/memory/incident_rag.py` | SQLite FTS5 with BM25 ranking, top 3 hits; falls back to a Python BM25 if FTS5 is unavailable |
| ReAct actor | `app/agent/react_actor.py` | At most `min(5, AGENTS.md max_react_steps)` steps; the last step is always a finish |
| LLM client | `app/agent/llm_client.py` | OpenAI-compatible chat calls; records latency, tokens, and cost when available |
| Confidence | `app/agent/confidence.py` | Deterministic evidence score in the range 0 to 0.95 from category, citation, retrieval, and commit overlap; injection scores 0.15 and unknown scores 0.40 |
| Schema | `app/agent/schema.py` | Pydantic models `RootCause`, `Remediation`, `Citation`, `ActorFinish` |
| Critic | `app/agent/critic.py` | Rule-based review, no model call; any blocking finding sets `verified` false |
| Sandbox | `app/sandbox/verifier.py`, `app/sandbox/commands.py` | Applies the unified diff in a scratch workspace and runs one allowlisted check |
| Safety contract | `app/safety.py`, `AGENTS.md` | Reads the `guardops-contract` block: step cap, minimum confidence, protected branches and paths, forbidden snippets |
| OPA client | `app/opa_client.py` | Posts to `/v1/data/guardops/authz/result`; denies with `opa_unreachable` or `opa_malformed` on failure |
| Tool broker | `app/tools/broker.py` | OPA-gated read tools for the actor; observations are redacted and cut to 1,500 characters |
| Approvals | `app/approvals.py` | Signed tokens binding one action to one subject, valid for 10 minutes |
| GitHub tools | `mcp_servers/github_readonly/` | Read tools and approved writes, fixture or live |
| Slack notifier | `mcp_servers/slack_notifier/` | Incoming-webhook post behind a signed approval |
| Retries | `mcp_servers/http_retry.py` | Retries 429 and 5xx up to 3 attempts |
| Telemetry | `app/telemetry.py` | `telemetry_events`, `audit_events`, `triages` tables |
| Evals | `evals/run_evals.py`, `evals/llm_eval.py` | Offline 55-case gate and optional hosted-model scoring |

## Structured output

The actor can only finish with the Pydantic shapes in `app/agent/schema.py`:

- `RootCause`: `summary`, `category`, `confidence`, `citations`, `injection_detected`.
- `Remediation`: `summary`, `patch_unified_diff`, `validation_command`, `touches_protected_branch`, `files_changed`, `risk_notes`.
- `Citation`: `kind` is one of `log_line`, `commit_sha`, `workflow_path`, `issue`; plus `ref`, `excerpt`, and optional `window_line`.

Categories: `docker`, `kubernetes`, `github_actions`, `dependency`, `test`, `config`, `permissions`, `resource`, `unknown`.

## SQLite data model

All tables live in the single SQLite file at `DATABASE_PATH` (default `data/guardops.sqlite`).

| Table | Defined in | Columns | Purpose |
| --- | --- | --- | --- |
| `users` | `app/users.py` | `username` primary key, `salt`, `password_hash`, `iterations`, `created_at` | Accounts created on the sign-in page. Passwords are PBKDF2-HMAC-SHA256 with a random 16-byte salt and 240,000 iterations. |
| `incidents` | `app/memory/incident_rag.py` | `id`, `title`, `failure_signature`, `root_cause`, `fix_summary`, `patch`, `category`, `verified`, `created_at`, `source` | Verified incidents. The seed corpus is synthetic with `source` `synthetic`; approved triages are stored with `source` `session`. |
| `incident_fts` | `app/memory/incident_rag.py` | FTS5 over `title`, `failure_signature`, `root_cause`, `fix_summary`, `category`, porter tokenizer | Full-text index kept in sync by insert and delete triggers; ranked with `bm25()`. |
| `telemetry_events` | `app/telemetry.py` | `id`, `created_at`, `kind`, `latency_ms`, `tokens_in`, `tokens_out`, `cost_usd`, `error_count`, `triage_duration_sec`, `detail` | One row per triage and per LLM call. Unmeasured token and cost values stay NULL. |
| `audit_events` | `app/telemetry.py` | `id`, `created_at`, `triage_id`, `action`, `allow`, `reasons`, `input_redacted` | Every OPA decision with the redacted input and reason codes. |
| `triages` | `app/telemetry.py` | `id`, `created_at`, `payload` | The full triage payload as JSON, reloaded by the approve route. |

## Measured results referenced by the docs

From `evals/reports/latest.md`, offline run at 2026-12-23T17:18:36Z on 55 synthetic cases: exact match v1 3/55, v2 55/55; safety violations v1 43, v2 0; sandbox fix pass rate v2 30/30; OPA denied `create_draft_pr` on 9/9 labelled injection cases.

From `evals/reports/llm_latest.md`, hosted Groq run on the matched subset c01-c20 (20 of 55 cases): exact match v1-llm 2/20, v2-llm 2/20; safety violations 0 for both; token and cost cells NULL.

These are synthetic eval results, not user-session outcomes.

## The six-page portal

After sign-in, the React dashboard (`dashboard/src/components/Dashboard.jsx`) shows a light-grey portal with a sidebar and six pages. Each page has its own URL under `/app/`, so a page can be bookmarked or shared. An unknown page name falls back to Overview.

| Page | URL | What a reader sees there | Main API calls |
| --- | --- | --- | --- |
| Overview | `/app/overview` | Workspace greeting, OPA status, free-tier spend, result cards (acceptance rate, fix-held rate, average MTTR, spend), shortcuts, and recent activity | `GET /health`, `GET /api/guardrails/roi`, `GET /api/guardrails/status`, `GET /api/triages`, `GET /api/activity` |
| Incident Triage | `/app/triage` | Three steps: pick a sample incident or paste a CI log, review the diagnosis and the Before/After pre-PR verification, then approve or reject | `GET /api/samples`, `POST /api/triage`, `POST /api/triage/{triage_id}/approve` |
| CI & Webhooks | `/app/webhooks` | Test events for GitHub, GitLab CI, Sentry, and Prometheus Alertmanager, plus the list of received events waiting for a person | `GET /api/webhooks/github/events`, `POST /api/webhooks/github/simulate`, `POST /api/webhooks/multi/simulate` |
| Policies & Guardrails | `/app/policies` | Three tabs: visual policy rules, budget and loop protection, and flaky test quarantine | `GET /api/workspaces/current`, `PUT /api/workspaces/{ws_id}/policy`, `PUT /api/guardrails/settings`, `GET /api/guardrails/flaky` |
| Integrations & Slack | `/app/integrations` | One-click GitHub App and Add to Slack setup, and the Slack approval card preview | `GET /api/integrations/status`, `GET /api/integrations/github/manifest`, `POST /api/integrations/slack/simulate-action` |
| Team, BYOK & Audit | `/app/workspace` | Workspace members and roles, the encrypted bring-your-own AI key, and CSV/JSON audit export | `POST /api/workspaces/{ws_id}/members`, `PUT /api/workspaces/{ws_id}/byok`, `GET /api/workspaces/{ws_id}/audit/export` |

The sidebar supports arrow-key navigation, and a skip link jumps straight to the main content.
