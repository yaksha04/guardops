import { useState } from "react";

const STORAGE_KEY = "guardops.gettingStarted.dismissed";
const DOCS = "https://github.com/yaksha04/guardops/blob/main/docs/GETTING_STARTED.md";
const FAQ = "https://github.com/yaksha04/guardops/blob/main/docs/FAQ.md";

function readDismissed() {
  try {
    return window.localStorage.getItem(STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

function writeDismissed(value) {
  try {
    if (value) window.localStorage.setItem(STORAGE_KEY, "1");
    else window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    /* Storage can be blocked; the panel still works for this visit. */
  }
}

export default function GettingStarted({ recent, onNavigate }) {
  const [dismissed, setDismissed] = useState(readDismissed);
  const items = Array.isArray(recent) ? recent : [];
  const triaged = items.length > 0;
  const decided = items.some(
    (item) => item.decision === "rejected" || item.decision === "approved" || item.has_draft_pr,
  );

  if (dismissed) {
    return (
      <p className="gs-reopen">
        <button
          type="button"
          className="gs-link"
          onClick={() => {
            writeDismissed(false);
            setDismissed(false);
          }}
        >
          Show the Getting started checklist
        </button>
      </p>
    );
  }

  const steps = [
    { done: true, text: "Sign in to GuardOps.", page: null },
    { done: triaged, text: "Diagnose a sample incident or paste a failed CI log.", page: "triage", cta: "Open Incident Triage" },
    { done: decided, text: "Check the proof (Before: FAIL -> After: PASS), then Approve or Reject.", page: "triage", cta: "Review a triage" },
    { done: false, optional: true, text: "See a failed build arrive on its own with a test webhook.", page: "webhooks", cta: "Open CI & Webhooks" },
    { done: false, optional: true, text: "Connect your own repository to get real Draft PRs.", href: DOCS, cta: "Read the setup guide" },
  ];

  return (
    <section className="ops-panel gs-panel" aria-labelledby="gs-title">
      <div className="ops-panel-head">
        <div>
          <h2 id="gs-title">Getting started</h2>
          <span className="ops-panel-meta">
            New here? GuardOps diagnoses a failed build, proves the fix in a sandbox, and opens a Draft PR only after you approve. Nothing is merged.
          </span>
        </div>
        <button
          type="button"
          className="ops-btn"
          onClick={() => {
            writeDismissed(true);
            setDismissed(true);
          }}
        >
          Dismiss
        </button>
      </div>
      <ol className="gs-steps">
        {steps.map((s) => (
          <li key={s.text} className={s.done ? "gs-step done" : "gs-step"}>
            <span className="gs-check" aria-hidden="true">{s.done ? "✓" : "○"}</span>
            <span className="gs-text">
              <span className="sr-only">{s.done ? "Done: " : "To do: "}</span>
              {s.text}
              {s.optional ? <span className="pill gs-optional">Optional</span> : null}
            </span>
            {s.page ? (
              <button type="button" className="ops-btn" onClick={() => onNavigate(s.page)}>{s.cta}</button>
            ) : null}
            {s.href ? (
              <a className="ops-btn" href={s.href} target="_blank" rel="noreferrer">{s.cta}</a>
            ) : null}
          </li>
        ))}
      </ol>
      <p className="muted gs-foot">
        Run locally with one command: <code>make demo</code>. Questions about safety, cost, or data:{" "}
        <a href={FAQ} target="_blank" rel="noreferrer">FAQ</a>.
      </p>
    </section>
  );
}
