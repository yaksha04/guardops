import { useCallback, useEffect, useState } from "react";
import { getSession } from "./api.js";
import Dashboard from "./components/Dashboard.jsx";
import LandingPage from "./components/LandingPage.jsx";
import LoginView from "./components/LoginView.jsx";

function currentPath() {
  return window.location.pathname.replace(/\/+$/, "") || "/";
}

export default function App() {
  const [session, setSession] = useState(null);
  const [ready, setReady] = useState(false);
  const [path, setPath] = useState(currentPath);

  useEffect(() => {
    getSession()
      .then(setSession)
      .catch(() => setSession(null))
      .finally(() => setReady(true));
    const onPop = () => setPath(currentPath());
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const go = useCallback((next, replace = false) => {
    if (currentPath() !== next) {
      window.history[replace ? "replaceState" : "pushState"]({}, "", next);
    }
    setPath(next);
    window.scrollTo(0, 0);
  }, []);

  if (!ready) {
    return (
      <main className="glass-page boot">
        <div className="glass-card boot-card">Checking the session</div>
      </main>
    );
  }

  const signedIn = Boolean(session?.authenticated);
  const dashboard = () => (
    <Dashboard session={session} onLogout={() => { setSession(null); go("/", true); }} />
  );

  if (signedIn) {
    return dashboard();
  }

  if (path === "/signin") {
    return (
      <LoginView
        onLogin={(next) => { setSession(next); go("/", true); }}
        onBack={() => go("/")}
      />
    );
  }

  return <LandingPage onSignIn={() => go("/signin")} />;
}
