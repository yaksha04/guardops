const PARTS = [
  {
    title: "PII scrubbing",
    body: "Secrets and personal data are redacted from the log before any model or tool sees it. Injection text in a log is treated as data, never as an instruction.",
  },
  {
    title: "Incident Memory",
    body: "A local SQLite FTS5 index returns similar incidents that were already verified, so the diagnosis starts from known fixes.",
  },
  {
    title: "Bounded actor and critic",
    body: "A ReAct actor investigates in at most five steps. A Reflexion critic checks the diagnosis and the patch, and fails closed when it cannot verify them.",
  },
  {
    title: "Sandbox verifier",
    body: "The proposed patch runs in an isolated sandbox with a fixed validation command. A patch that does not pass is never offered for approval.",
  },
  {
    title: "Fail-closed OPA gateway",
    body: "Every tool call and every write goes through Open Policy Agent. If OPA cannot be reached, the call is denied.",
  },
  {
    title: "Human-approved draft PR",
    body: "A draft pull request opens only after a person approves and OPA allows it. GuardOps never merges and never writes to a protected branch.",
  },
];

const STEPS = [
  ["Read", "Reads the failed CI/CD log and scrubs secrets from it."],
  ["Cite", "Cites the original log lines behind the diagnosis."],
  ["Propose", "Proposes a small, scoped fix."],
  ["Check", "Checks that fix in a sandbox."],
  ["Draft", "Opens a draft pull request only after OPA and a person allow it."],
];

export default function LandingPage({ signedIn = false, user = "", onSignIn, onOpenApp }) {
  return (
    <div className="glass-page">
      <div className="glass-shell">
        <header className="glass-nav">
          <a className="glass-brand" href="/">
            <span className="glass-logo" aria-hidden="true">✦</span>
            GuardOps
          </a>
          <nav className="glass-links" aria-label="Landing">
            <a href="#how">How it works</a>
            <a href="#parts">Components</a>
          </nav>
          {signedIn ? (
            <button className="glass-pill" type="button" onClick={onOpenApp}>
              Open dashboard
            </button>
          ) : (
            <button className="glass-pill" type="button" onClick={onSignIn}>
              Sign in
            </button>
          )}
        </header>

        <section className="glass-card glass-hero">
          <p className="glass-eyebrow">CI/CD triage assistant</p>
          <h1>Verify the fix before the pull request.</h1>
          <p className="glass-lede">
            GuardOps reads a failed CI/CD log, cites the original log lines, proposes a fix, checks that fix in a
            sandbox, and opens a draft pull request only after the OPA policy and a person allow it.
          </p>
          <div className="glass-actions">
            {signedIn ? (
              <button className="glass-pill solid" type="button" onClick={onOpenApp}>
                Signed in as {user}. Open dashboard
              </button>
            ) : (
              <button className="glass-pill solid" type="button" onClick={onSignIn}>
                Sign in to GuardOps
              </button>
            )}
            <a className="glass-pill ghost" href="#how">See how it works</a>
          </div>
        </section>

        <section id="how" className="glass-card">
          <h2>How it works</h2>
          <ol className="glass-steps">
            {STEPS.map(([title, body], index) => (
              <li key={title}>
                <span className="glass-step-no">{index + 1}</span>
                <strong>{title}</strong>
                <span>{body}</span>
              </li>
            ))}
          </ol>
        </section>

        <section id="parts" className="glass-grid" aria-label="GuardOps components">
          {PARTS.map((part) => (
            <article className="glass-card glass-feature" key={part.title}>
              <h3>{part.title}</h3>
              <p>{part.body}</p>
            </article>
          ))}
        </section>

        <footer className="glass-foot">
          GuardOps is a demo. Any accuracy figure in the repository comes from a labelled synthetic eval set, not from production.
        </footer>
      </div>
    </div>
  );
}
