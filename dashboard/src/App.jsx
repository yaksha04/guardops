import { useCallback, useEffect, useState } from "react";
import { getSession } from "./api.js";
import Dashboard from "./components/Dashboard.jsx";
import LandingPage from "./components/LandingPage.jsx";
import LoginView from "./components/LoginView.jsx";

export const LANDING = "/";
export const SIGNIN = "/signin";
export const APP = "/app";

function currentPath() {
  const path = window.location.pathname.replace(/\/+$/, "") || "/";
  // Portal sub-pages (/app/overview, /app/triage, ...) all belong to the signed-in main page.
  if (path.startsWith(`${APP}/`)) return APP;
  return path;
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
    // Keep any query string (e.g. ?mode=new) in the URL but route on the path only.
    setPath(next.split("?")[0].replace(/\/+$/, "") || "/");
    window.scrollTo(0, 0);
  }, []);

  const signedIn = Boolean(session?.authenticated);
  // The main page is only for a signed-in visitor. Anyone else who opens /app goes to sign-in.
  const guarded = path === APP && ready && !signedIn;

  useEffect(() => {
    if (guarded) go(SIGNIN, true);
  }, [guarded, go]);

  if (!ready) {
    return (
      <main className="glass-page boot login-grey">
        <div className="glass-card boot-card">Checking the session</div>
      </main>
    );
  }

  if (path === APP && signedIn) {
    return (
      <Dashboard
        session={session}
        onHome={() => go(LANDING)}
        onLogout={() => { setSession(null); go(LANDING, true); }}
      />
    );
  }

  if (path === SIGNIN || guarded) {
    if (signedIn) {
      return (
        <LandingPage signedIn user={session.user} onOpenApp={() => go(APP)} />
      );
    }
    return (
      <LoginView
        initialMode={new URLSearchParams(window.location.search).get("mode") === "new" ? "new" : "existing"}
        onLogin={(next) => { setSession(next); go(APP, true); }}
        onBack={() => go(LANDING)}
      />
    );
  }

  return (
    <LandingPage
      signedIn={signedIn}
      user={session?.user || ""}
      onSignIn={() => go(SIGNIN)}
      onCreateAccount={() => go(`${SIGNIN}?mode=new`)}
      onOpenApp={() => go(APP)}
    />
  );
}
