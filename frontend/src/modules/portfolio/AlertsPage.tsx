// Alerts: your rules (market-intelligence-terminal's price above/below, move %, strong news, new results; the
// options radar's view change), the alerts they raised, and how they reach you (in-app always; desktop
// notifications and order-flow alerts if you turn them on). Rules are checked on the server, with no window open.
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { realtime } from "../../api/realtime";
import type { StockCard } from "../../api/market";
import { useAuth } from "../../app/auth";
import { announceUnread, readPrefs, savePrefs, type NotifyPrefs } from "../../app/Notifications";
import { Badge, Card, Empty, ErrorNote, PageHeader, fmtTime, useAsync } from "../../components/ui";
import SymbolSearch from "../market/SymbolSearch";

interface Rule { id: number; symbol: string; kind: string; label: string; value: number | null; repeat: boolean; active: boolean; last_fired: string | null; created_at: string }
interface Ev { id: number; symbol: string; kind: string; title: string; message: string; url: string | null; read: boolean; created_at: string }
interface Overview { kinds: Record<string, string>; rules: Rule[]; events: Ev[]; unread: number }

const NEEDS_VALUE = new Set(["price_above", "price_below", "move_pct"]);
const OPTIONS_SYMS = ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"];

function valueText(r: Rule) {
  if (r.value == null) return "";
  return r.kind === "move_pct" ? `±${r.value}%` : `₹${r.value.toLocaleString("en-IN")}`;
}

export default function AlertsPage() {
  const { user } = useAuth();
  const st = useAsync(() => api<Overview>("/alerts"), []);
  const [err, setErr] = useState<unknown>(null);
  const [form, setForm] = useState({ symbol: "", kind: "price_above", value: "", repeat: false });
  const [prefs, setPrefs] = useState<NotifyPrefs>(() => readPrefs(user?.preferences));
  const [perm, setPerm] = useState(() => ("Notification" in window ? Notification.permission : "unsupported"));
  const d = st.data;
  useEffect(() => { if (d) announceUnread(d.unread); }, [d]);
  // a rule that fires changes both lists (its "last fired" / active state, and a new alert)
  useEffect(() => realtime.subscribe("alerts", () => { void st.reload(); }), []); // eslint-disable-line react-hooks/exhaustive-deps

  const add = () => {
    setErr(null);
    api("/alerts/rules", { method: "POST", json: { symbol: form.symbol, kind: form.kind, value: NEEDS_VALUE.has(form.kind) ? Number(form.value) : null, repeat: form.repeat } })
      .then(() => { setForm({ ...form, value: "" }); void st.reload(); }).catch(setErr);
  };
  const patch = (r: Rule, body: Partial<Rule>) => api(`/alerts/rules/${r.id}`, { method: "PATCH", json: body }).then(() => st.reload()).catch(setErr);
  const del = (r: Rule) => api(`/alerts/rules/${r.id}`, { method: "DELETE" }).then(() => st.reload()).catch(setErr);
  const readAll = () => api("/alerts/events/read", { method: "POST", json: {} }).then(() => st.reload()).catch(setErr);
  const clear = () => api("/alerts/events", { method: "DELETE" }).then(() => st.reload()).catch(setErr);
  const setPref = async (p: NotifyPrefs) => {
    if (p.desktop && "Notification" in window && Notification.permission === "default") setPerm(await Notification.requestPermission());
    setPrefs(p);
    savePrefs(p).catch(setErr);
  };

  return (
    <>
      <PageHeader title="Alerts" subtitle="Rules checked on the server, also with no window open. Alerts appear here, as a pop-up in any open window and, if you allow it, as a desktop notification." />
      <ErrorNote error={st.error || err} />
      <div className="grid grid-2">
        <Card title="New alert">
          <div className="form-inline row" style={{ flexWrap: "wrap", gap: 10 }}>
            <select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>
              {Object.entries(d?.kinds ?? { price_above: "Price goes above" }).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
            {form.kind === "options_view" ? (
              <select value={form.symbol} onChange={(e) => setForm({ ...form, symbol: e.target.value })}>
                <option value="">F&amp;O symbol…</option>
                {OPTIONS_SYMS.map((s) => <option key={s}>{s}</option>)}
              </select>
            ) : (
              <div style={{ minWidth: 220 }}>
                {form.symbol ? <span><b>{form.symbol}</b> <button className="ghost small" onClick={() => setForm({ ...form, symbol: "" })}>change</button></span>
                  : <SymbolSearch onPick={(s: StockCard) => setForm({ ...form, symbol: s.key })} placeholder="Stock or index…" />}
              </div>
            )}
            {NEEDS_VALUE.has(form.kind) && <label className="small">{form.kind === "move_pct" ? "±%" : "₹"} <input style={{ width: 100 }} value={form.value} onChange={(e) => setForm({ ...form, value: e.target.value })} /></label>}
            {(form.kind === "price_above" || form.kind === "price_below") && <label className="check small"><input type="checkbox" checked={form.repeat} onChange={(e) => setForm({ ...form, repeat: e.target.checked })} /> repeat</label>}
            <button className="primary" onClick={add} disabled={!form.symbol || (NEEDS_VALUE.has(form.kind) && !form.value)}>Add</button>
          </div>
          {form.kind === "options_view" && <p className="small muted">Any F&amp;O symbol works (type it on the <Link to="/trading/options">Options Radar</Link> and use 🔔 there). Checked every 2 minutes while NSE trades.</p>}
          <p className="small muted">Price rules fire once (or once per crossing with repeat); a move rule once a day; news rules for strongly positive or negative stories; results rules when NSE's filings feed brings new results. Prices are checked while NSE trades.</p>
        </Card>
        <Card title="How alerts reach you">
          <label className="check small"><input type="checkbox" checked={prefs.desktop} onChange={(e) => setPref({ ...prefs, desktop: e.target.checked })} /> Desktop notifications in this browser</label>
          <div className="small muted">{perm === "denied" ? "This browser blocks notifications for this site: allow them in the site settings." : perm === "unsupported" ? "This browser has no desktop notifications." : perm === "granted" ? "Allowed in this browser." : "The browser will ask once."}</div>
          <label className="check small" style={{ marginTop: 8 }}><input type="checkbox" checked={prefs.orderflow} onChange={(e) => setPref({ ...prefs, orderflow: e.target.checked })} /> Order-flow alerts too (in-zone, approaching an order block, new strong flow, flow flip)</label>
          <div className="small muted">Those come from the <Link to="/trading/order-flow">Order Flow</Link> desk while it runs. Pop-ups show in any open window of this platform.</div>
        </Card>
      </div>

      <Card title={`Your rules (${d?.rules.length ?? 0})`}>
        {d && !d.rules.length && <Empty>No rules yet.</Empty>}
        {d && d.rules.length > 0 && (
          <table className="table small">
            <thead><tr><th>Symbol</th><th>When</th><th>Value</th><th>Repeat</th><th>Last fired</th><th>Active</th><th /></tr></thead>
            <tbody>{d.rules.map((r) => (
              <tr key={r.id} className={r.active ? "" : "muted"}>
                <td><b>{r.symbol}</b></td><td>{r.label}</td><td>{valueText(r)}</td>
                <td>{r.kind.startsWith("price_") ? <input type="checkbox" checked={r.repeat} onChange={(e) => patch(r, { repeat: e.target.checked })} /> : ""}</td>
                <td className="muted">{r.last_fired ? fmtTime(r.last_fired) : "never"}</td>
                <td><input type="checkbox" checked={r.active} onChange={(e) => patch(r, { active: e.target.checked })} /></td>
                <td><button className="ghost danger small" onClick={() => del(r)}>Delete</button></td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </Card>

      <Card title={<>Alerts {d && d.unread > 0 && <Badge tone="info">{d.unread} new</Badge>}</>}
        actions={<><button className="small" onClick={readAll} disabled={!d?.unread}>Mark all read</button> <button className="small" onClick={clear} disabled={!d?.events.length}>Clear</button></>}>
        {d && !d.events.length && <Empty>No alerts yet.</Empty>}
        {d && d.events.length > 0 && (
          <table className="table small">
            <tbody>{d.events.map((e) => (
              <tr key={e.id} className={e.read ? "" : "row-hi"}>
                <td className="muted" style={{ whiteSpace: "nowrap" }}>{fmtTime(e.created_at)}</td>
                <td><b>{e.title}</b><div>{e.message}{e.url && <> · <a href={e.url} target="_blank" rel="noreferrer">source</a></>}</div></td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </Card>
    </>
  );
}
