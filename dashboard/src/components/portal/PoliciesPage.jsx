import { useState } from "react";
import WorkspacePanel from "../WorkspacePanel.jsx";
import GuardrailsPanel from "../GuardrailsPanel.jsx";

const TABS = [
  { id: "rules", label: "Visual Policy Rules" },
  { id: "budget", label: "Budget & Loop Protection" },
  { id: "flaky", label: "Flaky Test Quarantine" },
];

export default function PoliciesPage({ csrf }) {
  const [tab, setTab] = useState("rules");
  return (
    <>
      <div className="page-head">
        <div>
          <h1>Policies &amp; Guardrails</h1>
          <p>Safety rules in plain language. GuardOps turns them into an OPA policy that is enforced on every fix.</p>
          <p className="page-helper">The defaults are safe for a first run. Change them only when you want stricter or looser limits; every change is written to the audit log.</p>
        </div>
        <div className="page-head-pills"><span className="pill">Only Owners can edit rules</span></div>
      </div>
      <div className="ws-tabs" role="tablist" aria-label="Policy sections">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={tab === t.id}
            className={`ws-tab ${tab === t.id ? "active" : ""}`}
            onClick={() => setTab(t.id)}
          >
            {t.label}
          </button>
        ))}
      </div>
      {tab === "rules" ? <WorkspacePanel csrf={csrf} sections={["policy"]} /> : null}
      {tab === "budget" ? <GuardrailsPanel csrf={csrf} sections={["budget"]} showKpis={false} /> : null}
      {tab === "flaky" ? <GuardrailsPanel csrf={csrf} sections={["flaky"]} showKpis={false} /> : null}
    </>
  );
}
