export default function LandingPage({ signedIn = false, user = "", onSignIn, onOpenApp }) {
  return (
    <div className="glass-page glass-minimal">
      <div className="glass-shell">
        <header className="glass-nav">
          <a className="glass-brand" href="/">
            <span className="glass-logo" aria-hidden="true">✦</span>
            GuardOps
          </a>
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

        <main className="glass-card glass-hero glass-minimal-hero">
          <p className="glass-eyebrow">CI/CD triage assistant</p>
          <h1>Verify the fix before the pull request.</h1>
          <p className="glass-lede">
            GuardOps reads a failed CI/CD log, proposes a fix, checks it in a sandbox, and opens a draft pull request
            only after policy and a person allow it.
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
          </div>
        </main>
      </div>
    </div>
  );
}
