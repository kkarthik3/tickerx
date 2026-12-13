// Time Machine (dalal-street-dashboard): what an investment on a past date is worth now (dividends
// counted) against the Nifty 50 and Sensex, SIP XIRR, how often each holding period made money, the
// worst falls, the range of outcomes from here; and a day-trade replay over 60 days of 5-minute bars.
import { useState } from "react";
import { api } from "../../api/client";
import { fmtPrice } from "../../api/market";
import { Badge, Card, Empty, ErrorNote, PageHeader } from "../../components/ui";
import SymbolSearch from "../market/SymbolSearch";
import { LinesChart, Pct, cssVar, num, useJob } from "../markets/shared";
import { Notes, Sources, inr, type Src } from "./common";

interface Odds { key: string; label: string; windows: number; won_pct: number; median: number; p10: number; p90: number; worst: number; best: number; beat_pct: number | null }
interface TM {
  symbol: string; name: string; notes: string[]; amount: number; start: string; start_price: number; price: number; as_of: string; first_date: string; years_held: number;
  lump: { units: number; value_price_only: number; value_with_dividends: number; ret: number; cagr: number | null };
  vs: { name: string; value: number; ret: number; cagr: number | null }[];
  sip: { monthly: number; months: number; invested: number; value: number; xirr: number | null } | null;
  chart: { dates: string[]; series: Record<string, (number | null)[]> };
  periods: Record<string, unknown>[]; calendar: Record<string, unknown>[];
  drawdown: { max_dd_pct: number; peak: string; trough: string; recovered: string | null; now_from_high_pct: number };
  odds: Odds[]; hold_label: string; verdict: string;
  fan: { horizon: number; paths: number; bands: { day: number; p10: number; p25: number; p50: number; p75: number; p90: number }[]; p_gain: number; p_up20: number; p_down20: number; median_worst_dip_pct: number } | null;
  dividends: { last_12m_per_share: number; yield_pct: number | null; count: number; recent: { d: string; amount: number }[] };
  source: Src; bench_sources: Src[];
}
interface Replay {
  symbol: string; entry_time: string; verdict: string; sessions_used: number; source: Src;
  plan: { entry: number; stop: number; target: number; risk: number };
  mc: { p_target: number; p_stop: number; p_neither: number; avg_R: number; median_close: number; close_p10: number; close_p90: number };
  history: { sessions: number; target: number; stop: number; neither: number; avg_R: number };
}

export default function TimeMachinePage() {
  const [symbol, setSymbol] = useState<string | null>(null);
  const [mode, setMode] = useState<"hold" | "replay">("hold");
  const [f, setF] = useState({ amount: 100000, sip: 0, since: "5y", start: "", period: "1y", stop_pct: 1, target_r: 2, entry_time: "09:45", entry: "" });
  const [jobId, setJobId] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const job = useJob<TM & Replay>(jobId);
  const run = () => {
    if (!symbol) return;
    setErr(null);
    const body = mode === "hold"
      ? { symbol, mode, amount: f.amount, sip: f.sip, since: f.since, start: f.start, period: f.period }
      : { symbol, mode, stop_pct: f.stop_pct, target_r: f.target_r, entry_time: f.entry_time, entry: f.entry === "" ? null : Number(f.entry) };
    api<{ id: string }>("/research/time-machine", { method: "POST", json: body }).then((j) => setJobId(j.id)).catch(setErr);
  };
  const r = job?.state === "done" ? job.result : null;
  const input = (k: keyof typeof f, type = "number", w = 110) => (
    <input type={type} style={{ width: w }} value={f[k]} onChange={(e) => setF({ ...f, [k]: type === "number" ? Number(e.target.value) : e.target.value })} />
  );
  return (
    <>
      <PageHeader title="Time Machine" subtitle="What if you had bought it? And how a day-trade plan would have played out"
        actions={<div className="seg">{(["hold", "replay"] as const).map((m) => <button key={m} className={m === mode ? "seg-on" : ""} onClick={() => { setMode(m); setJobId(null); }}>{m === "hold" ? "Buy and hold" : "Day-trade replay"}</button>)}</div>} />
      <Card>
        <div className="form-inline row" style={{ flexWrap: "wrap", gap: 12 }}>
          <SymbolSearch onPick={(s) => s.kind === "equity" && setSymbol(s.symbol)} placeholder={symbol ?? "Pick a stock…"} />
          {symbol && <Badge tone="info">{symbol}</Badge>}
          {mode === "hold" ? (
            <>
              <label>Amount ₹ {input("amount")}</label>
              <label>Monthly SIP ₹ {input("sip")}</label>
              <label>Bought <select value={f.since} onChange={(e) => setF({ ...f, since: e.target.value, start: "" })}>
                {[["1y", "1 year ago"], ["3y", "3 years ago"], ["5y", "5 years ago"], ["10y", "10 years ago"], ["max", "at listing"]].map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
              <label>or on {input("start", "date", 150)}</label>
              <label>Holding period <select value={f.period} onChange={(e) => setF({ ...f, period: e.target.value })}>
                {["1m", "3m", "6m", "1y", "2y", "3y", "5y"].map((k) => <option key={k} value={k}>{k}</option>)}</select></label>
            </>
          ) : (
            <>
              <label>Entry ₹ <input style={{ width: 100 }} placeholder="latest" value={f.entry} onChange={(e) => setF({ ...f, entry: e.target.value })} /></label>
              <label>Stop % {input("stop_pct", "number", 70)}</label>
              <label>Target (R) {input("target_r", "number", 70)}</label>
              <label>Entry time {input("entry_time", "text", 70)}</label>
            </>
          )}
          <button className="primary" disabled={!symbol || job?.state === "running"} onClick={run}>Run</button>
        </div>
      </Card>
      <ErrorNote error={err} />
      {job?.state === "running" && <Empty>{job.progress?.what || "Working…"}</Empty>}
      {job?.state === "error" && <div className="note note-bad">{job.error}</div>}
      {r && mode === "hold" && r.lump && <HoldResult r={r} />}
      {r && mode === "replay" && r.mc && <ReplayResult r={r} />}
    </>
  );
}

function HoldResult({ r }: { r: TM }) {
  const colors = [cssVar("--accent"), cssVar("--warn"), cssVar("--muted")];
  const lines = [{ label: r.symbol, values: r.chart.series.value, color: colors[0] },
    ...Object.keys(r.chart.series).filter((k) => !["value", "price"].includes(k)).map((k, i) => ({ label: k, values: r.chart.series[k], color: colors[i + 1] }))];
  return (
    <>
      <Notes notes={r.notes} />
      <div className="grid grid-3" style={{ margin: "16px 0" }}>
        <Card title={`${inr(r.amount)} on ${r.start} is now`}>
          <div className="stat">{inr(r.lump.value_with_dividends)}</div>
          <div className="small"><Pct v={r.lump.ret} digits={1} /> · {r.lump.cagr !== null ? `${num(r.lump.cagr, 1)}% a year` : "under a year"} · {num(r.years_held, 1)} years</div>
          <div className="small muted">Price only: {inr(r.lump.value_price_only)} · {fmtPrice(r.start_price)} → {fmtPrice(r.price)} ({r.as_of})</div>
        </Card>
        <Card title="Same money in the index">
          {r.vs.map((v) => <div key={v.name}><b>{v.name}</b>: {inr(v.value)} <Pct v={v.ret} digits={1} /> {v.cagr !== null ? <span className="small muted">({num(v.cagr, 1)}%/yr)</span> : null}</div>)}
        </Card>
        {r.sip ? (
          <Card title={`SIP of ${inr(r.sip.monthly)} a month`}>
            <div className="stat">{inr(r.sip.value)}</div>
            <div className="small">invested {inr(r.sip.invested)} over {r.sip.months} months · XIRR {r.sip.xirr !== null ? `${r.sip.xirr}%` : "—"}</div>
          </Card>
        ) : <Card title="Verdict"><p>{r.verdict}</p></Card>}
      </div>
      <div className="grid grid-2">
        <Card title="Value of the investment (₹, dividends reinvested)"><LinesChart dates={r.chart.dates} lines={lines} /></Card>
        <Card title={`How often holding ${r.hold_label} made money`}>
          <p><b>{r.verdict}</b></p>
          <table className="table small"><thead><tr><th>Held for</th><th className="num">Made money</th><th className="num">Median</th><th className="num">Bad 10%</th><th className="num">Good 10%</th><th className="num">Beat Nifty</th></tr></thead>
            <tbody>{r.odds.map((o) => (
              <tr key={o.key}><td>{o.label}</td><td className="num">{o.won_pct}%</td><td className="num"><Pct v={o.median} digits={1} /></td><td className="num"><Pct v={o.p10} digits={1} /></td>
                <td className="num"><Pct v={o.p90} digits={1} /></td><td className="num">{o.beat_pct !== null ? `${o.beat_pct}%` : "—"}</td></tr>
            ))}</tbody></table>
        </Card>
        <Card title="Worst fall">
          <p>{num(r.drawdown.max_dd_pct, 1)}% from {r.drawdown.peak} to {r.drawdown.trough}; {r.drawdown.recovered ? `recovered by ${r.drawdown.recovered}` : "not yet recovered"}.</p>
          <p className="small">Now {num(r.drawdown.now_from_high_pct, 1)}% from its all-time high.</p>
        </Card>
        {r.fan && (
          <Card title={`Range of outcomes over the next ${r.fan.horizon} trading days`}>
            <p className="small">{r.fan.p_gain}% of {r.fan.paths.toLocaleString()} simulated paths end higher · {r.fan.p_up20}% gain 20%+ · {r.fan.p_down20}% lose 20%+ · typical worst dip {r.fan.median_worst_dip_pct}%</p>
            {(() => { const b = r.fan.bands[r.fan.bands.length - 1]; return <p className="small">At the end: bad 10% {fmtPrice(b.p10)} · median {fmtPrice(b.p50)} · good 10% {fmtPrice(b.p90)}</p>; })()}
            <p className="small muted">Resampled from the stock's own past 5-year moves. Not a forecast.</p>
          </Card>
        )}
        <Card title="Calendar-year returns">
          <table className="table small"><tbody>{r.calendar.map((c) => (
            <tr key={String(c.year)}><td>{String(c.year)}{c.partial ? " (part)" : ""}</td><td className="num"><Pct v={c.ret as number} digits={1} /></td>
              <td className="num muted">Nifty <Pct v={c["Nifty 50"] as number} digits={1} /></td></tr>
          ))}</tbody></table>
        </Card>
        <Card title="Dividends">
          <p className="small">Last 12 months: ₹{num(r.dividends.last_12m_per_share)} a share ({r.dividends.yield_pct ?? "—"}% yield) · {r.dividends.count} payouts on record</p>
          <Sources list={[r.source, ...r.bench_sources]} />
        </Card>
      </div>
    </>
  );
}

function ReplayResult({ r }: { r: Replay }) {
  return (
    <div className="grid grid-2" style={{ marginTop: 16 }}>
      <Card title={`${r.symbol}: buy ${fmtPrice(r.plan.entry)} at ${r.entry_time}, stop ${fmtPrice(r.plan.stop)}, target ${fmtPrice(r.plan.target)}`}>
        <p><b>{r.verdict}</b></p>
        <p className="small">Over the last {r.history.sessions} sessions: target {r.history.target}, stop {r.history.stop}, neither {r.history.neither} · average {num(r.history.avg_R)} R</p>
        <p className="small">Simulation: target {r.mc.p_target}% · stop {r.mc.p_stop}% · neither {r.mc.p_neither}% · average {num(r.mc.avg_R)} R</p>
        <p className="small muted">Squared off at 15:10. Uses {r.sessions_used} days of Yahoo 5-minute bars. The platform does not place orders.</p>
        <Sources list={[r.source]} />
      </Card>
    </div>
  );
}
