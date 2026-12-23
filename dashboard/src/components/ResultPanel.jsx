import { useState } from "react";

const TABS = [
  ["diagnosis", "Diagnosis"],
  ["incidents", "Incidents"],
  ["patch", "Patch"],
  ["sandbox", "Sandbox"],
  ["trace", "Trace"],
  ["policy", "OPA"],
];

export default function ResultPanel({ triage, busy, onApprove }) {
  const [tab, setTab] = useState("diagnosis");
  if (!triage) {
    return (
      <section className="neo card empty-result">
        <h2>No triage yet</h2>
        <p className="muted">Run a sample. The dependency sample can open a draft. The injection sample must stay blocked.</p>
      </section>
    );
  }

  const preview = triage.policy_if_approved?.create_draft_pr;
  const canApprove = Boolean(preview?.allow) && !triage.draft_pr;

  return (
    <section className="neo card result">
      <div className="result-head">
        <div>
          <p className="muted">Triage {triage.id}</p>
          <h2>{triage.root_cause.category}</h2>
          <p>{triage.root_cause.summary}</p>
        </div>
        <div className="metrics">
          <Metric label="Evidence" value={String(triage.root_cause.confidence)} note="Not a production accuracy rate" />
          <Metric label="Critic" value={triage.critic.verified ? "verified" : "blocked"} tone={triage.critic.verified ? "good" : "bad"} />
          <Metric label="Sandbox" value={triage.sandbox.passed ? "passed" : triage.sandbox.backend} tone={triage.sandbox.passed ? "good" : "wait"} />
          <Metric label="Measured" value={`${Number(triage.duration_sec).toFixed(3)}s`} note={triage.mode} />
        </div>
      </div>

      <div className="tabs" role="tablist">
        {TABS.map(([id, label]) => (
          <button key={id} className={`neo press small ${tab === id ? "inset" : ""}`} type="button" onClick={() => setTab(id)}>
            {label}
          </button>
        ))}
      </div>

      <div className="tab-body neo-inset">
        {tab === "diagnosis" ? <Diagnosis triage={triage} /> : null}
        {tab === "incidents" ? <Incidents triage={triage} /> : null}
        {tab === "patch" ? <Patch triage={triage} /> : null}
        {tab === "sandbox" ? <pre>{triage.sandbox.output}</pre> : null}
        {tab === "trace" ? <Trace triage={triage} /> : null}
        {tab === "policy" ? <Policy triage={triage} /> : null}
      </div>

      <div className="approve-row">
        {triage.draft_pr ? (
          <p className="good-copy">
            Draft on <code>{triage.draft_pr.head}</code>{" "}
            <a href={triage.draft_pr.url}>{triage.draft_pr.url}</a>
          </p>
        ) : null}
        {canApprove ? (
          <button className="neo press" type="button" onClick={onApprove} disabled={busy}>
            {busy ? "Asking OPA again" : "Approve and open draft PR"}
          </button>
        ) : null}
        {!canApprove && !triage.draft_pr ? <button className="neo press" type="button" disabled>Draft PR blocked by policy</button> : null}
      </div>
    </section>
  );
}

function Metric({ label, value, note, tone = "" }) {
  return (
    <div className={`metric neo-inset ${tone}`}>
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
