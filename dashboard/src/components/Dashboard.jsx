import { useEffect, useState } from "react";
import {
  approveTriage,
  getActivity,
  getGithubManifest,
  getGuardrailsRoi,
  getGuardrailsStatus,
  getHealth,
  getIntegrationsStatus,
  getRecentTriages,
  getSamples,
  getTriage,
  getWebhookEvents,
  logout,
  runTriage,
  simulateSlackAction,
  simulateWebhook,
} from "../api.js";
import OverviewPage from "./portal/OverviewPage.jsx";
import TriagePage from "./portal/TriagePage.jsx";
import WebhooksPage from "./portal/WebhooksPage.jsx";
import PoliciesPage from "./portal/PoliciesPage.jsx";
import IntegrationsPage from "./portal/IntegrationsPage.jsx";
import WorkspacePage from "./portal/WorkspacePage.jsx";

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

export const PAGES = [
  { id: "overview", label: "Overview", hint: "Health, results and shortcuts" },
  { id: "triage", label: "Incident Triage", hint: "Diagnose, verify, approve" },
  { id: "webhooks", label: "CI & Webhooks", hint: "Auto-trigger on failed CI" },
  { id: "policies", label: "Policies & Guardrails", hint: "Safety rules and limits" },
  { id: "integrations", label: "Integrations & Slack", hint: "GitHub App and Slack" },
  { id: "workspace", label: "Team, BYOK & Audit", hint: "Roles, keys and exports" },
];

function pageFromLocation() {
  const params = new URLSearchParams(window.location.search);
  if (params.get("triage")) return "triage";
  const seg = window.location.pathname.replace(/\/+$/, "").split("/")[2] || "";
  return PAGES.some((p) => p.id === seg) ? seg : "overview";
}

export default function Dashboard({ session, onLogout, onHome }) {
  const [csrf, setCsrf] = useState(session.csrf);
  const [page, setPage] = useState(pageFromLocation);
  const [samples, setSamples] = useState([]);
  const [activity, setActivity] = useState([]);
  const [recent, setRecent] = useState([]);
  const [health, setHealth] = useState(null);
  const [roi, setRoi] = useState(null);
  const [guardStatus, setGuardStatus] = useState(null);
  const [webhookData, setWebhookData] = useState({ config: null, events: [] });
  const [integrations, setIntegrations] = useState(null);
  const [ghManifest, setGhManifest] = useState(null);
  const [showGhSetup, setShowGhSetup] = useState(false);
  const [showSlackSetup, setShowSlackSetup] = useState(false);
  const [installNotice, setInstallNotice] = useState("");
  const [form, setForm] = useState(EMPTY_FORM);
  const [selectedSample, setSelectedSample] = useState("");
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
      setPage("integrations");
    } else if (installed === "slack") {
      setInstallNotice("Slack workspace connected.");
      setPage("integrations");
    }
    const onPop = () => setPage(pageFromLocation());
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  function refreshSide() {
    getHealth().then(setHealth).catch(() => setHealth({ opa: "unreachable" }));
    getActivity().then(setActivity).catch(() => setActivity([]));
    getRecentTriages().then(setRecent).catch(() => setRecent([]));
    getGuardrailsRoi().then(setRoi).catch(() => setRoi(null));
    getGuardrailsStatus().then(setGuardStatus).catch(() => setGuardStatus(null));
    getWebhookEvents()
      .then(setWebhookData)
      .catch(() => setWebhookData({ config: null, events: [] }));
    getIntegrationsStatus()
      .then(setIntegrations)
      .catch(() => setIntegrations(null));
  }

  // The Slack card preview needs a triage; after a reload, show the most recent stored one.
  useEffect(() => {
    if (page === "integrations" && !triage && recent.length) {
      loadTriageById(recent[0].id, false);
    }
  }, [page, triage, recent]);

  function navigate(next) {
    const target = PAGES.some((p) => p.id === next) ? next : "overview";
    const url = `/app/${target}`;
    if (window.location.pathname + window.location.search !== url) {
      window.history.pushState({}, "", url);
    }
    setPage(target);
    setError("");
    window.scrollTo(0, 0);
  }

  function update(field, value) {
    setForm((current) => ({ ...current, [field]: value }));
  }

  async function loadTriageById(triageId, goThere = true) {
    setBusy(`load:${triageId}`);
    setError("");
    try {
      const loaded = await getTriage(triageId);
      setTriage(loaded);
      if (goThere) {
        setPage("triage");
        if (!window.location.pathname.startsWith("/app/triage")) {
          window.history.pushState({}, "", "/app/triage");
        }
        window.scrollTo(0, 0);
      }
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
      setSelectedSample(sampleId);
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
      setSelectedSample("");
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

  // Arrow keys, Home, and End move focus between sidebar pages; Enter or Space opens one.
  function onNavKeyDown(event) {
    const keys = ["ArrowDown", "ArrowUp", "Home", "End"];
    if (!keys.includes(event.key)) return;
    const items = Array.from(event.currentTarget.querySelectorAll(".ops-nav-item"));
    const index = items.indexOf(document.activeElement);
    if (index === -1 || items.length === 0) return;
    event.preventDefault();
    let next = index;
    if (event.key === "ArrowDown") next = (index + 1) % items.length;
    if (event.key === "ArrowUp") next = (index - 1 + items.length) % items.length;
    if (event.key === "Home") next = 0;
    if (event.key === "End") next = items.length - 1;
    items[next].focus();
  }

  const opaUp = health?.opa === "reachable";
  const current = PAGES.find((p) => p.id === page) || PAGES[0];
  const workspaceName = guardStatus?.workspace_name || roi?.workspace_name || "";
  const slackBusy = busy === "slack-approve" || busy === "slack-reject";

  return (
    <div className="ops">
      <a className="ops-skip-link" href="#ops-content">Skip to main content</a>
      <aside className="ops-sidebar">
        <div className="ops-brand">
          <span className="ops-brand-mark" aria-hidden="true">G</span>
          <div>
            <strong>GuardOps</strong>
            <span>CI failure fixes, safely</span>
          </div>
        </div>
        <nav className="ops-nav" aria-label="Portal pages" onKeyDown={onNavKeyDown}>
          <p className="ops-nav-label">Pages</p>
          {PAGES.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`ops-nav-item ${page === item.id ? "active" : ""}`}
              aria-current={page === item.id ? "page" : undefined}
              onClick={() => navigate(item.id)}
            >
              <span className="nav-title">{item.label}</span>
              <span className="nav-hint">{item.hint}</span>
            </button>
          ))}
        </nav>
        <div className="ops-sidebar-foot">
          <span className={`ops-status ${opaUp ? "good" : "bad"}`}>
            <span className="ops-dot" aria-hidden="true" />
            Policy engine {health?.opa || "checking"}
          </span>
          {workspaceName ? <span className="muted">Workspace: {workspaceName}</span> : null}
        </div>
      </aside>

      <div className="ops-main">
        <header className="ops-topbar">
          <div className="ops-crumbs">
            <span>GuardOps</span>
            <span className="sep">/</span>
            <strong>{current.label}</strong>
            <span className="crumb-path">/app/{current.id}</span>
          </div>
          <div className="ops-top-actions">
            <span className={`ops-chip ${opaUp ? "good" : "bad"}`}>OPA {health?.opa || "checking"}</span>
            <span className="ops-chip user">{session.user}</span>
            {onHome ? (
              <button className="ops-btn" type="button" onClick={onHome}>Home</button>
            ) : null}
            <button className="ops-btn" type="button" onClick={refreshSide}>Refresh</button>
            <button className="ops-btn slate" type="button" onClick={signOut}>Sign out</button>
          </div>
        </header>

        <main className="ops-content" id="ops-content" tabIndex={-1}>
          {installNotice ? (
            <p className="ops-install-notice" role="status">{installNotice}</p>
          ) : null}
          {error ? <p className="alert" role="alert">{error}</p> : null}

          {page === "overview" ? (
            <OverviewPage
              workspaceName={workspaceName}
              opaUp={opaUp}
              health={health}
              roi={roi}
              guardStatus={guardStatus}
              recent={recent}
              activity={activity}
              onNavigate={navigate}
              onOpenTriage={(id) => loadTriageById(id)}
              onStartTriage={() => {
                setTriage(null);
                navigate("triage");
              }}
            />
          ) : null}

          {page === "triage" ? (
            <TriagePage
              samples={samples}
              selectedSample={selectedSample}
              setSelectedSample={setSelectedSample}
              form={form}
              update={update}
              busy={busy}
              triage={triage}
              onRunSample={submitSample}
              onPaste={submitPaste}
              onApprove={approve}
              onReject={() => handleSlackAction("reject")}
              onSlackAction={handleSlackAction}
              slackBusy={slackBusy}
              onNavigate={navigate}
              onReset={() => setTriage(null)}
            />
          ) : null}

          {page === "webhooks" ? (
            <WebhooksPage
              csrf={csrf}
              webhookData={webhookData}
              busy={busy}
              onSimulateGithub={triggerSimulatedWebhook}
              onRefresh={refreshSide}
              onReview={(id) => loadTriageById(id)}
              onTriageCreated={(created) => {
                setTriage(created);
                refreshSide();
              }}
            />
          ) : null}

          {page === "policies" ? <PoliciesPage csrf={csrf} /> : null}

          {page === "integrations" ? (
            <IntegrationsPage
              integrations={integrations}
              ghManifest={ghManifest}
              showGhSetup={showGhSetup}
              showSlackSetup={showSlackSetup}
              onGithubClick={toggleGithubSetup}
              onSlackClick={handleSlackInstallClick}
              triage={triage}
              slackBusy={slackBusy}
              onSlackAction={handleSlackAction}
              onNavigate={navigate}
            />
          ) : null}

          {page === "workspace" ? <WorkspacePage csrf={csrf} onWorkspaceChange={refreshSide} /> : null}
        </main>
      </div>
    </div>
  );
}
