// Alert delivery in the browser (Phase 7): the user's rule alerts arrive on the `alerts` topic (only their
// own), order-flow alerts on `orderflow:alert` when the user turned them on. Each shows as an in-app toast and,
// if the user allowed it, as a desktop notification. The bell counts unread rule alerts.
// market-intelligence-terminal showed macOS notifications from its desktop app; options-strategy-radar used the
// browser Notification API; tredye-noti showed in-page toasts.
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client";
import { realtime } from "../api/realtime";
import { useAuth } from "./auth";

export interface NotifyPrefs { desktop: boolean; orderflow: boolean }
const PREF_EVENT = "utp:notify-prefs";

export function readPrefs(p: Record<string, unknown> | undefined): NotifyPrefs {
  const n = (p?.notify ?? {}) as Partial<NotifyPrefs>;
  return { desktop: n.desktop ?? false, orderflow: n.orderflow ?? false };
}

export async function savePrefs(prefs: NotifyPrefs): Promise<void> {
  await api("/auth/me/preferences", { method: "PUT", json: { notify: prefs } });
  window.dispatchEvent(new CustomEvent(PREF_EVENT, { detail: prefs }));
}

export function announceUnread(n: number) {
  window.dispatchEvent(new CustomEvent("utp:alerts-unread", { detail: n }));
}

interface Toast { id: string; title: string; body: string; tone: "info" | "good" | "bad" | "warn"; link: string }

function desktop(title: string, body: string, enabled: boolean) {
  if (!enabled || !("Notification" in window) || Notification.permission !== "granted") return;
  try { new Notification(title, { body }); } catch { /* some browsers only allow it from a service worker */ }
}

export default function Notifications() {
  const { user } = useAuth();
  const nav = useNavigate();
  const [prefs, setPrefs] = useState<NotifyPrefs>(() => readPrefs(user?.preferences));
  const [unread, setUnread] = useState(0);
  const [toasts, setToasts] = useState<Toast[]>([]);

  useEffect(() => setPrefs(readPrefs(user?.preferences)), [user]);
  useEffect(() => {
    const onPrefs = (e: Event) => setPrefs((e as CustomEvent<NotifyPrefs>).detail);
    const onUnread = (e: Event) => setUnread((e as CustomEvent<number>).detail);
    window.addEventListener(PREF_EVENT, onPrefs);
    window.addEventListener("utp:alerts-unread", onUnread);
    return () => { window.removeEventListener(PREF_EVENT, onPrefs); window.removeEventListener("utp:alerts-unread", onUnread); };
  }, []);
  useEffect(() => {
    if (!user) return;
    api<{ unread: number }>("/alerts/events?limit=1").then((r) => setUnread(r.unread)).catch(() => undefined);
  }, [user]);

  const push = (t: Toast) => {
    setToasts((prev) => [t, ...prev].slice(0, 4));
    window.setTimeout(() => setToasts((prev) => prev.filter((x) => x.id !== t.id)), 9000);
  };

  useEffect(() => realtime.subscribe("alerts", (d) => {
    const e = d as { id: number; type?: string; title: string; message: string; kind: string; symbol: string };
    if (e.type !== "rule") return;
    setUnread((n) => n + 1);
    push({ id: `r${e.id}`, title: e.title, body: e.message, tone: e.kind === "price_below" ? "bad" : "info", link: "/portfolio/alerts" });
    desktop(e.title, e.message, prefs.desktop);
  }), [prefs.desktop]);

  useEffect(() => {
    if (!prefs.orderflow) return;
    return realtime.subscribe("orderflow:alert", (d) => {
      const a = d as { id: number; symbol: string; title: string; message: string; side?: string; source_mode?: string };
      const title = a.title || `${a.symbol} order-flow alert`;
      push({ id: `f${a.id}`, title, body: a.message, tone: a.side === "BEAR" ? "bad" : "good", link: "/trading/order-flow" });
      desktop(title, a.message, prefs.desktop);
    });
  }, [prefs.orderflow, prefs.desktop]);

  return (
    <>
      <button className="ghost bell" title="Alerts" onClick={() => nav("/portfolio/alerts")}>
        🔔{unread > 0 && <span className="bell-count">{unread > 99 ? "99+" : unread}</span>}
      </button>
      {toasts.length > 0 && (
        <div className="toasts" role="region" aria-label="Notifications">
          {toasts.map((t) => (
            <div key={t.id} className={`toast toast-${t.tone}`} onClick={() => { nav(t.link); setToasts((p) => p.filter((x) => x.id !== t.id)); }}>
              <b>{t.title}</b>
              <div className="small">{t.body}</div>
            </div>
          ))}
        </div>
      )}
    </>
  );
}
