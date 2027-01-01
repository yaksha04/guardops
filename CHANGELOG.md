# Changelog

Notable changes to GuardOps. Each entry names the pull request that shipped it.

## Unreleased

- **PR #71** Wire encrypted workspace BYOK API keys, provider defaults, and models into diagnosis without leaking secrets.
- **PR #72** Run before/after checks and discovered Python repo tests inside the sandbox, reporting honest Before FAIL -> After PASS results.
- **PR #74** Fetch real failing repository files from GitHub on webhooks (using samples only in FIXTURE_MODE/simulated runs) and route webhooks to the owning workspace.
- **PR #75** Target Draft PRs at the branch where the CI failure happened instead of always hardcoding `main`.
- **PR #76** Enforce the workspace `require_sandbox_pass` checkbox in OPA (`policy/guardops.rego`, 41/41 tests) and Draft PR approval.
- **PR #77** Enforce GuardOps workspace RBAC and audit logging on the real Slack interactive Approve/Reject endpoint.
- Label ROI `estimated_hours_saved` explicitly as an estimate with its formula in both API and dashboard UI.

- **PR #53** Pre-PR verification now blocks `rm -rf /` when it ends a line, with edge-case tests for skipped, invalid, and no-op diffs, syntax checks, dangerous commands, and failed sandbox runs.
- **PR #54** Tests for guardrails API access control and validation: circuit breaker reset, flaky quarantine, ROI reconciliation, and settings limits.
- **PR #55** Tests for `/health`, sample incidents, recent triages, activity, API logout, and triage lookup.

## 2026-12-31

- **PR #52** Tests for scrubber redaction, sessions and CSRF, approval tokens, the safety contract, token cost, failure signatures, webhook authenticators, BYOK encryption, workspace policy validation, and workflow log archives.
- Fix: dated model variants such as `gpt-4o-mini-<date>` are priced by the longest matching model name.
- Three more OPA policy tests (38/38).
- Accessibility: skip link, main landmark, arrow-key sidebar navigation, and labels for workspace form fields and tab lists.
- Docs: `CONTRIBUTING.md`, `SECURITY.md`, and GitHub issue and pull request templates.

## 2026-12-29

- **PR #51** Rewrote `README.md` for reader clarity, with a tour of the 6-page portal.

## 2026-12-27

- **PR #50** Matched the landing page (`/`) to the light-grey portal theme.
- **PR #49** Redesigned the portal into a spacious light-grey, 6-page app: Overview, Incident Triage, CI & Webhooks, Policies & Guardrails, Integrations & Slack, and Team, BYOK & Audit. The sign-in page uses the same theme.

## 2026-12-26

- **PR #48** Added the 2-minute HD demo video (`demo-v1`) and live links to `README.md`.
- **PR #47** Cost/token telemetry with budget cap and circuit breaker, flaky test detector and quarantine, pre-PR dry-run verification, post-merge ROI/MTTR metrics, and GitLab CI, Sentry, and Alertmanager webhook adapters.
- **PR #46** Team workspaces with role-based access, visual OPA policy builder, encrypted bring-your-own-key storage, and CSV/JSON audit export.
- **PR #45** One-click GitHub App setup, Add to Slack, and Slack interactive Approve/Reject cards.
- **PR #44** Demo Mode synthetic PR badge and webhook proof of concept.
- **PR #43** GitHub `workflow_run` webhook auto-trigger.
- **PR #42** Kinetic landing page.
