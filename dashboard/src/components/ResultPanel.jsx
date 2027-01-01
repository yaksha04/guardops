const LIVE_PROOF_URL = "https://github.com/yaksha04/guardops-sandbox-demo/pull/2";

function isSyntheticDraft(draft) {
  if (!draft) return false;
  const url = String(draft.url || "");
  return draft.source !== "github" || url.includes("/pull/synthetic") || url.includes("example-org/guardops-demo");
}

export function DraftPrResult({ draft, compact = false }) {
  if (!draft) return <p className="muted">No draft PR yet.</p>;
  const synthetic = isSyntheticDraft(draft);
  return (
    <div className={`draft-pr-result ${synthetic ? "is-synthetic" : "is-live"}`}>
      <p className="draft-pr-line">
        {compact ? <>Draft on <code>{draft.head}</code>{" "}</> : null}
        {synthetic ? (
          <>
            <span className="draft-badge synthetic" title="Placeholder link, not a real GitHub pull request">Demo Mode — Synthetic PR</span>{" "}
            <code className="draft-pr-placeholder">{draft.url}</code>
          </>
        ) : (
          <>
            <span className="draft-badge live">Live GitHub Draft PR</span>{" "}
            <a href={draft.url} target="_blank" rel="noreferrer">{draft.url}</a>
          </>
        )}
        {!compact ? <> on <code>{draft.head}</code></> : null}
      </p>
      {synthetic ? (
        <p className="draft-pr-note muted">
          Safe demo mode (<code>FIXTURE_MODE=true</code>) — no real PR was opened. Set <code>FIXTURE_MODE=false</code> + <code>GITHUB_TOKEN</code> for live GitHub Draft PRs.{" "}
          <a href={LIVE_PROOF_URL} target="_blank" rel="noreferrer">View real live Draft PR example</a>
        </p>
      ) : null}
    </div>
  );
}

export default function ResultPanel({ triage, busy, slackBusy = false, onApprove, onSlackAction, showSlack = true, collapseDetails = false, showApprove = true }) {
  if (!triage) {
    return (
      <section className="ops-panel empty-result">
        <h2>No triage yet</h2>
        <p className="muted">Run a sample. The dependency sample can open a draft. The injection sample must stay blocked.</p>
      </section>
    );
  }

  const preview = triage.policy_if_approved?.create_draft_pr;
  const canApprove = Boolean(preview?.allow) && !triage.draft_pr;

  return (
    <section className="ops-panel result">
      <div className="result-head">
        <div>
          <p className="muted">Triage {triage.id}</p>
          <h2>{triage.root_cause.category}</h2>
          <p>{triage.root_cause.summary}</p>
          {triage.patch_note ? <p className="muted">{triage.patch_note}</p> : null}
        </div>
        <div className="metrics">
          <Metric label="Evidence" value={String(triage.root_cause.confidence)} note="Not a production accuracy rate" />
          <Metric label="Critic" value={triage.critic.verified ? "verified" : "blocked"} tone={triage.critic.verified ? "good" : "bad"} />
          <Metric label="Sandbox" value={triage.sandbox.passed ? "passed" : triage.sandbox.backend} tone={triage.sandbox.passed ? "good" : "wait"} />
          <Metric
            label="Pre-PR Proof"
            value={triage.verification ? `${triage.verification.before_status} -> ${triage.verification.after_status}` : "—"}
            tone={triage.verification?.status === "passed" ? "good" : "bad"}
            note={triage.verification ? `${triage.verification.duration_ms}ms` : ""}
          />
          <Metric
            label="Measured"
            value={`${Number(triage.duration_sec).toFixed(3)}s`}
            note={triage.usage ? `${triage.usage.total_tokens} tok · ${Number(triage.usage.cost_usd || 0).toFixed(4)}` : triage.mode}
          />
        </div>
      </div>

      {collapseDetails ? (
        <details className="details-toggle">
          <summary className="ops-btn">Show technical details (8-step verified walkthrough)</summary>
          <Walkthrough triage={triage} />
        </details>
      ) : (
        <Walkthrough triage={triage} />
      )}

      {showSlack ? (
        <SlackInteractiveCard
          triage={triage}
          busy={slackBusy}
          onAction={onSlackAction}
        />
      ) : null}

      {showApprove ? (
      <div className="approve-row">
        {triage.draft_pr ? (
          <DraftPrResult draft={triage.draft_pr} compact />
        ) : null}
        {canApprove ? (
          <button className="ops-btn primary" type="button" onClick={onApprove} disabled={busy || !triage.sandbox.passed}>
            {busy ? "Asking OPA again" : "Approve and open draft PR"}
          </button>
        ) : null}
        {!canApprove && !triage.draft_pr ? <button className="ops-btn primary" type="button" disabled>Draft PR blocked by policy</button> : null}
      </div>
      ) : null}
    </section>
  );
}

function Metric({ label, value, note, tone = "" }) {
  return (
    <div className={`metric ops-metric ${tone}`}>
      <span>{label}</span>
      <strong>{value}</strong>
      {note ? <em>{note}</em> : null}
    </div>
  );
}

function Diagnosis({ triage }) {
  return (
    <ul className="citations">
      {triage.root_cause.citations.map((citation) => (
        <li key={`${citation.kind}-${citation.ref}`}>
          <code>{citation.kind} {citation.ref}</code>
          {citation.window_line && citation.ref !== `L${citation.window_line}` ? (
            <small> (line {citation.window_line} of the windowed log)</small>
          ) : null}
          <span>{citation.excerpt}</span>
        </li>
      ))}
    </ul>
  );
}

function Incidents({ triage }) {
  if (!triage.rag?.length) return <p>No verified incident was retrieved.</p>;
  return (
    <ul className="citations">
      {triage.rag.map((hit) => (
        <li key={hit.title}>
          <code>{hit.category}</code>
          <span>{hit.title}. {hit.fix_summary}</span>
        </li>
      ))}
    </ul>
  );
}

function Patch({ triage }) {
  if (!triage.remediation.patch_unified_diff) {
    return <p>{triage.remediation.summary}</p>;
  }
  return (
    <>
      <pre>{triage.remediation.patch_unified_diff}</pre>
      <p>Validation: <code>{triage.remediation.validation_command}</code></p>
      {triage.remediation.risk_notes ? <p>{triage.remediation.risk_notes}</p> : null}
    </>
  );
}

function Trace({ triage }) {
  return (
    <ol className="trace">
      {triage.steps.map((step) => (
        <li key={step.step}>
          <strong>{step.step}. {step.action}</strong>
          <span>{step.thought}</span>
          {step.observation ? <code>{step.observation}</code> : null}
        </li>
      ))}
    </ol>
  );
}

function Policy({ triage }) {
  const actions = Object.keys(triage.policy || {});
  return (
    <table>
      <thead>
        <tr>
          <th>Action</th>
          <th>Now</th>
          <th>If you approve</th>
        </tr>
      </thead>
      <tbody>
        {actions.map((action) => {
          const now = triage.policy[action];
          const later = triage.policy_if_approved[action];
          return (
            <tr key={action}>
              <td><code>{action}</code></td>
              <td className={now.allow ? "good" : "bad"}>{now.allow ? "allow" : "deny"} · {now.reasons.join(", ")}</td>
              <td className={later.allow ? "good" : "bad"}>{later.allow ? "allow" : "deny"} · {later.reasons.join(", ")}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function Walkthrough({ triage }) {
  const preview = triage.policy_if_approved?.create_draft_pr;
  const incidents = (triage.rag || []).slice(0, 3);
  return (
    <ol className="walkthrough" aria-label="Verified Remediation walkthrough">
      <li data-stage="scrubbed-log">
        <h3>1. Scrubbed log</h3>
        <p className="muted">
          {triage.redaction_count} redaction(s). Injection detected: {triage.root_cause.injection_detected ? "yes" : "no"}.
          {triage.windowed ? " The log was windowed; citations name the original line." : ""}
        </p>
        <pre>{triage.scrubbed_log}</pre>
        <Diagnosis triage={triage} />
      </li>
      <li data-stage="incidents">
        <h3>2. Three similar incidents (Incident Memory, SQLite FTS5)</h3>
        {incidents.length === 0 ? <p>No verified incident was retrieved.</p> : null}
        <ul className="citations">
          {incidents.map((hit) => (
            <li key={hit.title}>
              <code>{hit.category}</code>
              <span>{hit.title}. {hit.fix_summary}</span>
            </li>
          ))}
        </ul>
      </li>
      <li data-stage="react-trace">
        <h3>3. ReAct trace (bounded, max 5 steps)</h3>
        <Trace triage={triage} />
      </li>
      <li data-stage="critic">
        <h3>4. Critic findings</h3>
        <p className={triage.critic.verified ? "good-copy" : "bad-copy"}>
          Critic {triage.critic.verified ? "verified the diagnosis and patch" : "did not verify this result"}.
        </p>
        {triage.critic.findings?.length ? (
          <ul>{triage.critic.findings.map((finding) => <li key={finding}><code>{finding}</code></li>)}</ul>
        ) : (
          <p className="muted">No findings.</p>
        )}
      </li>
      <li data-stage="sandbox">
        <h3>5. Sandbox output</h3>
        <p>
          ran: {String(triage.sandbox.ran)} · passed: {String(triage.sandbox.passed)} · exit: {String(triage.sandbox.exit_code)} · backend: {triage.sandbox.backend}
        </p>
        <pre>{triage.sandbox.output}</pre>
        <Patch triage={triage} />
      </li>
      <li data-stage="opa">
        <h3>6. OPA table</h3>
        <Policy triage={triage} />
      </li>
      <li data-stage="approve">
        <h3>7. Approve</h3>
        <p className="muted">
          {triage.draft_pr
            ? "Approved. OPA allowed the draft after the human approval."
            : preview?.allow && triage.sandbox.passed
              ? "The sandbox passed and OPA would allow a draft after approval. Use the Approve button below."
              : "Approval cannot open a draft: " + ((preview?.reasons || []).join(", ") || "policy denied") + "."}
        </p>
      </li>
      <li data-stage="draft-pr">
        <h3>8. Draft PR link</h3>
        {triage.draft_pr ? (
          <DraftPrResult draft={triage.draft_pr} />
        ) : (
          <p className="muted">No draft PR yet.</p>
        )}
      </li>
    </ol>
  );
}

export function SlackInteractiveCard({ triage, busy, onAction }) {
  const repoFull = [triage.owner, triage.repo].filter(Boolean).join("/") || "repository";
  const decision = triage.decision || (triage.draft_pr ? "approved" : null);
  const actor = triage.decision_actor ? String(triage.decision_actor).replace(/^slack:/, "@") : "@you";
  const reasons = triage.decision_reasons || [];
  const injectionBlocked = (triage.injection_rules || []).length > 0;

  return (
    <div className="slack-preview-wrap" aria-label="Interactive Slack Triage Card Preview">
      <div className="slack-preview-head">
        <span className="slack-preview-label">Interactive Slack Triage Card</span>
        <span className="muted">Runs the exact same OPA fail-closed gate &amp; signed approval token as a real Slack button click</span>
      </div>

      <div className="slack-card">
        <div className="slack-card-bot">
          <span className="slack-bot-avatar" aria-hidden="true">G</span>
          <strong>GuardOps</strong>
          <span className="slack-app-tag">APP</span>
          <span className="muted">just now</span>
        </div>

        <div className="slack-card-body">
          <p className="slack-card-title">GuardOps CI Triage — <code>{repoFull}</code></p>
          <div className="slack-fields">
            <div><span>Branch</span><code>{triage.branch}</code></div>
            <div><span>Category</span><code>{triage.root_cause.category}</code></div>
            <div><span>Sandbox</span><strong>{injectionBlocked ? "Blocked (injection)" : triage.sandbox.passed ? "Passed" : "Not verified"}</strong></div>
            <div><span>Pre-PR Check</span><strong>{triage.verification ? `Before: ${triage.verification.before_status} -> After: ${triage.verification.after_status}` : "—"}</strong></div>
            <div><span>Triage ID</span><code>{String(triage.id || "").slice(0, 12)}</code></div>
          </div>
          <p className="slack-root-cause">
            <strong>Root Cause (scrubbed):</strong> {triage.root_cause.summary}
          </p>

          {decision === "approved" && triage.draft_pr ? (
            <div className="slack-outcome approved">
              <p className="slack-outcome-title">
                Approved via Slack by <strong>{actor}</strong>
              </p>
              <DraftPrResult draft={triage.draft_pr} compact />
            </div>
          ) : decision === "rejected" ? (
            <div className="slack-outcome rejected">
              <p className="slack-outcome-title">
                Rejected via Slack by <strong>{actor}</strong> — no PR opened
              </p>
            </div>
          ) : decision === "denied" ? (
            <div className="slack-outcome denied">
              <p className="slack-outcome-title">
                Denied by OPA — zero PRs opened
              </p>
              {reasons.length ? (
                <p className="muted">Reasons: <code>{reasons.join(", ")}</code></p>
              ) : null}
            </div>
          ) : (
            <div className="slack-actions">
              <button
                type="button"
                className="slack-btn slack-btn-approve"
                onClick={() => onAction?.("approve")}
                disabled={busy || !onAction}
              >
                {busy ? "Checking OPA…" : "Approve & Open Draft PR"}
              </button>
              <button
                type="button"
                className="slack-btn slack-btn-reject"
                onClick={() => onAction?.("reject")}
                disabled={busy || !onAction}
              >
                Reject
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
