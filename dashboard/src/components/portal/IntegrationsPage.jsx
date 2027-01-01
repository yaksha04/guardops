import { SlackInteractiveCard } from "../ResultPanel.jsx";

export default function IntegrationsPage({
  integrations,
  ghManifest,
  showGhSetup,
  showSlackSetup,
  onGithubClick,
  onSlackClick,
  triage,
  slackBusy,
  onSlackAction,
  onNavigate,
}) {
  const ghCount = integrations?.github?.installations?.length || 0;
  const slackCount = integrations?.slack?.installations?.length || 0;
  const ghLabel = ghCount > 0 ? `Connected (${ghCount})` : integrations?.github?.configured ? "Connected" : "Setup Ready";
  const slackLabel = slackCount > 0 ? `Connected (${slackCount})` : integrations?.slack?.configured ? "Connected" : "Setup Ready";
  return (
    <>
      <div className="page-head">
        <div>
          <h1>Integrations &amp; Slack</h1>
          <p>Connect GitHub and Slack with one click each, instead of pasting tokens and webhook URLs by hand.</p>
          <p className="page-helper">Both are optional. The demo works without them; setup steps for your own repository are in the Getting started guide.</p>
        </div>
      </div>

      <section className="two-col" aria-label="One-click integrations">
        <div className="source-card">
          <div className="source-head">
            <h3>GitHub App</h3>
            <span className={`pill ${ghCount > 0 || integrations?.github?.configured ? "good" : ""}`}>{ghLabel}</span>
          </div>
          <p>Lets GuardOps read failed builds and open Draft PRs with limited access to only the repositories you choose. Failed CI runs are picked up automatically.</p>
          <div className="check-row"><span className="pill">Installations: {ghCount}</span></div>
          <button className="ops-btn primary" type="button" onClick={onGithubClick}>
            {integrations?.github?.configured ? "Install GitHub App" : showGhSetup ? "Hide App Manifest & Setup" : "Install GitHub App"}
          </button>
          {showGhSetup ? (
            <div className="ops-int-drawer">
              <p className="muted">
                Set <code>GITHUB_APP_ID</code>, <code>GITHUB_APP_SLUG</code>, and <code>GITHUB_APP_PRIVATE_KEY</code> on your host to enable 1-click redirects. Ready-to-use manifest JSON:
              </p>
              <pre className="ops-int-pre">{ghManifest ? JSON.stringify(ghManifest, null, 2) : "Loading manifest…"}</pre>
            </div>
          ) : null}
        </div>

        <div className="source-card">
          <div className="source-head">
            <h3>Add to Slack</h3>
            <span className={`pill ${slackCount > 0 || integrations?.slack?.configured ? "good" : ""}`}>{slackLabel}</span>
          </div>
          <p>Sends a card to your Slack channel when a fix is ready. Approvers can click <strong>Approve &amp; Open Draft PR</strong> or <strong>Reject</strong> right from Slack, and the same OPA safety check runs.</p>
          <div className="check-row">
            <span className="pill">Workspaces: {slackCount}</span>
            <span className={`pill ${integrations?.slack?.signing_configured ? "good" : "warn"}`}>
              {integrations?.slack?.signing_configured ? "Slack signed requests active" : "Signed requests required (fail-closed)"}
            </span>
          </div>
          <button className="ops-btn primary" type="button" onClick={onSlackClick}>
            {integrations?.slack?.configured ? "Add to Slack" : showSlackSetup ? "Hide Slack Setup" : "Add to Slack"}
          </button>
          {showSlackSetup ? (
            <div className="ops-int-drawer">
              <ol className="int-list">
                <li>Create a Slack App with OAuth scopes <code>chat:write</code> and <code>incoming-webhook</code>.</li>
                <li>Enable <strong>Interactivity &amp; Shortcuts</strong> and set Request URL to <code>POST /api/integrations/slack/actions</code>.</li>
                <li>Set <code>SLACK_CLIENT_ID</code>, <code>SLACK_CLIENT_SECRET</code>, and <code>SLACK_SIGNING_SECRET</code> on your GuardOps host.</li>
              </ol>
            </div>
          ) : null}
        </div>
      </section>

      <section className="ops-panel" aria-label="Interactive Slack approval card preview">
        <div className="ops-panel-head">
          <div>
            <h2>Interactive Slack Approval Card Preview</h2>
            <span className="ops-panel-meta">This is what an approver sees in Slack. The buttons run the same OPA check as a real Slack click.</span>
          </div>
        </div>
        {triage ? (
          <SlackInteractiveCard triage={triage} busy={slackBusy} onAction={onSlackAction} />
        ) : (
          <div className="approval-box neutral">
            <p style={{ margin: 0 }}>Run a triage first, then come back here to approve or reject it from this Slack card.</p>
            <div><button type="button" className="ops-btn primary" onClick={() => onNavigate("triage")}>Go to Incident Triage</button></div>
          </div>
        )}
      </section>
    </>
  );
}
