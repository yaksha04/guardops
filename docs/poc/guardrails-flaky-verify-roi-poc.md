# Guardrails, Flaky Detection, Pre-PR Verification, ROI & Multi-Source Webhooks POC

**Zero-cost ($0 free-tier)** proof of concept exercising the real FastAPI application against a real OPA server evaluating `policy/guardops.rego`.

## Capabilities Verified

1. **Real Token/Cost Telemetry + Budget Cap & Runaway-Loop Circuit Breaker**
   - Tracks `prompt_tokens`, `completion_tokens`, `total_tokens`, and `cost_usd` (defaults to `$0.00` on free-tier/fixture runs, accurately computes USD cost for priced models).
   - Enforces per-workspace `daily_triage_limit`, `daily_cost_cap_usd`, `enforce_free_tier_only`, and runaway-loop `circuit_breaker_max_failures` (10-minute window) in both FastAPI and OPA (`budget_exceeded`, `circuit_breaker_open`).
   - Workspace `owner` can edit limits (`PUT /api/guardrails/settings`) and reset a tripped breaker (`POST /api/guardrails/circuit-breaker/reset`).
2. **Flaky Test Detector & Failure Deduplication**
   - Normalizes volatile timestamps/hashes/line numbers into deterministic failure signatures (`sig-<hash>`).
   - Quarantined signatures (`POST /api/guardrails/flaky/quarantine`, `DELETE /api/guardrails/flaky/{signature}`) suppress duplicate Draft PRs via real OPA (`flaky_suppressed`).
3. **Pre-PR Isolated Dry-Run Verification (`Before: FAIL -> After: PASS`)**
   - `app/verification.py` runs 4 in-memory checks before Slack approval / Draft PR creation: unified diff applicability, language-aware syntax/AST (`.py`, `.json`, `.yml/.yaml`, `.js/.ts`, manifests), forbidden/secret pattern scan, and dry-run resolution.
4. **Post-Merge Outcome & ROI Metrics**
   - Reconciles approved GuardOps triages when `main` CI completes (`fix_held` on green, `re_failed` on red) and exposes `GET /api/guardrails/roi` (`acceptance_rate_pct`, `fix_held_rate_pct`, `avg_mttr_seconds`, `flaky_suppressed_count`, `total_tokens`, `total_cost_usd`, `estimated_hours_saved`).
5. **Multi-Source Webhook Adapters (GitLab CI, Sentry, Prometheus Alertmanager)**
   - `POST /api/webhooks/gitlab` (`X-Gitlab-Token`), `POST /api/webhooks/sentry` (`Sentry-Hook-Signature` HMAC-SHA256), `POST /api/webhooks/alertmanager` (Bearer / HMAC-SHA256) — all fail-closed `503` when secrets are unset, `401` on invalid signatures, and strictly never auto-open PRs.
   - Authenticated Demo Mode simulator: `POST /api/webhooks/multi/simulate`.

## Quick Run

```bash
python scripts/run_guardrails_poc.py
pytest tests/test_guardrails_roi_webhooks.py tests/test_guardrails_poc.py
opa test policy/
```

## Observed Synthetic POC Results (10/10 Passed — Real FastAPI + Real OPA)

| Case | Group | Scenario | Expected & Observed |
|------|-------|----------|---------------------|
| `F1` | False | Daily triage budget cap exceeded | `429` `daily_triage_limit_exceeded` |
| `F2` | False | 3 identical failures trip runaway-loop circuit breaker | `403` `circuit_breaker_open`, owner reset restores triage |
| `F3` | False | Quarantined flaky test signature | Real OPA denies Draft PR (`403 flaky_suppressed`, 0 PRs) |
| `F4` | False | Invalid Python syntax & dangerous `eval()` patch | Pre-PR verification `FAIL` |
| `F5` | False | GitLab / Sentry / Alertmanager with unset secrets | `503` fail-closed across all 3 |
| `F6` | False | GitLab / Sentry / Alertmanager with invalid signatures | `401` across all 3 |
| `P1` | Positive | Real token/cost telemetry | Free-tier `$0.00`, `gpt-4o` (100k/50k) = `$0.75`, live spend `$0.0000` |
| `P2` | Positive | Valid patch Pre-PR Verification | `Before: FAIL -> After: PASS (4/4 checks passed)` |
| `P3` | Positive | GitLab CI, Sentry & Alertmanager normalized triage | `200` on all 3, `auto_pr_opened=False` |
| `P4` | Positive | Post-merge `main` CI green reconciles ROI | `acceptance=100.0%`, `fix_held=100.0%`, `avg_mttr >= 1.0s`, `cost=$0.0000` |
