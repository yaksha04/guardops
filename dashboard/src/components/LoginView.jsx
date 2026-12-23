import { useState } from "react";
import { login } from "../api.js";

export default function LoginView({ onLogin, onBack }) {
  const [username, setUsername] = useState("demo");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      onLogin(await login(username, password));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="glass-page">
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
          <form className="glass-card glass-auth-card" onSubmit={submit}>
            <p className="glass-eyebrow">Sign in</p>
            <h1>Welcome to GuardOps</h1>
            <p className="glass-lede small">Sign in with the shared demo account to open the incident desk.</p>
            {error ? <p className="glass-alert" role="alert">{error}</p> : null}
            <label htmlFor="username">Username</label>
            <input id="username" className="glass-input" value={username} onChange={(event) => setUsername(event.target.value)} autoComplete="username" />
            <label htmlFor="password">Password</label>
            <input id="password" className="glass-input" type="password" value={password} onChange={(event) => setPassword(event.target.value)} autoComplete="current-password" />
            <button className="glass-pill solid wide" type="submit" disabled={busy}>
              {busy ? "Checking" : "Sign in"}
            </button>
          </form>
        </main>
      </div>
    </div>
  );
}
