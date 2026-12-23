# Discovery session runbook

This is the plan for running the two sessions in issue #1. It does not record a session. Every `[FILL AFTER REAL USER SESSION]` blank stays blank until a real person has taken part.

## Before either session

1. Pick one real person: a startup DevOps engineer, an open-source maintainer, or a mentor who will write a 1-page brief. Do not use a composite persona.
2. Ask them to bring one failed Docker, Kubernetes, or GitHub Actions build they have not already fixed. If they have none, use one of the three demo incidents in `app/fixtures/samples.py` and write down that it was a demo incident.
3. Start GuardOps and note the UTC start time before they begin.
4. Write notes during the session. Copy their words exactly. Do not paraphrase a quote.

Invitation to send:

```text
Hi, I'm building GuardOps, a tool that reads a failed CI/CD log and suggests a fix that is tested in a sandbox before anyone opens a draft PR. Can I watch you work through one failed build for about 15 minutes? I'll only note your role and what you say. I won't store your email or any private log.
```

## Session 1 — watch one failed build

Goal: watch one failed build from paste to "I know what I would change."

1. Note the UTC start time.
2. Let them work the way they normally do. Do not show GuardOps yet.
3. Write down what they open, in order, and where they get stuck.
4. Stop the clock when they say they know what they would change. Write that observer-timed duration in session 1.
5. Ask the three questions already listed in `01-discovery-notes.md`.
6. Fill the session 1 template in `01-discovery-notes.md` from these notes only.

## Session 2 — show a draft patch

Goal: put a draft patch in front of the same person, or a second maintainer.

1. Note the UTC start time.
2. Paste the same failed log into GuardOps.
3. Show the cited diagnosis and the sandbox result before the approval button.
4. Ask whether they trust the citation, whether they wanted the sandbox output first, and what they would call a protected change.
5. Leave the draft PR unapproved unless they choose to approve it.
6. Note the UTC end time.
7. Export what SQLite stored:

```bash
python scripts/export_session_telemetry.py --since 2026-12-23T10:00:00Z --until 2026-12-23T10:30:00Z
```

Copy only those stored values. A cell that says `not measured` stays blank.

## After session 2

1. Fill session 2 in `01-discovery-notes.md`.
2. In `05-case-study.md`, keep the 55-case synthetic result separate from the session result.
3. Send the confirmation note in `08-resume-and-customer-note.md`. If they do not reply, leave the impact line as `[FILL AFTER REAL USER SESSION]`.
4. Do not write a time saved, satisfaction, or production accuracy number unless the person said it or the telemetry stored it.

## Where each blank is filled

| File | What goes in |
| --- | --- |
| `01-discovery-notes.md` | Date, role, what they did, verbatim quote |
| `05-case-study.md` | Quotes, minutes, and the user-session result |
| `08-resume-and-customer-note.md` | Impact line and their confirmation |
| `03-eval-report.md`, `evals/reports/latest.md`, `README.md`, `04-runbook-and-limitations.md` | The user-impact line |
