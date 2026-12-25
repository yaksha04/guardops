import { useEffect, useState } from "react";
import {
  approveTriage,
  getActivity,
  getGithubManifest,
  getHealth,
  getIntegrationsStatus,
  getSamples,
  getTriage,
  getWebhookEvents,
  logout,
  runTriage,
  simulateSlackAction,
  simulateWebhook,
} from "../api.js";
import ResultPanel from "./ResultPanel.jsx";
import GuardrailsPanel from "./GuardrailsPanel.jsx";
import WorkspacePanel from "./WorkspacePanel.jsx";

const EMPTY_FORM = {
  logs: "",
  branch: "fix/local",
  requirements_txt: "",
  dockerfile: "",
  manifest: "",
  workflow: "",
  commit_sha: "",
  commit_message: "",
};

export default function Dashboard({ session, onLogout, onHome }) {
  const [csrf, setCsrf] = useState(session.csrf);
  const [samples, setSamples] = useState([]);
  const [activity, setActivity] = useState([]);
  const [health, setHealth] = useState(null);
  const [webhookData, setWebhookData] = useState({ config: null, events: [] });
  const [integrations, setIntegrations] = useState(null);
  const [ghManifest, setGhManifest] = useState(null);
  const [showGhSetup, setShowGhSetup] = useState(false);
  const [showSlackSetup, setShowSlackSetup] = useState(false);
  const [installNotice, setInstallNotice] = useState("");
  const [form, setForm] = useState(EMPTY_FORM);
  const [triage, setTriage] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");

  useEffect(() => {
    getSamples().then(setSamples).catch((err) => setError(err.message));
    refreshSide();

    const params = new URLSearchParams(window.location.search);
    const linkedTriageId = params.get("triage");
    if (linkedTriageId) {
      loadTriageById(linkedTriageId);
    }
    const installed = params.get("installed");
    if (installed === "github") {
      setInstallNotice("GitHub App installation saved.");
    } else if (installed === "slack") {
      setInstallNotice("Slack workspace connected.");
    }
  }, []);

  function refreshSide() {
    getHealth().then(setHealth).catch(() => setHealth({ opa: "unreachable" }));
    getActivity().then(setActivity).catch(() => setActivity([]));
    getWebhookEvents()
      .then(setWebhookData)
      .catch(() => setWebhookData({ config: null, events: [] }));
    getIntegrationsStatus()
      .then(setIntegrations)
      .catch(() => setIntegrations(null));
  }

  function update(field, value) {
    setForm((current) => ({ ...current, [field]: value }));
  }

  async function loadTriageById(triageId) {
    setBusy(`load:${triageId}`);
    setError("");
    try {
      const loaded = await getTriage(triageId);
      setTriage(loaded);
      setTimeout(() => jump("result"), 50);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  }

  async function triggerSimulatedWebhook() {
    setBusy("simulate-webhook");
    setError("");
    try {
      const res = await simulateWebhook(csrf, { scenario: "missing-requests" });
      if (res.triage) {
        setTriage(res.triage);
      }
      refreshSide();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  }

  async function submitSample(sampleId) {
    setBusy(sampleId);
    setError("");
    try {
      setTriage(await runTriage(csrf, { sample_id: sampleId }));
      refreshSide();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  }

  async function submitPaste(event) {
    event.preventDefault();
    setBusy("paste");
    setError("");
    try {
      setTriage(await runTriage(csrf, form));
      refreshSide();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  }

  async function approve() {
    if (!triage) return;
    setBusy("approve");
    setError("");
    try {
      const result = await approveTriage(csrf, triage.id);
      setTriage(result.triage || triage);
      refreshSide();
    } catch (err) {
      setError(err.data?.reasons ? `Draft PR denied: ${err.data.reasons.join(", ")}` : err.message);
      if (err.data?.triage) setTriage(err.data.triage);
    } finally {
      setBusy("");
    }
  }

  async function handleSlackAction(action) {
    if (!triage) return;
    setBusy(`slack-${action}`);
    setError("");
    try {
      const result = await simulateSlackAction(csrf, triage.id, action);
      if (result.triage) setTriage(result.triage);
      refreshSide();
    } catch (err) {
      if (err.data?.triage) setTriage(err.data.triage);
      setError(
        err.data?.reasons?.length
          ? `Slack action denied by OPA: ${err.data.reasons.join(", ")}`
          : err.message
      );
      refreshSide();
    } finally {
      setBusy("");
    }
  }

  async function toggleGithubSetup() {
    if (integrations?.github?.configured) {
      window.open(integrations.github.install_url, "_blank", "noopener,noreferrer");
      return;
    }
    const next = !showGhSetup;
    setShowGhSetup(next);
    if (next && !ghManifest) {
      getGithubManifest().then(setGhManifest).catch(() => {});
    }
  }

  function handleSlackInstallClick() {
    if (integrations?.slack?.configured) {
      window.open(integrations.slack.install_url, "_blank", "noopener,noreferrer");
      return;
    }
    setShowSlackSetup((prev) => !prev);
  }

  async function signOut() {
    await logout(csrf).catch(() => {});
    setCsrf("");
    onLogout();
  }

  const opaUp = health?.opa === "reachable";
  const durations = activity.map((row) => row.triage_duration_sec).filter((value) => value != null).map(Number);
  const avgDuration = durations.length ? durations.reduce((sum, value) => sum + value, 0) / durations.length : null;
  const whConfig = webhookData.config;
  const whEvents = webhookData.events || [];

  function jump(id) {
    document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function statusTone(status) {
    if (status === "triaged") return "good";
    if (status === "blocked" || status === "failed") return "bad";
    return "wait";
  }

  function formatSlackStatus(ev) {
    if (ev.slack_notified) return "sent";
    if (ev.slack_status === "webhook_not_configured") return "not configured";
    return ev.slack_status || "—";
  }

  return (
    <div className="ops">
      <aside className="ops-sidebar">
        <div className="ops-brand">
          <span className="ops-brand-mark" aria-hidden="true">G</span>
          <div>
            <strong>GuardOps</strong>
            <span>CI/CD triage</span>
          </div>
        </div>
        <nav className="ops-nav" aria-label="Dashboard sections">
          <p className="ops-nav-label">Dashboards</p>
          <button type="button" className="ops-nav-item active" onClick={() => jump("overview")}>Overview</button>
          <button type="button" className="ops-nav-item" onClick={() => jump("integrations")}>Integrations</button>
          <button type="button" className="ops-nav-item" onClick={() => jump("webhooks")}>CI Auto-Trigger</button>
          <button type="button" className="ops-nav-item" onClick={() => jump("guardrails")}>Guardrails &amp; ROI</button>
          <button type="button" className="ops-nav-item" onClick={() => jump("explore")}>Explore a log</button>
          <button type="button" className="ops-nav-item" onClick={() => jump("result")}>Triage result</button>
          <button type="button" className="ops-nav-item" onClick={() => jump("activity")}>Recent triages</button>
          <p className="ops-nav-label">Samples</p>
          {samples.map((sample) => (
            <button
              key={sample.id}
              type="button"
              className="ops-nav-item sample"
              onClick={() => submitSample(sample.id)}
              disabled={Boolean(busy)}
            >
              <span className={`ops-dot ${busy === sample.id ? "wait" : ""}`} aria-hidden="true" />
              {busy === sample.id ? "Triaging…" : sample.title}
            </button>
          ))}
        </nav>
        <div className="ops-sidebar-foot">
          <span className={`ops-status ${opaUp ? "good" : "bad"}`}>
            <span className="ops-dot" aria-hidden="true" />
            Policy engine {health?.opa || "checking"}
          </span>
        </div>
      </aside>

      <div className="ops-main">
        <header className="ops-topbar">
          <div className="ops-crumbs">
            <span>GuardOps</span>
            <span className="sep">/</span>
            <strong>Incident desk</strong>
          </div>
          <div className="ops-top-actions">
            <span className="ops-chip">Data source: local SQLite</span>
            <span className={`ops-chip ${opaUp ? "good" : "bad"}`}>OPA {health?.opa || "checking"}</span>
            <span className="ops-chip user">{session.user}</span>
            {onHome ? (
              <button className="ops-btn" type="button" onClick={onHome}>Home</button>
            ) : null}
            <button className="ops-btn" type="button" onClick={refreshSide}>Refresh</button>
            <button className="ops-btn primary" type="button" onClick={signOut}>Sign out</button>
          </div>
        </header>

        <div className="ops-content">
          <section id="overview" className="ops-stats" aria-label="Overview">
            <Stat label="Policy engine (OPA)" value={health?.opa || "checking"} tone={opaUp ? "good" : "bad"} note="Fail-closed gateway" />
            <Stat label="Recent triages" value={String(activity.length)} note="Last runs stored in this database" />
            <Stat
              label="Avg triage duration"
              value={avgDuration == null ? "—" : `${avgDuration.toFixed(3)}s`}
              note={durations.length ? `Measured over ${durations.length} stored run(s)` : "No measured runs yet"}
            />
            <Stat
              label="Current triage"
              value={triage ? (triage.draft_pr ? "draft opened" : triage.sandbox.passed ? "sandbox passed" : "blocked") : "none"}
              tone={triage ? (triage.sandbox.passed ? "good" : "bad") : ""}
              note={triage ? triage.root_cause.category : "Run a sample or paste a log"}
            />
          </section>


          {installNotice ? (
            <p className="ops-install-notice" role="status">{installNotice}</p>
          ) : null}

          <section id="integrations" className="ops-panel" aria-label="One-Click Integrations">
            <div className="ops-panel-head">
              <div>
                <h2>One-Click Integrations (GitHub App &amp; Slack)</h2>
                <span className="ops-panel-meta">
                  Replace manual tokens and webhook pastes with OAuth app installs and interactive Slack Approve/Reject cards.
                </span>
              </div>
            </div>

            <div className="ops-integrations-grid">
              <div className="ops-int-card">
                <div className="ops-int-head">
                  <div>
                    <h3>GitHub App</h3>
                    <p className="muted">Scoped installation tokens + automatic <code>workflow_run</code> CI failure triggers.</p>
                  </div>
                  <span
                    className={`ops-chip ${
                      (integrations?.github?.installations?.length || 0) > 0 || integrations?.github?.configured
                        ? "good"
                        : ""
                    }`}
                  >
                    {(integrations?.github?.installations?.length || 0) > 0
                      ? `Connected (${integrations.github.installations.length})`
                      : integrations?.github?.configured
                        ? "Connected"
                        : "Setup Ready"}
                  </span>
                </div>
                <div className="ops-int-meta">
                  <span className="ops-chip">
                    Installations: <strong>{integrations?.github?.installations?.length || 0}</strong>
                  </span>
                  <span className="ops-chip">
                    Manifest: <code>/api/integrations/github/manifest</code>
                  </span>
                </div>
                <div className="ops-int-actions">
                  <button className="ops-btn primary" type="button" onClick={toggleGithubSetup}>
                    {integrations?.github?.configured
                      ? "Install GitHub App"
                      : showGhSetup
                        ? "Hide App Manifest & Setup"
                        : "Install GitHub App"}
                  </button>
                </div>
                {showGhSetup ? (
                  <div className="ops-int-drawer">
                    <p className="muted">
                      Set <code>GITHUB_APP_ID</code>, <code>GITHUB_APP_SLUG</code>, and <code>GITHUB_APP_PRIVATE_KEY</code> on your host to enable 1-click redirects. Ready-to-use manifest JSON:
                    </p>
                    <pre className="ops-int-pre">
                      {ghManifest ? JSON.stringify(ghManifest, null, 2) : "Loading manifest…"}
                    </pre>
                  </div>
                ) : null}
              </div>

              <div className="ops-int-card">
                <div className="ops-int-head">
                  <div>
                    <h3>Slack App</h3>
                    <p className="muted">Interactive Block Kit triage cards with <strong>Approve &amp; Open Draft PR</strong> / <strong>Reject</strong> buttons.</p>
                  </div>
                  <span
                    className={`ops-chip ${
                      (integrations?.slack?.installations?.length || 0) > 0 || integrations?.slack?.configured
                        ? "good"
                        : ""
                    }`}
                  >
                    {(integrations?.slack?.installations?.length || 0) > 0
                      ? `Connected (${integrations.slack.installations.length})`
                      : integrations?.slack?.configured
                        ? "Connected"
                        : "Setup Ready"}
                  </span>
                </div>
                <div className="ops-int-meta">
                  <span className="ops-chip">
                    Workspaces: <strong>{integrations?.slack?.installations?.length || 0}</strong>
                  </span>
                  <span className={`ops-chip ${integrations?.slack?.signing_configured ? "good" : ""}`}>
                    {integrations?.slack?.signing_configured ? "Slack HMAC active" : "HMAC fail-closed (503)"}
                  </span>
                </div>
                <div className="ops-int-actions">
                  <button className="ops-btn primary" type="button" onClick={handleSlackInstallClick}>
                    {integrations?.slack?.configured
                      ? "Add to Slack"
                      : showSlackSetup
                        ? "Hide Slack Setup"
                        : "Add to Slack"}
                  </button>
                </div>
                {showSlackSetup ? (
                  <div className="ops-int-drawer">
                    <ol className="ops-int-steps">
                      <li>Create a Slack App with OAuth scopes <code>chat:write</code> and <code>incoming-webhook</code>.</li>
                      <li>Enable <strong>Interactivity &amp; Shortcuts</strong> and set Request URL to <code>POST /api/integrations/slack/actions</code>.</li>
                      <li>Set <code>SLACK_CLIENT_ID</code>, <code>SLACK_CLIENT_SECRET</code>, and <code>SLACK_SIGNING_SECRET</code> on your GuardOps host.</li>
                    </ol>
                  </div>
                ) : null}
              </div>
            </div>
          </section>

          <section id="webhooks" className="ops-panel" aria-label="CI Auto-Trigger">
            <div className="ops-panel-head ops-webhook-head">
              <div>
                <h2>CI Auto-Trigger (GitHub Webhook)</h2>
                <span className="ops-panel-meta">
                  Auto-triages failed <code>workflow_run</code> builds in the background, verifies fixes in sandbox, and alerts Slack — never opens a PR without your click.
                </span>
              </div>
              <button
                className="ops-btn primary"
                type="button"
                onClick={triggerSimulatedWebhook}
                disabled={Boolean(busy)}
              >
                {busy === "simulate-webhook" ? "Simulating…" : "Simulate Failed CI Webhook"}
              </button>
            </div>

            <div className="ops-webhook-status">
              <span className="ops-chip">
                Endpoint: <code>POST {whConfig?.endpoint_path || "/api/webhooks/github"}</code>
              </span>
              <span
                className={`ops-chip ${
                  whConfig?.secret_configured ? "good" : whConfig?.fail_closed ? "bad" : ""
                }`}
              >
                {whConfig?.secret_configured
                  ? "HMAC-SHA256 active"
                  : whConfig?.fail_closed
                    ? "Fail-closed (secret unset)"
                    : "Local dev (secret unset)"}
              </span>
              <span className={`ops-chip ${whConfig?.slack_configured ? "good" : ""}`}>
                {whConfig?.slack_configured ? "Slack alerts active" : "Slack not configured"}
              </span>
            </div>

            {whEvents.length === 0 ? (
              <p className="muted">
                No CI webhook deliveries yet. Point a GitHub repository webhook (<code>workflow_run</code>) to{" "}
                <code>/api/webhooks/github</code>, or click <strong>Simulate Failed CI Webhook</strong> above.
              </p>
            ) : (
              <div className="ops-table-wrap">
                <table className="ops-table">
                  <thead>
                    <tr>
                      <th>Repo &amp; Workflow</th>
                      <th>Branch</th>
                      <th>Status</th>
                      <th>Slack</th>
                      <th>Time (UTC)</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {whEvents.map((ev) => (
                      <tr key={ev.id}>
                        <td>
                          <strong>{ev.repo}</strong>
                          <div className="muted">
                            {ev.workflow_name} {ev.simulated ? "(simulated)" : ""}
                          </div>
                        </td>
                        <td className="num">{ev.branch}</td>
                        <td>
                          <span className={`ops-badge ${statusTone(ev.status)}`}>{ev.status}</span>
                        </td>
                        <td className="num">{formatSlackStatus(ev)}</td>
                        <td className="num">{ev.created_at}</td>
                        <td>
                          {ev.triage_id ? (
                            <button
                              type="button"
                              className="ops-btn"
                              disabled={Boolean(busy)}
                              onClick={() => loadTriageById(ev.triage_id)}
                            >
                              {busy === `load:${ev.triage_id}` ? "Loading…" : "Review & Approve"}
                            </button>
                          ) : (
                            <span className="muted">{ev.reason || "—"}</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <WorkspacePanel csrf={csrf} />
          <GuardrailsPanel
            csrf={csrf}
            onTriageCreated={(nextTriage) => {
              setTriage(nextTriage);
              refreshSide();
            }}
          />

          <div className="ops-grid">
            <section id="explore" className="ops-panel">
              <div className="ops-panel-head">
                <h2>Explore a log</h2>
                <span className="ops-panel-meta">Paste a failed build log and the files it names</span>
              </div>
              <form onSubmit={submitPaste}>
                <div className="form-grid">
                  <Field label="Branch" value={form.branch} onChange={(value) => update("branch", value)} />
                  <Field label="Commit SHA" value={form.commit_sha} onChange={(value) => update("commit_sha", value)} />
                  <Field label="Commit message" value={form.commit_message} onChange={(value) => update("commit_message", value)} wide />
                  <Area label="Build log" value={form.logs} onChange={(value) => update("logs", value)} wide />
                  <Area label="requirements.txt" value={form.requirements_txt} onChange={(value) => update("requirements_txt", value)} />
                  <Area label="Dockerfile" value={form.dockerfile} onChange={(value) => update("dockerfile", value)} />
                  <Area label="k8s/deployment.yaml" value={form.manifest} onChange={(value) => update("manifest", value)} />
                  <Area label="Workflow YAML" value={form.workflow} onChange={(value) => update("workflow", value)} />
                </div>
                <button className="ops-btn primary" type="submit" disabled={Boolean(busy)}>
                  {busy === "paste" ? "Triaging" : "Triage this log"}
                </button>
              </form>
            </section>

            <section id="activity" className="ops-panel">
              <div className="ops-panel-head">
                <h2>Recent triages</h2>
                <span className="ops-panel-meta">{activity.length} row(s)</span>
              </div>
              {activity.length === 0 ? <p className="muted">No measured runs in this database yet.</p> : null}
              {activity.length ? (
                <table className="ops-table">
                  <thead>
                    <tr>
                      <th>Status</th>
                      <th>Detail</th>
                      <th>Duration</th>
                      <th>Latency</th>
                    </tr>
                  </thead>
                  <tbody>
                    {activity.map((row) => (
                      <tr key={row.id}>
                        <td>
                          <span className={`ops-badge ${row.error_count ? "bad" : "good"}`}>
                            {row.error_count ? `${row.error_count} error(s)` : "ok"}
                          </span>
                        </td>
                        <td>{row.detail || row.kind}</td>
                        <td className="num">
                          {row.triage_duration_sec == null ? "unset" : `${Number(row.triage_duration_sec).toFixed(3)}s`}
                        </td>
                        <td className="num">{row.latency_ms == null ? "—" : `${row.latency_ms} ms`}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : null}

              <div className="ops-panel-head sub">
                <h2>Sample incidents</h2>
              </div>
              <div className="ops-sample-list">
                {samples.map((sample) => (
                  <button
                    key={sample.id}
                    className="ops-btn block"
                    type="button"
                    onClick={() => submitSample(sample.id)}
                    disabled={Boolean(busy)}
                  >
                    {busy === sample.id ? "Triaging…" : sample.title}
                  </button>
                ))}
              </div>
            </section>
          </div>

          {error ? <p className="alert">{error}</p> : null}
          <div id="result">
            <ResultPanel triage={triage} busy={busy === "approve"} slackBusy={busy === "slack-approve" || busy === "slack-reject"} onApprove={approve} onSlackAction={handleSlackAction} />
          </div>
        </div>
      </div>
    </div>
  );
}

function Stat({ label, value, note, tone = "" }) {
  return (
    <div className={`ops-stat ${tone}`}>
      <span className="ops-stat-label">{label}</span>
      <strong className="ops-stat-value">{value}</strong>
      {note ? <span className="ops-stat-note">{note}</span> : null}
    </div>
  );
}

function Field({ label, value, onChange, wide = false }) {
  return (
    <label className={wide ? "wide" : ""}>
      {label}
      <input className="ops-input" value={value} onChange={(event) => onChange(event.target.value)} />
    </label>
  );
}

function Area({ label, value, onChange, wide = false }) {
  return (
    <label className={wide ? "wide" : ""}>
      {label}
      <textarea className="ops-input" value={value} onChange={(event) => onChange(event.target.value)} />
    </label>
  );
}
