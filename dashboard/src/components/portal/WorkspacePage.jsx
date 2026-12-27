import WorkspacePanel from "../WorkspacePanel.jsx";

export default function WorkspacePage({ csrf, onWorkspaceChange }) {
  return (
    <>
      <div className="page-head">
        <div>
          <h1>Team, BYOK &amp; Audit</h1>
          <p>Manage who can do what in this workspace, manage your encrypted AI key, and download compliance logs.</p>
        </div>
      </div>
      <WorkspacePanel csrf={csrf} sections={["team", "byok", "audit"]} onWorkspaceChange={onWorkspaceChange} />
    </>
  );
}
