import { useCallback, useEffect, useLayoutEffect, useState } from "react";
import { flushSync } from "react-dom";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import CommandPalette, { usePaletteHotkey } from "./CommandPalette";
import { api, auth } from "../api/client";
import { realtime } from "../api/realtime";
import { useAuth } from "./auth";
import { NAV } from "./nav";
import { useModules } from "./modules";
import TickerTape from "../modules/market/TickerTape";
import Notifications from "./Notifications";

interface Clock {
  now_ist: string;
  phase: string;
  is_open: boolean;
  next_open: string;
  holiday: string | null;
}

interface JobView {
  id: string;
  label: string;
  state: string;
  progress: { done: number; total: number; what: string };
}

const PHASE_LABEL: Record<string, string> = {
  LIVE: "NSE open", PRE_OPEN: "Pre-open", BEFORE_OPEN: "Closed", AFTER_CLOSE: "Closed",
  WEEKEND: "Weekend", HOLIDAY: "Holiday",
};

function useTheme() {
  const [theme, setTheme] = useState(() => localStorage.getItem("utp.theme") ??
    (matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark"));
  useLayoutEffect(() => {  // layout effect: applied inside the theme view transition
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("utp.theme", theme);
  }, [theme]);
  const toggle = () => {
    const next = theme === "dark" ? "light" : "dark";
    const doc = document as Document & { startViewTransition?: (cb: () => void) => unknown };
    if (doc.startViewTransition && document.documentElement.dataset.motion !== "reduced") doc.startViewTransition(() => flushSync(() => setTheme(next)));
    else setTheme(next);
  };
  return [theme, toggle] as const;
}

function ClockPill() {
  const [clock, setClock] = useState<Clock | null>(null);
  useEffect(() => {
    const load = () => api<Clock>("/market/clock").then(setClock).catch(() => undefined);
    void load();
    const t = window.setInterval(load, 60000);
    return () => window.clearInterval(t);
  }, []);
  if (!clock) return null;
  const tone = clock.is_open ? "good" : clock.phase === "PRE_OPEN" ? "warn" : "neutral";
  return (
    <span className={`pill pill-${tone}`} title={clock.holiday ?? `Next open ${clock.next_open}`}>
      {PHASE_LABEL[clock.phase] ?? clock.phase}
      {!clock.is_open && <span className="muted"> · opens {new Date(clock.next_open).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" })}</span>}
    </span>
  );
}

function JobTray() {
  const [jobs, setJobs] = useState<Record<string, JobView>>({});
  useEffect(() => realtime.subscribe("jobs", (d) => {
    const j = d as JobView;
    setJobs((prev) => {
      const next = { ...prev, [j.id]: j };
      if (j.state !== "running") window.setTimeout(() => setJobs((p) => {
        const { [j.id]: _, ...rest } = p;
        return rest;
      }), 8000);
      return next;
    });
  }), []);
  const list = Object.values(jobs);
  if (!list.length) return null;
  return (
    <div className="job-tray">
      <div className="nav-group-label">Running in background</div>
      {list.map((j) => (
        <div key={j.id} className={`job job-${j.state}`}>
          <span>{j.label}</span>
          <span className="muted">
            {j.state === "running" ? (j.progress.total ? `${j.progress.done}/${j.progress.total}` : "…") : j.state}
          </span>
        </div>
      ))}
    </div>
  );
}

export default function Layout() {
  const { user, can } = useAuth();
  const modules = useModules();
  const nav = useNavigate();
  const [theme, toggleTheme] = useTheme();
  const [ws, setWs] = useState(realtime.status);
  useEffect(() => realtime.onStatus(setWs), []);
  const loc = useLocation();
  const [palette, setPalette] = useState(false);
  const openPalette = useCallback(() => setPalette(true), []);
  usePaletteHotkey(openPalette);
  const [navOpen, setNavOpen] = useState(false);
  useEffect(() => setNavOpen(false), [loc.pathname]);

  return (
    <div className="shell">
      {navOpen && <div className="nav-scrim" onClick={() => setNavOpen(false)} />}
      <aside className={`sidebar${navOpen ? " open" : ""}`}>
        <div className="brand"><span className="brand-mark" aria-hidden="true" /><span className="brand-text">Unified Trading</span></div>
        <nav>
          {NAV.map((g) => {
            const items = g.items.filter((i) => !i.minRole || can(i.minRole));
            if (!items.length) return null;
            return (
              <div key={g.label} className="nav-group">
                <div className="nav-group-label">{g.label}</div>
                {items.map((i) => {
                  const planned = modules[i.module]?.status !== "integrated";
                  return (
                    <NavLink key={i.path} to={i.path} end={i.path === "/"} className={({ isActive }) => `nav-item${isActive ? " active" : ""}${planned ? " planned" : ""}`}>
                      {i.label}
                      {planned && <span className="nav-phase">P{modules[i.module]?.phase ?? "?"}</span>}
                    </NavLink>
                  );
                })}
              </div>
            );
          })}
        </nav>
        <JobTray />
      </aside>
      <div className="main">
        <header className="topbar">
          <button className="ghost nav-toggle" aria-label="Menu" aria-expanded={navOpen} onClick={() => setNavOpen((v) => !v)}>☰</button>
          <button className="pal-open" onClick={openPalette} title="Search pages, actions and stocks"><span>⌕ Search…</span><span className="pal-keys"><kbd>Ctrl</kbd><kbd>K</kbd></span></button>
          <ClockPill />
          <span className={`pill pill-${ws === "open" ? "good" : "neutral"}`} title="Real-time connection">
            <span className={`ws-dot${ws === "open" ? " on" : ""}`} />{ws === "open" ? "Live link" : "Reconnecting"}
          </span>
          <span className="pill pill-neutral pill-readonly" title="No order is ever placed by this platform">Read-only: no orders placed</span>
          <div className="spacer" />
          {modules.alerts?.status === "integrated" && <Notifications />}
          <button className="ghost" onClick={toggleTheme}>{theme === "dark" ? "☀ Light" : "☾ Dark"}</button>
          <span className="who">
            {user?.display_name} <span className="muted">({user?.role})</span>
          </span>
          <button className="ghost" onClick={async () => { await auth.logout(); nav("/login"); }}>Sign out</button>
        </header>
        {modules.market_data?.status === "integrated" && <TickerTape />}
        <main className="content">
          <div key={loc.pathname} className="page-enter"><Outlet /></div>
        </main>
        {palette && <CommandPalette onClose={() => setPalette(false)} toggleTheme={toggleTheme} />}
        <footer className="footer muted">
          Education and tooling, not investment advice. Not SEBI-registered research.
        </footer>
      </div>
    </div>
  );
}
