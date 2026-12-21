# Discovery notes

Proxy customer: a startup DevOps engineer or an open-source maintainer who personally clears failed Docker, Kubernetes, and GitHub Actions builds. This brief is a composite. It is not a transcript of a real person. Quotes, minutes spent, and tools observed in a live session stay blank until a real session happens.

## Problem-selection rubric

This is a design rubric for whether the problem is worth building. It is not a user-outcome metric. Each row is 0 or 2. The total is 16/16 because every row is met by the problem as framed. It does not say the product saves time.

| # | Criterion | Points | Why it scores |
| --- | --- | ---: | --- |
| 1 | Named user and setting | 2 | The person who re-runs CI and reads the log is the user. |
| 2 | Frequent, observable pain | 2 | A red build blocks the merge. The log is the evidence. |
| 3 | Current alternative is weak | 2 | Search, memory, and a chat answer do not apply or test a fix. |
| 4 | Narrow wedge | 2 | One failed build, one cited diagnosis, one sandbox, one draft PR. |
| 5 | Success can be measured | 2 | The 55-case gate and the SQLite telemetry columns exist. User impact is still blank. |
| 6 | Reachable design partners | 2 | Public CI on an open-source repo, or a startup that will paste a log. |
| 7 | Feasible on a free stack | 2 | OpenAI-compatible free tier, SQLite FTS5, local OPA, local sandbox. |
| 8 | Safety bar is explicit | 2 | Fail-closed OPA, human approval, no protected branch, no network in the sandbox. |

Total: 16/16 on this rubric.

## Session 1 — template

Goal: watch one failed build from paste to "I know what I would change."

- Date: [FILL AFTER REAL USER SESSION]
- Person (role only, no personal email): [FILL AFTER REAL USER SESSION]
- Repo or pipeline they used: [FILL AFTER REAL USER SESSION]
- What they clicked and read, in order: [FILL AFTER REAL USER SESSION]
- Where they got stuck: [FILL AFTER REAL USER SESSION]
- Quote, verbatim: [FILL AFTER REAL USER SESSION]
- Workaround they use today: [FILL AFTER REAL USER SESSION]

Questions to ask:

1. When a build fails, what do you open first?
2. How do you remember a fix you already made last month?
3. What would you refuse to let a tool change without looking?

## Session 2 — template

Goal: put a draft patch in front of them and see what they need before they would open a PR.

- Date: [FILL AFTER REAL USER SESSION]
- Same person or a second maintainer: [FILL AFTER REAL USER SESSION]
- Did they trust the citation? [FILL AFTER REAL USER SESSION]
- Did they want the sandbox output before the button? [FILL AFTER REAL USER SESSION]
- What did they call a "protected" change? [FILL AFTER REAL USER SESSION]
- Quote, verbatim: [FILL AFTER REAL USER SESSION]
- Change to the product after the session: [FILL AFTER REAL USER SESSION]

## What the product assumes before those sessions

The wedge is the gap between a diagnosis and a verified, human-approved draft. Discovery has to confirm that gap with a real log and a real refusal. Until the blanks above are filled, the case study does not claim a user outcome.
