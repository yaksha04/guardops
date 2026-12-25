# GuardOps documentation

This folder holds the technical documentation for GuardOps. Every path, route, environment variable, policy rule, and number in these pages was checked against the code in this repository. Measured eval figures are quoted from `evals/reports/` and are results on synthetic cases, not user outcomes.

## Pages in this folder

| Page | What it covers |
| --- | --- |
| [architecture.md](architecture.md) | System architecture flowchart, end-to-end triage and guardrail flowchart, human approval and draft PR sequence diagram, component breakdown, SQLite data model |
| [security-and-guardrails.md](security-and-guardrails.md) | Threat model, secret and PII scrubbing, prompt-injection defense, fail-closed OPA gateway with an allow/deny flowchart, sandbox isolation, signed approvals, shared-deploy auth hardening |
| [api-and-integrations.md](api-and-integrations.md) | FastAPI routes and auth flow, GitHub MCP server tools and live-mode setup, Slack MCP notifier, retry and backoff, fixture mode vs live mode |
| [deployment-and-cicd.md](deployment-and-cicd.md) | Local development, Docker Compose, Render cloud image, Hugging Face Space, environment variable table, CI/CD and Render deploy hook pipeline |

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
