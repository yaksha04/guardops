import { useEffect, useState } from "react";
import {
  clearWorkspaceByok,
  createWorkspace,
  getAuditExportUrl,
  getCurrentWorkspace,
  switchWorkspace,
  updateWorkspaceByok,
  updateWorkspacePolicy,
  upsertWorkspaceMember,
} from "../api.js";

const TABS = [
  { id: "policy", label: "Policy Builder" },
  { id: "team", label: "Team & RBAC" },
  { id: "byok", label: "BYOK LLM" },
  { id: "audit", label: "Audit Export" },
];

export default function WorkspacePanel({ csrf, onWorkspaceChange, sections = null }) {
  const shows = (name) => !sections || sections.includes(name);
  const [data, setData] = useState(null);
  const [tab, setTab] = useState(sections && sections.length ? sections[0] : "policy");
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  // New workspace toggle
  const [showNewWs, setShowNewWs] = useState(false);
  const [newWsName, setNewWsName] = useState("");

  // Policy Builder draft state
  const [branches, setBranches] = useState([]);
  const [paths, setPaths] = useState([]);
  const [minConfidence, setMinConfidence] = useState(0.7);
  const [requireSandbox, setRequireSandbox] = useState(true);
  const [branchInput, setBranchInput] = useState("");
  const [pathInput, setPathInput] = useState("");
  const [showRego, setShowRego] = useState(false);

  // Team & RBAC form
  const [memberUser, setMemberUser] = useState("");
  const [memberRole, setMemberRole] = useState("approver");

  // BYOK form
  const [byokProvider, setByokProvider] = useState("none");
  const [byokModel, setByokModel] = useState("");
  const [byokApiBase, setByokApiBase] = useState("");
  const [byokKey, setByokKey] = useState("");

  function hydrate(payload) {
    setData(payload);
    const p = payload?.policy || {};
    setBranches(Array.isArray(p.protected_branches) ? p.protected_branches : []);
    setPaths(Array.isArray(p.protected_paths) ? p.protected_paths : []);
    setMinConfidence(typeof p.min_confidence === "number" ? p.min_confidence : 0.7);
    setRequireSandbox(p.require_sandbox_pass !== false);
    const b = payload?.byok || {};
    setByokProvider(b.provider || "none");
    setByokModel(b.model || "");
    setByokApiBase(b.api_base || "");
    setByokKey("");
    if (onWorkspaceChange) onWorkspaceChange(payload);
  }

  async function loadWorkspace() {
    try {
      const payload = await getCurrentWorkspace();
      hydrate(payload);
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    loadWorkspace();
  }, []);

  const isOwner = data?.role === "owner";
  const wsId = data?.workspace?.id || "";

  async function handleSwitch(nextId) {
    if (!nextId || nextId === wsId) return;
    setBusy("switch");
    setError("");
    setNotice("");
    try {
      const payload = await switchWorkspace(csrf, nextId);
      hydrate(payload);
      setNotice(`Switched to ${payload.workspace.name}.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  }

  async function handleCreateWorkspace(event) {
    event.preventDefault();
    if (!newWsName.trim()) return;
    setBusy("create-ws");
    setError("");
    setNotice("");
    try {
      const payload = await createWorkspace(csrf, newWsName.trim());
      hydrate(payload);
      setNewWsName("");
      setShowNewWs(false);
      setNotice(`Workspace "${payload.workspace.name}" created.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  }

  function addBranch() {
    const val = branchInput.trim();
    if (!val || branches.includes(val)) return;
    setBranches([...branches, val]);
    setBranchInput("");
  }

  function addPath() {
    const val = pathInput.trim();
    if (!val || paths.includes(val)) return;
    setPaths([...paths, val]);
    setPathInput("");
  }

  async function savePolicy() {
    setBusy("policy");
    setError("");
    setNotice("");
    try {
      const res = await updateWorkspacePolicy(csrf, wsId, {
        protected_branches: branches,
        protected_paths: paths,
        min_confidence: Number(minConfidence),
        require_sandbox_pass: Boolean(requireSandbox),
      });
      setData((prev) =>
        prev
          ? {
              ...prev,
              policy: res.policy,
              rego_preview: res.rego_preview,
              audit_count: (prev.audit_count || 0) + 1,
            }
          : prev
      );
      setNotice("Visual OPA policy saved and active for all Draft PR gates.");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  }

  async function handleAddMember(event) {
    event.preventDefault();
    if (!memberUser.trim()) return;
    setBusy("member");
    setError("");
    setNotice("");
    try {
      const res = await upsertWorkspaceMember(csrf, wsId, memberUser.trim(), memberRole);
      setData((prev) =>
        prev
          ? { ...prev, members: res.members, audit_count: (prev.audit_count || 0) + 1 }
          : prev
      );
      setMemberUser("");
      setNotice(`Updated ${res.member.username} to ${res.member.role}.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  }

  async function handleSaveByok(event) {
    event.preventDefault();
    setBusy("byok-save");
    setError("");
    setNotice("");
    try {
      const res = await updateWorkspaceByok(csrf, wsId, {
        provider: byokProvider,
        model: byokModel.trim(),
        api_base: byokApiBase.trim(),
        api_key: byokKey.trim(),
      });
      setData((prev) =>
        prev
          ? { ...prev, byok: res.byok, audit_count: (prev.audit_count || 0) + 1 }
          : prev
      );
      setByokKey("");
      setNotice(
        res.byok?.configured
          ? `Encrypted BYOK saved (${res.byok.provider} ${res.byok.key_hint}).`
          : "Switched back to built-in LLM default."
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  }

  async function handleClearByok() {
    setBusy("byok-clear");
    setError("");
    setNotice("");
    try {
      const res = await clearWorkspaceByok(csrf, wsId);
      setData((prev) =>
        prev
          ? { ...prev, byok: res.byok, audit_count: (prev.audit_count || 0) + 1 }
          : prev
      );
      setByokProvider("none");
      setByokModel("");
      setByokApiBase("");
      setByokKey("");
      setNotice("Stored BYOK key cleared.");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  }

  if (!data) {
    return (
      <section id="workspace" className={`ops-panel ${sections ? "panel-embedded" : ""}`}>
        <div className="ops-panel-head">
          <h2>{sections ? (sections.includes("policy") ? "Visual Policy Rules" : "Workspace, Team & Keys") : "Workspace, Policy Builder (OPA) & BYOK"}</h2>
          <span className="ops-panel-meta">Loading workspace…</span>
        </div>
      </section>
    );
  }

  return (
    <section id="workspace" className={`ops-panel ${sections ? "panel-embedded" : ""}`}>
      <div className="ops-panel-head">
        <div>
          <h2>{sections ? (sections.includes("policy") ? "Visual Policy Rules" : "Workspace, Team & Keys") : "Workspace, Policy Builder (OPA) & BYOK"}</h2>
          <span className="ops-panel-meta">
            {sections ? (sections.includes("policy") ? "Protected branches and files, minimum confidence, and the generated Rego policy" : "Switch or create workspaces, manage team roles, your encrypted AI key, and audit exports") : "Team RBAC, live fail-closed OPA guardrails, encrypted BYOK keys, and compliance audit export"}
          </span>
        </div>
        <div className="ws-topbar">
          <select
            className="ops-input ws-select"
            aria-label="Active workspace"
            value={wsId}
            disabled={Boolean(busy)}
            onChange={(e) => handleSwitch(e.target.value)}
          >
            {(data.workspaces || []).map((ws) => (
              <option key={ws.id} value={ws.id}>
                {ws.name} ({ws.role})
              </option>
            ))}
          </select>
          <span className={`ops-badge ${data.role === "owner" ? "good" : data.role === "approver" ? "warn" : ""}`}>
            role: {data.role}
          </span>
          <button
            type="button"
            className="ops-btn"
            onClick={() => setShowNewWs((v) => !v)}
          >
            {showNewWs ? "Cancel" : "+ New Workspace"}
          </button>
        </div>
      </div>

      {showNewWs ? (
        <form className="ws-inline-form" onSubmit={handleCreateWorkspace}>
          <input
            className="ops-input"
            placeholder="e.g. Platform SRE Team"
            aria-label="New workspace name"
            value={newWsName}
            onChange={(e) => setNewWsName(e.target.value)}
          />
          <button className="ops-btn primary" type="submit" disabled={Boolean(busy)}>
            {busy === "create-ws" ? "Creating…" : "Create"}
          </button>
        </form>
      ) : null}

      <div className="ws-tabs" role="tablist" aria-label="Workspace sections" hidden={Boolean(sections)}>
        {TABS.filter((item) => shows(item.id)).map((item) => (
          <button
            key={item.id}
            type="button"
            role="tab"
            aria-selected={tab === item.id}
            className={`ws-tab ${tab === item.id ? "active" : ""}`}
            onClick={() => {
              setTab(item.id);
              setError("");
            }}
          >
            {item.label}
          </button>
        ))}
      </div>

      {notice ? <p className="ops-install-notice">{notice}</p> : null}
      {error ? <p className="alert">{error}</p> : null}

      {(sections ? shows("policy") : tab === "policy") ? (
        <div className="ws-tab-body">
          <div className="ws-policy-grid">
            <div className="ws-rule-box">
              <h4>Protected Branches</h4>
              <p className="muted">OPA blocks Draft PRs targeting any listed branch.</p>
              <div className="ws-chips">
                {branches.map((b) => (
                  <span key={b} className="ws-chip">
                    <code>{b}</code>
                    {isOwner ? (
                      <button
                        type="button"
                        aria-label={`Remove ${b}`}
                        onClick={() => setBranches(branches.filter((x) => x !== b))}
                      >
                        ×
                      </button>
                    ) : null}
                  </span>
                ))}
              </div>
              {isOwner ? (
                <div className="ws-chip-add">
                  <input
                    className="ops-input"
                    placeholder="e.g. release/v1"
                    aria-label="Protected branch to add"
                    value={branchInput}
                    onChange={(e) => setBranchInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault();
                        addBranch();
                      }
                    }}
                  />
                  <button type="button" className="ops-btn" onClick={addBranch}>
                    Add
                  </button>
                </div>
              ) : null}
            </div>

            <div className="ws-rule-box">
              <h4>Protected Paths</h4>
              <p className="muted">OPA denies patches touching these files or prefixes.</p>
              <div className="ws-chips">
                {paths.map((p) => (
                  <span key={p} className="ws-chip">
                    <code>{p}</code>
                    {isOwner ? (
                      <button
                        type="button"
                        aria-label={`Remove ${p}`}
                        onClick={() => setPaths(paths.filter((x) => x !== p))}
                      >
                        ×
                      </button>
                    ) : null}
                  </span>
                ))}
              </div>
              {isOwner ? (
                <div className="ws-chip-add">
                  <input
                    className="ops-input"
                    placeholder="e.g. payments/"
                    aria-label="Protected path to add"
                    value={pathInput}
                    onChange={(e) => setPathInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault();
                        addPath();
                      }
                    }}
                  />
                  <button type="button" className="ops-btn" onClick={addPath}>
                    Add
                  </button>
                </div>
              ) : null}
            </div>
          </div>

          <div className="ws-policy-controls">
            <label className="ws-slider-label">
              <span>
                Minimum Confidence: <strong>{Number(minConfidence).toFixed(2)}</strong>
              </span>
              <input
                type="range"
                min="0.50"
                max="0.99"
                step="0.01"
                disabled={!isOwner}
                value={minConfidence}
                onChange={(e) => setMinConfidence(parseFloat(e.target.value))}
              />
            </label>
            <label className="ws-check-label">
              <input
                type="checkbox"
                disabled={!isOwner}
                checked={requireSandbox}
                onChange={(e) => setRequireSandbox(e.target.checked)}
              />
              <span>Require sandbox verification pass before Draft PR</span>
            </label>
          </div>

          <div className="ws-actions-row">
            <button
              type="button"
              className="ops-btn primary"
              disabled={!isOwner || Boolean(busy)}
              onClick={savePolicy}
            >
              {busy === "policy" ? "Saving…" : "Save OPA Policy"}
            </button>
            <button
              type="button"
              className="ops-btn"
              onClick={() => setShowRego((v) => !v)}
            >
              {showRego ? "Hide Rego Preview" : "Generated Rego Preview"}
            </button>
            {!isOwner ? (
              <span className="muted">Only workspace owners can edit OPA policy rules.</span>
            ) : null}
          </div>

          {showRego ? (
            <div className="ops-int-drawer">
              <strong>Live Generated Rego Policy</strong>
              <pre className="ops-int-pre">{data.rego_preview}</pre>
            </div>
          ) : null}
        </div>
      ) : null}

      {(sections ? shows("team") : tab === "team") ? (
        <div className="ws-tab-body">
          <table className="ops-table">
            <thead>
              <tr>
                <th scope="col">Username</th>
                <th scope="col">Role</th>
                <th scope="col">Permissions</th>
                <th scope="col">Added</th>
              </tr>
            </thead>
            <tbody>
              {(data.members || []).map((m) => (
                <tr key={m.username}>
                  <td><code>{m.username}</code></td>
                  <td>
                    <span className={`ops-badge ${m.role === "owner" ? "good" : m.role === "approver" ? "warn" : ""}`}>
                      {m.role}
                    </span>
                  </td>
                  <td className="muted">
                    {m.role === "owner"
                      ? "Full access (policy, BYOK, members, approve, export)"
                      : m.role === "approver"
                      ? "Run triages, approve/reject Draft PRs, export audit"
                      : "Read-only (view triages, policy & audit logs)"}
                  </td>
                  <td className="num">{m.added_at}</td>
                </tr>
              ))}
            </tbody>
          </table>

          {isOwner ? (
            <form className="ws-inline-form" onSubmit={handleAddMember}>
              <input
                className="ops-input"
                placeholder="Username (e.g. priya)"
                aria-label="Member username"
                value={memberUser}
                onChange={(e) => setMemberUser(e.target.value)}
              />
              <select
                className="ops-input"
                aria-label="Member role"
                value={memberRole}
                onChange={(e) => setMemberRole(e.target.value)}
              >
                <option value="approver">approver</option>
                <option value="viewer">viewer</option>
                <option value="owner">owner</option>
              </select>
              <button className="ops-btn primary" type="submit" disabled={Boolean(busy)}>
                {busy === "member" ? "Saving…" : "Add / Update Member"}
              </button>
            </form>
          ) : (
            <p className="muted">Only workspace owners can add or change member roles.</p>
          )}
        </div>
      ) : null}

      {(sections ? shows("byok") : tab === "byok") ? (
        <div className="ws-tab-body">
          <div className="ws-byok-status">
            <span>Current LLM Key:</span>
            {data.byok?.configured ? (
              <span className="ops-badge good">
                {data.byok.provider} · {data.byok.model || "default model"} · {data.byok.key_hint}
              </span>
            ) : (
              <span className="ops-badge">Built-in Default (no BYOK key stored)</span>
            )}
          </div>
          <form className="ws-byok-form" onSubmit={handleSaveByok}>
            <label>
              Provider
              <select
                className="ops-input"
                disabled={!isOwner}
                value={byokProvider}
                onChange={(e) => setByokProvider(e.target.value)}
              >
                <option value="none">Built-in Default</option>
                <option value="groq">Groq</option>
                <option value="openai">OpenAI</option>
                <option value="anthropic">Anthropic</option>
              </select>
            </label>
            <label>
              Model
              <input
                className="ops-input"
                disabled={!isOwner || byokProvider === "none"}
                placeholder="e.g. llama-3.3-70b-versatile or gpt-4o-mini"
                value={byokModel}
                onChange={(e) => setByokModel(e.target.value)}
              />
            </label>
            <label>
              Custom API Base (optional)
              <input
                className="ops-input"
                disabled={!isOwner || byokProvider === "none"}
                placeholder="https://api.openai.com/v1"
                value={byokApiBase}
                onChange={(e) => setByokApiBase(e.target.value)}
              />
            </label>
            <label>
              API Key (Fernet-encrypted at rest, never shown again)
              <input
                className="ops-input"
                type="password"
                autoComplete="new-password"
                disabled={!isOwner || byokProvider === "none"}
                placeholder={data.byok?.configured ? `Saved (${data.byok.key_hint}) — enter to rotate` : "sk-..."}
                value={byokKey}
                onChange={(e) => setByokKey(e.target.value)}
              />
            </label>
            <div className="ws-actions-row">
              <button className="ops-btn primary" type="submit" disabled={!isOwner || Boolean(busy)}>
                {busy === "byok-save" ? "Encrypting…" : "Save BYOK"}
              </button>
              <button
                className="ops-btn"
                type="button"
                disabled={!isOwner || !data.byok?.configured || Boolean(busy)}
                onClick={handleClearByok}
              >
                {busy === "byok-clear" ? "Clearing…" : "Clear Key"}
              </button>
              {!isOwner ? (
                <span className="muted">Only workspace owners can configure or clear BYOK keys.</span>
              ) : null}
            </div>
          </form>
        </div>
      ) : null}

      {(sections ? shows("audit") : tab === "audit") ? (
        <div className="ws-tab-body">
          <p className="muted">
            Download scrubbed compliance audit logs for <strong>{data.workspace.name}</strong> — includes OPA allow/deny decisions, RBAC denials, policy edits, and BYOK metadata changes with zero raw secrets.
          </p>
          <div className="ws-audit-bar">
            <span className="ops-badge good">{data.audit_count ?? 0} audit event(s)</span>
            <a
              className="ops-btn primary"
              href={getAuditExportUrl(wsId, "csv")}
              download
            >
              Download Audit CSV
            </a>
            <a
              className="ops-btn"
              href={getAuditExportUrl(wsId, "json")}
              download
            >
              Download Audit JSON
            </a>
          </div>
        </div>
      ) : null}
    </section>
  );
}
