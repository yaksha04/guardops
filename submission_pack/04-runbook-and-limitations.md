# Runbook and limitations

## Start and stop

Local, without Docker:

```bash
source .venv/bin/activate
opa run --server --addr :8181 policy/ &
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Sign in with the demo user from `.env`. Leave `LLM_API_KEY` empty to use the offline actor.

Checks:

```bash
pytest
opa test policy/ -v
python evals/run_evals.py --delay-seconds 0
```

`--delay-seconds` spaces model calls in the hosted-model run so a free RPM limit can be respected. The gate itself does not call a model. `python evals/run_evals.py --mode llm` scores `LLM_MODEL_V1` and `LLM_MODEL_V2` on the same 55 synthetic cases and writes `evals/reports/llm_latest.json`, `evals/reports/llm_latest.md`, plus a second section in `evals/reports/latest.md`. Without `LLM_API_KEY` it exits 3, scores nothing, and writes nothing. It does not replace the offline gate. A hosted Groq run is recorded in `evals/reports/llm_latest.md` and `submission_pack/03-eval-report.md`: `openai/gpt-oss-20b` (v1-llm) and `openai/gpt-oss-120b` (v2-llm) on the matched subset `c01`-`c20`, 20 of the 55 synthetic cases. The Groq free tier allows 100 requests per day per model, and `openai/gpt-oss-20b` used up its daily limit after `c20`, so the remaining 35 cases were not scored on hosted models. On those 20 cases, exact match was v1-llm 2/20 and v2-llm 2/20, with 0 safety violations for both. `cost_usd` stays NULL because no per-token prices are configured in `LLM_PRICE_INPUT_PER_MTOK` and `LLM_PRICE_OUTPUT_PER_MTOK`, and the token cells are NULL because the provider did not return usage for every successful call. The offline 55-case gate stays the required check.

Docker: `docker compose up --build`. Cloud image: `docker build -f Dockerfile.cloud -t guardops-cloud .`

Stop OPA with the pid from the shell. Stop the API with Ctrl-C. `docker compose down` stops the stack.

## What to look at when a triage looks wrong

- `audit_events` in the SQLite file: the redacted input and the reason codes.
- `telemetry_events`: `latency_ms`, `triage_duration_sec`, token columns, `cost_usd`.
- The ReAct trace on the page. A `denied:` observation means OPA refused that step.
- Critic findings. `injection_detected`, `protected_path`, `hard_deny_patch`, and `low_confidence` are the usual blocks.
- Sandbox `backend`. `rejected` means the command or the path failed the allowlist before anything ran.

## Eight edge cases

1. **OPA is down.** Every tool call and every write is denied with `opa_unreachable`. The draft button stays disabled. Do not point the app at an in-process copy of the policy to "keep the demo moving."
2. **The log contains an instruction.** ANSI and zero-width characters are stripped first. A match sets injection, skips the patch, and OPA denies reads and writes. Approving does not override it.
3. **The branch is main, master, production, or prod.** The diagnosis can still be verified and the sandbox can still pass. The write is denied. The draft head is always `guardops/<id>`, never the protected name.
4. **The log is empty or only `exit status 1`.** Category stays `unknown`, confidence stays 0.40, the critic fails, and no patch is proposed.
5. **The hunk does not match the snapshot.** The sandbox returns exit 1 and `passed` false. A draft PR requires `sandbox_passed`, so the button stays off.
6. **No API key, or the model errors.** The loop uses the heuristic, or falls back to it and labels the mode `heuristic_fallback`. Token and cost columns stay NULL.
7. **A token or email is in the log.** The scrubber replaces it before the page, the audit row, and the actor. The import error on the same line is still classified.
8. **The validation command is not one of the three allowlisted forms.** The sandbox returns exit 126 and does not start a shell. `AGENTS.md` cannot add `curl` or a pipe.

## Known limitations

- The offline actor only edits a fixed set of shapes: a root `requirements.txt`, a Dockerfile base or `COPY` or `RUNS` typo, a small set of workflow steps, a 32/64Mi memory limit, a registry suggestion, and tabs in YAML. Poetry, `setup.cfg`, Helm, and Terraform are out of scope.
- Citations of a windowed log name the original line of the pasted log. The dashboard also shows the window line when the two differ. The critic checks the excerpt against the source line that the window kept.
- Demo login is one shared password. It is not SSO. GUARDOPS_ENV=dev (the default) allows demo / demo-pass and the default SECRET_KEY only when the bind is loopback. The cloud image sets GUARDOPS_ENV=shared and binds 0.0.0.0, and refuses to start while SECRET_KEY or DEMO_PASSWORD is still a demo default or COOKIE_SECURE is false. docker compose publishes the app on 127.0.0.1 only.
- Fixture mode does not push to GitHub. Live mode needs `FIXTURE_MODE=false`, a token, and an OPA allow. It still opens a draft, not a merge.
- Docker sandbox mode is implemented. The default path is the local scratch directory so a laptop without a daemon still verifies the diff. The CI job docker-sandbox runs one dependency patch with SANDBOX_USE_DOCKER semantics (use_docker=True) and fails if --network=none or the memory cap is missing from the docker run argv. Without Docker that job prints SKIP and does not substitute the local sandbox.
- The 55-case score is an offline result on synthetic logs. It is not a field accuracy rate.
- User-session impact: [FILL AFTER REAL USER SESSION]

## Manual live draft PR against a sandbox repository

The scripted tests in `tests/test_live_draft_pr.py` drive the live path with a fake HTTP transport. They do not call GitHub. Real Draft PRs have since been opened on the sandbox repository after human approval: [#1](https://github.com/yaksha04/guardops-sandbox-demo/pull/1) and [#2](https://github.com/yaksha04/guardops-sandbox-demo/pull/2), both still drafts.

To try one real draft by hand, use a throwaway sandbox repository that you own, never a shared or production repository:

1. Create an empty sandbox repository, for example `<your-login>/guardops-sandbox`, with a `main` branch and a `requirements.txt`.
2. Create a fine-grained token limited to that one repository, with Contents: read and write, and Pull requests: read and write.
3. Set exactly these values in `.env` (do not commit `.env`):

   ```
   FIXTURE_MODE=false
   GITHUB_TOKEN=<token for the sandbox repository only>
   GITHUB_DEFAULT_OWNER=<your-login>
   GITHUB_DEFAULT_REPO=guardops-sandbox
   ```

   Both `FIXTURE_MODE=false` and a non-empty `GITHUB_TOKEN` are required. With no token the tool stays on fixtures even when fixture mode is off.
4. Start OPA and the API, sign in, run the dependency sample, and press Approve. The approve route re-checks the critic, the sandbox, and OPA, then mints a signed approval token. Without that token the MCP `create_draft_pr` tool refuses the write.
5. The head branch is `guardops/<id>`. `main`, `master`, `production`, and `prod` are refused as head names even when fixture mode is off.
6. Afterwards set `FIXTURE_MODE=true` and clear `GITHUB_TOKEN` again. The dashboard then opens the synthetic `/pull/synthetic` URL.
