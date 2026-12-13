// Screeners (Phase 12): RSI, implied volatility and futures basis for every F&O stock, as three tabs (?tab=rsi|iv|basis).
import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../../api/client";
import { fmtPrice } from "../../api/market";
import { useAuth } from "../../app/auth";
import { AnimatedNumber, Loading } from "../../components/fx";
import { Badge, Card, Empty, ErrorNote, PageHeader, fmtTime, useAsync } from "../../components/ui";
import { Pct, num, useJob } from "../markets/shared";
import { Sources, type Src } from "../research/common";
import { pickBasis, pickRsi, rsiLeft, sortIv, type BasisRow, type BasisView, type IvRow, type IvSort, type RsiRow, type RsiView } from "./scan";

type Tab = "rsi" | "iv" | "basis";
const TABS: [Tab, string][] = [["rsi", "RSI"], ["iv", "Implied volatility"], ["basis", "Futures basis"]];
const chart = (s: string) => `/markets/chart?symbol=${encodeURIComponent(s)}`;
interface Daily { built_for: string | null; fresh: boolean; progress: string; job: string | null; stocks: number }

export default function ScreenersPage() {
  const [params, setParams] = useSearchParams();
  const tab = (["rsi", "iv", "basis"].includes(params.get("tab") || "") ? params.get("tab") : "rsi") as Tab;
  return (
    <>
      <PageHeader title="Screeners" subtitle="Every F&O stock by RSI, implied volatility and futures basis"
        actions={<div className="seg">{TABS.map(([k, l]) => <button key={k} className={k === tab ? "seg-on" : ""} onClick={() => setParams({ tab: k }, { replace: true })}>{l}</button>)}</div>} />
      {tab === "rsi" && <RsiTab />}
      {tab === "iv" && <IvTab />}
      {tab === "basis" && <BasisTab />}
    </>
  );
}

function Search({ q, setQ }: { q: string; setQ: (v: string) => void }) {
  return <input placeholder="Search symbol" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search symbol" />;
}

function DailyNote({ d }: { d: Daily }) {
  const job = useJob<{ stocks: number }>(d.job);
  if (d.fresh) return null;
  return <div className="note">{job?.state === "running" ? `Building daily statistics: ${job.progress?.what ?? ""} ${job.progress ? `${job.progress.done}/${job.progress.total}` : ""}…` : `Daily statistics are for ${d.built_for ?? "no session yet"}; the current ones are being built. Refresh in a minute.`}</div>;
}

// ---------------------------------------------------------------------- RSI
interface RsiScreen { rows: RsiRow[]; bands: { overbought: number; oversold: number }; counts: Record<string, number>; daily: Daily; errors: string[]; sources: Src[]; clock: { now_ist: string } }

function RsiTab() {
  const { data: d, error, loading, reload } = useAsync(() => api<RsiScreen>("/scan/rsi"), []);
  const [view, setView] = useState<RsiView>("all");
  const [q, setQ] = useState("");
  const rows = useMemo(() => (d ? pickRsi(d.rows, view, q) : []), [d, view, q]);
  if (loading && !d) return <Loading lines={6}>Working out RSI for every F&O stock…</Loading>;
  return (
    <>
      <ErrorNote error={error} />
      {d && <DailyNote d={d.daily} />}
      {d?.errors.length ? <div className="note">Some sources failed: {d.errors.join(" · ")}</div> : null}
      {d && (
        <>
          <div className="spike-kinds">
            {([["all", "All", d.rows.length], ["overbought", `Overbought (≥ ${d.bands.overbought})`, d.counts.overbought], ["oversold", `Oversold (≤ ${d.bands.oversold})`, d.counts.oversold],
              ["crossed", "Crossed a band today", d.rows.filter((r) => r.cross).length]] as [RsiView, string, number][]).map(([k, l, n]) => (
              <button key={k} className={`spike-kind${view === k ? " active" : ""}`} onClick={() => setView(k)} aria-pressed={view === k}>
                <span className="small">{l}</span><b><AnimatedNumber value={n} /></b><span className="small muted">stocks</span>
              </button>
            ))}
          </div>
          <Card title={`RSI(14), daily (${rows.length})`} actions={<div className="row" style={{ gap: 8 }}><Search q={q} setQ={setQ} /><button onClick={() => void reload()} disabled={loading}>Refresh</button></div>}>
            {rows.length ? (
              <div className="table-wrap"><table className="table small">
                <thead><tr><th>Stock</th><th className="num">Price</th><th className="num">Today</th><th className="num">RSI now</th><th style={{ minWidth: 160 }}>0 · 30 · 70 · 100</th><th className="num">Last close</th><th>Today</th></tr></thead>
                <tbody>{rows.slice(0, 250).map((r) => (
                  <tr key={r.sym}>
                    <td><Link to={chart(r.sym)}><b>{r.sym}</b></Link></td><td className="num">{fmtPrice(r.ltp)}</td><td className="num"><Pct v={r.pct} /></td>
                    <td className={`num ${r.zone === "overbought" ? "chg-bad" : r.zone === "oversold" ? "chg-good" : ""}`}><b>{r.rsi?.toFixed(2) ?? "—"}</b></td>
                    <td><div className="rsi-track"><span className="rsi-band" /><span className={`rsi-dot z-${r.zone}`} style={{ left: `${rsiLeft(r.rsi)}%` }} /></div></td>
                    <td className="num muted">{r.rsi_prev?.toFixed(2) ?? "—"}</td>
                    <td>{r.cross ? <Badge tone={r.cross.startsWith("into") ? "warn" : "neutral"}>{r.cross}</Badge> : null}</td>
                  </tr>
                ))}</tbody>
              </table></div>
            ) : <Empty>No stocks match.</Empty>}
            <p className="small muted">RSI(14) with Wilder's smoothing on daily closes; "now" counts today's live price as today's close, "last close" is the session before. Overbought / oversold describe the move so far, not what comes next.</p>
          </Card>
          <Sources list={d.sources} />
        </>
      )}
    </>
  );
}

// ---------------------------------------------------------------------- IV
interface IvScreen { rows: IvRow[]; scanned_at: string | null; of: number | null; errors: string[]; days_recorded: number; min_days: number; can_rescan_in_s: number; sources: Src[] }

function IvTab() {
  const { can } = useAuth();
  const { data: d, error, loading, reload } = useAsync(() => api<IvScreen>("/scan/iv"), []);
  const [by, setBy] = useState<IvSort>("atm_iv");
  const [q, setQ] = useState("");
  const [jobId, setJobId] = useState<string | null>(null);
  const [startErr, setStartErr] = useState<unknown>(null);
  const job = useJob<{ stocks: number }>(jobId);
  const running = job?.state === "running";
  useEffect(() => { if (job?.state === "done") { setJobId(null); void reload(); } }, [job?.state, reload]);
  const start = async () => {
    setStartErr(null);
    try { setJobId((await api<{ id: string }>("/scan/iv", { method: "POST" })).id); } catch (e) { setStartErr(e); }
  };
  const rows = useMemo(() => (d ? sortIv(d.rows, by, q) : []), [d, by, q]);
  if (loading && !d) return <Loading lines={5}>Reading the last IV scan…</Loading>;
  return (
    <>
      <ErrorNote error={error ?? startErr} />
      {d && (
        <Card title="Implied volatility" actions={<div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          <Search q={q} setQ={setQ} />
          <select value={by} onChange={(e) => setBy(e.target.value as IvSort)} aria-label="Sort by">
            <option value="atm_iv">Highest ATM IV</option><option value="iv_hv">Highest IV ÷ realised</option>
            <option value="iv_pctl">Highest IV percentile</option><option value="pcr">Highest put-call ratio</option>
          </select>
          {can("trader") && <button onClick={() => void start()} disabled={running || d.can_rescan_in_s > 0}
            title={d.can_rescan_in_s > 0 ? `Next scan possible in ${Math.ceil(d.can_rescan_in_s / 60)} min` : "About two NSE requests per stock; takes about 4 minutes"}>
            {running ? `Scanning ${job?.progress?.what ?? ""} ${job?.progress ? `${job.progress.done}/${job.progress.total}` : ""}` : "Scan all F&O stocks"}</button>}
        </div>}>
          {d.scanned_at ? <p className="small muted">Last scan {fmtTime(d.scanned_at)}: {d.rows.length} of {d.of} stocks. IV percentile needs {d.min_days} recorded days ({d.days_recorded} so far).{d.errors.length ? ` ${d.errors.length} stocks failed.` : ""}</p>
            : <Empty>No IV scan yet. {can("trader") ? "Start one with “Scan all F&O stocks” (about 4 minutes)." : "A trader or admin can start one."}</Empty>}
          {rows.length > 0 && (
            <div className="table-wrap"><table className="table small">
              <thead><tr><th>Stock</th><th className="num">Spot</th><th className="num">ATM IV %</th><th className="num">Realised 20d %</th><th className="num">IV ÷ realised</th>
                <th className="num">IV percentile</th><th className="num">PCR</th><th className="num">Expected move</th><th className="num">Days</th><th>Radar's view</th></tr></thead>
              <tbody>{rows.slice(0, 250).map((r) => (
                <tr key={r.sym}>
                  <td><Link to={chart(r.sym)}><b>{r.sym}</b></Link></td><td className="num">{fmtPrice(r.spot)}</td>
                  <td className="num"><b>{num(r.atm_iv, 1)}</b></td><td className="num">{num(r.hv20, 1)}</td>
                  <td className={`num ${(r.iv_hv ?? 0) >= 1.5 ? "chg-warn" : ""}`}>{r.iv_hv == null ? "—" : `${num(r.iv_hv, 2)}×`}</td>
                  <td className="num">{r.iv_pctl == null ? <span className="muted" title={`${r.days} of ${d.min_days} days recorded`}>{r.days}/{d.min_days} d</span> : `${num(r.iv_pctl, 0)}%`}</td>
                  <td className="num">{num(r.pcr, 2)}</td><td className="num">{r.em_pct == null ? "—" : `±${num(r.em_pct, 1)}%`}</td>
                  <td className="num">{r.dte ?? "—"}</td><td className="small">{r.view}</td>
                </tr>
              ))}</tbody>
            </table></div>
          )}
          <p className="small muted">ATM IV, put-call ratio, expected move and view come from options-strategy-radar's analysis of the nearest expiry's option chain (NSE). Realised volatility: 20 sessions of daily returns, annualised. Options Radar shows the full chain for its 25 names.</p>
        </Card>
      )}
      {d && <Sources list={d.sources} />}
    </>
  );
}

// ---------------------------------------------------------------------- futures basis
interface BasisScreen { rows: BasisRow[]; date: string | null; live: number; errors: string[]; sources: Src[] }

function BasisTab() {
  const { data: d, error, loading, reload } = useAsync(() => api<BasisScreen>("/scan/basis"), []);
  const [view, setView] = useState<BasisView>("premium");
  const [q, setQ] = useState("");
  const rows = useMemo(() => (d ? pickBasis(d.rows, view, q) : []), [d, view, q]);
  if (loading && !d) return <Loading lines={5}>Reading NSE's F&O bhavcopy…</Loading>;
  return (
    <>
      <ErrorNote error={error} />
      {d?.errors.length ? <div className="note">{d.errors.join(" · ")}</div> : null}
      {d && (
        <Card title={`Futures basis · NSE ${d.date ?? "—"}${d.live ? ` · ${d.live} live` : ""}`} actions={<div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          <div className="seg">{([["premium", "Biggest premium"], ["discount", "Biggest discount"], ["indices", "Indices"]] as [BasisView, string][]).map(([k, l]) =>
            <button key={k} className={k === view ? "seg-on" : ""} onClick={() => setView(k)}>{l}</button>)}</div>
          <Search q={q} setQ={setQ} /><button onClick={() => void reload()} disabled={loading}>Refresh</button>
        </div>}>
          {rows.length ? (
            <div className="table-wrap"><table className="table small">
              <thead><tr><th>Underlying</th><th>Price</th><th className="num">Future</th><th className="num">Underlying</th><th className="num">Basis</th><th className="num">Basis %</th>
                <th className="num">Annualised</th><th className="num">Days</th><th className="num">Next months (annualised)</th><th className="num">Futures OI chg</th></tr></thead>
              <tbody>{rows.slice(0, 250).map((r) => (
                <tr key={r.sym}>
                  <td><Link to={chart(r.sym === "NIFTY" ? "NIFTY 50" : r.sym)}><b>{r.sym}</b></Link></td>
                  <td>{r.when === "live" ? <Badge tone="good">live</Badge> : <span className="muted small">close</span>}</td>
                  <td className="num">{fmtPrice(r.fut)}</td><td className="num">{fmtPrice(r.underlying)}</td><td className="num">{num(r.basis, 2)}</td>
                  <td className="num"><Pct v={r.basis_pct} digits={2} /></td><td className="num"><b><Pct v={r.ann_pct} digits={1} /></b></td><td className="num">{r.dte ?? "—"}</td>
                  <td className="num small">{r.next.map((n) => <span key={n.expiry} className="nowrap" title={n.expiry}>{n.expiry.slice(5)} <Pct v={n.ann_pct} digits={1} />{" "}</span>)}</td>
                  <td className="num"><Pct v={r.fut_oi_pct} /></td>
                </tr>
              ))}</tbody>
            </table></div>
          ) : <Empty>No futures match.</Empty>}
          <p className="small muted">Basis = futures price − underlying, near month. Annualised = basis % × 365 ÷ days to expiry. Futures OI change covers all three expiries (futures only, unlike OI Flow). End-of-day figures from NSE's bhavcopy; during market hours NSE's live list replaces them for the most active contracts.</p>
        </Card>
      )}
      {d && <Sources list={d.sources} />}
    </>
  );
}
