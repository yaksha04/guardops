import GettingStarted from "./GettingStarted.jsx";
import Icon from "../Icon.jsx";
import "./overview.css";

function fmtTime(value) {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

function fmtDate(value) {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function undecided(item) {
  return !item.decision && !item.has_draft_pr && !item.injection_detected;
}

function readyForApproval(item) {
  return undecided(item) && item.verification === "passed";
}

function triageStatus(item) {
  if (item.decision === "rejected") return { label: "Rejected", tone: "neutral", icon: "blocked" };
  if (item.has_draft_pr || item.decision === "approved") return { label: "Draft PR", tone: "good", icon: "check" };
  if (item.injection_detected) return { label: "Blocked for safety", tone: "bad", icon: "policies" };
  if (readyForApproval(item)) return { label: "Needs approval", tone: "warn", icon: "alert" };
  return { label: "Needs review", tone: "warn", icon: "alert" };
}

const CATEGORY_LABELS = {
  kubernetes: "Kubernetes error",
  docker: "Docker error",
  github_actions: "GitHub Actions error",
  dependency: "Missing package",
  config: "Configuration error",
  permissions: "Permission denied",
  resource: "Resource limit",
  test: "Failed test",
  unknown: "Failed build",
};

function incidentName(item) {
  if (item.injection_detected) return "Unsafe build log";
  const s = String(item.summary || "");
  if (/\bOOM(?:Killed)?\b|out of memory|memory limit/i.test(s)) return "Out of memory";
  if (item.category === "dependency") {
    const match = s.match(/^Add ([a-zA-Z0-9_.@/-]{1,32}) to (?:requirements\.txt|package\.json)/);
    return match ? "Missing package: " + match[1] : "Missing package";
  }
  if (/disk (?:is )?full|no space left/i.test(s)) return "Disk full";
  if (item.category === "config" && /tab/i.test(s)) return "YAML indentation error";
  if (item.category === "github_actions" && /checkout/i.test(s)) return "Checkout step error";
  if (/imagepullbackoff|failed to pull|pull.*image/i.test(s)) return "Image download failed";
  return CATEGORY_LABELS[item.category] || item.category || "Failed build";
}

function incidentIcon(item) {
  if (item.injection_detected) return "policies";
  if (/\bOOM(?:Killed)?\b|out of memory|memory limit/i.test(item.summary || "")) return "memory";
  if (item.category === "dependency" || item.category === "docker") return "package";
  return "file";
}

function incidentDescription(item) {
  if (item.injection_detected) return "The log contains instructions trying to control GuardOps.";
  if (item.has_fix === false) return item.summary || "No automatic fix was proposed.";
  const s = String(item.fix_summary || item.summary || "").trim();
  if (!s) return "Open this incident to see details.";
  const memory = s.match(/^Raise the container memory limit .* to (\d+(?:\.\d+)?\s*(?:Mi|Gi|MB|GB|M|G))\b/i);
  if (memory) {
    const value = memory[1].replace(/Mi$/, " MiB").replace(/Gi$/, " GiB");
    return "Proposed fix: Increase memory limit to " + value;
  }
  const dep = s.match(/^Add ([a-zA-Z0-9_.@/-]{1,40}) to (requirements\.txt|package\.json)\b/);
  if (dep) {
    const file = dep[2] === "requirements.txt" ? "Python packages" : "JavaScript packages";
    return "Proposed fix: Add " + dep[1] + " to the " + file;
  }
  const first = s.split(/(?<=[.!?])\s+/)[0];
  return item.has_fix ? "Proposed fix: " + first : first;
}

function verificationLabel(item) {
  if (item.verification === "passed") {
    return {
      label: item.tests_ran && item.sandbox_passed ? "Fix tested: passed" : "Fix checks: passed",
      tone: "good",
      icon: "check",
    };
  }
  if (item.verification === "failed") return { label: "Fix checks: failed", tone: "bad", icon: "blocked" };
  return { label: "Fix not checked yet", tone: "neutral", icon: "alert" };
}

function IncidentList({ items, onOpenTriage, priority = false }) {
  return (
    <ul className="v2-list">
      {items.map((item) => {
        const st = triageStatus(item);
        const name = incidentName(item);
        const detail = [item.summary, item.repo, item.branch, fmtTime(item.created_at)].filter(Boolean).join(" · ");
        const content = (
          <>
            <span className={"v2-item-icon " + (priority ? "priority" : st.tone)}>
              <Icon name={incidentIcon(item)} size={20} />
            </span>
            <span className="v3-item-copy">
              <span className="v2-item-name">{name}</span>
              <span className="v3-description">{incidentDescription(item)}</span>
              {priority ? (
                <span className={"v2-status v3-verification " + verificationLabel(item).tone}>
                  <Icon name={verificationLabel(item).icon} size={15} />
                  <span>{verificationLabel(item).label}</span>
                </span>
              ) : null}
            </span>
          </>
        );
        return (
          <li key={item.id}>
            {priority ? (
              <div className="v2-row v2-priority-row">
                <button type="button" className="v2-item-open" onClick={() => onOpenTriage(item.id)} title={detail}>
                  {content}
                </button>
                <button type="button" className="ops-btn primary v2-review" onClick={() => onOpenTriage(item.id)}
                  aria-label={(readyForApproval(item) ? "Review fix: " : "Review: ") + name}>
                  {readyForApproval(item) ? "Review fix" : "Review"}
                  <Icon name="arrow" size={16} />
                </button>
              </div>
            ) : (
              <button type="button" className="v2-row v2-history-row" onClick={() => onOpenTriage(item.id)} title={detail}>
                {content}
                <span className={"v2-status " + st.tone}>
                  <Icon name={st.icon} size={15} />
                  <span>{st.label}</span>
                </span>
                <span className="v2-date">{fmtDate(item.created_at)}</span>
                <Icon name="chevron" size={16} className="v2-chevron" />
              </button>
            )}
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
  const waiting = recent.filter(readyForApproval).length;
  const priority = [
    ...recent.filter(readyForApproval),
    ...recent.filter((item) => undecided(item) && !readyForApproval(item)),
  ];
  const history = recent.filter((item) => !undecided(item));
  const start = onStartTriage || (() => onNavigate("triage"));
  const details = [
    {
      label: "Builds checked",
      value: roi ? roi.total_triages : "—",
      note: roi ? roi.approved_count + " approved" : "—",
    },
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
    <div className="simple-overview v2-overview">
      {((health && !opaUp) || breakerOpen || freeOnly === false) ? (
        <div className="simple-warnings" role="status">
          {health && !opaUp ? <div className="v2-warning bad"><Icon name="alert" /><span>Safety checks unavailable. You can't approve fixes right now.</span></div> : null}
          {breakerOpen ? (
            <div className="v2-warning bad">
              <Icon name="alert" /><span>Checks are paused. An owner must resume them.</span>
              <button type="button" onClick={() => onNavigate("policies")}>Safety rules</button>
            </div>
          ) : null}
          {freeOnly === false ? <div className="v2-warning warn"><Icon name="alert" /><span>Free-tier protection is off. Usage may incur costs.</span></div> : null}
        </div>
      ) : null}

      <div className="page-head v2-head">
        <div className="v3-heading">
          <h1>Overview</h1>
          <p>GuardOps finds why builds fail and suggests fixes for you to approve.</p>
        </div>
        {recent.length ? (
          <button type="button" className={"ops-btn v2-start " + (priority.length ? "" : "primary")} onClick={start}>
            <Icon name="plus" size={18} /> Fix a build
          </button>
        ) : null}
      </div>

      {priority.length ? (
        <section className="v2-section" aria-labelledby="v2-priority-title">
          <div className="v2-section-head">
            <h2 id="v2-priority-title">{waiting === priority.length ? "Needs your approval" : "Needs your attention"}</h2>
            <span className="v2-count">{priority.length}</span>
          </div>
          <div className="v2-card v2-priority-card">
            <IncidentList items={priority.slice(0, 3)} onOpenTriage={onOpenTriage} priority />
            {priority.length > 3 ? (
              <details className="v2-earlier">
                <summary>Show {priority.length - 3} more</summary>
                <IncidentList items={priority.slice(3)} onOpenTriage={onOpenTriage} priority />
              </details>
            ) : null}
          </div>
        </section>
      ) : null}

      {history.length ? (
        <section className="v2-section" aria-labelledby="v2-history-title">
          <div className="v2-section-head">
            <h2 id="v2-history-title">Recent builds</h2>
          </div>
          <div className="v2-card">
            <IncidentList items={history.slice(0, 4)} onOpenTriage={onOpenTriage} />
            {history.length > 4 ? (
              <details className="v2-earlier">
                <summary>Show {history.length - 4} more</summary>
                <IncidentList items={history.slice(4)} onOpenTriage={onOpenTriage} />
              </details>
            ) : null}
          </div>
        </section>
      ) : null}

      {!recent.length ? (
        <section className="v2-card v2-empty">
          <span className="v2-empty-icon"><Icon name="triage" size={30} /></span>
          <h2>Fix your first failed build</h2>
          <button type="button" className="ops-btn primary v2-start" onClick={start}>
            <Icon name="plus" size={18} /> Fix a build
          </button>
        </section>
      ) : null}

      <div className="simple-secondary">
        <details className="simple-disclosure">
          <summary><Icon name="help" size={16} /> Help</summary>
          <div className="simple-disclosure-body">
            <ol className="v2-help-steps">
              <li>Choose a failed build</li>
              <li>GuardOps finds the cause</li>
              <li>GuardOps tests a fix</li>
              <li>You approve or reject it</li>
              <li>Approval opens a draft PR; nothing is merged</li>
            </ol>
            <GettingStarted recent={recent} onNavigate={onNavigate} />
          </div>
        </details>

        <details className="simple-disclosure">
          <summary><Icon name="details" size={16} /> Details</summary>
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
