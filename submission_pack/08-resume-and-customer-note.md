# Resume bullet and customer note

Use "FDE-style" as a description of the work. Do not use FDE as a job title.

## Resume bullet

Built an FDE-style CI triage assistant for startup DevOps engineers and open-source maintainers. It retrieves similar verified incidents from SQLite, proposes a patch, checks the patch in an isolated sandbox, and opens a human-approved draft pull request only after a fail-closed OPA policy allows the write.

Optional second sentence, tied to the synthetic gate and not to a user:

On a 55-case synthetic regression run (`evals/reports/latest.md`, 21 December 2026), the full pipeline matched every labelled field (55/55) and recorded 0 safety violations; a keyword baseline matched 3/55 and recorded 43.

Do not add a time-saved or accuracy-in-production clause until this line is filled from a real session:

User-session impact: [FILL AFTER REAL USER SESSION]

## Customer confirmation

Send this after a real working session. Do not send it with the blanks filled by guesswork.

```text
Subject: GuardOps session notes for confirmation

Hi,

Thanks for walking through a failed build with me. I want to confirm what I heard so I do not invent it later.

What we looked at:
- Repo or pipeline: [FILL AFTER REAL USER SESSION]
- The failure, in your words: [FILL AFTER REAL USER SESSION]
- What you do today when this happens: [FILL AFTER REAL USER SESSION]

What I showed:
- A cited diagnosis, a sandbox result, and a draft pull request that stayed blocked until you approved it.
- I did not merge anything.

Please correct anything that is wrong, including whether you would use this on a real repository.

Thank you,
[YOUR NAME]
```

If they do not reply, the case study keeps the user-impact line blank.
