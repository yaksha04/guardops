# Security Policy

## Reporting a vulnerability

Please do not open a public GitHub issue for a security problem.

Report it privately to the repository owner, Yaksha Tikoria, through GitHub: open the [yaksha04/guardops](https://github.com/yaksha04/guardops) repository and use a private channel such as a GitHub security advisory if it is enabled, or contact the owner through her GitHub profile.

Include:

- A short description of the issue and its impact.
- Steps to reproduce it, using sample or fake data only.
- The affected commit or version, if known.

Please do not include real secrets, tokens, or personal data in the report.

## Supported version

Only the latest `main` branch is supported.

## Security design in brief

GuardOps is built to fail closed. The details are in [docs/security-and-guardrails.md](docs/security-and-guardrails.md).

- **Untrusted logs:** CI logs are treated as untrusted. ANSI and zero-width characters are stripped, secrets and emails are redacted, and prompt injection is detected before the log is shortened.
- **Policy gate:** Open Policy Agent decides every action. A missing field, an unreachable policy engine, or a malformed response results in **deny**.
- **Human approval:** Draft pull requests are opened only after a human approves. GuardOps never merges.
- **Sandbox first:** A candidate fix is verified in an isolated sandbox before a Draft PR can be opened.
- **Signed approvals:** MCP write tools require a signed approval token bound to one action and one subject.
- **Sessions:** The session cookie is signed, HttpOnly, and SameSite=Lax, and state-changing requests need a matching CSRF token.
- **Shared deploys:** A shared deployment refuses to start with the default signing secret, the default demo password, or an insecure cookie.
- **Bring your own key:** Workspace API keys are encrypted at rest and never returned to the browser.

## Secrets

Never commit secrets. Configure them through environment variables on the host. If a secret is ever committed, rotate it immediately.
