import { useState } from "react";
import { simulateMultiWebhook } from "../../api.js";

const SOURCES = [
  { id: "github", name: "GitHub Actions", text: "Starts a triage when a workflow_run build fails. Requests are signature-checked.", endpoint: "POST /api/webhooks/github" },
  { id: "gitlab", name: "GitLab CI", text: "Accepts failed GitLab pipeline events and turns them into the same triage format.", endpoint: "POST /api/webhooks/gitlab" },
  { id: "sentry", name: "Sentry", text: "Accepts Sentry error alerts so production errors follow the same safety checks.", endpoint: "POST /api/webhooks/sentry" },
  { id: "alertmanager", name: "Prometheus Alertmanager", text: "Accepts firing alerts from Alertmanager and routes them through the same checks.", endpoint: "POST /api/webhooks/alertmanager" },
];

function sourceName(ev) {
  const t = String(ev.event_type || "");
  if (t.startsWith("gitlab")) return "GitLab CI";
  if (t.startsWith("sentry")) return "Sentry";
  if (t.startsWith("alertmanager")) return "Prometheus Alertmanager";
  return "GitHub Actions";
}

function statusTone(status) {
  if (status === "triaged") return "good";
  if (status === "blocked" || status === "failed") return "bad";
  return "warn";
}

function slackText(ev) {
  if (ev.slack_notified) return "sent";
  if (ev.slack_status === "webhook_not_configured") return "not configured";
  return ev.slack_status || "—";
}

export default function WebhooksPage({ csrf, webhookData, busy, onSimulateGithub, onRefresh, onReview, onTriageCreated }) {
  const [multiBusy, setMultiBusy] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const config = webhookData?.config;
  const events = webhookData?.events || [];

  async function runMulti(source) {
    setMultiBusy(source);
    setError("");
    setNotice("");
    try {
      const res = await simulateMultiWebhook(csrf, source);
      setNotice(`${SOURCES.find((s) => s.id === source)?.name} test event: ${res.status}. Auto-PR opened: No.`);
      if (res.triage && onTriageCreated) onTriageCreated(res.triage);
      else onRefresh();
    } catch (err) {
      setError(err.data?.reasons?.length ? `${err.message}: ${err.data.reasons.join(", ")}` : err.message);
      onRefresh();
    } finally {
      setMultiBusy("");
    }
  }

  return (
    <>
      <div className="page-head">
        <div>
          <h1>CI &amp; Webhooks</h1>
          <p>When a build fails, GuardOps can diagnose it automatically in the background. It alerts you, but never opens a PR without your approval.</p>
          <p className="page-helper">New here? Click <strong>Run Test Event</strong> on any source to see a delivery arrive. To receive real GitHub events, your GuardOps needs a public HTTPS URL.</p>
        </div>
        <div className="page-head-pills">
          <span className={`pill ${config?.secret_configured ? "good" : "warn"}`}>
            {config?.secret_configured ? "GitHub signature checks active" : config?.fail_closed ? "GitHub webhook fail-closed (secret unset)" : "GitHub secret unset (local dev)"}
          </span>
          <span className={`pill ${config?.slack_configured ? "good" : ""}`}>
            {config?.slack_configured ? "Slack alerts active" : "Slack alerts not configured"}
          </span>
        </div>
      </div>

      {notice ? <p className="ops-notice" role="status">{notice}</p> : null}
      {error ? <p className="alert" role="alert">{error}</p> : null}

      <section className="source-grid" aria-label="Webhook sources">
        {SOURCES.map((s) => {
          const running = s.id === "github" ? busy === "simulate-webhook" : multiBusy === s.id;
          return (
            <div key={s.id} className="source-card">
              <div className="source-head">
                <h3>{s.name}</h3>
                <span className="pill good">Ready</span>
              </div>
              <p>{s.text}</p>
              <span className="endpoint">{s.endpoint}</span>
              <button
                type="button"
                className="ops-btn primary"
                disabled={Boolean(busy) || Boolean(multiBusy)}
                onClick={() => (s.id === "github" ? onSimulateGithub() : runMulti(s.id))}
              >
                {running ? "Running…" : "Run Test Event"}
              </button>
            </div>
          );
        })}
      </section>

      <section className="ops-panel" aria-label="Received webhook events">
        <div className="ops-panel-head">
          <div>
            <h2>Received events</h2>
            <span className="ops-panel-meta">Every event is normalized, scrubbed of secrets, and checked by OPA before it waits for a person.</span>
          </div>
          <span className="pill">{events.length} event(s)</span>
        </div>
        {events.length === 0 ? (
          <p className="muted">No webhook deliveries yet. Click <strong>Run Test Event</strong> on any source above.</p>
        ) : (
          <div className="ops-table-wrap">
            <table className="ops-table">
              <thead>
                <tr>
                  <th scope="col">Source</th>
                  <th scope="col">Repository</th>
                  <th scope="col">Branch</th>
                  <th scope="col">Status</th>
                  <th scope="col">Slack</th>
                  <th scope="col">Auto-PR Opened</th>
                  <th scope="col">Time (UTC)</th>
                  <th scope="col">Action</th>
                </tr>
              </thead>
              <tbody>
                {events.map((ev) => (
                  <tr key={ev.id}>
                    <td>
                      <strong>{sourceName(ev)}</strong>
                      <div className="muted">{ev.workflow_name} {ev.simulated ? "(simulated)" : ""}</div>
                    </td>
                    <td><code>{ev.repo}</code></td>
                    <td><code>{ev.branch}</code></td>
                    <td><span className={`pill ${statusTone(ev.status)}`}>{ev.status}</span></td>
                    <td>{slackText(ev)}</td>
                    <td><span className="pill warn">No — Waiting for Human Approval</span></td>
                    <td>{ev.created_at}</td>
                    <td>
                      {ev.triage_id ? (
                        <button type="button" className="ops-btn" disabled={Boolean(busy)} onClick={() => onReview(ev.triage_id)}>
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
    </>
  );
}
