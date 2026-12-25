# Workspace, Visual OPA Policy Builder, BYOK & Audit Export POC

This page documents the synthetic end-to-end proof of concept for GuardOps **Team Workspaces + RBAC**, **Visual OPA Policy Builder** (live fail-closed enforcement in `policy/guardops.rego`), **Fernet-encrypted BYOK** (OpenAI / Groq / Anthropic), and **Downloadable Compliance Audit Logs (CSV/JSON)**.

Run it locally with:

```bash
python scripts/run_workspace_poc.py
python scripts/run_workspace_poc.py --json --out workspace-poc-report.json
```

The runner drives the real FastAPI app (`app/workspaces.py`, `app/api.py`, `app/integrations.py`, `app/pipeline.py`) against a real local OPA server evaluating `policy/guardops.rego`. If OPA is not running on `127.0.0.1:8181`, the script starts `/home/box/bin/opa` (or `OPA_BIN` / `PATH`) on a free port and stops it cleanly on exit.

## Recorded Results (26 Dec 2026 IST — 11/11 passed in 0.942 s)

### Group A — False / Negative Cases (7/7 passed)

| Case | Scenario | Expected | Observed |
| --- | --- | --- | --- |
| `F1` | Unauthenticated `GET /api/workspaces/current` & `/audit/export` | HTTP `401` | `401, 401, 401` |
| `F2` | `viewer` attempts Draft PR approval (dashboard + Slack simulate) | HTTP `403` `rbac_denied`, 0 PRs | `dash=403, slack=403, draft_pr=None` |
| `F3` | `approver` attempts policy edit, BYOK update, or member management | HTTP `403` | `policy=403, byok=403, members=403` |
| `F4` | Non-member attempts workspace switch or audit export | HTTP `403` | `switch=403, export=403` |
| `F5` | Visual Policy adds `requirements.txt` to `protected_paths` | Real OPA denies Draft PR | `403`, `['default_deny', 'workspace_protected_path']` |
| `F6` | Visual Policy adds `release/v1` to `protected_branches` + `min_confidence=0.99` | Real OPA denies Draft PR | `403`, `['default_deny', 'workspace_low_confidence', 'workspace_protected_branch']` |
| `F7` | BYOK raw key safety check across SQLite file bytes, `/current`, & CSV/JSON exports | 0 leaks + Clear resets | `leaked_db=False, leaked_api=False, leaked_export=False, cleared=True` |

### Group B — Positive Synthetic End-to-End Cases (4/4 passed)

| Case | Scenario | Observed |
| --- | --- | --- |
| `P1` | Owner creates team workspace, adds `approver` & `viewer`, switches workspaces | `201`, 3 members, switch `200` |
| `P2` | Owner updates Visual Policy -> `/policy/rego` reflects rules -> `approver` approves safe patch | `rego_ok=True`, `approver_status=200`, `pr_draft=True` |
| `P3` | Owner saves BYOK key (`openai`) -> encrypted at rest + masked hint | `configured=True`, `hint=••••9876` |
| `P4` | Downloadable CSV & JSON Audit Export (`Content-Disposition: attachment`) | 30 events (OPA + RBAC + policy + BYOK), 0 secrets |

## Tests

- `policy/guardops_test.rego`: 5 new Rego unit tests covering `workspace_protected_branch`, `workspace_protected_path` (exact + prefix), `workspace_low_confidence`, and safe allow (**30/30** OPA tests).
- `tests/test_workspaces_policy_byok.py`: unit & integration tests for RBAC, live OPA enforcement, Fernet BYOK encryption, and CSV/JSON audit export.
- `tests/test_workspace_poc.py`: pytest wrapper asserting all 11 POC cases pass.
