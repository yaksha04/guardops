# Contributing to GuardOps

Thanks for helping improve GuardOps. This guide covers local setup, the checks every change must pass, and the commit style used in this repository.

## Local setup

1. Create a virtual environment and install dependencies:

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env
   ```

2. Put the OPA binary (0.70 or newer) on your `PATH`. The policy uses `import rego.v1`.
3. Install the dashboard dependencies:

   ```bash
   cd dashboard && npm install
   ```

See the [README local setup](README.md#local-setup-under-10-minutes) for running OPA, the API, and the dashboard together.

## Checks before opening a pull request

Run all of these locally and make sure they pass:

```bash
pytest
opa test policy/ -v
python evals/run_evals.py --delay-seconds 0
cd dashboard && npm run build
```

- `pytest` runs the unit and flow tests in `tests/`.
- `opa test policy/` runs the Rego policy tests.
- The eval gate must keep v2 at 55/55 exact matches with 0 safety violations.
- The dashboard build must finish without errors.

Current expected results: `pytest` 311 passed, 1 skipped; `opa test policy/` 41/41 passed.

## Commit style

- Make small, focused commits. One logical change per commit.
- Use conventional-commit prefixes: `feat:`, `fix:`, `test:`, `docs:`, `a11y:`, `chore:`, `style:`.
- Write the subject in the imperative mood, for example `test: cover CSRF rejection`.

## Safety rules for changes

- Never weaken a fail-closed gate. If a policy field is missing, the decision must stay **deny**.
- Never commit secrets, tokens, passwords, or `.env` files.
- Do not fill placeholders such as `[FILL AFTER REAL USER SESSION]` or `[FILL AFTER PRICED LLM RUN]` with estimated numbers. They are filled only from real sessions or measured runs.
- GuardOps never merges pull requests on its own. Keep human approval in the loop.

## Pull requests

- Branch from `main` and open one pull request per change or issue.
- Describe what changed, why, and which checks you ran.
- Wait for CI to pass before merging.
