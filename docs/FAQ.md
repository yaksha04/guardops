# GuardOps FAQ

Short answers for engineers who are new to GuardOps. Setup steps are in [GETTING_STARTED.md](GETTING_STARTED.md).

## Is it safe to run?

GuardOps is built to fail closed:

- Secrets in logs (tokens, passwords, emails) are scrubbed before anything else reads the log.
- Instructions hidden inside a log are treated as prompt injection and block the fix.
- A proposed fix is applied and tested in an isolated sandbox before anyone is asked to approve it.
- An OPA policy gate checks every write. If OPA is unreachable, every action is denied.
- A Draft PR is opened only after a person clicks **Approve** in the portal or in Slack.

Start in demo mode (`FIXTURE_MODE=true`, the default). It uses sample incidents and simulated Draft PRs and never touches GitHub.

## Will it push to my main branch or merge anything?

No. After approval GuardOps creates a new branch named `guardops/<id>` and opens a **Draft** pull request against `main`. It never pushes to `main` and never merges. You review the Draft PR on GitHub like any other PR. Workspace policy can also protect extra branches and files.

## What does it cost?

GuardOps itself is free and open source. It is designed to run on free tiers:

- Local run: free.
- Render free web service or a Hugging Face Space: free tiers.
- Groq free tier for the optional hosted model.
- GitHub tokens, webhooks, and Draft PRs: free.

Leave the optional price settings (`LLM_PRICE_*`) empty unless you know your prices. GuardOps never invents a cost. Check the current terms of each provider yourself before relying on a free tier.

## What data leaves my machine?

- **Demo mode, no `LLM_API_KEY`**: nothing is sent to an AI model or to GitHub.
- **With `LLM_API_KEY`**: the *scrubbed* log, the list of snapshot file names, and any snapshot file the agent reads are sent to the model gateway you configured (`LLM_API_BASE`, Groq by default).
- **Real-repo mode**: GuardOps calls the GitHub API to read workflow logs and, after approval, to create the fix branch, commit the patch, and open the Draft PR.
- **Slack configured**: scrubbed triage alerts go to your Slack webhook.

Triages, accounts, and audit rows are stored in the local SQLite file (`DATABASE_PATH`), or in PostgreSQL if you set `DATABASE_URL`.

## Do I need an AI model key?

No. Without `LLM_API_KEY`, GuardOps uses its offline heuristic actor. If a key is set, the hosted model proposes the fix.

## Why does my triage say "Before: FAIL -> After: FAIL"?

The proposed patch did not pass verification, so GuardOps will not offer it as a verified fix. This can happen when a hosted model returns a patch in a format other than a unified diff, or cites evidence the critic cannot match. For a first demo, unset `LLM_API_KEY` and try again. Remember that a variable exported in your shell overrides `.env`; check with `make doctor`.

## Why do I see an old plain sign-in page on port 8000?

The React portal is served from `dashboard/dist`. If it has not been built, port 8000 falls back to the older server-rendered pages. Run `cd dashboard && npm install && npm run build`, or use `make demo`, which builds it for you. During development, `make dev` serves the portal on http://127.0.0.1:5173.

## How do I sign in the first time?

Choose **New user** and create an account, or choose **Existing user** and use the demo account whose `DEMO_USERNAME` and `DEMO_PASSWORD` are in your local `.env`.

## Can GitHub send webhooks to my laptop?

No. GitHub must reach a public HTTPS URL. Deploy GuardOps (for example on a free Render web service) before adding the webhook, or use GuardOps by pasting failed logs on **Incident Triage**. Locally you can use **Run Test Event** on **CI & Webhooks**.

## Does the GitHub App replace the token?

Not today. The GitHub App install flow records installations, but real Draft PRs are opened with `GITHUB_TOKEN`. See [GETTING_STARTED.md](GETTING_STARTED.md#36-about-the-github-app-buttons).

## How do I turn it off?

- Stop a local run with **Ctrl-C**; stop Docker Compose with `docker compose down`.
- Stop automatic triages by disabling or deleting the webhook in your repository's **Settings -> Webhooks**.
- Remove access by deleting the GitHub token and unsetting `GITHUB_TOKEN`.
- Switch back to demo mode with `FIXTURE_MODE=true`.

## Where do I report a security issue?

See [SECURITY.md](../SECURITY.md).
