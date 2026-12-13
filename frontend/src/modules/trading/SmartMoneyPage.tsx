// Smart Money (market-lab): the live F&O tape — every F&O stock's move from the open scaled by its normal
// daily range ("displacement"), the 20 strongest each way with their intraday path, structure read
// (BOS / CHoCH, order block, fair-value gap) and previous-day liquidity sweeps; sectors; the indices.
// Replay rebuilds any saved session minute by minute from the stored 5-minute bars.
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { fmtPrice } from "../../api/market";
import { useAuth } from "../../app/auth";
import { Badge, Card, Empty, ErrorNote, PageHeader, useAsync } from "../../components/ui";
import { Pct, cssVar, num, useJob } from "../markets/shared";
import { Loading } from "../../components/fx";

interface Read { struct: { type: string; dir: string; time: number | string } | null; ob: { dir: string; lo: number; hi: number; dist_pct: number } | null; fvg: { dir: string; lo: number; hi: number } | null; ev?: [number, number][] }
interface Row {
  sym: string; name: string; sector: string; ltp: number; pct: number; from_open: number; disp: number; path?: [number, number][];
  value_cr?: number | null; pdh?: number; pdl?: number; liq?: string[]; read: Read | null; rank?: number; side?: "bull" | "bear"; trail?: number | null; live?: boolean;
}
interface Idx { ltp: number; pct: number | null; from_open: number; path: [number, number][]; read: Read | null; expiry: string | null; delay: number | null }
interface Snap {
  time: string; market: string; errors: number; indices: Record<string, Idx>; stocks: Row[]; sectors: { name: string; pct: number; up: number; down: number; n: number }[];
  bull: string[]; bear: string[]; status?: string; progress?: string; source?: { name: string; url: string }; replay?: { date: string; minute: number };
}
const CHART_SYM: Record<string, string> = { NIFTY: "NIFTY 50", BANKNIFTY: "NIFTY BANK", SENSEX: "SENSEX" };
const hm = (m: number) => { const t = 555 + m; return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`; };

export default function SmartMoneyPage() {
  const { user } = useAuth();
  const [mode, setMode] = useState<"live" | "replay">("live");
  const [snap, setSnap] = useState<Snap | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [day, setDay] = useState("");
  const [minute, setMinute] = useState(375);
  const [playing, setPlaying] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const job = useJob<{ saved?: number }>(jobId);
  const dates = useAsync(() => api<{ dates: string[] }>("/smartmoney/replay/dates"), [job?.state]);

  useEffect(() => {
    if (mode !== "live") return;
    let stop = false;
    const tick = () => api<Snap>("/smartmoney/live").then((s) => { if (!stop) { setSnap(s); setErr(null); } }).catch((e) => !stop && setErr(e));
    void tick();
    const t = window.setInterval(tick, 5000);
    return () => { stop = true; window.clearInterval(t); };
  }, [mode]);
  useEffect(() => {
    if (mode !== "replay") return;
    const d = day || dates.data?.dates[0];
    if (!d) return;
    if (!day) setDay(d);
    let stop = false;
    api<Snap>(`/smartmoney/replay?date=${d}&m=${minute}`).then((s) => !stop && setSnap(s)).catch((e) => !stop && setErr(e));
    return () => { stop = true; };
  }, [mode, day, minute, dates.data]);
  useEffect(() => {
    if (!playing) return;
    const t = window.setInterval(() => setMinute((m) => { if (m >= 375) { setPlaying(false); return 375; } return m + 5; }), 700);
    return () => window.clearInterval(t);
  }, [playing]);

  const by = useMemo(() => new Map((snap?.stocks ?? []).map((r) => [r.sym, r])), [snap]);
  const bull = (snap?.bull ?? []).slice(0, 20).map((s) => by.get(s)).filter(Boolean) as Row[];
  const bear = (snap?.bear ?? []).slice(0, 20).map((s) => by.get(s)).filter(Boolean) as Row[];
  const canSave = user?.role === "trader" || user?.role === "admin";
  return (
    <>
      <PageHeader title="Smart Money" subtitle="Where the F&O money is moving today, scaled by each stock's normal range — with structure and liquidity reads"
        actions={<div className="seg">{(["live", "replay"] as const).map((m) => <button key={m} className={m === mode ? "seg-on" : ""} onClick={() => { setMode(m); setSnap(null); setPlaying(false); }}>{m === "live" ? "Live" : "Replay"}</button>)}</div>} />
      {mode === "replay" && (
        <Card>
          <div className="form-inline row" style={{ gap: 12, flexWrap: "wrap" }}>
            <select value={day} onChange={(e) => { setDay(e.target.value); setMinute(375); }}>{(dates.data?.dates ?? []).map((d) => <option key={d}>{d}</option>)}</select>
            <input type="range" min={5} max={375} step={5} value={minute} onChange={(e) => setMinute(Number(e.target.value))} style={{ width: 320 }} />
            <b className="mono">{hm(minute)}</b>
            <button onClick={() => { if (minute >= 375) setMinute(5); setPlaying(!playing); }}>{playing ? "Pause" : "Play"}</button>
            {canSave && <button onClick={() => api<{ id: string }>("/smartmoney/bars", { method: "POST", json: {} }).then((j) => setJobId(j.id)).catch(setErr)} disabled={job?.state === "running"}>Save today's bars</button>}
            {job?.state === "running" && <span className="small muted">{job.progress?.what} {job.progress ? `${job.progress.done}/${job.progress.total}` : ""}</span>}
          </div>
          {dates.data && !dates.data.dates.length && <p className="small muted">No saved sessions yet. Bars are saved every evening after 16:00 IST, or now with “Save today's bars”.</p>}
        </Card>
      )}
      <ErrorNote error={err} />
      {snap?.status && snap.status !== "ready" && mode === "live" && <div className="note">{snap.status}{snap.progress ? ` — ${snap.progress}` : ""}</div>}
      {!snap && <Loading>{mode === "live" ? "Starting the tape (the first load reads 200+ F&O stocks, about 30 s)…" : "Loading the session…"}</Loading>}
      {snap && (
        <>
          <div className="grid grid-3">
            {Object.entries(snap.indices).map(([k, x]) => (
              <Card key={k} title={<Link to={`/markets/chart?symbol=${encodeURIComponent(CHART_SYM[k] ?? k)}&tf=5m&smc=lab`}>{k}</Link>}
                actions={x.expiry ? <span className="small muted">expiry {x.expiry}</span> : null}>
                <div className="row"><span className="stat">{num(x.ltp)}</span><Pct v={x.pct} /><span className="small muted">from open <Pct v={x.from_open} /></span></div>
                <Spark path={x.path} />
                <div className="small">{x.read?.struct ? <StructBadge t={x.read.struct.type} d={x.read.struct.dir} /> : <span className="muted">no structure break yet</span>}
                  {x.read?.ob ? <span className="muted"> · OB {num(x.read.ob.lo)}–{num(x.read.ob.hi)}</span> : null}
                  {snap.market === "open" && x.delay !== null && x.delay > 120 ? <span className="muted"> · {Math.round(x.delay / 60)} min old</span> : null}</div>
              </Card>
            ))}
          </div>
          <div className="grid grid-2" style={{ marginTop: 16 }}>
            <Leaders title="Bulls — strongest up from the open" rows={bull} />
            <Leaders title="Bears — weakest from the open" rows={bear} />
          </div>
          <Card title="Sectors">
            <table className="table small"><thead><tr><th>Sector</th><th className="num">Avg move</th><th className="num">Up</th><th className="num">Down</th><th className="num">Stocks</th></tr></thead>
              <tbody>{snap.sectors.map((s) => (
                <tr key={s.name}><td>{s.name}</td><td className="num"><Pct v={s.pct} /></td><td className="num chg-good">{s.up}</td><td className="num chg-bad">{s.down}</td><td className="num">{s.n}</td></tr>
              ))}</tbody></table>
          </Card>
          <p className="small muted">{snap.market === "replay" ? `Replay of ${snap.replay?.date} at ${hm(snap.replay?.minute ?? 375)} from saved 5-minute bars.` : `Market ${snap.market} · ${snap.time}`}
            {snap.source ? <> · <a href={snap.source.url} target="_blank" rel="noreferrer">{snap.source.name}</a></> : null}
            {snap.errors ? ` · ${snap.errors} fetch errors` : ""}. Displacement = move from the open ÷ the stock's average daily range (20 days). Not advice.</p>
        </>
      )}
    </>
  );
}

function StructBadge({ t, d, at }: { t: string; d: string; at?: string }) {
  return <Badge tone={d === "bull" ? "good" : "bad"}>{t} {d === "bull" ? "↑" : "↓"}{at ? ` ${at}` : ""}</Badge>;
}

function Leaders({ title, rows }: { title: string; rows: Row[] }) {
  return (
    <Card title={title}>
      {!rows.length ? <Empty>None yet.</Empty> : (
        <table className="table small"><thead><tr><th>#</th><th>Stock</th><th className="num">LTP</th><th className="num">Day</th><th className="num">From open</th><th className="num">Disp.</th><th>Path</th><th>Read</th></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={r.sym}>
              <td className="muted">{r.rank}</td>
              <td><Link to={`/markets/chart?symbol=${encodeURIComponent(r.sym)}&tf=5m&smc=lab`}><b>{r.sym}</b></Link><div className="muted">{r.sector}{r.value_cr ? ` · ₹${num(r.value_cr, 0)} cr` : ""}</div></td>
              <td className="num">{fmtPrice(r.ltp)}</td><td className="num"><Pct v={r.pct} /></td><td className="num"><Pct v={r.from_open} /></td>
              <td className="num"><b>{num(r.disp)}</b></td>
              <td><Spark path={r.path ?? []} w={110} h={28} /></td>
              <td>{r.read?.struct ? <StructBadge t={r.read.struct.type} d={r.read.struct.dir} /> : null}
                {r.read?.ob ? <span className="muted"> OB {num(r.read.ob.lo)}–{num(r.read.ob.hi)}</span> : null}
                {(r.liq ?? []).map((l) => <> <Badge key={l} tone="warn">{l} swept</Badge></>)}</td>
            </tr>
          ))}</tbody></table>
      )}
    </Card>
  );
}

/** Intraday path: % from the open against minutes since 09:15. */
function Spark({ path, w = 260, h = 46 }: { path: [number, number][]; w?: number; h?: number }) {
  if (!path || path.length < 2) return <div style={{ height: h }} className="muted small">—</div>;
  const ys = path.map((p) => p[1]);
  const lo = Math.min(0, ...ys), hi = Math.max(0, ...ys), span = hi - lo || 1;
  const x = (m: number) => (m / 375) * w, y = (v: number) => h - 2 - ((v - lo) / span) * (h - 4);
  const last = ys[ys.length - 1];
  return (
    <svg width={w} height={h} style={{ display: "block" }}>
      <line x1={0} x2={w} y1={y(0)} y2={y(0)} stroke={cssVar("--border")} strokeDasharray="3 3" />
      <polyline fill="none" stroke={last >= 0 ? cssVar("--good") : cssVar("--bad")} strokeWidth={1.5} points={path.map((p) => `${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join(" ")} />
    </svg>
  );
}
