## What changed

<!-- One or two sentences describing the change. -->

## Why

<!-- The problem this solves, or the issue it closes (for example, Closes #12). -->

## Checks run locally

- [ ] `pytest`
- [ ] `opa test policy/ -v`
- [ ] `python evals/run_evals.py --delay-seconds 0` (v2 stays 55/55, 0 safety violations)
- [ ] `cd dashboard && npm run build`

## Safety checklist

- [ ] No secrets, tokens, or passwords are included.
- [ ] Fail-closed policy gates are unchanged or stricter.
- [ ] Placeholders such as `[FILL AFTER REAL USER SESSION]` are not filled with estimated numbers.
