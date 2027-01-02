import { useEffect, useRef, useState } from "react";
import Icon from "./Icon.jsx";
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
  { id: "overview", label: "Overview" },
  { id: "triage", label: "Fix builds" },
  { id: "webhooks", label: "Automatic alerts" },
  { id: "policies", label: "Safety rules" },
  { id: "integrations", label: "Connections" },
  { id: "workspace", label: "Team & history" },
];

function pageFromLocation() {
  const params = new URLSearchParams(window.location.search);
  if (params.get("triage")) return "triage";
  const seg = window.location.pathname.replace(/\/+$/, "").split("/")[2] || "";
  return PAGES.some((p) => p.id === seg) ? seg : "overview";
}

export default function Dashboard({ session, onLogout, onHome }) {
  const [csrf, setCsrf] = useState(session.csrf);
  const accountRef = useRef(null);

  useEffect(() => {
    function closeAccount(event) {
      if (accountRef.current?.open && !accountRef.current.contains(event.target)) {
        accountRef.current.open = false;
      }
    }
    document.addEventListener("pointerdown", closeAccount);
    return () => document.removeEventListener("pointerdown", closeAccount);
  }, []);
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
    <div className="ops polished">
      <a className="ops-skip-link" href="#ops-content">Skip to main content</a>
      <aside className="ops-sidebar">
        <div className="ops-brand">
          <span className="ops-brand-mark" aria-hidden="true">G</span>
          <div>
            <strong>GuardOps</strong>
          </div>
        </div>
        <nav className="ops-nav" aria-label="Portal pages" onKeyDown={onNavKeyDown}>
          {PAGES.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`ops-nav-item ${page === item.id ? "active" : ""}`}
              aria-current={page === item.id ? "page" : undefined}
              onClick={() => navigate(item.id)}
            >
              <Icon name={item.id} />
              <span className="nav-title">{item.label}</span>
            </button>
          ))}
        </nav>
        <div className="ops-sidebar-foot">
          <span className={`ops-status ${opaUp ? "good" : "bad"}`}>
            <span className="ops-dot" aria-hidden="true" />
            {opaUp ? "Safety checks on" : health ? "Safety checks unavailable" : "Checking safety status…"}
          </span>
        </div>
      </aside>

      <div className="ops-main">
        <header className="ops-topbar">
          <div className="ops-crumbs">
            <span className="v2-top-context">{page === "overview" ? workspaceName : current.label}</span>
          </div>
          <div className="ops-top-actions">
            {page !== "overview" && health && !opaUp ? (
              <span className="ops-chip bad">Safety checks unavailable</span>
            ) : null}
            <button className="v2-icon-btn" type="button" onClick={refreshSide} aria-label="Refresh" title="Refresh">
              <Icon name="refresh" />
            </button>
            <details className="v2-account" ref={accountRef}
              onKeyDown={(event) => {
                if (event.key === "Escape" && accountRef.current) {
                  accountRef.current.open = false;
                  accountRef.current.querySelector("summary")?.focus();
                }
              }}>
              <summary aria-label={"Account: " + session.user} title={session.user}>
                <span className="v2-avatar" aria-hidden="true">{String(session.user || "U").slice(0, 1).toUpperCase()}</span>
                <Icon name="down" size={14} />
              </summary>
              <div className="v2-account-menu">
                <div className="v2-account-user">{session.user}</div>
                {onHome ? <button type="button" onClick={onHome}>Home</button> : null}
                <button type="button" onClick={signOut}>Sign out</button>
              </div>
            </details>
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
