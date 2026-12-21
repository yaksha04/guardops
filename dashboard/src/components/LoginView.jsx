import { useState } from "react";
import { login } from "../api.js";

export default function LoginView({ onLogin }) {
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
    <main className="login-screen">
      <form className="neo login-card" onSubmit={submit}>
        <p className="eyebrow">GuardOps</p>
        <h1>Verify the fix before the pull request.</h1>
        <p className="lede">Shared demo password. This screen is not SSO.</p>
        {error ? <p className="alert">{error}</p> : null}
        <label htmlFor="username">Username</label>
        <input id="username" className="neo-inset" value={username} onChange={(event) => setUsername(event.target.value)} autoComplete="username" />
        <label htmlFor="password">Password</label>
        <input id="password" className="neo-inset" type="password" value={password} onChange={(event) => setPassword(event.target.value)} autoComplete="current-password" />
        <button className="neo press" type="submit" disabled={busy}>
          {busy ? "Checking" : "Enter the desk"}
        </button>
      </form>
    </main>
  );
}
