# Getting started with GuardOps

This guide takes you from zero to a working demo in about 5 minutes, then shows how to connect GuardOps to your own GitHub repository. You do not need to ask anyone, and everything here uses free tiers only.

- [Part 1: Run the demo in 5 minutes](#part-1-run-the-demo-in-5-minutes)
- [Part 2: Your first triage](#part-2-your-first-triage)
- [Part 3: Connect GuardOps to your own repository](#part-3-connect-guardops-to-your-own-repository)
- [Part 4: How to know it worked](#part-4-how-to-know-it-worked)
- [Part 5: Stop or turn off GuardOps](#part-5-stop-or-turn-off-guardops)

If you only want to look around, open the live demo: https://guardops-yaksha04.onrender.com (safe demo mode, no setup).

---

## Part 1: Run the demo in 5 minutes

### What you need

| Tool | Needed for | Check |
| --- | --- | --- |
| Python 3.11 or newer | The GuardOps API | `python3 --version` |
| Node.js 20 or newer (18 works) | Building the portal | `node --version` |
| Git | Cloning the repository | `git --version` |
| OPA 0.70 or newer | The safety policy gate | Not needed up front: the quickstart downloads it into `.tools/` if it is missing |
| Docker | Optional, only for Docker Compose | `docker --version` |
| `make` | Optional shortcut | `make --version` |

Nothing here costs money.

### One command

```bash
git clone https://github.com/yaksha04/guardops.git
cd guardops
make demo
```

No `make`? Run the same script directly: `bash scripts/quickstart.sh`.

The script checks your tools and tells you in plain words if something is missing. It creates `.venv` and `.env`, installs dependencies, downloads OPA if needed, builds the portal, and starts everything. When you see this, it is ready:

```text
GuardOps is ready:  http://127.0.0.1:8000
```

Open http://127.0.0.1:8000. Press **Ctrl-C** in that terminal to stop GuardOps.

If port 8000 is busy: `GUARDOPS_PORT=8010 make demo`.

### Other ways to run it

**Docker Compose** (if you have Docker):

```bash
git clone https://github.com/yaksha04/guardops.git
cd guardops
cp .env.example .env
docker compose up --build
```

Open http://127.0.0.1:8000. Stop it with Ctrl-C, or `docker compose down` from another terminal.

**Manual development setup** (OPA, API, and the Vite dev server with hot reload on port 5173): see [Local Setup in the README](../README.md#local-setup-under-10-minutes), or run `make dev` after installing dependencies.

### Check your setup

In a second terminal, from the `guardops` folder:

```bash
make doctor
# or: python3 scripts/doctor.py
# add --url to also ping a running GuardOps:
python3 scripts/doctor.py --url http://127.0.0.1:8000
```

It lists prerequisites, whether you are in demo or real-repo mode, and which integrations are set or missing. It never prints secret values.

### Sign in the first time

The portal opens on a landing page. Click **Sign in** (or **Create Account**).

- **New user**: pick a username and a password of at least 8 characters. This is the easiest choice.
- **Existing user**: sign in with an account you created, or with the built-in demo account. Its username and password are `DEMO_USERNAME` and `DEMO_PASSWORD` in your local `.env` file (copied from `.env.example`).

---

## Part 2: Your first triage

After sign-in you land on **Overview**. Click **Fix a build** to start a new triage. The **Getting started** checklist is under **Help** at the bottom of Overview.

1. Open **Fix builds** in the sidebar.
2. Under **Step 1**, pick a sample incident, for example **Missing Python dependency**, and run the diagnosis.
3. Under **Step 2**, read the root cause and the log line it came from. Look for the Pre-PR Verification result **Before: FAIL -> After: PASS**. That means the proposed fix was applied and tested in an isolated sandbox.
4. Under **Step 3**, click **Approve**. In demo mode GuardOps shows a *simulated* Draft PR (its link ends in `/pull/synthetic`). Click **Reject** instead to record the decision with no PR.

You can also paste your own failed CI log in Step 1.

Optional: on **Automatic alerts**, click **Run Test Event** to see a failed build arrive automatically.

> **Using an AI model key?** If `LLM_API_KEY` is set (in `.env` or in your shell), GuardOps asks the hosted model instead of using the offline heuristic. The demo works without a key. See [FAQ](FAQ.md) if a hosted-model triage shows `After: FAIL`.

---

## Part 3: Connect GuardOps to your own repository

Demo mode never touches GitHub. To get **real** Draft PRs on your repository, run your own GuardOps and switch it to real-repo mode. GuardOps still never merges anything and never writes to your repository until a person clicks **Approve**.

### 3.1 Create a GitHub token

GuardOps opens real Draft PRs with a GitHub token. A fine-grained token limited to one repository is the safest choice.

1. Open https://github.com/settings/personal-access-tokens/new
2. **Token name**: for example `guardops`. **Expiration**: pick a date.
3. **Repository access**: choose **Only select repositories** and pick the repository GuardOps should fix.
4. **Permissions** -> **Repository permissions**:
   - **Contents**: Read and write (to create the fix branch and commit the patch)
   - **Pull requests**: Read and write (to open the Draft PR)
   - **Actions**: Read (to download failed workflow logs)
   - **Metadata**: Read (added automatically)
5. Click **Generate token** and copy it. GitHub shows it only once.

Try it first on a throwaway or sandbox repository, not on a production repository.

### 3.2 Get a free Groq key (optional)

Without a key, GuardOps uses its offline heuristic actor, which is enough for the demo. To use a hosted model:

1. Sign up at https://console.groq.com
2. Open https://console.groq.com/keys and create an API key.
3. Put it in `LLM_API_KEY`. Keep `LLM_API_BASE=https://api.groq.com/openai/v1`.

The Groq free tier has daily request limits. GuardOps does not need a paid plan.

### 3.3 Switch GuardOps to real-repo mode

Stop GuardOps (Ctrl-C), then edit `.env`:

```bash
FIXTURE_MODE=false
GITHUB_TOKEN=              # paste the token from 3.1 after the =
GITHUB_DEFAULT_OWNER=      # your GitHub user or org, e.g. octocat
GITHUB_DEFAULT_REPO=       # your repository name, e.g. my-service
GITHUB_WEBHOOK_SECRET=     # any long random string you choose (needed for 3.4)
LLM_API_KEY=               # optional, from 3.2
```

Generate a random webhook secret with: `python3 -c "import secrets; print(secrets.token_hex(32))"`

Start GuardOps again (`make demo`) and run `make doctor`. It should say **Mode: REAL REPO** and **GitHub token (GITHUB_TOKEN): set**.

Notes:
- If `FIXTURE_MODE=false` but `GITHUB_TOKEN` is empty, Draft PRs stay simulated.
- A variable exported in your shell overrides the same variable in `.env`.
- When you triage from the portal (sample or pasted log), the Draft PR goes to `GITHUB_DEFAULT_OWNER/GITHUB_DEFAULT_REPO`. A webhook triage goes to the repository that sent the webhook.
- Docker Compose passes these settings from `.env` into the app container.

### 3.4 Let failed CI runs start a triage automatically (webhook)

GitHub sends webhooks over the internet, so your GuardOps must be reachable at a public HTTPS URL. A local `http://127.0.0.1:8000` cannot receive GitHub webhooks. Deploy GuardOps first, for example to a free Render web service with `Dockerfile.cloud` (see [deployment-and-cicd.md](deployment-and-cicd.md)). On a shared deploy, set your own `SECRET_KEY` and `DEMO_PASSWORD` and `COOKIE_SECURE=true`, otherwise GuardOps refuses to start.

In your repository on GitHub, go to **Settings -> Webhooks -> Add webhook**:

| Field | Value |
| --- | --- |
| **Payload URL** | `https://<your-guardops-host>/api/webhooks/github` |
| **Content type** | `application/json` |
| **Secret** | the same value as `GITHUB_WEBHOOK_SECRET` |
| **Which events?** | **Let me select individual events** -> tick **Workflow runs** |
| **Active** | ticked |

Save. GitHub sends a `ping`; the webhook's **Recent Deliveries** tab should show a 200 response. After that, only `workflow_run` events with action `completed` and conclusion `failure` start a triage. GuardOps diagnoses the failure and waits. It never opens a PR from a webhook alone.

Without a webhook you can still use GuardOps by pasting a failed log on **Fix builds**.

### 3.5 Slack approvals (optional)

1. Create a Slack app at https://api.slack.com/apps (**From scratch**).
2. Under **OAuth & Permissions**, add the bot scopes `chat:write` and `incoming-webhook`.
3. Under **Interactivity & Shortcuts**, turn Interactivity on and set **Request URL** to `https://<your-guardops-host>/api/integrations/slack/actions`.
4. Set on your GuardOps host: `SLACK_CLIENT_ID`, `SLACK_CLIENT_SECRET`, and `SLACK_SIGNING_SECRET` (from **Basic Information**). For alerts only, `SLACK_WEBHOOK_URL` (an incoming webhook) is enough.
5. If `SLACK_SIGNING_SECRET` is not set, Slack button clicks fail closed with HTTP 503.

The **Connections** page shows the same setup steps and a preview of the approval card.

### 3.6 About the GitHub App buttons

The **Connections** page can show a GitHub App manifest and an install link (`GITHUB_APP_ID`, `GITHUB_APP_SLUG`, `GITHUB_APP_PRIVATE_KEY`). The manifest asks for the same permissions as in 3.1. Today, real Draft PRs are opened with `GITHUB_TOKEN`, so set the token from 3.1 even if you install the app.

---

## Part 4: How to know it worked

| Check | Expected result |
| --- | --- |
| `curl http://127.0.0.1:8000/health` | `{"status":"ok","opa":"reachable"}` |
| `make doctor` | Prerequisites `[ok]`, and the mode you expect (DEMO or REAL REPO) |
| Open http://127.0.0.1:8000 | The light-grey GuardOps landing page (not the old plain sign-in page) |
| Demo triage of **Missing Python dependency** | Root cause cites the log line, verification says **Before: FAIL -> After: PASS** |
| Approve in demo mode | A simulated Draft PR link ending in `/pull/synthetic` |
| Approve in real-repo mode | A real **Draft** PR in your repository, on a branch named `guardops/<id>`. Nothing is merged. |
| GitHub webhook **Recent Deliveries** | `ping` returns 200; a failed workflow run returns 202 `accepted` |
| **Automatic alerts** page | The delivery appears under **Received events** |

## Part 5: Stop or turn off GuardOps

- Stop a local run: press **Ctrl-C** in the terminal that runs it. For Docker Compose: `docker compose down`.
- Stop automatic triages: delete or disable the webhook in **Settings -> Webhooks**, or unset `GITHUB_TOKEN`.
- Remove access completely: delete the token at https://github.com/settings/personal-access-tokens.

More answers: [FAQ.md](FAQ.md).
