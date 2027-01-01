import { useEffect, useState } from "react";
import {
  getFlakyTests,
  getGuardrailsRoi,
  getGuardrailsStatus,
  quarantineFlakyTest,
  resetCircuitBreaker,
  simulateMultiWebhook,
  unquarantineFlakyTest,
  updateGuardrailsSettings,
} from "../api.js";

export default function GuardrailsPanel({ csrf, onTriageCreated, sections = null, showKpis = true }) {
  const shows = (name) => !sections || sections.includes(name);
  const [tab, setTab] = useState(sections && sections.length ? sections[0] : "budget");
  const [status, setStatus] = useState(null);
  const [roi, setRoi] = useState(null);
  const [flaky, setFlaky] = useState({ items: [], role: "viewer" });
  const [form, setForm] = useState({
    daily_triage_limit: 50,
    daily_cost_cap_usd: 0.0,
    enforce_free_tier_only: true,
    circuit_breaker_max_failures: 5,
  });
  const [multiResult, setMultiResult] = useState(null);
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  async function refresh() {
    try {
      const [st, r, fl] = await Promise.all([
        getGuardrailsStatus(),
        getGuardrailsRoi(),
        getFlakyTests(),
      ]);
      setStatus(st);
      setRoi(r);
      setFlaky(fl);
      if (st?.settings) {
        setForm({
          daily_triage_limit: st.settings.daily_triage_limit,
          daily_cost_cap_usd: st.settings.daily_cost_cap_usd,
          enforce_free_tier_only: st.settings.enforce_free_tier_only,
          circuit_breaker_max_failures: st.settings.circuit_breaker_max_failures,
        });
      }
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    refresh();
  }, []);

  const isOwner = status?.role === "owner";
  const canApprove = status?.role === "owner" || status?.role === "approver";
  const breakerOpen = Boolean(status?.circuit_breaker_open);

  async function saveSettings(e) {
    e.preventDefault();
    setBusy("save");
    setError("");
    setNotice("");
    try {
      await updateGuardrailsSettings(csrf, {
        daily_triage_limit: Number(form.daily_triage_limit),
        daily_cost_cap_usd: Number(form.daily_cost_cap_usd),
        enforce_free_tier_only: Boolean(form.enforce_free_tier_only),
        circuit_breaker_max_failures: Number(form.circuit_breaker_max_failures),
      });
      setNotice("Workspace guardrail settings saved.");
      await refresh();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  }

  async function handleResetBreaker() {
    setBusy("reset");
    setError("");
    setNotice("");
    try {
      await resetCircuitBreaker(csrf);
      setNotice("Circuit breaker reset. Auto-triage resumed.");
      await refresh();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  }

  async function toggleQuarantine(item) {
    setBusy(`flaky:${item.signature}`);
    setError("");
    setNotice("");
    try {
      if (item.quarantined) {
        await unquarantineFlakyTest(csrf, item.signature);
        setNotice(`Unquarantined ${item.signature}.`);
      } else {
        await quarantineFlakyTest(csrf, {
          signature: item.signature,
          repo: item.repo,
          test_name: item.test_name,
          sample_error: item.sample_error,
        });
        setNotice(`Quarantined ${item.signature} — duplicate Draft PRs will be suppressed.`);
      }
      await refresh();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  }

  async function triggerMulti(source) {
    setBusy(`multi:${source}`);
    setError("");
    setNotice("");
    try {
      const res = await simulateMultiWebhook(csrf, source);
      setMultiResult(res);
      setNotice(`Simulated ${source.toUpperCase()} webhook -> ${res.status} (0 auto-PRs opened).`);
      if (res.triage && onTriageCreated) {
        onTriageCreated(res.triage);
      }
      await refresh();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  }

  return (
    <section id="guardrails" className={`ops-panel gr-panel ${sections ? "panel-embedded" : ""}`} aria-label="Guardrails, Flaky Tests, ROI & Multi-Source Webhooks">
      <div className="ops-panel-head">
        <div>
          <h2>{sections ? (sections.includes("webhooks") ? "Multi-Source Alerts" : sections.includes("flaky") ? "Flaky Test Quarantine" : "Budget & Loop Protection") : "Guardrails, Flaky Detection, ROI & Multi-Source Webhooks"}</h2>
          <p className="muted">
            Per-workspace $0 free-tier cost telemetry, runaway-loop circuit breaker, flaky deduplication, and GitLab / Sentry / Alertmanager adapters.
          </p>
        </div>
        <span className={`ops-status ${breakerOpen ? "bad" : "good"}`}>
          <span className="ops-dot" aria-hidden="true" />
          Circuit Breaker: {breakerOpen ? "TRIPPED (paused)" : "Healthy"}
        </span>
      </div>

      {/* ROI & Cost Telemetry KPI Row */}
      {showKpis ? (
      <div className="gr-kpi-grid">
        <div className="ops-metric">
          <span>Acceptance Rate</span>
          <strong>{roi ? `${roi.acceptance_rate_pct}%` : "—"}</strong>
          <em>{roi ? `${roi.approved_count} approved / ${roi.rejected_count} rejected` : ""}</em>
        </div>
        <div className="ops-metric good">
          <span>Fix-Held Rate (main)</span>
          <strong>{roi ? `${roi.fix_held_rate_pct}%` : "—"}</strong>
          <em>{roi ? `${roi.fix_held_count} held / ${roi.re_failed_count} re-failed` : ""}</em>
        </div>
        <div className="ops-metric">
          <span>Avg MTTR</span>
          <strong>{roi ? `${roi.avg_mttr_seconds}s` : "—"}</strong>
          <em title={roi?.hours_saved_formula || "approved_count * 0.35h + flaky_suppressed_count * 0.15h"}>{roi ? `Est. ~${roi.estimated_hours_saved}h saved (estimate: 0.35h/approved + 0.15h/flaky)` : ""}</em>
        </div>
        <div className="ops-metric good">
          <span>Tokens &amp; Spend</span>
          <strong>${roi ? Number(roi.total_cost_usd).toFixed(4) : "0.0000"}</strong>
          <em>{roi ? `${roi.total_tokens.toLocaleString()} tokens ($0 free-tier)` : ""}</em>
        </div>
        <div className="ops-metric wait">
          <span>Flaky Suppressed</span>
          <strong>{roi ? String(roi.flaky_suppressed_count) : "0"}</strong>
          <em>Duplicate PR spam prevented</em>
        </div>
      </div>
      ) : null}

      {notice ? <p className="ops-notice" role="status">{notice}</p> : null}
      {error ? <p className="ops-error" role="alert">{error}</p> : null}

      <div className="ws-tabs" role="tablist" aria-label="Guardrail sections" hidden={Boolean(sections) && sections.length < 2}>
        {shows("budget") ? <button type="button" className={`ws-tab ${tab === "budget" ? "active" : ""}`} onClick={() => setTab("budget")}>
          Budget &amp; Circuit Breaker
        </button> : null}
        {shows("flaky") ? <button type="button" className={`ws-tab ${tab === "flaky" ? "active" : ""}`} onClick={() => setTab("flaky")}>
          Flaky Quarantine ({flaky.items?.length || 0})
        </button> : null}
        {shows("webhooks") ? <button type="button" className={`ws-tab ${tab === "webhooks" ? "active" : ""}`} onClick={() => setTab("webhooks")}>
          Multi-Source Webhooks
        </button> : null}
      </div>

      {(sections ? shows("budget") : tab === "budget") ? (
        <div className="ws-tab-body">
          <div className="ws-rule-box">
            <h4>Today&apos;s Usage &amp; Circuit Breaker</h4>
            <p className="muted">
              Triages today: <strong>{status?.usage?.triage_count ?? 0}</strong> / <strong>{status?.settings?.daily_triage_limit ?? 50}</strong>
              {" · "}
              Spend today: <strong>${Number(status?.usage?.cost_usd || 0).toFixed(4)}</strong> / <strong>${Number(status?.settings?.daily_cost_cap_usd || 0).toFixed(2)}</strong>
              {breakerOpen && status?.settings?.circuit_breaker_reason ? (
                <>{" · "}Reason: <code>{status.settings.circuit_breaker_reason}</code></>
              ) : null}
            </p>
            {breakerOpen ? (
              <div className="ws-actions-row">
                <button
                  type="button"
                  className="ops-btn primary"
                  disabled={!isOwner || busy === "reset"}
                  onClick={handleResetBreaker}
                >
                  {busy === "reset" ? "Resetting…" : "Reset Circuit Breaker (Owner)"}
                </button>
              </div>
            ) : null}
          </div>

          <form className="ws-byok-form" onSubmit={saveSettings}>
            <label>
              Daily Triage Limit
              <input
                type="number"
                className="ops-input"
                min={1}
                max={10000}
                disabled={!isOwner}
                value={form.daily_triage_limit}
                onChange={(e) => setForm((f) => ({ ...f, daily_triage_limit: e.target.value }))}
              />
            </label>
            <label>
              Daily Cost Cap (USD)
              <input
                type="number"
                step="0.01"
                className="ops-input"
                min={0}
                max={10000}
                disabled={!isOwner}
                value={form.daily_cost_cap_usd}
                onChange={(e) => setForm((f) => ({ ...f, daily_cost_cap_usd: e.target.value }))}
              />
            </label>
            <label>
              Circuit Breaker Max Failures (10m window)
              <input
                type="number"
                className="ops-input"
                min={1}
                max={100}
                disabled={!isOwner}
                value={form.circuit_breaker_max_failures}
                onChange={(e) => setForm((f) => ({ ...f, circuit_breaker_max_failures: e.target.value }))}
              />
            </label>
            <label className="ws-check-label">
              <input
                type="checkbox"
                disabled={!isOwner}
                checked={Boolean(form.enforce_free_tier_only)}
                onChange={(e) => setForm((f) => ({ ...f, enforce_free_tier_only: e.target.checked }))}
              />
              Enforce strict $0 free-tier only
            </label>
            <div className="ws-actions-row">
              <button type="submit" className="ops-btn primary" disabled={!isOwner || busy === "save"}>
                {busy === "save" ? "Saving…" : isOwner ? "Save Guardrail Limits" : "Owner Role Required"}
              </button>
            </div>
          </form>
        </div>
      ) : null}

      {(sections ? shows("flaky") : tab === "flaky") ? (
        <div className="ws-tab-body">
          {!flaky.items?.length ? (
            <p className="muted">No failure signatures observed yet. Run a triage or simulate a webhook to populate signatures.</p>
          ) : (
            <div className="gr-table-wrap">
              <table className="ops-table">
                <thead>
                  <tr>
                    <th scope="col">Signature</th>
                    <th scope="col">Test / Error</th>
                    <th scope="col">Seen</th>
                    <th scope="col">Status</th>
                    <th scope="col">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {flaky.items.map((item) => (
                    <tr key={item.signature}>
                      <td><code>{item.signature}</code></td>
                      <td>
                        <strong>{item.test_name || "ci_failure"}</strong>
                        <div className="muted">{item.sample_error?.slice(0, 90)}</div>
                      </td>
                      <td>{item.occurrences}x</td>
                      <td>
                        <span className={`ops-status ${item.quarantined ? "bad" : item.detected_flaky ? "wait" : "good"}`}>
                          {item.quarantined ? "Quarantined" : item.detected_flaky ? "Flaky" : "Active"}
                        </span>
                      </td>
                      <td>
                        <button
                          type="button"
                          className="ops-btn"
                          disabled={!canApprove || busy === `flaky:${item.signature}`}
                          onClick={() => toggleQuarantine(item)}
                        >
                          {item.quarantined ? "Unquarantine" : "Quarantine"}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : null}

      {(sections ? shows("webhooks") : tab === "webhooks") ? (
        <div className="ws-tab-body">
          <div className="ws-rule-box">
            <h4>Simulate Multi-Source Alerts (Demo Mode — Zero Auto-PRs)</h4>
            <p className="muted">
              Routes GitLab CI, Sentry, and Prometheus Alertmanager payloads through the exact same secret scrubber, injection defense, flaky deduplicator, Pre-PR verifier, and OPA policy gate.
            </p>
            <div className="ws-actions-row">
              <button type="button" className="ops-btn primary" disabled={Boolean(busy)} onClick={() => triggerMulti("gitlab")}>
                {busy === "multi:gitlab" ? "Simulating…" : "Simulate GitLab CI"}
              </button>
              <button type="button" className="ops-btn primary" disabled={Boolean(busy)} onClick={() => triggerMulti("sentry")}>
                {busy === "multi:sentry" ? "Simulating…" : "Simulate Sentry Alert"}
              </button>
              <button type="button" className="ops-btn primary" disabled={Boolean(busy)} onClick={() => triggerMulti("alertmanager")}>
                {busy === "multi:alertmanager" ? "Simulating…" : "Simulate Alertmanager"}
              </button>
            </div>
          </div>
          {multiResult ? (
            <div className="ws-rule-box">
              <h4>Latest Normalized Event ({String(multiResult.source || "").toUpperCase()})</h4>
              <p className="muted">
                Repo: <code>{multiResult.repo}</code> · Status: <strong>{multiResult.status}</strong> · Auto-PR Opened: <strong>No</strong>
                {multiResult.triage?.verification ? (
                  <> · Verification: <code>{multiResult.triage.verification.summary}</code></>
                ) : null}
              </p>
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
