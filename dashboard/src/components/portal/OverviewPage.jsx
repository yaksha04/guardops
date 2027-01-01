import GettingStarted from "./GettingStarted.jsx";

function fmtTime(value) {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

function triageStatus(item) {
  if (item.decision === "rejected") return { label: "Rejected", tone: "bad" };
  if (item.has_draft_pr || item.decision === "approved") return { label: "Draft PR opened", tone: "good" };
  if (item.injection_detected) return { label: "Blocked", tone: "bad" };
  return { label: "Awaiting approval", tone: "warn" };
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
}) {
  const freeOnly = guardStatus?.settings?.enforce_free_tier_only;
  const spend = roi ? Number(roi.total_cost_usd || 0) : 0;
  const kpis = [
    {
      label: "Fix Acceptance Rate",
      value: roi ? `${roi.acceptance_rate_pct}%` : "—",
      note: roi ? `${roi.approved_count} approved · ${roi.rejected_count} rejected` : "Loading…",
    },
    {
      label: "Fix-Held Rate",
      value: roi ? `${roi.fix_held_rate_pct}%` : "—",
      note: roi ? `${roi.fix_held_count} held · ${roi.re_failed_count} re-failed on main` : "Fixes still green on main",
    },
    {
      label: "Avg MTTR",
      value: roi ? `${roi.avg_mttr_seconds}s` : "—",
      note: roi ? `Est. ~${roi.estimated_hours_saved}h saved (estimate: ${roi.hours_saved_formula || "approved_count * 0.35h + flaky_suppressed_count * 0.15h"})` : "Time to a verified fix",
    },
    {
      label: "Total Spend",
      value: `$${spend.toFixed(2)}`,
      note: roi ? `${Number(roi.total_tokens || 0).toLocaleString()} tokens · free tier` : "Free tier",
    },
  ];
  const actions = [
    { title: "Diagnose a Failed Build", text: "Pick a sample incident or paste a CI log. See the cause, the fix, and proof it works.", to: "triage", cta: "Open Incident Triage" },
    { title: "Test a Webhook", text: "Send a test event from GitHub, GitLab, Sentry or Alertmanager and watch it get checked.", to: "webhooks", cta: "Open CI & Webhooks" },
    { title: "Edit Safety Rules", text: "Choose protected branches and files, set confidence, budgets and flaky-test quarantine.", to: "policies", cta: "Open Policies & Guardrails" },
  ];
  const breakerOpen = Boolean(guardStatus?.circuit_breaker_open);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Welcome{workspaceName ? `, ${workspaceName}` : ""}</h1>
          <p>Here is how your CI fixes are doing. Nothing opens a pull request until a person approves it.</p>
        </div>
        <div className="page-head-pills">
          <span className={`pill ${opaUp ? "good" : "bad"}`}>
            <span className="pill-dot" aria-hidden="true" />
            OPA Policy Engine: {opaUp ? "Active" : health?.opa || "checking"}
          </span>
          <span className="pill info">
            {freeOnly === false ? "Free-tier enforcement: off" : "Free Tier"}: ${spend.toFixed(2)}
          </span>
          {breakerOpen ? <span className="pill bad">Circuit breaker: paused</span> : null}
        </div>
      </div>

      <GettingStarted recent={recent} onNavigate={onNavigate} />

      <section className="kpi-grid" aria-label="Results" aria-busy={!roi}>
        {kpis.map((k) => (
          <div key={k.label} className="kpi-card">
            <span className="kpi-label">{k.label}</span>
            <span className="kpi-value">{k.value}</span>
            <span className="kpi-note" aria-live="polite">{k.note}</span>
          </div>
        ))}
      </section>

      <section className="quick-grid" aria-label="Quick actions">
        {actions.map((a) => (
          <div key={a.title} className="quick-card">
            <h3>{a.title}</h3>
            <p>{a.text}</p>
            <button type="button" className="ops-btn primary" onClick={() => onNavigate(a.to)}>{a.cta}</button>
          </div>
        ))}
      </section>

      <section className="ops-panel" aria-label="Recent activity">
        <div className="ops-panel-head">
          <div>
            <h2>Recent Activity</h2>
            <span className="ops-panel-meta">Latest triages in this GuardOps database. Click one to open it in Incident Triage.</span>
          </div>
          {roi ? <span className="pill">{roi.total_triages} triage(s) · {roi.flaky_suppressed_count} flaky duplicate(s) suppressed</span> : null}
        </div>
        {recent.length ? (
          <ul className="activity-list">
            {recent.map((item) => {
              const st = triageStatus(item);
              return (
                <li key={item.id}>
                  <button type="button" className="activity-row" onClick={() => onOpenTriage(item.id)}>
                    <span className="activity-main">
                      <span className="activity-title">{item.category}</span>
                      <span className="activity-detail">
                        {item.summary || "No summary"}
                        {item.branch ? ` · ${item.branch}` : ""}
                      </span>
                    </span>
                    <span className={`pill ${st.tone}`}>{st.label}</span>
                    <span className="activity-time">{fmtTime(item.created_at)}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="muted">No triages yet. Start with “Diagnose a Failed Build”.</p>
        )}
        {activity.length ? (
          <p className="muted" style={{ marginTop: 14, marginBottom: 0 }}>
            {activity.length} measured triage run(s) recorded
            {(() => {
              const ds = activity.map((r) => r.triage_duration_sec).filter((v) => v != null).map(Number);
              return ds.length ? ` · average duration ${(ds.reduce((a, b) => a + b, 0) / ds.length).toFixed(3)}s` : "";
            })()}
            .
          </p>
        ) : null}
      </section>
    </>
  );
}
