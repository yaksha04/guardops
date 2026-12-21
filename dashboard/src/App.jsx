import { useEffect, useState } from "react";
import { getSession } from "./api.js";
import Dashboard from "./components/Dashboard.jsx";
import LoginView from "./components/LoginView.jsx";

export default function App() {
  const [session, setSession] = useState(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    getSession()
      .then(setSession)
      .catch(() => setSession(null))
      .finally(() => setReady(true));
  }, []);

  if (!ready) {
    return (
      <main className="boot">
        <div className="neo boot-card">Checking the session</div>
      </main>
    );
  }

  if (!session?.authenticated) {
    return <LoginView onLogin={setSession} />;
  }

  return <Dashboard session={session} onLogout={() => setSession(null)} />;
}
