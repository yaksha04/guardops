# API and integrations

GuardOps exposes two HTTP surfaces from one FastAPI app: the JSON API used by the React dashboard (`app/api.py`) and the server-rendered Jinja pages (`app/main.py`). Both call the same pipeline. Integrations with GitHub and Slack live in `mcp_servers/`.

## Authentication flow

```mermaid
sequenceDiagram
  actor User
  participant UI as React dashboard
  participant API as FastAPI
  participant Users as UserStore SQLite

  User->>UI: Open / landing page, choose Sign in
  alt Existing user
    UI->>API: POST /api/login with username and password
    API->>API: Compare with demo account
    API->>Users: Otherwise verify PBKDF2 hash
    API-->>UI: 200 with session cookie, or 401
  else New user
    UI->>API: POST /api/signup with username, password, confirm
    API->>Users: Validate and store salted PBKDF2 hash
    API-->>UI: 201 with session cookie, 400, or 409 if taken
  end
  UI->>API: GET /api/session
  API-->>UI: authenticated, user, csrf
  UI->>API: POST /api/triage with csrf
  API-->>UI: Triage result, or 401 or 400
```

The session cookie is `guardops_session`: signed, HttpOnly, SameSite=Lax, 8-hour lifetime. State-changing API calls send the CSRF token from `GET /api/session` in the JSON body field `csrf`.

## JSON API routes

| Method and path | Auth | Body | Success | Errors |
| --- | --- | --- | --- | --- |
| `GET /api/session` | Cookie | none | `authenticated`, `user`, `csrf` | 401 `authenticated: false` |
| `POST /api/login` | none | `username`, `password` | 200, sets session cookie | 401 unknown username or password |
| `POST /api/signup` | none | `username`, `password`, optional `confirm` | 201, sets session cookie | 400 validation or mismatched passwords, 409 username taken |
| `POST /api/logout` | Cookie | `csrf` | `authenticated: false`, cookie deleted | 400 CSRF mismatch |
| `GET /api/samples` | Session | none | List of sample `id` and `title` | 401 |
| `GET /api/activity` | Session | none | Up to 8 recent triage telemetry rows: `id`, `created_at`, `kind`, `latency_ms`, `triage_duration_sec`, `error_count`, `detail` | 401 |
| `POST /api/triage` | Session and CSRF | `sample_id`, or `logs` with optional `branch`, `workflow`, `commit_sha`, `commit_message`, `requirements_txt`, `dockerfile`, `manifest` | Triage payload | 401, 400 CSRF mismatch, 400 empty log or log over 2,000,000 characters |
| `GET /api/triage/{triage_id}` | Session | none | Stored triage payload | 401, 404 |
| `POST /api/triage/{triage_id}/approve` | Session and CSRF | `csrf` | 200 `ok: true` with `pull_request` | 401, 400 CSRF mismatch, 403 policy denied or triage missing |
| `POST /api/webhooks/github` | HMAC-SHA256 (`X-Hub-Signature-256`) | GitHub `ping` or `workflow_run` JSON | 200 (`ping`, `ignored`, `duplicate`) or 202 (`accepted`) | 400 invalid JSON, 401 invalid/missing signature, 503 `webhook_secret_not_configured` in `GUARDOPS_ENV=shared` |
| `GET /api/webhooks/github/events` | Session | none | `config` status and up to 20 recent webhook deliveries | 401 |
| `POST /api/webhooks/github/simulate` | Session and CSRF | `csrf`, optional `scenario`, `repo`, `workflow_name`, `branch` | 200 `ok: true` with `event`, `triage_id`, `triage` | 401, 400 CSRF mismatch |

Workspace files are built from the optional fields: `requirements_txt` becomes `requirements.txt`, `dockerfile` becomes `Dockerfile`, and `manifest` becomes `k8s/deployment.yaml`. The default branch is `fix/local`. The owner and repo on a triage come from `GITHUB_DEFAULT_OWNER` and `GITHUB_DEFAULT_REPO`.

## Page and health routes

| Method and path | Purpose |
| --- | --- |
| `GET /health` | `{"status": "ok", "opa": "reachable"}`, or `"opa": "unreachable"` when the OPA check fails closed |
| `GET /` | React dashboard build; if no build exists, redirects to `/login` or `/triage` |
| `GET /signin`, `GET /app` | Client-side routes of the React dashboard |
| `GET /login`, `POST /login` | Jinja sign-in, demo account only; success redirects to `/triage` |
| `POST /logout` | Jinja logout with CSRF form field |
| `GET /triage`, `POST /triage` | Jinja triage form and result |
| `POST /triage/{triage_id}/approve` | Jinja approve; 403 when the draft PR is denied |
| `GET /static/...`, `GET /assets/...` | Jinja static files and dashboard build assets |

## GitHub MCP server

`mcp_servers/github_readonly/` holds the GitHub tools (`tools.py`) and an MCP adapter (`server.py`, server name `guardops-github`). The adapter runs over stdio by default, or streamable HTTP when `MCP_TRANSPORT=streamable-http`, on `MCP_HOST` (default `0.0.0.0`) and `PORT` (default `8081`). Docker Compose runs it as `mcp-github` on port 8081.

| MCP tool | Kind | Arguments | Behavior |
| --- | --- | --- | --- |
| `get_failed_logs` | Read | `owner`, `repo`, `run_id` | Workflow run logs, or the fixture log |
| `get_recent_commits` | Read | `owner`, `repo`, `limit` default 5 | Commit SHAs and first-line messages |
| `read_workflow_yaml` | Read | `owner`, `repo`, `path` | Decoded file contents; unsafe paths refused |
| `search_open_issues` | Read | `owner`, `repo`, `query` | Up to 5 open issues |
| `create_issue_comment` | Write | `approval_token` only | Verifies a token for `create_issue_comment` and posts the comment from the token subject |
| `create_draft_pr` | Write | `approval_token` only | Verifies a token for `create_draft_pr`; creates head branch `guardops/<id>` from the base, commits each file, opens a draft pull request |

Inside the app, the actor does not call GitHub over the network. Its read tools are served by `ToolBroker` from the scrubbed triage inputs and Incident Memory. The approve route calls `GitHubTools.create_draft_pr` in process after OPA allows it.

Live draft PR steps in live mode: read the base branch ref, create `refs/heads/<head>`, create or update each changed file on that branch, then `POST /repos/{owner}/{repo}/pulls` with `draft: true`.

Authentication: live calls send `Authorization: Bearer <GITHUB_TOKEN>` with `Accept: application/vnd.github+json` and `X-GitHub-Api-Version: 2022-11-28`. The token is read from the environment and is never put in an error message.

### Live-mode setup

Keep live mode on a throwaway repository you own. The full manual steps are in [`submission_pack/04-runbook-and-limitations.md`](../submission_pack/04-runbook-and-limitations.md#manual-live-draft-pr-against-a-sandbox-repository). Set in the environment, never in a committed file:

```
FIXTURE_MODE=false
GITHUB_TOKEN=<token limited to the sandbox repository>
GITHUB_DEFAULT_OWNER=<owner of the sandbox repository>
GITHUB_DEFAULT_REPO=<sandbox repository name>
```

Both `FIXTURE_MODE=false` and a non-empty `GITHUB_TOKEN` are required. `GitHubTools` sets fixture mode whenever the token is empty.

## Slack MCP notifier

`mcp_servers/slack_notifier/` exposes one MCP tool, `post_triage_summary`, which takes only an `approval_token`. It verifies the token for action `post_triage_summary`, then posts `{"text": summary}` from the token subject to the incoming webhook in `SLACK_WEBHOOK_URL`. The write refuses to run unless `approved=True`.

- If `SLACK_WEBHOOK_URL` is empty, the tool returns `{"delivered": false, "reason": "webhook_not_configured"}` and does not claim delivery.
- On success it returns `{"delivered": true, "reason": "sent"}`.
- Transport: stdio by default, or streamable HTTP on port 8082 (`PORT`). Docker Compose runs it as `mcp-slack`.

The dashboard approve route does not call the Slack notifier. Slack posting is available through the MCP server.

## Retry and backoff

`mcp_servers/http_retry.py` is shared by the GitHub and Slack clients.

| Status | Handling |
| --- | --- |
| 2xx | Success |
| 429, 500, 502, 503, 504 | `TransientHTTPError`, retried |
| Other non-2xx | `PermanentHTTPError`, not retried |
| Network error | `PermanentHTTPError` with status 599 |

`call_with_retries` uses tenacity: at most 3 attempts, exponential wait with multiplier 0.05, minimum 0.05 s and maximum 0.4 s, and reraises the last error. Response text attached to errors is stripped and redacted, and cut to 300 characters.

## Fixture mode vs live mode

| | Fixture mode, default | Live mode |
| --- | --- | --- |
| Settings | `FIXTURE_MODE=true`, or any mode with empty `GITHUB_TOKEN` | `FIXTURE_MODE=false` and `GITHUB_TOKEN` set |
| Reads | Sample log, commits, workflow, and issues from `mcp_servers/github_readonly/fixtures.py`, `"source": "fixture"` | GitHub REST API, `"source": "github"` |
| Draft PR | Returns a synthetic result with `"draft": true`, number 0, and URL `https://github.com/<owner>/<repo>/pull/synthetic` | Creates the branch, commits files, opens a real draft pull request |
| Approval rules | Same: `approved=True` required, protected head names refused | Same |
| Where used | Local demo, Docker Compose, and the Render cloud image (`FIXTURE_MODE=true` in `Dockerfile.cloud`) | Manual run against a sandbox repository |

`tests/test_live_draft_pr.py` drives the live path with a fake HTTP transport and does not call GitHub. `tests/test_mcp_retries.py` covers the retry behavior.


## GitHub `workflow_run` Webhook Auto-Trigger

GuardOps can automatically triage failed GitHub Actions workflows in the background without waiting for an engineer to paste a log.

### Endpoint & HMAC security

- **Endpoint:** `POST /api/webhooks/github` (authenticated via `X-Hub-Signature-256`, never session cookies).
- **Signature check:** Computes `sha256=<hex>` over the raw request body using `GITHUB_WEBHOOK_SECRET` and compares with `hmac.compare_digest`. Missing or invalid signatures return HTTP 401.
- **Fail-closed shared deploys:** When `GUARDOPS_ENV=shared` and `GITHUB_WEBHOOK_SECRET` is unset, the endpoint returns HTTP 503 (`webhook_secret_not_configured`) so unauthenticated callers cannot trigger background runs.

### Payload flow

1. `X-GitHub-Event: ping` returns HTTP 200 `{"ok": true, "event": "ping", "zen": "..."}`.
2. `X-GitHub-Event: workflow_run` with `action != "completed"` or `workflow_run.conclusion != "failure"` is recorded as `ignored` (HTTP 200).
3. Duplicate deliveries matching an existing `X-GitHub-Delivery` or `(repo, run_id)` return HTTP 200 `{"ok": true, "status": "duplicate"}`.
4. Qualifying failures return HTTP 202 immediately and run in FastAPI `BackgroundTasks`:
   - Fetch failed workflow logs (`GET /repos/{owner}/{repo}/actions/runs/{run_id}/logs` zip extraction when `FIXTURE_MODE=false` and `GITHUB_TOKEN` is set; clean fixture fallback otherwise).
   - Run the full GuardOps pipeline: secret scrubber -> prompt-injection shield -> Incident Memory RAG -> triage -> isolated sandbox patch verification -> OPA check (`human_approved=False`).
   - **Strict safety boundary:** A webhook NEVER opens a GitHub PR or pushes code automatically. It saves the triaged incident for 1-click **Review & Approve** in the dashboard.
   - Send a scrubbed Slack triage alert via `SlackNotifier` when `SLACK_WEBHOOK_URL` is configured (with clickable `{GUARDOPS_PUBLIC_URL}/app?triage={triage_id}` link and zero secrets), or gracefully record `webhook_not_configured`.

### GitHub repository setup

In your GitHub repository -> **Settings -> Webhooks -> Add webhook**:

- **Payload URL:** `https://<your-guardops-host>/api/webhooks/github`
- **Content type:** `application/json`
- **Secret:** Same value as `GITHUB_WEBHOOK_SECRET`
- **Events:** Select individual events -> **Workflow runs** (`workflow_run`)

## One-Click GitHub App, Add-to-Slack OAuth & Interactive Approve/Reject

Companies do not want to paste manual `GITHUB_TOKEN` or webhook URLs. GuardOps provides one-click OAuth app flows and interactive Slack Block Kit triage cards.

### Endpoints

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| `GET` | `/api/integrations/github/manifest` | Public | Ready-to-use GitHub App Manifest JSON (`workflow_run`, `actions:read`, `contents:write`, `pull_requests:write`, `metadata:read`). |
| `GET` | `/api/integrations/github/install` | Public | Redirects (`302`) to `https://github.com/apps/{GITHUB_APP_SLUG}/installations/new?state=<signed>` when configured, or returns setup JSON. |
| `GET` | `/api/integrations/github/callback` | Signed `state` (optional) | Saves connected GitHub App installation in `app_installations` and redirects to `/app?installed=github`. |
| `GET` | `/api/integrations/slack/install` | Public | Redirects (`302`) to Slack OAuth v2 (`chat:write,incoming-webhook`) with signed `state` when configured, or returns setup JSON. |
| `GET` | `/api/integrations/slack/callback` | Signed `state` (required) | Exchanges `code` via `https://slack.com/api/oauth.v2.access`, stores workspace metadata without exposing raw tokens, and redirects to `/app?installed=slack`. |
| `POST` | `/api/integrations/slack/actions` | Slack HMAC-SHA256 + 5-min replay check | Handles Slack Block Kit button clicks (`guardops_approve_pr` / `guardops_reject_pr`). Fails closed with HTTP `503` when `SLACK_SIGNING_SECRET` is unset. |
| `GET` | `/api/integrations/status` | Session cookie | Returns GitHub App & Slack App configuration status and connected installations (no raw tokens). |
| `POST` | `/api/integrations/slack/simulate-action` | Session + CSRF | Runs the exact same `handle_slack_action` (real OPA gate + signed approval token + audit row) from the dashboard's Interactive Slack Card preview. |

### Slack Interactivity Security

- **Signature & replay protection:** Verifies `X-Slack-Request-Timestamp` (rejects missing, non-numeric, or `>300s` drift with HTTP `401`) and `X-Slack-Signature` (`v0=` + HMAC-SHA256 over `v0:{timestamp}:{raw_body}`) with `hmac.compare_digest`.
- **Fail-closed:** Returns HTTP `503` (`slack_signing_secret_not_configured`) whenever `SLACK_SIGNING_SECRET` is unset.
- **OPA gate on every Slack approval:** Clicking **Approve & Open Draft PR** re-evaluates OPA fail-closed and mints a signed approval token before calling `GitHubTools.create_draft_pr`. Injection-tainted or unverified triages are denied with zero PRs opened; clicking **Reject** records the actor and opens zero PRs.

## Team Workspaces, Visual OPA Policy Builder, BYOK & Audit Export

| Method & Path | Role Required | Purpose |
| --- | --- | --- |
| `GET /api/workspaces/current` | Any signed-in user | Returns active workspace (auto-provisioned on first access), caller role, workspaces list, members, policy rules, masked BYOK config, and generated Rego preview |
| `POST /api/workspaces` | Any signed-in user | Create a new team workspace (caller becomes `owner`) |
| `POST /api/workspaces/{ws_id}/switch` | Workspace member | Switch active workspace (`403` + `rbac_denied` audit for non-members) |
| `POST /api/workspaces/{ws_id}/members` | `owner` | Add or update member role (`owner`, `approver`, `viewer`) |
| `PUT /api/workspaces/{ws_id}/policy` | `owner` | Save Visual OPA Policy rules (`protected_branches`, `protected_paths`, `min_confidence`, `require_sandbox_pass`), enforced live by `policy/guardops.rego` |
| `GET /api/workspaces/{ws_id}/policy/rego` | Workspace member | Live generated Rego snippet reflecting the workspace's visual rules |
| `PUT /api/workspaces/{ws_id}/byok` | `owner` | Save Fernet-encrypted BYOK key (`groq`, `openai`, `anthropic`, `none`); returns only masked `••••xxxx` hint |
| `DELETE /api/workspaces/{ws_id}/byok` | `owner` | Clear stored BYOK key |
| `GET /api/workspaces/{ws_id}/audit/export?format=json\|csv` | Workspace member | Download scrubbed compliance audit log (`Content-Disposition: attachment`) |

## Guardrails, flaky tests, ROI, and multi-source webhooks

These routes were added with the cost guardrails, flaky test detector, ROI metrics, and GitLab CI, Sentry, and Alertmanager adapters. Session routes need the session cookie. Routes that change data also need the CSRF token, sent as `csrf` in the JSON body or as the `X-CSRF-Token` header.

| Method and path | Auth | Body | Success | Errors |
| --- | --- | --- | --- | --- |
| `GET /api/triages` | Session | none | Up to 12 recent triages for the Overview activity list | 401 |
| `GET /api/guardrails/status` | Session | none | Active workspace, caller role, settings, usage, `budget_exceeded`, `circuit_breaker_open`, `reasons` | 401 |
| `PUT /api/guardrails/settings` | Session, CSRF, `owner` | Any of `daily_triage_limit` (1 to 10000), `daily_cost_cap_usd` (0.0 to 10000.0), `enforce_free_tier_only`, `circuit_breaker_max_failures` (1 to 100), `circuit_breaker_window_sec` (30 to 86400) | `ok: true` and updated settings | 400 CSRF mismatch, invalid or out-of-range value; 403 non-owner (`rbac_denied`) |
| `POST /api/guardrails/circuit-breaker/reset` | Session, CSRF, `owner` | `csrf` | `ok: true` and settings with the breaker closed | 400 CSRF mismatch; 403 non-owner |
| `GET /api/guardrails/flaky` | Session | none | `items`: observed failure signatures for the active workspace | 401 |
| `POST /api/guardrails/flaky/quarantine` | Session, CSRF, `owner` or `approver` | `signature`, or `logs` with optional `repo` to derive the signature | `ok: true` and the quarantined item | 400 missing signature and logs, CSRF mismatch; 403 `viewer` |
| `DELETE /api/guardrails/flaky/{signature}` | Session, CSRF, `owner` or `approver` | `csrf` | `ok: true` and the item with `quarantined: false` | 400 CSRF mismatch; 403 `viewer` |
| `GET /api/guardrails/roi` | Session | none | Acceptance rate, fix-held rate, average MTTR, tokens, spend, and flaky duplicates suppressed | 401 |
| `POST /api/guardrails/outcomes/reconcile` | Session, CSRF, `owner` or `approver` | `repo`, `conclusion` (`success` or `failure`, default `success`) | `ok: true`, `reconciled` count, updated outcomes and ROI | 400 missing repo or unknown conclusion; 403 `viewer` |
| `POST /api/webhooks/gitlab` | `X-Gitlab-Token` equals `GITLAB_WEBHOOK_TOKEN` | GitLab pipeline JSON | Normalized event, triaged and held for approval | 401 invalid token; 503 token not configured |
| `POST /api/webhooks/sentry` | Sentry signature with `SENTRY_WEBHOOK_SECRET` | Sentry issue alert JSON | Normalized event, triaged and held for approval | 401 invalid signature; 503 secret not configured |
| `POST /api/webhooks/alertmanager` | Alertmanager secret with `ALERTMANAGER_WEBHOOK_SECRET` | Prometheus Alertmanager JSON | Normalized event, triaged and held for approval | 401 invalid secret; 503 secret not configured |
| `POST /api/webhooks/multi/simulate` | Session, CSRF | `csrf`, `source` (`gitlab`, `sentry`, or `alertmanager`) | Simulated delivery shown on the Automatic alerts page | 401, 400 |
