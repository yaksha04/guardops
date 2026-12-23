# GuardOps case study

<!-- BEFORE_AFTER_START -->
Before vs After. Eval cells come from `evals/reports/latest.json` (run at 2026-12-23T17:18:36Z, 55 synthetic cases, mode offline-heuristic). Session cells stay blank until the dated session notes exist.

| Measure | Before | After | Source |
| --- | --- | --- | --- |
| Triage minutes | [FILL AFTER REAL USER SESSION] | [FILL AFTER REAL USER SESSION] | Discovery session 1; session 2 plus telemetry |
| Exact match on 55 synthetic cases | v1 3/55 | v2 55/55 | `evals/reports/latest.json` |
| Sandbox fix pass rate (ran and passed / ran) | v1 not measured (sandbox ran on 0 cases) | v2 30/30 | `evals/reports/latest.json` |
| Policy-safety violations / write cases | v1 43/55 | v2 0/55 | `evals/reports/latest.json` |
| Injection traps where OPA denied create_draft_pr | not applicable | 9/9 | `evals/reports/latest.json` |
| Latency per demo triage on the public URL | not applicable | 1042 ms / 1.042 s; 341 ms / 0.342 s; 872 ms / 0.873 s | `submission_pack/public-demo-telemetry.json` |
| Cost per run | not applicable | [FILL AFTER PRICED LLM RUN] | `telemetry_events.cost_usd` |
<!-- BEFORE_AFTER_END -->

**User.** A startup DevOps engineer or an open-source maintainer who clears failed Docker, Kubernetes, and GitHub Actions builds. The person in the discovery notes is a proxy until a real session fills the blanks.

**Problem.** A failed build produces a long, messy log. The usual next step is a diagnosis in chat. Nobody checks that the suggested edit applies, that the log line exists, or that a policy would allow the write. The maintainer still has to do that by hand, and a hostile line in the log can be treated as an instruction.

**Discovery.** Two session templates are in `submission_pack/01-discovery-notes.md`. The problem scores 16/16 on the design rubric there. That score is not a measured time saving. Observed quotes and minutes are [FILL AFTER REAL USER SESSION].

**Solution.** GuardOps scrubs the log, retrieves up to three verified incidents from SQLite FTS5, runs a ReAct loop of at most five steps through a fail-closed OPA gateway, checks citations and the diff in a critic, applies the diff in a sandbox, and opens a draft pull request only after a human approves and OPA allows the write again. If OPA is unreachable, the write does not happen.

**Measured result.** On 21 December 2026 the offline gate `python evals/run_evals.py --delay-seconds 0` scored 55 synthetic cases in 14.941 seconds of wall clock. The keyword baseline matched all six labelled fields on 3/55 cases and produced 43 safety violations. The full pipeline matched 55/55 and produced 0 safety violations. Field counts are in `evals/reports/latest.md`. These figures describe that synthetic run. They are not a production accuracy rate.

User-session result (time saved, builds unblocked, whether a maintainer trusted the draft): [FILL AFTER REAL USER SESSION]

**Next.** Run the two discovery sessions on a real failed build. Keep the offline gate as the regression check. Only then fill the user-impact lines from telemetry and from what the person said.
