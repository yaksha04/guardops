import GettingStarted from "./GettingStarted.jsx";
import "./overview.css";

function fmtTime(value) {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

function triageStatus(item) {
  if (item.decision === "rejected") return { label: "Rejected", tone: "bad" };
  if (item.has_draft_pr || item.decision === "approved") return { label: "Draft PR opened", tone: "good" };
  if (item.injection_detected) return { label: "Blocked for safety", tone: "bad" };
  if (item.verification === "passed") return { label: "Needs your approval", tone: "warn" };
  return { label: "Needs review", tone: "warn" };
}

const CATEGORY_LABELS = {
  kubernetes: "Kubernetes problem",
  docker: "Docker problem",
  github_actions: "GitHub Actions problem",
  dependency: "Dependency problem",
  config: "Configuration problem",
  permissions: "Permission problem",
  resource: "Resource problem",
  test: "Test failure",
  unknown: "Unidentified build problem",
};

const FLOW = [
  { title: "Failed build", note: "Add the error log" },
  { title: "Diagnose", note: "Find the cause" },
  { title: "Verify fix", note: "Test the fix safely" },
  { title: "Approve", note: "You make the decision" },
  { title: "Draft PR", note: "Nothing is merged" },
];

function IncidentList({ items, onOpenTriage }) {
  return (
    <ul className="activity-list">
      {items.map((item) => {
        const st = triageStatus(item);
        const title = item.injection_detected
          ? "Unsafe instructions in log"
          : CATEGORY_LABELS[item.category] || item.category || "Failed build";
        const detail = [item.summary || "No summary", item.branch].filter(Boolean).join(" · ");
        return (
          <li key={item.id}>
            <button type="button" className="activity-row simple-incident" onClick={() => onOpenTriage(item.id)}>
              <span className="activity-main simple-incident-main">
                <span className="activity-title">{title}</span>
                <span className="activity-detail" title={detail}>{item.summary || "No summary"}</span>
              </span>
              <span className={"pill " + st.tone}>{st.label}</span>
              <span className="activity-time">{fmtTime(item.created_at)}</span>
              <span className="simple-chevron" aria-hidden="true">›</span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

export default function OverviewPage({
  workspaceName,
  opaUp,
  health,
  roi,
  guardStatus,
  recent,
  activity,
  onNavigate,
  onOpenTriage,
  onStartTriage,
}) {
  const freeOnly = guardStatus?.settings?.enforce_free_tier_only;
  const spend = roi ? Number(roi.total_cost_usd || 0) : 0;
  const breakerOpen = Boolean(guardStatus?.circuit_breaker_open);
  const waiting = recent.filter(
    (item) => !item.decision && !item.has_draft_pr && !item.injection_detected && item.verification === "passed",
  ).length;
  const stats = [
    { label: "Builds checked", value: roi ? roi.total_triages : "—" },
    { label: recent.length >= 12 ? "Need approval (latest 12)" : "Need your approval", value: waiting },
    { label: "Approved fixes", value: roi ? roi.approved_count : "—" },
  ];
  const details = [
    {
      label: "Fix acceptance rate",
      value: roi ? roi.acceptance_rate_pct + "%" : "—",
      note: roi ? roi.approved_count + " approved · " + roi.rejected_count + " rejected" : "—",
    },
    {
      label: "Fixes that kept working",
      value: roi ? roi.fix_held_rate_pct + "%" : "—",
      note: roi ? roi.fix_held_count + " kept working · " + roi.re_failed_count + " failed again on main" : "Fixes still working on main",
    },
    {
      label: "Average time to fix",
      value: roi ? roi.avg_mttr_seconds + "s" : "—",
      note: "Time to a verified fix",
    },
    {
      label: "Estimated time saved",
      value: roi ? "~" + roi.estimated_hours_saved + "h" : "—",
      note: roi
        ? "Estimate only: " + (roi.hours_saved_formula || "approved_count * 0.35h + flaky_suppressed_count * 0.15h")
        : "Estimate only",
    },
    {
      label: "Total spend",
      value: "$" + spend.toFixed(2),
      note: Number(roi?.total_tokens || 0).toLocaleString() + " tokens · " + (freeOnly === false ? "free-tier enforcement off" : "free tier"),
    },
  ];
  const durations = activity.map((r) => r.triage_duration_sec).filter((v) => v != null).map(Number);

  return (
    <div className="simple-overview">
      {((health && !opaUp) || breakerOpen || freeOnly === false) ? (
        <div className="simple-warnings" role="status">
          {health && !opaUp ? <span className="pill bad">Safety checks unavailable — fixes cannot be approved</span> : null}
          {breakerOpen ? <span className="pill bad">Checks paused — an owner must resume them in Safety rules</span> : null}
          {freeOnly === false ? <span className="pill warn">Free-tier only setting is off</span> : null}
        </div>
      ) : null}

      <section className="simple-hero" aria-labelledby="simple-title">
        <div className="page-head simple-head">
          <div>
            <h1 id="simple-title">Fix failed builds</h1>
            <p>GuardOps finds the problem and tests a fix. You decide what happens next.</p>
          </div>
          <button type="button" className="ops-btn primary big simple-primary" onClick={onStartTriage || (() => onNavigate("triage"))}>
            Fix a failed build <span aria-hidden="true">→</span>
          </button>
        </div>
        <ol className="simple-flow" aria-label="How GuardOps works">
          {FLOW.map((step, i) => (
            <li key={step.title}>
              <span className="simple-step-num" aria-hidden="true">{i + 1}</span>
              <span className="simple-step-text">
                <strong>{step.title}</strong>
                <span>{step.note}</span>
              </span>
              {i < FLOW.length - 1 ? <span className="simple-arrow" aria-hidden="true">→</span> : null}
            </li>
          ))}
        </ol>
      </section>

      <section className="simple-stats" aria-label="Summary" aria-busy={!roi}>
        {stats.map((s) => (
          <div className="simple-stat" key={s.label}>
            <strong>{s.value}</strong>
            <span>{s.label}</span>
          </div>
        ))}
      </section>

      <section className="ops-panel simple-recent" aria-labelledby="simple-recent-title">
        <div className="simple-recent-head">
          <h2 id="simple-recent-title">Recent incidents</h2>
          <span className="muted">Select one to view details</span>
        </div>
        {recent.length ? (
          <IncidentList items={recent.slice(0, 4)} onOpenTriage={onOpenTriage} />
        ) : (
          <div className="simple-empty">
            <strong>No incidents yet</strong>
            <p className="muted">Choose “Fix a failed build” to try an example or add your own error log.</p>
          </div>
        )}
        {recent.length > 4 ? (
          <details className="simple-earlier">
            <summary>Show earlier incidents ({recent.length - 4})</summary>
            <IncidentList items={recent.slice(4)} onOpenTriage={onOpenTriage} />
          </details>
        ) : null}
      </section>

      <div className="simple-secondary">
        <details className="simple-disclosure">
          <summary>Getting started guide</summary>
          <div className="simple-disclosure-body">
            <GettingStarted recent={recent} onNavigate={onNavigate} />
          </div>
        </details>

        <details className="simple-disclosure">
          <summary>More details and tools</summary>
          <div className="simple-disclosure-body">
            <div className="simple-detail-grid">
              {details.map((item) => (
                <div key={item.label}>
                  <span className="muted">{item.label}</span>
                  <strong>{item.value}</strong>
                  <span className="muted">{item.note}</span>
                </div>
              ))}
            </div>
            <div className="simple-system">
              {workspaceName ? <span>Workspace: {workspaceName}</span> : null}
              <span>OPA safety checks: {opaUp ? "active" : health?.opa || "checking"}</span>
              {roi ? <span>{roi.flaky_suppressed_count} repeated flaky-test alerts ignored</span> : null}
              {activity.length ? (
                <span>
                  {activity.length} measured run(s)
                  {durations.length ? ", average " + (durations.reduce((a, b) => a + b, 0) / durations.length).toFixed(3) + "s" : ""}
                </span>
              ) : null}
            </div>
            {recent.length ? (
              <details className="simple-earlier">
                <summary>Incident branches</summary>
                <ul className="simple-branches">
                  {recent.map((item) => (
                    <li key={item.id}>
                      <button type="button" className="gs-link" onClick={() => onOpenTriage(item.id)}>
                        {item.repo || "Repository"} · {item.branch || "No branch"} · {fmtTime(item.created_at)}
                      </button>
                    </li>
                  ))}
                </ul>
              </details>
            ) : null}
            <div className="simple-tools">
              <button type="button" className="ops-btn" onClick={() => onNavigate("webhooks")}>Test automatic alerts</button>
              <button type="button" className="ops-btn" onClick={() => onNavigate("policies")}>Safety rules</button>
            </div>
          </div>
        </details>
      </div>
    </div>
  );
}
