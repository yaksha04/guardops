# GuardOps proof of concept (POC)

This folder is the dedicated proof-of-concept documentation for GuardOps. It is separate from the design docs in [`docs/`](../README.md). Every status, URL, payload, latency, and count on these pages comes from real runs of [`scripts/run_poc.py`](../../scripts/run_poc.py) and from the GitHub API, recorded on 25 Dec 2026 (IST). Nothing here fills in the discovery-session or priced-LLM blanks elsewhere in the repository.

## Pages

| Page | What it covers |
| --- | --- |
| [github-and-slack-poc.md](github-and-slack-poc.md) | The live GitHub Draft PR on the sandbox repository, the read-first and human-approved write flow, the Slack webhook retry proof (HTTP 500 then 200) with the captured payload, and how to switch Render or a local run to live GitHub and a real Slack webhook |
| [webhook-auto-trigger-poc.md](webhook-auto-trigger-poc.md) | The GitHub `workflow_run` CI failure webhook auto-trigger: 8 false/negative (adversarial) cases and 4 synthetic end-to-end cases run by `scripts/run_webhook_poc.py`, plus the dashboard Demo Mode vs live Draft PR labels |
| [workspace-policy-byok-poc.md](workspace-policy-byok-poc.md) | Team Workspaces + RBAC, Visual OPA Policy Builder (live OPA enforcement), Fernet-encrypted BYOK, and CSV/JSON Compliance Audit Export: 7 false/negative cases (F1–F7) and 4 positive E2E cases (P1–P4) run by `scripts/run_workspace_poc.py` |
| [end-to-end-walkthrough.md](end-to-end-walkthrough.md) | Secret scrubbing, prompt-injection blocking, incident-memory RAG, structured triage with line citations, sandbox verification, fail-closed OPA, signed human approvals, telemetry, and PostgreSQL-backed accounts, each with the observed output |

## What the POC runs

`scripts/run_poc.py` calls the real GuardOps modules. It does not reimplement them.

```mermaid
flowchart TD
  Log["Noisy CI log with synthetic secrets"] --> S1["Step 1: scrub_log redacts secrets and email"]
  S1 --> S2["Step 2: injection log is flagged and OPA denies the draft PR"]
  S1 --> S3["Step 3: incident memory RAG and structured triage with line citations"]
  S3 --> S4["Step 4: sandbox applies the patch and runs the allowlisted check"]
  S4 --> S5["Step 5: OPA allow, deny, and fail-closed when unreachable"]
  S5 --> S6["Step 6: signed approval token minted and verified"]
  S6 --> S7{"Step 7: --live-github?"}
  S7 -- no --> Fixture["Fixture draft PR, no network write"]
  S7 -- yes --> Live["Real draft PR on yaksha04/guardops-sandbox-demo"]
  S6 --> S8["Step 8: Slack notifier posts after OPA allow"]
  S8 --> Retry{"Receiver answers 500?"}
  Retry -- yes --> Again["http_retry retries, second attempt gets 200"]
  Retry -- no --> Sent["Delivered"]
  Again --> S9["Step 9: SQLite telemetry and UserStore backends"]
  Sent --> S9
  Live --> S9
  Fixture --> S9
```

## Quick run

From the repository root, with the project dependencies installed:

```bash
# Offline: GitHub fixture mode, Slack posted to a local 127.0.0.1 receiver
python scripts/run_poc.py

# Same run, machine-readable
python scripts/run_poc.py --json --out poc-report.json

# Live: open a real draft PR on the sandbox repository.
# The token stays in the environment and is never printed.
GITHUB_TOKEN=$(gh auth token) python scripts/run_poc.py --live-github

# Optional: post the Slack summary to a real incoming webhook
python scripts/run_poc.py --slack-webhook-url "$SLACK_WEBHOOK_URL"
```

The runner uses an OPA server already listening on `OPA_URL` (default `http://127.0.0.1:8181`). If none is listening, it starts `opa run --server` from `policy/` on a free local port and stops it at the end. The OPA binary is found through `OPA_BIN`, `/home/box/bin/opa`, `/tmp/opa`, or `PATH`.

The triage actor runs offline (heuristic mode, no LLM key), so the POC is reproducible without a hosted model. All POC state goes to a temporary SQLite directory that is deleted when the run ends. The exit code is 0 only when every step passes.

## Recorded results

| Run | Command | Result | Elapsed |
| --- | --- | --- | --- |
| Offline | `python scripts/run_poc.py` | 9/9 steps passed | 1.146 s |
| Live GitHub | `GITHUB_TOKEN=$(gh auth token) python scripts/run_poc.py --live-github` | 9/9 steps passed, draft PR [#1](https://github.com/yaksha04/guardops-sandbox-demo/pull/1) opened | 24.379 s |

## What is proven live and what is reproducible locally

| Capability | Proven live | Reproducible locally with `python scripts/run_poc.py` |
| --- | --- | --- |
| Secret scrubbing | Local run of `app/scrubber.py` | Yes |
| Prompt-injection defense | Local run of the triage pipeline and OPA | Yes |
| Incident memory RAG and structured triage | Local run, workspace read from the live sandbox repository in the live run | Yes |
| Sandbox patch verification | Local sandbox backend (Docker is not installed on the POC machine) | Yes |
| Fail-closed OPA | Local OPA 0.70.0 started by the runner | Yes |
| Signed human approval | Local run of `app/approvals.py` and the MCP write boundary | Yes |
| GitHub draft PR | **Live**: [yaksha04/guardops-sandbox-demo#1](https://github.com/yaksha04/guardops-sandbox-demo/pull/1), draft, branch `guardops/9a340386` | Fixture mode by default |
| Slack webhook and retry | Real HTTP to a local receiver that returned 500 then 200. No real Slack workspace was connected. | Yes |
| Telemetry | Local SQLite written by the pipeline | Yes |
| Persistent accounts | PostgreSQL backend selection checked by URL scheme. The Render database `guardops-users-db` was connected earlier (PR #40) and is not contacted by this runner. | Yes |

## Tests

`tests/test_poc_runner.py` runs the script in offline mode and checks all nine steps, the 500 then 200 Slack retry with an identical payload, and that the synthetic secret values never appear in the report.

- [guardrails-flaky-verify-roi-poc.md](guardrails-flaky-verify-roi-poc.md): 10-case synthetic POC (`scripts/run_guardrails_poc.py`) for cost/budget guardrails, circuit breaker, flaky test quarantine, Pre-PR verification (`Before: FAIL -> After: PASS`), ROI/MTTR tracking, and GitLab CI / Sentry / Prometheus Alertmanager webhooks.
