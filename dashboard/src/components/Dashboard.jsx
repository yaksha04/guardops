import { useEffect, useState } from "react";
import { approveTriage, getActivity, getHealth, getSamples, logout, runTriage } from "../api.js";
import ResultPanel from "./ResultPanel.jsx";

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

export default function Dashboard({ session, onLogout }) {
  const [csrf, setCsrf] = useState(session.csrf);
  const [samples, setSamples] = useState([]);
  const [activity, setActivity] = useState([]);
  const [health, setHealth] = useState(null);
  const [form, setForm] = useState(EMPTY_FORM);
  const [triage, setTriage] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");

  useEffect(() => {
    getSamples().then(setSamples).catch((err) => setError(err.message));
    refreshSide();
  }, []);

  function refreshSide() {
    getHealth().then(setHealth).catch(() => setHealth({ opa: "unreachable" }));
    getActivity().then(setActivity).catch(() => setActivity([]));
  }

  function update(field, value) {
    setForm((current) => ({ ...current, [field]: value }));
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

  async function signOut() {
    await logout(csrf).catch(() => {});
    setCsrf("");
    onLogout();
  }

  return (
    <div className="desk">
      <header className="neo topbar">
        <div>
          <p className="eyebrow">GuardOps</p>
          <h1>Incident desk</h1>
        </div>
        <div className="top-actions">
          <span className={`pill ${health?.opa === "reachable" ? "good" : "bad"}`}>
            OPA {health?.opa || "checking"}
          </span>
          <span className="pill">{session.user}</span>
          <button className="neo press small" type="button" onClick={signOut}>
            Sign out
          </button>
        </div>
      </header>

      <div className="layout">
        <aside className="column">
          <section className="neo card">
            <h2>Samples</h2>
            <div className="stack">
              {samples.map((sample) => (
                <button
                  key={sample.id}
                  className={`neo press ${busy === sample.id ? "inset" : ""}`}
                  type="button"
                  onClick={() => submitSample(sample.id)}
                  disabled={Boolean(busy)}
                >
                  {sample.title}
                </button>
              ))}
            </div>
          </section>

          <section className="neo card">
            <h2>Recent triages</h2>
            {activity.length === 0 ? <p className="muted">No measured runs in this database yet.</p> : null}
            <ul className="activity">
              {activity.map((row) => (
                <li key={row.id}>
                  <strong>{row.detail || row.kind}</strong>
                  <span>
                    {row.triage_duration_sec == null ? "duration unset" : `${Number(row.triage_duration_sec).toFixed(3)}s`}
                    {row.latency_ms == null ? "" : ` · ${row.latency_ms} ms`}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        </aside>

        <section className="column wide">
          <form className="neo card" onSubmit={submitPaste}>
            <h2>Paste a log</h2>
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
            <button className="neo press" type="submit" disabled={Boolean(busy)}>
              {busy === "paste" ? "Triaging" : "Triage this log"}
            </button>
          </form>

          {error ? <p className="alert neo-inset">{error}</p> : null}
          <ResultPanel triage={triage} busy={busy === "approve"} onApprove={approve} />
        </section>
      </div>
    </div>
  );
}

function Field({ label, value, onChange, wide = false }) {
  return (
    <label className={wide ? "wide" : ""}>
      {label}
      <input className="neo-inset" value={value} onChange={(event) => onChange(event.target.value)} />
    </label>
  );
}

function Area({ label, value, onChange, wide = false }) {
  return (
    <label className={wide ? "wide" : ""}>
      {label}
      <textarea className="neo-inset" value={value} onChange={(event) => onChange(event.target.value)} />
    </label>
  );
}
