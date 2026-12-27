import { useState } from "react";
import { login, signup } from "../api.js";

/**
 * Ask the browser to save the username and password through the standard
 * Credential Management API. Browsers without it, or that decline, are ignored.
 */
async function rememberCredentials(username, password) {
  if (typeof window !== "undefined" && "PasswordCredential" in window && navigator.credentials?.store) {
    try {
      const cred = new window.PasswordCredential({ id: username.trim(), password });
      await navigator.credentials.store(cred);
    } catch {
      // Ignore browsers that block or decline Credential Management API.
    }
  }
}

export default function LoginView({ onLogin, onBack, initialMode = "existing" }) {
  const [mode, setMode] = useState(initialMode);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const isNew = mode === "new";

  function switchMode(next) {
    setMode(next);
    setError("");
    setPassword("");
    setConfirm("");
  }

  async function handleSubmit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const session = isNew ? await signup(username, password, confirm) : await login(username, password);
      await rememberCredentials(username, password);
      onLogin(session);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="glass-page login-grey">
      <div className="glass-shell">
        <header className="glass-nav">
          <button className="glass-brand plain" type="button" onClick={onBack}>
            <span className="glass-logo" aria-hidden="true">✦</span>
            GuardOps
          </button>
          <button className="glass-pill" type="button" onClick={onBack}>
            Back to home
          </button>
        </header>
        <main className="glass-auth">
          <form
              className="glass-card glass-auth-card"
              method="post"
              action={isNew ? "/api/signup" : "/api/login"}
              autoComplete="on"
              onSubmit={handleSubmit}
            >
            <p className="glass-eyebrow">{isNew ? "New user" : "Existing user"}</p>
            <h1>{isNew ? "Create your account" : "Welcome back"}</h1>
            <div className="glass-switch" role="tablist" aria-label="Account type">
              <button
                type="button"
                role="tab"
                aria-selected={!isNew}
                className={`glass-switch-option ${!isNew ? "active" : ""}`}
                onClick={() => switchMode("existing")}
              >
                Existing user
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={isNew}
                className={`glass-switch-option ${isNew ? "active" : ""}`}
                onClick={() => switchMode("new")}
              >
                New user
              </button>
            </div>
            <p className="glass-lede small">
              {isNew
                ? "Pick a username and a password of at least 8 characters."
                : "Sign in with an account you created, or with the demo account."}
            </p>
            {error ? <p className="glass-alert" role="alert">{error}</p> : null}
            <label htmlFor="username">Username</label>
            <input
              id="username"
              name="username"
              className="glass-input"
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              autoComplete="username"
              placeholder={isNew ? "Choose a username" : "Your username"}
            />
            <label htmlFor="password">Password</label>
            <input
              id="password"
              name="password"
              className="glass-input"
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoComplete={isNew ? "new-password" : "current-password"}
            />
            {isNew ? (
              <>
                <label htmlFor="confirm">Confirm password</label>
                <input
                  id="confirm"
                  name="confirm"
                  className="glass-input"
                  type="password"
                  value={confirm}
                  onChange={(event) => setConfirm(event.target.value)}
                  autoComplete="new-password"
                />
              </>
            ) : null}
            <button className="glass-pill solid wide" type="submit" disabled={busy}>
              {busy ? "Checking" : isNew ? "Create account" : "Sign in"}
            </button>
            <p className="glass-note">
              New accounts are stored on the server disk. On the free hosted deploy that disk is reset on a redeploy,
              so a created account may need to be created again.
            </p>
          </form>
        </main>
      </div>
    </div>
  );
}
