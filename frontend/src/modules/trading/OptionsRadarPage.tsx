// Options Radar (options-strategy-radar): market view from the live NSE option chain (OI walls, PCR, IV,
// expected move, trend) and 12 ranked strategies with legs, payoff at expiry, max profit / loss,
// breakevens, POP and Greeks. Fixes over the original page: the payoff of a covered call and a
// protective put includes the stock leg, the playbook groups list every strategy by key, and lot sizes
// say where they came from. Phase 7: "＋ Track" keeps a strategy as a paper position (Paper Trading) and the
// view-change alert is a server-side rule (Alerts), so both work with this page closed.
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { useAuth } from "../../app/auth";
import { Badge, Card, Empty, ErrorNote, PageHeader, useAsync } from "../../components/ui";
import { cssVar, num, useJob } from "../markets/shared";
import { SourceLink, type Src } from "../research/common";
import { Loading } from "../../components/fx";
import { fromRadar, legsParam } from "../options/optools";

interface Leg { action: "BUY" | "SELL"; type: "CE" | "PE"; strike: number; price: number; oi?: number; iv?: number }
interface Strategy {
  key: string; name: string; group: string; why: string; legs: Leg[]; greeks: { delta?: number; gamma?: number; theta?: number; vega?: number };
  unit: "DEBIT" | "CREDIT"; net: number; maxLoss: number | null; maxProfit: number | null; maxLossNote?: string | null; maxProfitNote?: string | null;
  breakevens: number[]; pop: number | null; fit: string; fit_note: string;
}
interface OiRow { strike: number; ce_oi: number; pe_oi: number; ce_chg: number; pe_chg: number; ce_lab: string; pe_lab: string }
interface Radar {
  symbol: string; spot: number; expiry: string; dte: number; expiry_dates: string[]; timestamp: string; pcr: number; pcr_chg: number;
  support: number; support2: number; resistance: number; resistance2: number; atm: number; atm_iv: number; term_iv: number | null;
  straddle_pts: number; em_pct: number; trend: { available?: boolean; rsi14?: number; ema20?: number; ema50?: number; chg1d?: number };
  view: string; view_label: string; dir_norm: number; vol_score: number; event: boolean; confidence: number; reasons: string[];
  lot: number; lot_source: string; source?: Src; stock_leg: Record<string, number>; strategies: Strategy[]; oi_view: OiRow[]; errors: string[];
}
interface ScreenRow { symbol: string; view: string; view_label: string; conf: number; spot: number; pcr: number; atm_iv: number; em_pct: number; dte: number; support: number; resistance: number; top_strategy: string; event: boolean; expiry: string }

const inr = (v: number | null | undefined) => (v === null || v === undefined || !isFinite(v) ? "—" : `${v < 0 ? "−" : ""}₹${Math.abs(Math.round(v)).toLocaleString("en-IN")}`);
const GROUPS: [string, string[]][] = [
  ["Bullish — market up", ["bull_call_spread", "covered_call", "long_call"]],
  ["Bearish — market down", ["bear_call_spread", "bear_put_spread", "protective_put", "long_put"]],
  ["Neutral / sideways — range", ["short_straddle", "short_strangle", "iron_condor", "iron_butterfly"]],
  ["Volatile — big event move", ["long_straddle", "long_strangle"]],
];
const LAB: Record<string, string> = { "Long Buildup": "LB", "Short Buildup": "SB", "Short Covering": "SC", "Long Unwinding": "LU" };

export default function OptionsRadarPage() {
  const syms = useAsync(() => api<{ symbols: string[]; screener: string[] }>("/options/symbols"), []);
  const [symbol, setSymbol] = useState("NIFTY");
  const [expiry, setExpiry] = useState<string>("");
  const [lot, setLot] = useState<number | null>(null);
  const [auto, setAuto] = useState(false);
  const [tick, setTick] = useState(0);
  const [screenJob, setScreenJob] = useState<string | null>(null);
  const screen = useJob<{ rows: ScreenRow[]; errors: string[]; generated: string }>(screenJob);
  const radar = useAsync(() => api<Radar>(`/options/analyze?symbol=${encodeURIComponent(symbol)}${expiry ? `&expiry=${encodeURIComponent(expiry)}` : ""}${tick ? "&force=true" : ""}`), [symbol, expiry, tick]);
  useEffect(() => {
    if (!auto) return;
    const t = window.setInterval(() => setTick((n) => n + 1), 60000);
    return () => window.clearInterval(t);
  }, [auto]);
  const d = radar.data;
  const L = lot ?? d?.lot ?? 1;
  const { can } = useAuth();
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
  const say = (ok: boolean, text: string) => { setNote({ ok, text }); window.setTimeout(() => setNote(null), 6000); };
  const watchView = () => d && api("/alerts/rules", { method: "POST", json: { symbol: d.symbol, kind: "options_view" } })
    .then(() => say(true, `You'll be alerted when ${d.symbol}'s view changes or event risk appears (checked every 2 minutes while NSE trades).`))
    .catch((e: Error) => say(false, e.message));
  const track = (s: Strategy) => d && api("/portfolio/paper", { method: "POST", json: { symbol: d.symbol, expiry: d.expiry, key: s.key, lot: L } })
    .then(() => say(true, `Tracking ${s.name} on ${d.symbol} ${d.expiry} in Paper Trading.`))
    .catch((e: Error) => say(false, e.message));
  return (
    <>
      <PageHeader title="Options Radar" subtitle="Live NSE option chain → market view → ranked strategies. Educational; not advice. Nothing is traded."
        actions={<>
          <select value={symbol} onChange={(e) => { setSymbol(e.target.value); setExpiry(""); setLot(null); }}>
            {(syms.data?.symbols ?? ["NIFTY", "BANKNIFTY"]).map((s) => <option key={s}>{s}</option>)}
          </select>
          {d && <select value={expiry || d.expiry} onChange={(e) => setExpiry(e.target.value)}>{d.expiry_dates.map((x) => <option key={x}>{x}</option>)}</select>}
          <label className="small">Lot <input type="number" style={{ width: 70 }} value={L} onChange={(e) => setLot(Math.max(1, Number(e.target.value)))} /></label>
          <label className="check small"><input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} /> refresh every 60 s</label>
          <button onClick={() => setTick((n) => n + 1)} disabled={radar.loading}>Refresh</button>
          <button onClick={watchView} disabled={!d} title="A server-side alert: works with this page closed">🔔 Alert on view change</button>
          <button onClick={() => window.print()}>Print</button>
        </>} />
      <ErrorNote error={radar.error} />
      {note && <div className={`note ${note.ok ? "note-good" : "note-bad"}`}>{note.text} {note.ok && <Link to={note.text.startsWith("Tracking") ? "/portfolio/paper" : "/portfolio/alerts"}>Open</Link>}</div>}
      {radar.loading && !d && <Loading>Reading the option chain…</Loading>}
      {d && (
        <>
          <div className="grid grid-3">
            <Card title={<>Market view <Badge tone={d.view.includes("bull") ? "good" : d.view.includes("bear") ? "bad" : "info"}>{d.view_label}</Badge>{d.event && <> <Badge tone="warn">event / expiry risk</Badge></>}</>}>
              <div style={{ position: "relative", height: 10, background: `linear-gradient(90deg, ${cssVar("--bad")}, ${cssVar("--panel-2")}, ${cssVar("--good")})`, borderRadius: 5, margin: "8px 0 12px" }}>
                <div style={{ position: "absolute", left: `${50 + d.dir_norm * 46}%`, top: -4, width: 4, height: 18, background: cssVar("--text"), borderRadius: 2 }} />
              </div>
              <div className="small">Confidence <b>{d.confidence}%</b> · volatility score <b>{d.vol_score}</b> · as of {d.timestamp}</div>
              <ul className="small">{d.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
            </Card>
            <Card title="Key levels (OI walls)">
              <div className="tiles">
                <div className="tile"><span className="muted small">Put support</span><b className="chg-good">{num(d.support, 0)}</b></div>
                <div className="tile"><span className="muted small">2nd</span><b className="chg-good">{num(d.support2, 0)}</b></div>
                <div className="tile"><span className="muted small">Call resistance</span><b className="chg-bad">{num(d.resistance, 0)}</b></div>
                <div className="tile"><span className="muted small">2nd</span><b className="chg-bad">{num(d.resistance2, 0)}</b></div>
              </div>
            </Card>
            <Card title={`${d.symbol} ${num(d.spot)}`}>
              <table className="table small"><tbody>
                <tr><td>Expiry (DTE)</td><td className="num">{d.expiry} ({d.dte}d)</td></tr>
                <tr><td>PCR (OI)</td><td className="num">{d.pcr} <span className="muted">Δ {d.pcr_chg}</span></td></tr>
                <tr><td>ATM IV</td><td className="num">{d.atm_iv}{d.term_iv ? ` · next month ${d.term_iv}` : ""}</td></tr>
                <tr><td>Expected move</td><td className="num">{d.em_pct}% · {num(d.straddle_pts)} pts</td></tr>
                <tr><td>RSI-14 · EMA 20/50</td><td className="num">{d.trend.rsi14 ?? "—"} · {d.trend.ema20 ?? "—"} / {d.trend.ema50 ?? "—"}</td></tr>
                <tr><td>Lot</td><td className="num">{d.lot} <span className="muted small">({d.lot_source})</span></td></tr>
              </tbody></table>
              <SourceLink s={d.source} />
            </Card>
          </div>
          {d.errors?.length > 0 && <div className="note">{d.errors.join(" · ")}</div>}
          <h2 style={{ margin: "18px 0 8px" }}>Strategies <span className="muted small">₹ figures at {L} per lot</span></h2>
          <div className="grid grid-3">
            {d.strategies.map((s) => <StrategyCard key={s.key} s={s} d={d} lot={L} onTrack={can("trader") ? () => track(s) : undefined} />)}
          </div>
          <div className="grid grid-2" style={{ marginTop: 16 }}>
            <Card title="Open interest by strike"><OiLadder d={d} /></Card>
            <Card title="Playbook">
              {GROUPS.map(([title, keys]) => (
                <div key={title} style={{ marginBottom: 10 }}>
                  <b className="small">{title}</b>
                  <table className="table small"><tbody>
                    {d.strategies.filter((s) => keys.includes(s.key)).map((s) => (
                      <tr key={s.key}><td>{s.fit === "recommended" ? <Badge tone="good">fit</Badge> : null} {s.name}</td>
                        <td className="mono">{s.legs.map((l) => `${l.action} ${num(l.strike, 0)} ${l.type}`).join(" + ")}{d.stock_leg[s.key] ? " + stock" : ""}</td>
                        <td className="muted">{s.why.split(":")[0].split(";")[0]}</td></tr>
                    ))}
                  </tbody></table>
                </div>
              ))}
            </Card>
          </div>
        </>
      )}
      <Card title="Screener" actions={<button onClick={() => api<{ id: string }>("/options/screener", { method: "POST", json: { force: false } }).then((j) => setScreenJob(j.id))} disabled={screen?.state === "running"}>Scan 20 F&amp;O names</button>}>
        {!screen && <Empty>Runs the radar over the index and liquid F&amp;O names (cached 5 minutes).</Empty>}
        {screen?.state === "running" && <Empty>{screen.progress?.what || "Scanning…"} {screen.progress ? `${screen.progress.done}/${screen.progress.total}` : ""}</Empty>}
        {screen?.state === "error" && <div className="note note-bad">{screen.error}</div>}
        {screen?.result && (
          <table className="table small"><thead><tr><th>Symbol</th><th>View</th><th className="num">Confidence</th><th className="num">Spot</th><th className="num">PCR</th><th className="num">ATM IV</th><th className="num">Exp. move</th><th className="num">Support / resistance</th><th>Top strategy</th></tr></thead>
            <tbody>{screen.result.rows.map((r) => (
              <tr key={r.symbol} onClick={() => { setSymbol(r.symbol); setExpiry(""); setLot(null); }} style={{ cursor: "pointer" }}>
                <td><b>{r.symbol}</b> <span className="muted small">{r.expiry}</span></td><td>{r.view_label}{r.event ? " · event" : ""}</td><td className="num">{r.conf}%</td>
                <td className="num">{num(r.spot)}</td><td className="num">{r.pcr}</td><td className="num">{r.atm_iv}</td><td className="num">{r.em_pct}%</td>
                <td className="num">{num(r.support, 0)} / {num(r.resistance, 0)}</td><td>{r.top_strategy}</td></tr>
            ))}</tbody></table>
        )}
        {screen?.result && screen.result.errors.length > 0 && <div className="small muted">Not analysed: {screen.result.errors.join(" · ")}</div>}
      </Card>
    </>
  );
}

function StrategyCard({ s, d, lot, onTrack }: { s: Strategy; d: Radar; lot: number; onTrack?: () => void }) {
  const debit = s.unit === "DEBIT";
  const g = s.greeks || {};
  return (
    <Card title={<>{s.name} <span className="muted small">{s.group}</span></>} actions={<Badge tone={s.fit === "recommended" ? "good" : s.fit === "avoid" ? "bad" : "neutral"}>{s.fit}</Badge>}>
      <p className="small">{s.why} <b>— {s.fit_note}</b></p>
      <table className="table small"><tbody>
        {d.stock_leg[s.key] ? <tr><td className="chg-good">BUY</td><td>Stock / futures ({d.stock_leg[s.key]}× lot)</td><td className="num">{num(d.spot)}</td><td /></tr> : null}
        {s.legs.map((l, i) => (
          <tr key={i}><td className={l.action === "BUY" ? "chg-good" : "chg-bad"}>{l.action}</td><td>{l.type} {num(l.strike, 0)}</td><td className="num">₹{l.price}</td>
            <td className="muted">OI {l.oi?.toLocaleString("en-IN") ?? "—"} · IV {l.iv ?? "—"}</td></tr>
        ))}
      </tbody></table>
      <Payoff s={s} d={d} lot={lot} />
      <div className="tiles small">
        <div className="tile"><span className="muted">Net {s.unit}</span><b className={debit ? "chg-bad" : "chg-good"}>{inr((debit ? -1 : 1) * Math.abs(s.net || 0) * lot)}</b></div>
        <div className="tile"><span className="muted">Max profit</span><b className="chg-good">{s.maxProfit !== null ? inr(s.maxProfit * lot) : s.maxProfitNote || "unlimited"}</b></div>
        <div className="tile"><span className="muted">Max loss</span><b className="chg-bad">{s.maxLoss !== null ? inr(s.maxLoss * lot) : s.maxLossNote || "unlimited"}</b></div>
        <div className="tile"><span className="muted">Breakeven · POP</span><b>{s.breakevens.map((b) => num(b, 0)).join(" / ") || "—"} · {s.pop !== null ? `~${s.pop}%` : "—"}</b></div>
      </div>
      <div className="small muted">Δ {g.delta ?? "—"} · Γ {g.gamma ?? "—"} · Θ {inr((g.theta || 0) * lot)}/day · Vega {inr((g.vega || 0) * lot)} per 1%</div>
      <div className="row" style={{ marginTop: 8 }}>
        {onTrack && <button className="small" onClick={onTrack} title="Paper-trade it at these prices">＋ Track</button>}
        <Link className="small" to={`/trading/options-tools?${new URLSearchParams({ tab: "builder", symbol: d.symbol, expiry: d.expiry, legs: legsParam(fromRadar(s.legs, !!d.stock_leg[s.key])) })}`}
          title="Change strikes and lots, see today's P&L curve (Options Tools)">Open in builder →</Link>
      </div>
    </Card>
  );
}

/** P&L at expiry across spot ± max(3× straddle, 2%), including the stock leg (the original omitted it). */
function Payoff({ s, d, lot }: { s: Strategy; d: Radar; lot: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const cv = ref.current;
    if (!cv) return;
    const W = cv.clientWidth || 360, H = 120, dp = window.devicePixelRatio || 1;
    cv.width = W * dp; cv.height = H * dp;
    const ctx = cv.getContext("2d");
    if (!ctx) return;
    ctx.scale(dp, dp);
    const spot = d.spot, R = Math.max(d.straddle_pts * 3, spot * 0.02), lo = spot - R, hi = spot + R;
    const stock = d.stock_leg[s.key] || 0;
    const pnl = (S: number) => {
      let p = s.unit === "DEBIT" ? -(s.net || 0) : s.net || 0;
      for (const l of s.legs) p += (l.action === "BUY" ? 1 : -1) * (l.type === "CE" ? Math.max(S - l.strike, 0) : Math.max(l.strike - S, 0));
      return (p + stock * (S - spot)) * lot;
    };
    const N = 140, pts: [number, number][] = [];
    let mn = 0, mx = 0;
    for (let i = 0; i <= N; i++) { const x = lo + ((hi - lo) * i) / N, y = pnl(x); pts.push([x, y]); mn = Math.min(mn, y); mx = Math.max(mx, y); }
    const pad = 10, sx = (v: number) => pad + ((v - lo) / (hi - lo)) * (W - 2 * pad), sy = (v: number) => H - pad - ((v - mn) / (mx - mn || 1)) * (H - 2 * pad);
    const poly = () => { ctx.beginPath(); ctx.moveTo(sx(pts[0][0]), sy(0)); pts.forEach(([x, y]) => ctx.lineTo(sx(x), sy(y))); ctx.lineTo(sx(pts[N][0]), sy(0)); ctx.closePath(); };
    ctx.save(); ctx.beginPath(); ctx.rect(0, 0, W, sy(0)); ctx.clip(); poly(); ctx.fillStyle = cssVar("--good-bg") || "rgba(34,197,94,.18)"; ctx.fill(); ctx.restore();
    ctx.save(); ctx.beginPath(); ctx.rect(0, sy(0), W, H - sy(0)); ctx.clip(); poly(); ctx.fillStyle = cssVar("--bad-bg") || "rgba(239,68,68,.18)"; ctx.fill(); ctx.restore();
    ctx.strokeStyle = cssVar("--border"); ctx.setLineDash([3, 3]); ctx.beginPath(); ctx.moveTo(pad, sy(0)); ctx.lineTo(W - pad, sy(0)); ctx.stroke(); ctx.setLineDash([]);
    ctx.strokeStyle = cssVar("--text"); ctx.lineWidth = 1.6; ctx.beginPath(); pts.forEach(([x, y], i) => (i ? ctx.lineTo(sx(x), sy(y)) : ctx.moveTo(sx(x), sy(y)))); ctx.stroke();
    ctx.strokeStyle = cssVar("--warn"); ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(sx(spot), pad); ctx.lineTo(sx(spot), H - pad); ctx.stroke();
    ctx.fillStyle = cssVar("--warn"); ctx.font = "10px system-ui"; ctx.fillText("spot", sx(spot) + 3, pad + 6);
    for (const b of s.breakevens || []) if (b > lo && b < hi) { ctx.strokeStyle = cssVar("--info"); ctx.setLineDash([2, 3]); ctx.beginPath(); ctx.moveTo(sx(b), pad); ctx.lineTo(sx(b), H - pad); ctx.stroke(); ctx.setLineDash([]); }
    ctx.fillStyle = cssVar("--muted"); ctx.fillText(`P&L at expiry (₹, ${lot}/lot${stock ? ", with stock" : ""})`, pad + 2, H - 2);
  }, [s, d, lot]);
  return <canvas ref={ref} style={{ width: "100%", height: 120, display: "block", margin: "6px 0" }} />;
}

function OiLadder({ d }: { d: Radar }) {
  const max = Math.max(1, ...d.oi_view.map((r) => Math.max(r.ce_oi, r.pe_oi)));
  return (
    <div className="small">
      <div className="row muted"><span>◀ Call OI (resistance)</span><span className="spacer" /><span>LB long build-up · SB short build-up · SC short covering · LU long unwinding</span><span className="spacer" /><span>Put OI (support) ▶</span></div>
      {d.oi_view.map((r) => (
        <div key={r.strike} style={{ display: "grid", gridTemplateColumns: "80px 1fr 70px 1fr 80px", gap: 6, alignItems: "center", margin: "2px 0" }}>
          <span className="num" style={{ color: r.ce_chg > 0 ? cssVar("--bad") : undefined }}>{(r.ce_oi / 1000).toFixed(1)}k {LAB[r.ce_lab] ?? ""}</span>
          <div style={{ display: "flex", justifyContent: "flex-end" }}><div style={{ width: `${(r.ce_oi / max) * 100}%`, height: 8, background: cssVar("--bad"), opacity: 0.6, borderRadius: 2 }} /></div>
          <b className="num" style={{ textAlign: "center", color: r.strike === d.atm ? cssVar("--warn") : undefined }}>{num(r.strike, 0)}</b>
          <div><div style={{ width: `${(r.pe_oi / max) * 100}%`, height: 8, background: cssVar("--good"), opacity: 0.6, borderRadius: 2 }} /></div>
          <span style={{ color: r.pe_chg > 0 ? cssVar("--good") : undefined }}>{LAB[r.pe_lab] ?? ""} {(r.pe_oi / 1000).toFixed(1)}k</span>
        </div>
      ))}
    </div>
  );
}
