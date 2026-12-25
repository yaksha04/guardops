# GitHub and Slack integration POC

This page records the live GitHub Draft PR proof and the Slack webhook retry proof. Both were produced by [`scripts/run_poc.py`](../../scripts/run_poc.py) on 25 Dec 2026 (IST). No token or webhook URL appears here.

## Sandbox repository

| Item | Value |
| --- | --- |
| Repository | [yaksha04/guardops-sandbox-demo](https://github.com/yaksha04/guardops-sandbox-demo) (public) |
| Purpose | Target for GuardOps live, human-approved draft pull requests |
| Seeded failure | `src/health.py` imports `requests`, but `requirements.txt` only lists `fastapi==0.115.0` |
| Seed commit on `main` | `dec413bc2c09`, "Seed the GuardOps live Draft PR sandbox with a missing-dependency CI failure" |
| Follow-up on `main` | `606bed77963a`, adds `pytest.ini` with `pythonpath = .` so `src` imports under the `pytest` console script |

The seed commit's CI run on `main` (run 51827979110) failed. After `pytest.ini` was added, the `main` CI run (51828380440) failed with `ModuleNotFoundError: No module named 'requests'`, which is the failure GuardOps is meant to fix.

## How the read-first, human-approved Draft PR flow works

```mermaid
sequenceDiagram
  participant POC as scripts/run_poc.py
  participant GH as GitHubTools
  participant Pipe as run_triage
  participant OPA as OPA policy
  participant Approve as open_draft_pr
  POC->>GH: get_recent_commits, read workflow, read requirements.txt
  GH-->>POC: live repository contents
  POC->>Pipe: scrubbed log plus live workspace
  Pipe->>OPA: create_draft_pr with human_approved=false
  OPA-->>Pipe: deny, human_approval_required
  Pipe->>OPA: create_draft_pr with human_approved=true
  OPA-->>Pipe: allow, tier2_draft_pr_sandbox
  POC->>Approve: approve the stored triage
  Approve->>OPA: re-check critic and sandbox, then authorize
  OPA-->>Approve: allow
  Approve->>Approve: mint and verify signed approval token
  Approve->>GH: create_draft_pr approved=true
  GH->>GH: create guardops branch, write files, open draft pull
  GH-->>POC: draft PR URL and number
```

Guard details, from the code:

- `GitHubTools.create_draft_pr` refuses unless `approved=True`, and refuses a head branch named `main`, `master`, `production`, or `prod`.
- With `FIXTURE_MODE=true`, or with no `GITHUB_TOKEN`, the same call returns a fixture result and makes no network write.
- `open_draft_pr` recomputes the critic and sandbox from the stored triage, asks OPA again, and only then mints a signed approval bound to the owner, repo, title, branch, and files.
- The live write sequence is: read the base ref, create `refs/heads/guardops/<first 8 chars of triage id>`, write each changed file on that branch, then open the pull request with `draft: true`.

## Live run result

Command:

```bash
GITHUB_TOKEN=$(gh auth token) python scripts/run_poc.py --live-github
```

Result: 9/9 steps passed in 24.379 s.

Reads from the sandbox repository, as reported by the runner:

| Read | Source | Observed |
| --- | --- | --- |
| Recent commits | `github` | `dec413bc2c09` "Seed the GuardOps live Draft PR sandbox with a missing-dependency CI failure" |
| `.github/workflows/ci.yml` | `github` | read succeeded |
| `requirements.txt` | `github` | `fastapi==0.115.0` |

Triage of that live context: category `dependency`, evidence score `0.85`, critic verified, sandbox passed (`exit_code` 0, backend `local`). Before approval, OPA denied `create_draft_pr` with `default_deny` and `human_approval_required`. With approval, OPA allowed it with `tier2_draft_pr_sandbox`.

Draft PR call without approval: `rejected: write tool requires approved=True after an OPA allow`.

Approved result returned by GuardOps:

| Field | Value |
| --- | --- |
| URL | https://github.com/yaksha04/guardops-sandbox-demo/pull/1 |
| Number | 1 |
| Source | `github` |
| Draft | `true` |
| Head | `guardops/9a340386` |
| Base | `main` |
| Files | `requirements.txt` |

GitHub API confirmation of [pull request #1](https://github.com/yaksha04/guardops-sandbox-demo/pull/1):

- `isDraft: true`, state open, created 25 Dec 2026, 11:49 PM IST.
- Title: "Add requests to requirements.txt. The log imports requests and the file does not install it."
- The GuardOps commit on the branch is `60d8078ba5d2`, message "GuardOps draft: Add requests to requirements.txt. ...". `requirements.txt` on that branch is `fastapi==0.115.0` followed by `requests`.
- The pull request body starts with "Draft opened by GuardOps after a human approval and an OPA allow." and includes the citations `log_line L8` and `commit_sha dec413bc2c095a2fce81c5dd331a019ed240472a`, plus "Sandbox: passed=True exit=0 backend=local".

Branch history note: the GitHub contents API first recorded the GuardOps commit (`db4f6cacea49`) with the account's GitHub profile name and email. That commit was recreated with the same tree, parent, message, and timestamp as `60d8078ba5d2`, authored and committed by `yaksha04 <yaksha04@gmail.com>`. Afterwards `pytest.ini` was added on top (`72c66ef7cd58`) so the branch CI could import `src`. Because of that later commit, the pull request currently lists two changed files, `requirements.txt` and `pytest.ini`. The draft branch CI run 51828450440 completed with success. The pull request is still a draft and has not been merged.

```mermaid
flowchart LR
  Main["main: requirements.txt without requests, CI fails"] --> Branch["guardops/9a340386 created by GuardOps"]
  Branch --> Fix["60d8078ba5d2: requirements.txt adds requests"]
  Fix --> Ini["72c66ef7cd58: pytest.ini for the test import path"]
  Ini --> PR["Draft PR 1 into main, CI success"]
```

## Fixture mode result

`python scripts/run_poc.py` without `--live-github` passed 9/9 steps in 1.146 s. Step 7 reported `mode: fixture`, reads with `source: fixture`, and an approved draft result with `source: fixture`, `draft: true`, `number: 0`, head `guardops/2fa97bc9`, and URL `https://github.com/yaksha04/guardops-sandbox-demo/pull/synthetic`. That URL is the fixture placeholder, not a real pull request.

## Switching Render from fixture mode to live GitHub

The public Render service currently runs with fixture mode on, so the demo cannot write to GitHub. To point it at the sandbox:

1. Open the `guardops-yaksha04` service in Render, then Environment.
2. Set `FIXTURE_MODE=false`.
3. Set `GITHUB_TOKEN` to a token that can read the sandbox repository and create branches, contents, and pull requests there. Use a token limited to `yaksha04/guardops-sandbox-demo`.
4. Set `GITHUB_DEFAULT_OWNER=yaksha04` and `GITHUB_DEFAULT_REPO=guardops-sandbox-demo`.
5. Save and redeploy. Both `FIXTURE_MODE=false` and a non-empty token are required. An empty token keeps fixture mode on.

Then sign in, run a triage for the missing `requests` failure with the sandbox `requirements.txt`, and approve it. GuardOps opens a draft PR on a new `guardops/` branch. Running `--live-github` again creates another triage id, so it opens a new branch and a new draft PR.

## Slack webhook POC

`SlackNotifier.post_triage_summary` sends `{"text": summary}` to the incoming webhook. It refuses unless `approved=True`. If the webhook URL is empty it returns `{"delivered": false, "reason": "webhook_not_configured"}`. `mcp_servers/http_retry.py` retries only HTTP 429 and 5xx, up to three attempts, with exponential backoff between 0.05 s and 0.4 s.

When `--slack-webhook-url` is not given, the runner starts a real HTTP server on `127.0.0.1` and a free port. That server answers HTTP 500 to the first POST and HTTP 200 to later POSTs, and records each body. The runner then calls the real `SlackNotifier`.

```mermaid
sequenceDiagram
  participant POC as scripts/run_poc.py
  participant OPA as OPA policy
  participant Slack as SlackNotifier
  participant Retry as http_retry
  participant Hook as Local receiver on 127.0.0.1
  POC->>OPA: post_triage_summary, human_approved=true
  OPA-->>POC: allow, tier2_comment
  POC->>Slack: post_triage_summary approved=true
  Slack->>Retry: send JSON text payload
  Retry->>Hook: POST attempt 1
  Hook-->>Retry: HTTP 500
  Retry->>Hook: POST attempt 2
  Hook-->>Retry: HTTP 200 ok
  Retry-->>Slack: delivered
  Slack-->>POC: delivered true, reason sent
```

Observed in the live GitHub run (the Slack target was still the local receiver):

| Attempt | Status returned by receiver | Content-Type |
| --- | --- | --- |
| 1 | 500 | `application/json` |
| 2 | 200 | `application/json` |

Payload captured on both attempts, identical:

```json
{"text": "GuardOps POC: dependency - Add requests to requirements.txt. The log imports requests and the file does not install it. (evidence score 0.85). Draft PR awaits human review."}
```

Notifier result: `{"delivered": true, "reason": "sent"}`. Time including the retry backoff: 62 ms.

Other Slack checks in the same run:

- OPA allowed the approved summary with `tier2_comment`.
- Post without approval: `rejected: slack post requires approved=True after an OPA allow`.
- Empty webhook: `{"delivered": false, "reason": "webhook_not_configured"}`.

The offline run recorded the same 500 then 200 sequence, with evidence score 0.9 in the text and 77 ms including backoff.

This proves the notifier, the payload format, and the retry over real HTTP. It does not prove delivery into a Slack workspace, because no Slack workspace webhook was connected for this POC.

## Connect a real Slack webhook in about 30 seconds

1. In Slack, open the workspace's app settings, create or pick an app, and turn on Incoming Webhooks.
2. Add a webhook to the channel that should receive triage summaries, and copy the webhook URL. Treat it as a secret.
3. Local check:
   ```bash
   python scripts/run_poc.py --slack-webhook-url "$SLACK_WEBHOOK_URL"
   ```
   Step 8 then reports `mode: configured webhook (URL not shown)` and passes when Slack accepts the message.
4. Render: add `SLACK_WEBHOOK_URL` in the service Environment and redeploy. Do not commit the URL.

The Slack MCP tool `post_triage_summary` reads `SLACK_WEBHOOK_URL`. The web approval route in `app/main.py` opens the draft PR and does not itself post to Slack, so a channel alert from the web flow would need that call to be wired in. The POC exercises the notifier directly.
