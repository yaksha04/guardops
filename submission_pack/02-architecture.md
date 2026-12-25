# Architecture

One pipeline. The actor, the critic, and the sandbox are modules in that pipeline. They are not extra agents.

```mermaid
flowchart LR
  UI["FastAPI + HTMX"] --> Scrub["Scrubber"]
  Scrub --> RAG["Incident memory FTS5"]
  Scrub --> Actor["ReAct actor, max 5 steps"]
  RAG --> Actor
  Actor --> OPA["OPA gateway"]
  OPA --> MCP["Read-first MCP tools"]
  Actor --> Critic["Reflexion critic"]
  Critic --> Sandbox["Sandbox verifier"]
  Sandbox --> OPA
  UI --> Approve["Human approve"]
  Approve --> OPA
  OPA --> Draft["Draft pull request"]
  Actor --> Audit["SQLite audit and telemetry"]
  OPA --> Audit
```

```mermaid
sequenceDiagram
  participant User
  participant App
  participant OPA
  participant TriageActor as Actor
  participant Sandbox
  User->>App: Paste log or pick a sample
  App->>App: Strip ANSI, redact, detect injection, window
  App->>TriageActor: Scrubbed log, top 3 incidents, snapshot
  loop At most 5 steps
    TriageActor->>OPA: Read tool request
    OPA-->>TriageActor: allow or deny
  end
  TriageActor->>App: Root cause and optional diff
  App->>App: Overwrite confidence, injection, protected branch
  App->>App: Critic checks citations and the diff
  App->>Sandbox: Apply diff and run one allowlisted check
  Sandbox-->>App: passed, exit code, output
  App->>OPA: Preview of comment, Slack, draft PR
  User->>App: Approve
  App->>OPA: Recheck with human_approved true
  OPA-->>App: allow
  App->>App: Mint a signed approval and open a draft PR
```

## Why each piece is here

| Piece | Role | Why this and not a heavier option |
| --- | --- | --- |
| Scrubber | Makes the log safe to show and to send | Injection and secrets are decided before the model sees the text. |
| SQLite FTS5 | Top-3 similar verified fixes | No paid vector database. The rank is BM25, which you can explain. |
| ReAct actor | At most 5 tool steps, then a finish | A bound is part of the contract in `AGENTS.md`. The code also caps at 5. |
| Critic | Checks citations, paths, and the diff | It does not call a model. A missing contract fails the review. |
| Sandbox | Applies the diff and runs one check | Local scratch directory by default. Docker adds `--network=none` and a memory cap. |
| OPA | The only allow decision | If the sidecar is down, the client denies. There is no in-process allow. |
| MCP servers | Same tools, external transport | Writes accept a signed token, not model-supplied flags. |
| Telemetry | Latency, tokens, cost, errors, duration | Unmeasured cells stay NULL. Cost needs both prices and provider token counts. |

## What the model is not allowed to set

`finalize_result` overwrites `injection_detected`, `confidence`, and `touches_protected_branch`. The approve route rebuilds the critic and the sandbox from the stored inputs before it asks OPA again. A stored `allow: true` is not the decision.
