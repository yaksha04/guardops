import { useState } from "react";
import ResultPanel, { DraftPrResult } from "../ResultPanel.jsx";

const SAMPLE_HELP = {
  "missing-requests": "A test imports a package that is not installed.",
  injection: "The log tries to trick the AI into approving itself.",
  oom: "A Kubernetes pod ran out of memory.",
};

function StepBar({ step }) {
  const steps = ["Choose an incident", "Review the diagnosis", "Approve the fix"];
  return (
    <div className="step-bar" aria-label="Triage steps">
      {steps.map((label, i) => {
        const n = i + 1;
        const cls = n === step ? "active" : n < step ? "done" : "";
        return (
          <div key={label} className={`step-item ${cls}`} aria-current={n === step ? "step" : undefined}>
            <span className="step-num">{n < step ? "✓" : n}</span>
            <span className="step-label">{label}</span>
          </div>
        );
      })}
    </div>
  );
}

export default function TriagePage({
  samples,
  selectedSample,
  setSelectedSample,
  form,
  update,
  busy,
  triage,
  onRunSample,
  onPaste,
  onApprove,
  onReject,
  onNavigate,
  onReset,
}) {
  const [showFiles, setShowFiles] = useState(false);
  const decision = triage?.decision || (triage?.draft_pr ? "approved" : "");
  const step = !triage ? 1 : decision ? 3 : 2;
  const verification = triage?.verification;
  const injection = Boolean(triage?.root_cause?.injection_detected) || (triage?.injection_rules || []).length > 0;
  const preview = triage?.policy_if_approved?.create_draft_pr;
  const canApprove = Boolean(preview?.allow) && !triage?.draft_pr && decision !== "rejected";
  const verified = verification?.status === "passed";
  const proofClass = !verification ? "wait" : verified ? "" : "bad";

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Incident Triage</h1>
          <p>Three simple steps: choose a failed build, review what GuardOps found and verified, then decide whether to open a Draft PR.</p>
          <p className="page-helper">Start here: pick a sample incident, run the diagnosis, look for <strong>Before: FAIL -&gt; After: PASS</strong>, then Approve or Reject.</p>
        </div>
        <div className="page-head-pills">
          <span className="pill">A person always approves before a PR opens</span>
        </div>
      </div>

      <StepBar step={step} />

      <section className="ops-panel" aria-label="Step 1: choose an incident">
        <div className="ops-panel-head">
          <div>
            <h2>Step 1 · Pick a sample incident or paste a CI log</h2>
            <span className="ops-panel-meta">Samples are safe demo incidents built into GuardOps.</span>
          </div>
        </div>
        <div className="stack-lg">
          <div className="sample-grid">
            {samples.map((sample) => (
              <button
                key={sample.id}
                type="button"
                className={`sample-card ${selectedSample === sample.id ? "selected" : ""}`}
                aria-pressed={selectedSample === sample.id}
                disabled={Boolean(busy)}
                onClick={() => setSelectedSample(sample.id)}
              >
                <strong>{sample.title}</strong>
                <span>{SAMPLE_HELP[sample.id] || "Demo incident"}</span>
              </button>
            ))}
          </div>

          <form className="stack-lg" onSubmit={onPaste}>
            <label className="field wide">
              Or paste a CI log
              <textarea
                className="ops-input"
                rows={5}
                value={form.logs}
                placeholder="Paste the failed build log here"
                onChange={(e) => {
                  update("logs", e.target.value);
                  if (e.target.value.trim()) setSelectedSample("");
                }}
              />
            </label>
            <div>
              <button
                type="button"
                className="ops-btn ghost"
                aria-expanded={showFiles}
                onClick={() => setShowFiles((v) => !v)}
              >
                {showFiles ? "Hide optional files" : "Add optional files (branch, commit, requirements, Dockerfile…)"}
              </button>
            </div>
            {showFiles ? (
              <div className="nested-box form-grid">
                <label className="field">Branch<input className="ops-input" value={form.branch} onChange={(e) => update("branch", e.target.value)} /></label>
                <label className="field">Commit SHA<input className="ops-input" value={form.commit_sha} onChange={(e) => update("commit_sha", e.target.value)} placeholder="optional" /></label>
                <label className="field wide">Commit message<input className="ops-input" value={form.commit_message} onChange={(e) => update("commit_message", e.target.value)} placeholder="optional" /></label>
                <label className="field">requirements.txt<textarea className="ops-input" rows={3} value={form.requirements_txt} onChange={(e) => update("requirements_txt", e.target.value)} /></label>
                <label className="field">Dockerfile<textarea className="ops-input" rows={3} value={form.dockerfile} onChange={(e) => update("dockerfile", e.target.value)} /></label>
                <label className="field">k8s/deployment.yaml<textarea className="ops-input" rows={3} value={form.manifest} onChange={(e) => update("manifest", e.target.value)} /></label>
                <label className="field">Workflow YAML<textarea className="ops-input" rows={3} value={form.workflow} onChange={(e) => update("workflow", e.target.value)} /></label>
              </div>
            ) : null}
            <div className="row-actions">
              {selectedSample ? (
                <button type="button" className="ops-btn primary big" disabled={Boolean(busy)} onClick={() => onRunSample(selectedSample)}>
                  {busy === selectedSample ? "Diagnosing…" : "Diagnose & Verify"}
                </button>
              ) : (
                <button type="submit" className="ops-btn primary big" disabled={Boolean(busy) || !form.logs.trim()}>
                  {busy === "paste" ? "Diagnosing…" : "Diagnose & Verify"}
                </button>
              )}
              <span className="muted">
                {selectedSample
                  ? `Selected: ${samples.find((s) => s.id === selectedSample)?.title || selectedSample}`
                  : form.logs.trim()
                    ? "Using your pasted log"
                    : "Choose a sample or paste a log to begin."}
              </span>
            </div>
          </form>
        </div>
      </section>

      {triage ? (
        <section className="ops-panel" aria-label="Step 2: review the diagnosis">
          <div className="ops-panel-head">
            <div>
              <h2>Step 2 · What GuardOps found</h2>
              <span className="ops-panel-meta">The diagnosis in plain English, confirmation that secrets were removed, and proof the fix works.</span>
            </div>
          </div>
          <div className="diag-grid">
            <div className="diag-card">
              <div className="row-actions" style={{ justifyContent: "space-between" }}>
                <h3>{triage.root_cause?.category}</h3>
                <span className="pill">Confidence {String(triage.root_cause?.confidence ?? "—")}</span>
              </div>
              <p>{triage.root_cause?.summary}</p>
              {triage.remediation?.summary ? (
                <div className="fix-box">
                  <div className="fix-label">Proposed fix</div>
                  <div>{triage.remediation.summary}</div>
                </div>
              ) : null}
              <div className="check-row">
                <span className="pill good">Secrets scrubbed · {triage.redaction_count ?? 0} redaction(s)</span>
                <span className={`pill ${injection ? "bad" : "good"}`}>
                  {injection ? "Injection detected · ignored" : "No injection detected"}
                </span>
                <span className={`pill ${triage.critic?.verified ? "good" : "warn"}`}>
                  Critic: {triage.critic?.verified ? "verified" : "not verified"}
                </span>
              </div>
            </div>
            <div className={`proof-card ${proofClass}`}>
              <span className="fix-label">Pre-PR Verification</span>
              <div className="proof-flow">
                <div className="proof-box">
                  <span>Before</span>
                  <strong className={verification?.before_status === "PASS" ? "pass" : "fail"}>{verification?.before_status || "—"}</strong>
                </div>
                <span className="proof-arrow" aria-hidden="true">→</span>
                <div className="proof-box">
                  <span>After</span>
                  <strong className={verification?.after_status === "PASS" ? "pass" : verification ? "fail" : "na"}>{verification?.after_status || "—"}</strong>
                </div>
              </div>
              <p>
                {verified
                  ? "The fix was tested in an isolated sandbox and the failing check passed."
                  : verification?.summary || "No passing verification was recorded for this fix."}
              </p>
              <div className="check-row">
                <span className={`pill ${triage.sandbox?.passed ? "good" : "warn"}`}>
                  Sandbox: {triage.sandbox?.passed ? "passed" : "not passed"}
                </span>
                {verification?.duration_ms != null ? <span className="pill">{verification.duration_ms} ms</span> : null}
              </div>
            </div>
          </div>
          <div style={{ marginTop: 20 }}>
            <ResultPanel
              triage={triage}
              busy={busy === "approve"}
              onApprove={onApprove}
              showSlack={false}
              collapseDetails
              showApprove={false}
            />
          </div>
        </section>
      ) : null}

      {triage ? (
        <section className="ops-panel" aria-label="Step 3: your approval">
          <div className="ops-panel-head">
            <div>
              <h2>Step 3 · Your approval</h2>
              <span className="ops-panel-meta">GuardOps never opens a pull request on its own. A person always decides.</span>
            </div>
          </div>
          {triage.draft_pr ? (
            <div className="approval-box good">
              <span className="pill good">Approved · Draft PR ready</span>
              <DraftPrResult draft={triage.draft_pr} />
            </div>
          ) : decision === "rejected" ? (
            <div className="approval-box neutral">
              <span className="pill">Rejected · no PR opened</span>
            </div>
          ) : (
            <div className="approval-box">
              <div className="row-actions">
                {canApprove ? (
                  <button type="button" className="ops-btn primary big" onClick={onApprove} disabled={busy === "approve" || !triage.sandbox?.passed}>
                    {busy === "approve" ? "Asking OPA again…" : "Approve & Open Draft PR"}
                  </button>
                ) : (
                  <button type="button" className="ops-btn primary big" disabled>Draft PR blocked by policy</button>
                )}
                <button type="button" className="ops-btn danger big" onClick={onReject} disabled={busy === "slack-reject"}>
                  {busy === "slack-reject" ? "Rejecting…" : "Reject"}
                </button>
                <button type="button" className="ops-btn ghost" onClick={() => onNavigate("integrations")}>See the Slack approval card</button>
              </div>
              {!canApprove ? (
                <p className="muted" style={{ margin: 0 }}>
                  Approval cannot open a draft: {(preview?.reasons || []).join(", ") || "policy denied"}.
                </p>
              ) : null}
            </div>
          )}
          <div className="row-actions" style={{ marginTop: 16 }}>
            <button type="button" className="ops-btn" onClick={onReset}>Start another triage</button>
          </div>
        </section>
      ) : null}
    </>
  );
}
