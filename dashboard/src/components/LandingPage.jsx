import { useEffect, useRef, useState } from "react";
import "../landing.css";

const STEPS = [
  {
    step: "01",
    title: "Hide Secrets",
    status: "SAFE",
    summary: "Removes passwords, tokens, and emails before AI sees your logs.",
    proof: "Private keys never leave your safe zone.",
  },
  {
    step: "02",
    title: "Block Tricks",
    status: "SHIELDED",
    summary: "Spots and ignores fake commands hidden inside broken build logs.",
    proof: "20/20 trick tests blocked with zero leaks.",
  },
  {
    step: "03",
    title: "Find the Cause",
    status: "FOUND",
    summary: "Matches past incidents and points to the exact line that failed.",
    proof: "55/55 accuracy on real error logs.",
  },
  {
    step: "04",
    title: "Test in Safe Box",
    status: "TESTED",
    summary: "Tries the fix inside a private box first to prove tests pass.",
    proof: "Only working fixes reach your screen.",
  },
  {
    step: "05",
    title: "Safety Gate",
    status: "CHECKED",
    summary: "Checks strict safety rules. If anything looks wrong, it stops.",
    proof: "Auto-blocks if the safety guard is offline.",
  },
  {
    step: "06",
    title: "Your Approval",
    status: "READY",
    summary: "Opens a GitHub Draft PR and alerts Slack only after you click Approve.",
    proof: "Live-proven on GitHub Draft PR #1 + Slack.",
  },
];

const COMPARE = {
  before: {
    label: "Before",
    cards: [
      { title: "Hours reading logs" },
      { title: "Risk of leaking keys" },
      { title: "Untested AI guesses" },
      { title: "No control" },
    ],
  },
  after: {
    label: "With GuardOps",
    cards: [
      { title: "Instant root cause" },
      { title: "Secrets auto-hidden" },
      { title: "Tested before review" },
      { title: "One-click approval" },
    ],
  },
};

const PLUGINS = [
  {
    id: "github",
    tag: "MCP CONNECTOR",
    name: "GitHub MCP",
    badge: "Human-approved Draft PRs",
    role: "Reads failed builds and opens Draft PRs, never pushes to main.",
    points: ["Draft PRs only, no auto-merge", "Safe demo mode + real repo mode", "Live-tested on GitHub PR #1"],
  },
  {
    id: "slack",
    tag: "MCP CONNECTOR",
    name: "Slack Notifier MCP",
    badge: "Reliable team alerts",
    role: "Sends short fix summaries and review links to your team channel.",
    points: ["Instant channel alerts", "Auto-retries if Slack hiccups", "Zero secrets in alert messages"],
  },
  {
    id: "opa",
    tag: "SAFETY PLUGIN",
    name: "OPA Policy Guard",
    badge: "0 unapproved actions",
    role: "A security bouncer that checks every outside tool before it runs.",
    points: ["Protects sensitive files & branches", "Blocks everything if rules fail", "Clear log of every decision"],
  },
  {
    id: "sandbox",
    tag: "TESTING PLUGIN",
    name: "Isolated Test Box",
    badge: "Proven fixes only",
    role: "Runs the suggested fix privately so you never review a broken patch.",
    points: ["No internet during test runs", "Checks real pass/fail output", "Stops half-baked PRs"],
  },
];

const METRICS = [
  { metric: "55 / 55", label: "Accuracy Gate", note: "Passed every test case with zero safety slips." },
  { metric: "0", label: "Surprise Changes", note: "Nothing touches GitHub without your click." },
  { metric: "152", label: "Auto Tests", note: "Checked automatically on every live update." },
  { metric: "9 / 9", label: "Live POC Checks", note: "End-to-end proof with GitHub & Slack." },
];

const NAV_LINKS = [
  ["how", "How it works"],
  ["compare", "Before & After"],
  ["plugins", "Plugins & MCP"],
  ["results", "Results"],
];

const STEP_MS = 2600;

function prefersReducedMotion() {
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
}

function scrollToId(id) {
  const el = document.getElementById(id);
  if (!el) return;
  el.scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "start" });
}

export default function LandingPage({ signedIn = false, user = "", onSignIn, onCreateAccount, onOpenApp }) {
  const pageRef = useRef(null);
  const [active, setActive] = useState(0);
  const [playing, setPlaying] = useState(() => !prefersReducedMotion());
  const [compare, setCompare] = useState("after");
  const [plugin, setPlugin] = useState(0);

  const primary = signedIn ? onOpenApp : onSignIn;
  const primaryLabel = signedIn ? "Open dashboard" : "Sign in";

  // Mouse-tracking silver spotlight.
  useEffect(() => {
    const page = pageRef.current;
    if (!page || prefersReducedMotion()) return undefined;
    let frame = 0;
    const onMove = (event) => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        page.style.setProperty("--mx", `${event.clientX}px`);
        page.style.setProperty("--my", `${event.clientY}px`);
      });
    };
    window.addEventListener("pointermove", onMove, { passive: true });
    return () => {
      window.removeEventListener("pointermove", onMove);
      cancelAnimationFrame(frame);
    };
  }, []);

  // Scroll reveal with spring curves.
  useEffect(() => {
    const page = pageRef.current;
    if (!page) return undefined;
    const items = page.querySelectorAll("[data-reveal]");
    if (prefersReducedMotion() || !("IntersectionObserver" in window)) {
      items.forEach((el) => el.classList.add("kl-in"));
      return undefined;
    }
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add("kl-in");
            observer.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.15, rootMargin: "0px 0px -8% 0px" },
    );
    items.forEach((el) => observer.observe(el));
    return () => observer.disconnect();
  }, []);

  // Auto-play through the six steps.
  useEffect(() => {
    if (!playing) return undefined;
    const timer = window.setInterval(() => setActive((i) => (i + 1) % STEPS.length), STEP_MS);
    return () => window.clearInterval(timer);
  }, [playing]);

  function pickStep(index) {
    setActive(index);
    setPlaying(false);
  }

  const current = PLUGINS[plugin];
  const side = COMPARE[compare];
  const progress = ((active + 1) / STEPS.length) * 100;

  return (
    <div className="glass-page kl" ref={pageRef}>
      <div className="kl-spotlight" aria-hidden="true" />
      <div className="kl-orb kl-orb-a" aria-hidden="true" />
      <div className="kl-orb kl-orb-b" aria-hidden="true" />

      <header className="kl-nav-wrap">
        <nav className="kl-nav" aria-label="Main">
          <a className="kl-brand" href="/" onClick={(e) => { e.preventDefault(); window.scrollTo({ top: 0, behavior: prefersReducedMotion() ? "auto" : "smooth" }); }}>
            <span className="kl-logo" aria-hidden="true">✦</span>
            GuardOps
          </a>
          <div className="kl-links">
            {NAV_LINKS.map(([id, label]) => (
              <a key={id} href={`#${id}`} onClick={(e) => { e.preventDefault(); scrollToId(id); }}>
                {label}
              </a>
            ))}
          </div>
          <button className="kl-btn kl-btn-silver kl-btn-sm" type="button" onClick={primary}>
            {primaryLabel}
          </button>
        </nav>
      </header>

      <main className="kl-main">
        <section className="kl-hero" aria-labelledby="kl-hero-title">
          <p className="kl-pill-tag kl-rise" style={{ "--d": "0ms" }}>
            <span className="kl-dot" aria-hidden="true" />
            AI BUILD FIXER • HUMAN ALWAYS IN CONTROL
          </p>
          <h1 id="kl-hero-title" className="kl-rise" style={{ "--d": "90ms" }}>
            Your build broke. <span className="kl-silver">GuardOps fixes it safely.</span>
          </h1>
          <p className="kl-sub kl-rise" style={{ "--d": "180ms" }}>
            Reads error logs, tests the fix in a safe box, and waits for your okay before touching GitHub or Slack.
          </p>
          <div className="kl-actions kl-rise" style={{ "--d": "270ms" }}>
            <button className="kl-btn kl-btn-silver" type="button" onClick={primary}>
              {signedIn ? `Signed in as ${user}. Open dashboard` : "Get Started / Sign in"}
            </button>
            <button className="kl-btn kl-btn-glass" type="button" onClick={() => scrollToId("how")}>
              See How It Works
            </button>
          </div>
        </section>

        <section id="how" className="kl-section" aria-labelledby="kl-how-title">
          <div className="kl-head" data-reveal>
            <div>
              <p className="kl-kicker">How it works</p>
              <h2 id="kl-how-title">6 simple steps from error to fix</h2>
            </div>
            <button
              className="kl-toggle-play"
              type="button"
              aria-pressed={playing}
              onClick={() => setPlaying((p) => !p)}
            >
              <span className={`kl-play-dot ${playing ? "on" : ""}`} aria-hidden="true" />
              Auto-play: {playing ? "On" : "Paused"}
            </button>
          </div>

          <div className="kl-progress" data-reveal aria-hidden="true">
            <div className="kl-progress-fill" style={{ width: `${progress}%` }} />
          </div>

          <ol className="kl-steps">
            {STEPS.map((s, i) => (
              <li key={s.step} data-reveal style={{ "--d": `${i * 70}ms` }}>
                <button
                  type="button"
                  className={`kl-step ${i === active ? "active" : ""} ${i < active ? "done" : ""}`}
                  aria-pressed={i === active}
                  onClick={() => pickStep(i)}
                >
                  <span className="kl-step-top">
                    <span className="kl-step-no">{s.step}</span>
                    <span className="kl-step-status">{s.status}</span>
                  </span>
                  <span className="kl-step-title">{s.title}</span>
                  <span className="kl-step-summary">{s.summary}</span>
                  <span className="kl-step-proof">
                    <span aria-hidden="true">✓</span> {s.proof}
                  </span>
                </button>
              </li>
            ))}
          </ol>
        </section>

        <section id="compare" className="kl-section" aria-labelledby="kl-compare-title">
          <div className="kl-head center" data-reveal>
            <div>
              <p className="kl-kicker">The problem it solves</p>
              <h2 id="kl-compare-title">Before vs With GuardOps</h2>
            </div>
            <div className="kl-switch" role="tablist" aria-label="Before or with GuardOps">
              {["before", "after"].map((key) => (
                <button
                  key={key}
                  type="button"
                  role="tab"
                  aria-selected={compare === key}
                  className={`kl-switch-option ${compare === key ? "active" : ""}`}
                  onClick={() => setCompare(key)}
                >
                  {COMPARE[key].label}
                </button>
              ))}
            </div>
          </div>
          <div className={`kl-compare ${compare}`} key={compare}>
            {side.cards.map((c, i) => (
              <article className="kl-compare-card" key={c.title} style={{ "--d": `${i * 70}ms` }}>
                <span className="kl-compare-icon" aria-hidden="true">{compare === "before" ? "✕" : "✓"}</span>
                <h3>{c.title}</h3>
              </article>
            ))}
          </div>
        </section>

        <section id="plugins" className="kl-section" aria-labelledby="kl-plugins-title">
          <div className="kl-head center" data-reveal>
            <div>
              <p className="kl-kicker">Under the hood</p>
              <h2 id="kl-plugins-title">Plugins &amp; MCP tools inside</h2>
            </div>
          </div>
          <div className="kl-inspector" data-reveal>
            <div className="kl-plugin-list" role="tablist" aria-label="Plugins and MCP tools">
              {PLUGINS.map((p, i) => (
                <button
                  key={p.id}
                  type="button"
                  role="tab"
                  aria-selected={plugin === i}
                  className={`kl-plugin-item ${plugin === i ? "active" : ""}`}
                  onClick={() => setPlugin(i)}
                >
                  <span className="kl-plugin-tag">{p.tag}</span>
                  <span className="kl-plugin-name">{p.name}</span>
                </button>
              ))}
            </div>
            <div className="kl-plugin-detail" key={current.id} role="tabpanel">
              <div className="kl-plugin-detail-head">
                <span className="kl-plugin-tag">{current.tag}</span>
                <span className="kl-badge">{current.badge}</span>
              </div>
              <h3>{current.name}</h3>
              <p className="kl-plugin-role">{current.role}</p>
              <ul className="kl-checks">
                {current.points.map((pt) => (
                  <li key={pt}><span aria-hidden="true">✓</span>{pt}</li>
                ))}
              </ul>
            </div>
          </div>
        </section>

        <section id="results" className="kl-section" aria-labelledby="kl-results-title">
          <div className="kl-head center" data-reveal>
            <div>
              <p className="kl-kicker">Results</p>
              <h2 id="kl-results-title">Proven numbers</h2>
            </div>
          </div>
          <div className="kl-metrics">
            {METRICS.map((m, i) => (
              <article className="kl-metric" key={m.label} data-reveal style={{ "--d": `${i * 80}ms` }}>
                <div className="kl-metric-value">{m.metric}</div>
                <div className="kl-metric-label">{m.label}</div>
                <p>{m.note}</p>
              </article>
            ))}
          </div>
        </section>

        <section className="kl-cta" data-reveal aria-labelledby="kl-cta-title">
          <h2 id="kl-cta-title">Ready to fix builds safely?</h2>
          <p>Sign in or create an account to try it.</p>
          <div className="kl-actions">
            {signedIn ? (
              <button className="kl-btn kl-btn-silver" type="button" onClick={onOpenApp}>Open dashboard</button>
            ) : (
              <>
                <button className="kl-btn kl-btn-silver" type="button" onClick={onSignIn}>Sign in</button>
                <button className="kl-btn kl-btn-glass" type="button" onClick={onCreateAccount || onSignIn}>Create Account</button>
              </>
            )}
          </div>
        </section>

        <footer className="kl-foot">GuardOps • AI fixes builds. You stay in control.</footer>
      </main>
    </div>
  );
}
