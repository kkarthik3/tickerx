// Day Trade desk (dalal-street-dashboard): market clock, opening-range breakouts on your watchlist,
// a trade plan sized to your risk limits with every rule checked, an order ticket to copy into your
// broker, today's log and your risk settings. The platform never places orders.
import { useState } from "react";
import { api } from "../../api/client";
import { fmtPrice } from "../../api/market";
import { useAuth } from "../../app/auth";
import { Badge, Card, Empty, ErrorNote, PageHeader, useAsync } from "../../components/ui";
import { num } from "../markets/shared";
import { SourceLink, type Src } from "../research/common";

type Cfg = Record<string, number | string | boolean | string[]>;
interface Clock { now_ist: string; hm: string; open: boolean; pre_open: boolean; trading_day: boolean; holiday: string | null; next_open: string }
interface Trade { id: number; date: string; time: string; symbol: string; qty: number; entry: number; max_loss: number }
interface State { config: Cfg; defaults: Cfg; clock: Clock; today: Trade[]; watchlist: string[] }
interface Orb { symbol: string; session: string; or_high: number; or_low: number; or_mid: number; or_end: string; triggered: boolean; trigger_time: string | null; trigger_price: number | null; last: number; last_time: string; source?: Src }
interface Plan {
  plan: { entry: number; stop: number; target: number; risk_per_share: number; target_r: number };
  sized: { qty: number; decided_by: string; value: number; max_loss: number; gain_at_target: number; charges_round_trip: number; leverage: number };
  risk: { pass: boolean; checks: { ok: boolean; rule: string; detail: string }[] };
  ticket: Record<string, unknown>; quote: { price?: number; circuit_high?: number; circuit_low?: number } | null; note: string;
}

const LABELS: Record<string, string> = {
  budget: "Trading capital ₹", cash_buffer_pct: "Cash buffer %", max_position_pct: "Max position % of capital", max_order_value: "Max order value ₹",
  max_loss_per_trade: "Max loss per trade ₹", max_daily_loss: "Max daily loss ₹", max_trades_per_day: "Max trades a day", min_reward_risk: "Min reward : risk",
  no_entries_before: "No entries before", no_entries_after: "No entries after", flat_by: "Square off by", allow_leverage: "Allow MIS leverage", blocked: "Blocked symbols",
};

export default function DayTradePage() {
  const { user } = useAuth();
  const canEdit = user?.role === "trader" || user?.role === "admin";
  const st = useAsync(() => api<State>("/daytrade/state"), []);
  const [orb, setOrb] = useState<{ rows: Orb[]; errors: string[]; minutes: number } | null>(null);
  const [orbMin, setOrbMin] = useState(15);
  const [orbSyms, setOrbSyms] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [form, setForm] = useState({ symbol: "", entry: "", stop_rule: "pct", stop_value: "1", or_low: "", or_mid: "", target_r: "2", product: "MIS" });
  const [plan, setPlan] = useState<Plan | null>(null);
  const [edit, setEdit] = useState<Cfg | null>(null);
  const s = st.data;

  const runOrb = () => {
    setBusy(true); setErr(null);
    const symbols = orbSyms.split(/[\s,]+/).map((x) => x.trim().toUpperCase()).filter(Boolean);
    api<{ rows: Orb[]; errors: string[]; minutes: number }>("/daytrade/orb", { method: "POST", json: { symbols, minutes: orbMin } })
      .then(setOrb).catch(setErr).finally(() => setBusy(false));
  };
  const pick = (o: Orb) => setForm({ ...form, symbol: o.symbol, entry: String(o.or_high), stop_rule: "or_low", or_low: String(o.or_low), or_mid: String(o.or_mid) });
  const runPlan = () => {
    setErr(null);
    const b: Record<string, unknown> = { symbol: form.symbol, entry: Number(form.entry), stop_rule: form.stop_rule, target_r: Number(form.target_r), product: form.product };
    if (form.stop_rule === "pct" || form.stop_rule === "price") b.stop_value = Number(form.stop_value);
    if (form.or_low) b.or_low = Number(form.or_low);
    if (form.or_mid) b.or_mid = Number(form.or_mid);
    api<Plan>("/daytrade/plan", { method: "POST", json: b }).then(setPlan).catch(setErr);
  };
  const logIt = () => plan && api<{ today: Trade[] }>("/daytrade/log", { method: "POST", json: { symbol: form.symbol, qty: plan.sized.qty, entry: plan.plan.entry, max_loss: plan.sized.max_loss } })
    .then((r) => st.setData(s ? { ...s, today: r.today } : s)).catch(setErr);
  const del = (id: number) => api<{ today: Trade[] }>(`/daytrade/log/${id}`, { method: "DELETE" }).then((r) => st.setData(s ? { ...s, today: r.today } : s)).catch(setErr);
  const save = () => edit && api<{ config: Cfg }>("/daytrade/config", { method: "PUT", json: { fields: edit } })
    .then((r) => { st.setData(s ? { ...s, config: r.config } : s); setEdit(null); }).catch(setErr);

  const lossToday = (s?.today ?? []).reduce((a, t) => a + t.max_loss, 0);
  return (
    <>
      <PageHeader title="Day Trade Desk" subtitle="Plan, size and check an intraday trade against your own rules. The platform never places orders." />
      <ErrorNote error={st.error || err} />
      {s && (
        <div className="grid grid-3">
          <Card title="Market clock">
            <div className="stat">{s.clock.hm} IST</div>
            <div className="small">{s.clock.open ? <Badge tone="good">open</Badge> : s.clock.pre_open ? <Badge tone="warn">pre-open</Badge> : <Badge tone="neutral">closed</Badge>}
              {s.clock.holiday ? ` · holiday: ${s.clock.holiday}` : ""} · next open {s.clock.next_open}</div>
            <div className="small muted">Entries {String(s.config.no_entries_before)}–{String(s.config.no_entries_after)} · flat by {String(s.config.flat_by)}</div>
          </Card>
          <Card title="Today">
            <div className="stat">{s.today.length} / {String(s.config.max_trades_per_day)} trades</div>
            <div className="small">Risk taken ₹{num(lossToday, 0)} of ₹{num(Number(s.config.max_daily_loss), 0)} daily limit</div>
          </Card>
          <Card title="Limits">
            <div className="small">Capital ₹{num(Number(s.config.budget), 0)} · max loss/trade ₹{num(Number(s.config.max_loss_per_trade), 0)} · min R:R {String(s.config.min_reward_risk)}</div>
            {canEdit && <button className="small" onClick={() => setEdit({ ...s.config })}>Edit risk settings</button>}
          </Card>
        </div>
      )}
      {edit && s && (
        <Card title="Risk settings" actions={<><button onClick={() => setEdit(null)}>Cancel</button> <button className="primary" onClick={save}>Save</button></>}>
          <div className="form-inline row" style={{ flexWrap: "wrap", gap: 12 }}>
            {Object.keys(s.defaults).map((k) => (
              <label key={k} className="small">{LABELS[k] ?? k}{" "}
                {typeof s.defaults[k] === "boolean"
                  ? <input type="checkbox" checked={Boolean(edit[k])} onChange={(e) => setEdit({ ...edit, [k]: e.target.checked })} />
                  : <input style={{ width: Array.isArray(s.defaults[k]) ? 220 : 110 }} value={Array.isArray(edit[k]) ? (edit[k] as string[]).join(", ") : String(edit[k] ?? "")}
                      onChange={(e) => setEdit({ ...edit, [k]: Array.isArray(s.defaults[k]) ? e.target.value : typeof s.defaults[k] === "number" ? (e.target.value === "" ? "" : Number(e.target.value)) : e.target.value })} />}
              </label>
            ))}
          </div>
          <p className="small muted">Your own settings; an admin can set organisation defaults under Settings.</p>
        </Card>
      )}
      <div className="grid grid-2" style={{ marginTop: 16 }}>
        <Card title="Opening-range breakouts" actions={<>
          <label className="small">OR <select value={orbMin} onChange={(e) => setOrbMin(Number(e.target.value))}>{[5, 15, 30, 60].map((m) => <option key={m} value={m}>{m} min</option>)}</select></label>
          <button onClick={runOrb} disabled={busy}>Scan</button></>}>
          <input style={{ width: "100%" }} placeholder={`Symbols (default: your watchlists — ${(s?.watchlist ?? []).slice(0, 6).join(", ")}${(s?.watchlist.length ?? 0) > 6 ? "…" : ""})`} value={orbSyms} onChange={(e) => setOrbSyms(e.target.value)} />
          {busy && <Empty>Reading 5-minute bars…</Empty>}
          {orb && (
            <table className="table small"><thead><tr><th>Symbol</th><th className="num">OR high</th><th className="num">OR low</th><th className="num">Last</th><th>Breakout</th><th /></tr></thead>
              <tbody>{orb.rows.map((o) => (
                <tr key={o.symbol}><td><b>{o.symbol}</b> <span className="muted">{o.session}</span></td><td className="num">{fmtPrice(o.or_high)}</td><td className="num">{fmtPrice(o.or_low)}</td>
                  <td className="num">{fmtPrice(o.last)} <span className="muted">{o.last_time}</span></td>
                  <td>{o.triggered ? <Badge tone="good">{o.trigger_time} @ {fmtPrice(o.trigger_price)}</Badge> : <span className="muted">not yet</span>}</td>
                  <td><button className="small" onClick={() => pick(o)}>Plan</button></td></tr>
              ))}</tbody></table>
          )}
          {orb && orb.errors.length > 0 && <div className="small muted">{orb.errors.join(" · ")}</div>}
          {orb && orb.rows.length > 0 && <SourceLink s={orb.rows[0].source} />}
        </Card>
        <Card title="Trade plan (long)">
          <div className="form-inline row" style={{ flexWrap: "wrap", gap: 10 }}>
            <label>Symbol <input style={{ width: 120 }} value={form.symbol} onChange={(e) => setForm({ ...form, symbol: e.target.value.toUpperCase() })} /></label>
            <label>Entry ₹ <input style={{ width: 90 }} value={form.entry} onChange={(e) => setForm({ ...form, entry: e.target.value })} /></label>
            <label>Stop <select value={form.stop_rule} onChange={(e) => setForm({ ...form, stop_rule: e.target.value })}>
              <option value="pct">% below entry</option><option value="price">at price</option><option value="or_low">OR low</option><option value="or_mid">OR mid</option></select></label>
            {(form.stop_rule === "pct" || form.stop_rule === "price") && <input style={{ width: 80 }} value={form.stop_value} onChange={(e) => setForm({ ...form, stop_value: e.target.value })} />}
            {form.stop_rule === "or_low" && <input style={{ width: 90 }} placeholder="OR low" value={form.or_low} onChange={(e) => setForm({ ...form, or_low: e.target.value })} />}
            {form.stop_rule === "or_mid" && <input style={{ width: 90 }} placeholder="OR mid" value={form.or_mid} onChange={(e) => setForm({ ...form, or_mid: e.target.value })} />}
            <label>Target R <input style={{ width: 60 }} value={form.target_r} onChange={(e) => setForm({ ...form, target_r: e.target.value })} /></label>
            <select value={form.product} onChange={(e) => setForm({ ...form, product: e.target.value })}><option>MIS</option><option>CNC</option></select>
            <button className="primary" disabled={!form.symbol || !form.entry} onClick={runPlan}>Check</button>
          </div>
          {plan && (
            <>
              <div className="tiles small" style={{ marginTop: 10 }}>
                <div className="tile"><span className="muted">Entry / stop / target</span><b>{fmtPrice(plan.plan.entry)} / {fmtPrice(plan.plan.stop)} / {fmtPrice(plan.plan.target)}</b></div>
                <div className="tile"><span className="muted">Quantity</span><b>{plan.sized.qty}</b><span className="muted">{plan.sized.decided_by}</span></div>
                <div className="tile"><span className="muted">Value · loss at stop</span><b>₹{num(plan.sized.value, 0)} · ₹{num(plan.sized.max_loss, 0)}</b></div>
                <div className="tile"><span className="muted">Gain at target</span><b className="chg-good">₹{num(plan.sized.gain_at_target, 0)}</b><span className="muted">charges ₹{num(plan.sized.charges_round_trip)}</span></div>
              </div>
              <div style={{ margin: "8px 0" }}>{plan.risk.pass ? <Badge tone="good">all rules pass</Badge> : <Badge tone="bad">rules broken</Badge>}</div>
              <table className="table small"><tbody>{plan.risk.checks.map((c, i) => (
                <tr key={i}><td>{c.ok ? "✓" : "✗"}</td><td className={c.ok ? "" : "chg-bad"}>{c.rule}</td><td className="muted">{c.detail}</td></tr>
              ))}</tbody></table>
              <Card title="Order ticket (copy into your broker)">
                <pre className="mono small" style={{ whiteSpace: "pre-wrap" }}>{JSON.stringify(plan.ticket, null, 2)}</pre>
                <div className="row"><button onClick={() => void navigator.clipboard?.writeText(JSON.stringify(plan.ticket, null, 2))}>Copy</button>
                  {canEdit && <button disabled={!plan.sized.qty} onClick={logIt}>Add to today's log</button>}</div>
                <p className="small muted">{plan.note}</p>
              </Card>
            </>
          )}
        </Card>
      </div>
      <Card title="Today's log">
        {!s?.today.length ? <Empty>No trades logged today.</Empty> : (
          <table className="table small"><thead><tr><th>Time</th><th>Symbol</th><th className="num">Qty</th><th className="num">Entry</th><th className="num">Max loss</th><th /></tr></thead>
            <tbody>{s.today.map((t) => (
              <tr key={t.id}><td>{t.time}</td><td>{t.symbol}</td><td className="num">{t.qty}</td><td className="num">{fmtPrice(t.entry)}</td><td className="num">₹{num(t.max_loss, 0)}</td>
                <td>{canEdit && <button className="small" onClick={() => del(t.id)}>Remove</button>}</td></tr>
            ))}</tbody></table>
        )}
      </Card>
    </>
  );
}
