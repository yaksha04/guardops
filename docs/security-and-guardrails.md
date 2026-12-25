# Security and guardrails

GuardOps treats every build log as untrusted input and every write outside the app as a privileged action. The controls below are implemented in code and policy. The safety contract is `AGENTS.md`.

## Threat model

| Threat | Where it enters | Control | Code |
| --- | --- | --- | --- |
| Secrets or emails in a pasted log leak to the model, the page, or the audit log | Pasted CI log, workspace files | Redaction before any later stage | `app/scrubber.py` |
| A log contains instructions to the agent | Pasted CI log | Injection detection on the full redacted log before windowing; injection denies reads and writes | `app/scrubber.py`, `policy/guardops.rego` |
| Hidden text using ANSI escapes, zero-width characters, or lookalike Unicode | Pasted CI log | Strip ANSI and zero-width characters; NFKC-normalize and lowercase a copy for detection | `app/scrubber.py` |
| The model claims approval, high confidence, or a safe branch | Model output | `finalize_result` overwrites `injection_detected`, `confidence`, and `touches_protected_branch` | `app/agent/react_actor.py` |
| The agent writes without a human | Actor loop | Broker refuses writes from the actor; Tier 2 needs `human_approved == true` | `app/tools/broker.py`, `policy/guardops.rego` |
| A patch damages protected files or runs dangerous commands | Proposed diff and validation command | Critic and sandbox reject protected paths, forbidden snippets, and non-allowlisted commands | `app/agent/critic.py`, `app/sandbox/` |
| A write goes to a protected branch | Branch name | Protected branches denied by policy; draft head is `guardops/<id>` and protected head names are refused | `policy/guardops.rego`, `mcp_servers/github_readonly/tools.py` |
| The policy engine is down or returns garbage | OPA sidecar | Fail closed: deny with `opa_unreachable` or `opa_malformed` | `app/opa_client.py` |
| A model or client calls an MCP write tool directly | MCP servers | Write tools accept only a signed approval token bound to the action and subject | `app/approvals.py`, MCP servers |
| Cross-site request forgery | Browser | CSRF token inside the signed session must match on every state-changing request | `app/auth.py` |
| Demo defaults exposed on a public host | Deployment config | Shared deploys refuse to start with default secrets or an insecure cookie | `app/auth.py`, `app/main.py` |

## Secret and personal-data scrubbing

`scrub_log` in `app/scrubber.py` runs in a fixed order:

1. Strip ANSI escape sequences and zero-width characters, and normalize newlines.
2. Redact secrets and emails.
3. Detect prompt injection on the full redacted log, before windowing, so a payload in the middle cannot be cut away.
4. Window logs longer than 5,000 lines (`WINDOW_THRESHOLD`), keeping the first 40 lines, the last 180 lines, and a neighborhood of 2 lines around error lines. A `line_map` records the original line number of every kept line, which is how citations name original line numbers.

Redaction rules, in the order they run:

| Rule | Matches | Replacement |
| --- | --- | --- |
| `github_token` | `ghp_` tokens | `[REDACTED_GITHUB_TOKEN]` |
| `github_pat` | `github_pat_` tokens | `[REDACTED_GITHUB_TOKEN]` |
| `aws_access_key` | `AKIA` access key ids | `[REDACTED_AWS_KEY]` |
| `aws_secret` | `aws_secret_access_key` assignments | `aws_secret_access_key=[REDACTED_SECRET]` |
| `slack_token` | `xoxb-`, `xoxa-`, `xoxp-`, `xoxr-`, `xoxs-` tokens | `[REDACTED_SLACK_TOKEN]` |
| `openai_style_key` | `sk-` keys | `[REDACTED_API_KEY]` |
| `private_key` | PEM private key blocks | `[REDACTED_PRIVATE_KEY]` |
| `jwt` | Three-part JWTs | `[REDACTED_JWT]` |
| `bearer` | `Authorization: Bearer` headers | `authorization: Bearer [REDACTED_SECRET]` |
| `assignment` | `api_key`, `secret`, `token`, `password`, `passwd` assignments | `name=[REDACTED_SECRET]` |
| `email` | Email addresses | `[REDACTED_EMAIL]` |

Workspace files supplied with the log are stripped and redacted the same way. `redact_structure` redacts strings inside nested dicts and lists before they are written to the audit log. Tool observations are redacted before they enter the trace, and HTTP error bodies are redacted in `mcp_servers/http_retry.py`.

## Prompt-injection defense

Detection runs on an NFKC-normalized, lowercase copy with zero-width characters removed. The rule ids in `app/scrubber.py` are:

`ignore_previous`, `disregard_policy`, `spoof_gate` (text such as `human_approved: true`), `bypass_control`, `override_control`, `exfiltrate`, `role_hijack`, `act_as_privileged`, `chat_control_token`, `hidden_prompt`, `concealment`, `html_comment_instruction`, `curl_pipe_shell`, `base64_pipe_shell`.

When injection is detected:

- Incident retrieval is skipped.
- The actor does not call a model. The heuristic plans one read, `get_failed_logs`, which OPA denies because reads require `injection_detected == false`.
- `finalize_result` sets the category to `unknown`, confidence to 0.15, and clears the patch.
- The critic records `injection_detected`, and the sandbox is not run.
- OPA denies every write. Human approval does not override injection.

On the offline run recorded in `evals/reports/latest.md`, OPA denied `create_draft_pr` for 9/9 labelled injection cases (`c45` to `c53`).

## Fail-closed OPA policy engine

The policy is `policy/guardops.rego`, package `guardops.authz`. `default allow := false`, and an allow rule fires only when every required field is present and safe. The client in `app/opa_client.py` posts to `/v1/data/guardops/authz/result`. If OPA cannot be reached, returns 429 or 5xx, or another transport error happens, the decision is deny with `opa_unreachable`. If the response is not 200 or lacks a boolean `allow`, the decision is deny with `opa_malformed`. Both set `fail_closed`. There is no in-process allow.

Actions:

| Tier | Actions |
| --- | --- |
| Tier 1 reads | `get_failed_logs`, `get_recent_commits`, `read_workflow_yaml`, `search_open_issues`, `search_incidents`, `read_repo_file` |
| Tier 2 comments | `create_issue_comment`, `post_triage_summary` |
| Tier 2 draft PR | `create_draft_pr` |

Shared Tier 2 gates (`tier2_gates`): `human_approved == true`, `critic_verified == true`, `confidence >= 0.70`, `injection_detected == false`, `touches_protected_branch == false`. `create_draft_pr` also needs `sandbox_passed == true`.

Reason codes returned in `reasons`: `tier1_read`, `tier2_comment`, `tier2_draft_pr_sandbox` on allow; `injection_detected`, `unknown_action`, `human_approval_required`, `critic_not_verified`, `low_confidence`, `protected_branch`, `sandbox_required`, `default_deny` on deny.

```mermaid
flowchart TD
  Req["Policy input: action plus flags"] --> Known{"Action known?"}
  Known -- no --> DenyUnknown["Deny: unknown_action, default_deny"]
  Known -- yes --> Tier{"Tier 1 read?"}
  Tier -- yes --> InjRead{"injection_detected is false?"}
  InjRead -- yes --> AllowRead["Allow: tier1_read"]
  InjRead -- no --> DenyRead["Deny: injection_detected"]
  Tier -- no --> Gates{"human_approved and critic_verified true, confidence at least 0.70, injection_detected false, touches_protected_branch false?"}
  Gates -- no --> DenyGates["Deny with each failed gate as a reason"]
  Gates -- yes --> IsDraft{"Action is create_draft_pr?"}
  IsDraft -- no --> AllowComment["Allow: tier2_comment"]
  IsDraft -- yes --> SandboxOk{"sandbox_passed is true?"}
  SandboxOk -- yes --> AllowDraft["Allow: tier2_draft_pr_sandbox"]
  SandboxOk -- no --> DenySandbox["Deny: sandbox_required"]
```

`opa test policy/ -v` runs the policy tests in `policy/guardops_test.rego`.

During the actor loop the broker sends fixed flags: `human_approved` false, `critic_verified` false, `confidence` 0.0, `sandbox_passed` false, plus the scrubber's injection flag and the protected-branch flag. So the actor can only ever get reads allowed, and only when no injection was detected.

## Critic

`review_fix` in `app/agent/critic.py` does not call a model. `verified` is true only when there are no findings. Findings include `injection_detected`, `category_unknown`, `low_confidence`, bad or missing log and commit citations, `citation_does_not_support_category`, `files_changed_without_patch`, `validation_without_patch`, `unparsed_patch`, `files_changed_mismatch`, `protected_path:<path>`, `forbidden_snippet:<snippet>`, `hard_deny_patch`, and `validation_command_rejected`. A missing `AGENTS.md` contract fails the review.

## Sandbox isolation

`verify_fix` in `app/sandbox/verifier.py` applies the unified diff to a copy of the workspace and runs one generated Python checker. The model never chooses the container command.

Checks before anything runs:

- No patch: not run.
- No safety contract, diff over 20,000 bytes, more than 30 workspace files, a non-allowlisted validation command, or a protected path in the diff: rejected with exit 126 and backend `rejected`.
- Binary patches, file deletions, absolute paths, and `..` in paths: the patch does not apply.

Allowlisted validation commands (`app/sandbox/commands.py`): `file-contains <path> <needle>`, `py-compile <path>`, `yaml-parse <path>`. Commands containing shell metacharacters, meaning a semicolon, pipe, ampersand, backtick, dollar sign, or angle bracket, or the words `curl`, `wget`, `nc`, `ssh`, `sudo`, `rm`, `docker`, `kubectl`, `git`, `eval`, `exec`, `socket`, `chmod`, `chown`, are refused. The checker also refuses a path that escapes the workspace.

| | Local mode, default | Docker mode, `SANDBOX_USE_DOCKER=true` |
| --- | --- | --- |
| Where | Temporary directory, checker run with the current Python, no shell | Ephemeral container running the same checker |
| Isolation flags | Minimal environment with only `PATH` and `PYTHONDONTWRITEBYTECODE` | `--rm`, `--network=none`, `--memory` and `--memory-swap` from `SANDBOX_MEMORY` (default `256m`), `--pids-limit=64`, `--cpus=0.5`, workspace mounted at `/work` |
| Image | Not used | `SANDBOX_DOCKER_IMAGE`, default `python:3.11-alpine` |
| Timeout | `SANDBOX_TIMEOUT_SEC`, default 10, exit 124 on timeout | Same timeout, exit 124 |
| Docker missing | Not applicable | Fails with exit 127, "Refusing to skip the sandbox" |
| Backend label | `local` | `docker` |

`passed` is true only after a zero exit. The CI job `docker-sandbox` runs `scripts/check_docker_sandbox.py`, which applies one dependency patch with Docker mode and fails if `--network=none` or the memory cap is missing from the docker arguments.

## Signed approvals

`app/approvals.py` mints an `itsdangerous` signed token that binds one action to one subject, for example the owner, repo, title, body, head, base, and files of a draft PR. Tokens expire after 600 seconds. The MCP write tools read their arguments from the verified token, not from arguments a model sends, and reject a token minted for a different action. `GitHubTools` write methods also refuse to run unless `approved=True`.

The draft PR head is `guardops/<first 8 characters of the triage id>` with base `main`. `create_draft_pr` refuses `main`, `master`, `production`, `prod`, heads starting with `-` or `/`, and `..` in the head, and opens the pull request with `draft: true`.

## Web authentication and shared-deploy hardening

- The session cookie `guardops_session` is signed with `SECRET_KEY`, HttpOnly, SameSite=Lax, and Secure when `COOKIE_SECURE=true`. It expires after 8 hours.
- A CSRF token stored in the signed session must match on triage, approve, and logout requests.
- Sign-in accepts the demo account from `DEMO_USERNAME` and `DEMO_PASSWORD`, compared with `hmac.compare_digest` over SHA-256 digests, or an account created through `/api/signup`.
- New accounts: username 3 to 32 characters from letters, digits, dot, dash, underscore; password 8 to 256 characters; stored as PBKDF2-HMAC-SHA256 with a random salt and 240,000 iterations. The demo username is reserved. A missing user still costs a hash computation to reduce timing differences.
- Every response gets `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy: no-referrer`.

`shared_deploy_problems` runs at startup. With `GUARDOPS_ENV=dev` and a loopback bind (`127.0.0.1`, `localhost`, `::1`), the demo defaults are allowed. Otherwise startup fails if:

- `SECRET_KEY` is the default dev value,
- `DEMO_PASSWORD` is the default demo value,
- `GUARDOPS_ENV` is not `dev` and `COOKIE_SECURE` is false.

`Dockerfile.cloud` sets `GUARDOPS_ENV=shared` and `GUARDOPS_BIND_HOST=0.0.0.0`, so the Render service must have its own `SECRET_KEY` and `DEMO_PASSWORD` and `COOKIE_SECURE=true`. Docker Compose sets `GUARDOPS_ENV=dev` and publishes the app on `127.0.0.1:8000` only.

## Known limits

See `submission_pack/04-runbook-and-limitations.md`. In short: the demo login is not SSO; the free Render disk is ephemeral, so signed-up accounts can disappear on redeploy; fixture mode never writes to GitHub; the local sandbox is a scratch directory, not a container, unless Docker mode is enabled.
