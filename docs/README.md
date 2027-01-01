# GuardOps documentation

This folder holds the technical documentation for GuardOps. Every path, route, environment variable, policy rule, and number in these pages was checked against the code in this repository. Measured eval figures are quoted from `evals/reports/` and are results on synthetic cases, not user outcomes.

## Pages in this folder

| Page | What it covers |
| --- | --- |
| [GETTING_STARTED.md](GETTING_STARTED.md) | Start here: 5-minute demo run, first triage, connecting GuardOps to your own repository, and checks that show it worked |
| [FAQ.md](FAQ.md) | Is it safe, will it push to main, cost, what data leaves your machine, and how to turn it off |
| [architecture.md](architecture.md) | System architecture flowchart, end-to-end triage and guardrail flowchart, human approval and draft PR sequence diagram, component breakdown, SQLite data model |
| [security-and-guardrails.md](security-and-guardrails.md) | Threat model, secret and PII scrubbing, prompt-injection defense, fail-closed OPA gateway with an allow/deny flowchart, sandbox isolation, signed approvals, shared-deploy auth hardening |
| [api-and-integrations.md](api-and-integrations.md) | FastAPI routes and auth flow, GitHub MCP server tools and live-mode setup, Slack MCP notifier, retry and backoff, fixture mode vs live mode |
| [deployment-and-cicd.md](deployment-and-cicd.md) | Local development, Docker Compose, Render cloud image, Hugging Face Space, environment variable table, CI/CD and Render deploy hook pipeline |

## Live Proof of Concept (POC)

The end-to-end POC is recorded in [`poc/`](poc/README.md). The live run of `scripts/run_poc.py --live-github` passed 9/9 steps.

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

- [docs/poc/README.md](poc/README.md): POC index, flow diagram, quick-run commands, live vs local summary
- [docs/poc/github-and-slack-poc.md](poc/github-and-slack-poc.md): live GitHub Draft PR and Slack webhook retry proof
- [docs/poc/end-to-end-walkthrough.md](poc/end-to-end-walkthrough.md): the other capabilities with observed outputs

## Proof of concept

| Page | What it covers |
| --- | --- |
| [poc/README.md](poc/README.md) | Dedicated POC index, end-to-end POC flow diagram, quick-run commands, and what is proven live vs locally reproducible |
| [poc/github-and-slack-poc.md](poc/github-and-slack-poc.md) | Live Draft PR on `yaksha04/guardops-sandbox-demo`, the approved write flow, Slack webhook retry proof, and live-mode setup |
| [poc/end-to-end-walkthrough.md](poc/end-to-end-walkthrough.md) | Scrubbing, injection blocking, RAG, triage citations, sandbox, OPA, signed approvals, telemetry, and persistent accounts, with observed outputs |

## Handover pack

The FDE submission pack lives in [`submission_pack/`](../submission_pack/).

| File | What it covers |
| --- | --- |
| [01-discovery-notes.md](../submission_pack/01-discovery-notes.md) | Discovery session templates. Session fields stay blank until real sessions are logged. |
| [02-architecture.md](../submission_pack/02-architecture.md) | Short architecture summary with diagrams and the reason for each piece |
| [03-eval-report.md](../submission_pack/03-eval-report.md) | Eval set size, metrics, and scores per version |
| [04-runbook-and-limitations.md](../submission_pack/04-runbook-and-limitations.md) | Start and stop, debugging a triage, eight edge cases, known limitations, manual live draft PR steps |
| [05-case-study.md](../submission_pack/05-case-study.md) | One-page case study |
| [06-demo-script-2min.md](../submission_pack/06-demo-script-2min.md) | Script for the two-minute demo video |
| [07-mock-interview-12q.md](../submission_pack/07-mock-interview-12q.md) | Preparation for the 12 mock interview questions |
| [08-resume-and-customer-note.md](../submission_pack/08-resume-and-customer-note.md) | Resume line and customer confirmation note template |
| [09-session-runbook.md](../submission_pack/09-session-runbook.md) | How to run the two discovery sessions and copy only stored telemetry |
| [public-demo-telemetry.json](../submission_pack/public-demo-telemetry.json) | Latency recorded from `/api/activity` on the public URL |

## Other references

- [README.md](../README.md): quick start in under 10 minutes, measured results, layout.
- [AGENTS.md](../AGENTS.md): the machine-readable safety contract the critic and sandbox read.
- [`policy/guardops.rego`](../policy/guardops.rego) and [`policy/guardops_test.rego`](../policy/guardops_test.rego): the OPA policy and its tests.
- [`.env.example`](../.env.example): every configuration variable with a comment.
- [poc/guardrails-flaky-verify-roi-poc.md](poc/guardrails-flaky-verify-roi-poc.md): synthetic 10-case POC for cost/budget guardrails, circuit breaker, flaky quarantine, Pre-PR verification, ROI metrics, and GitLab/Sentry/Alertmanager webhooks.
