// Strategy Library (Phase 6).
// - Intraday lab: market-lab's Strategy Lab, 39 intraday strategies × trend filters × exits on 5-minute and 1-hour
//   bars after Indian costs, and its candidate system (lab/report.py).
// - Swing lab: market-lab's Swing Lab (web/lab.html), 23 daily strategies, the model portfolio against Nifty and an
//   equal-weight universe, today's radar, stock profile and leaderboard.
// - PyneCore: the pynecore-strategies catalogue (449 strategies, 471 indicators) with licences, run on NSE candles.
import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../../api/client";
import { Badge, Card, Empty, ErrorNote, PageHeader, useAsync } from "../../components/ui";
import { LinesChart, cssVar, useJob } from "../markets/shared";
import SymbolSearch from "../market/SymbolSearch";
import { Loading } from "../../components/fx";
import {
  JobLine, type PyneRun, type PyneScript, Tile, istDate, n2, signed, startJob, toneNum, useCanRun,
} from "./common";

type Tab = "intraday" | "swing" | "pyne";

export default function LibraryPage() {
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") || "intraday") as Tab;
  const setTab = (t: Tab) => { const p = new URLSearchParams(params); p.set("tab", t); setParams(p); };
  return (
    <>
      <PageHeader title="Strategy Library"
        subtitle="market-lab's intraday and swing research on NSE history, and the PyneCore library of TradingView scripts"
        actions={<div className="seg">{([["intraday", "Intraday lab"], ["swing", "Swing lab"], ["pyne", "PyneCore library"]] as const).map(([k, l]) => (
          <button key={k} className={k === tab ? "seg-on" : ""} onClick={() => setTab(k)}>{l}</button>))}</div>} />
      {tab !== "pyne" && <LabData />}
      {tab === "intraday" && <IntradayLab />}
      {tab === "swing" && <SwingLab />}
      {tab === "pyne" && <PyneLibrary />}
    </>
  );
}

// ---------------------------------------------------------------------- lab data and runs
interface LabStatus { files: Record<string, number>; coverage: Record<string, { symbols: number; from: string | null; to: string | null }>; running: boolean }

function LabData() {
  const canRun = useCanRun();
  const st = useAsync(() => api<LabStatus>("/strategies/lab/status"));
  const [jobId, setJobId] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const job = useJob<unknown>(jobId);
  useEffect(() => { if (job && job.state !== "running") st.reload(); }, [job?.state]); // eslint-disable-line react-hooks/exhaustive-deps
  const go = (name: string, p: Record<string, unknown> = {}) => { setErr(null); startJob(name, p).then(setJobId).catch(setErr); };
  const s = st.data;
  const busy = job?.state === "running" || s?.running;
  const built = (f: string) => (s?.files[f] ? new Date(s.files[f] * 1000).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "not yet");
  return (
    <Card title="Lab data" actions={canRun ? (
      <div className="row">
        <button disabled={busy} onClick={() => go("lab.data")} title="Daily (5 years) and 5-minute (60 days) history for Nifty 500 + F&O stocks and the indices">Download history</button>
        <button disabled={busy} onClick={() => go("lab.data", { intraday: true })} title="Also 1-hour history (2 years), needed by the intraday research">+ 1-hour</button>
        <button disabled={busy} onClick={() => go("lab.swing")}>Run swing backtest</button>
        <button disabled={busy} onClick={() => go("lab.intraday")} title="About 2 minutes on 4 processes">Run intraday research</button>
      </div>) : undefined}>
      <ErrorNote error={st.error ?? err} />
      {s && <div className="tiles">
        {([["1d", "Daily"], ["5m", "5-minute"], ["60m", "1-hour"]] as const).map(([k, l]) => (
          <Tile key={k} label={`${l} history`}>{s.coverage[k]?.symbols ?? 0} stocks <span className="muted small">{s.coverage[k]?.from ? `${s.coverage[k].from} → ${s.coverage[k].to}` : ""}</span></Tile>))}
        <Tile label="Swing backtest">{built("swing_trades.pkl")}</Tile>
        <Tile label="Intraday research">{built("lab_summary.json")}</Tile>
      </div>}
      <JobLine job={job} />
      {!canRun && <div className="muted small">A trader or admin runs the research; results are shared with everyone.</div>}
    </Card>
  );
}

// ---------------------------------------------------------------------- intraday lab
interface Stat { n: number; win: number; avgR: number; PF?: number; totR: number; gross?: number; cost?: number; years?: Record<string, number> }
interface CandTf { stats: Stat; gross: number; cost: number; curve: [string, number][]; rupees_per_R: number; maxDD_R: number; years: Record<string, { R: number; n: number; avgR: number }> }
interface LabSummary {
  error?: string; built?: string; list: string[];
  data?: { symbols_5m: number; symbols_60m: number; trades_5m: number; trades_60m: number; from_5m: string; from_60m: string; to: string; strategies: number; combos: number };
  costs?: { stock_pct: number; index_pct: number };
  strategies?: Record<"h60" | "m5", Record<string, { raw: Stat; fixed: Stat }>>;
  candidate?: { strat: string; trend: string; exit: string; label: string; rules: string[]; h60: CandTf; m5: CandTf };
  findings?: [string, string][]; verdict?: string;
}

function IntradayLab() {
  const { data, error } = useAsync(() => api<LabSummary>("/strategies/lab/summary"));
  const [tf, setTf] = useState<"h60" | "m5">("h60");
  const [sort, setSort] = useState<"avgR" | "n" | "win">("avgR");
  if (error) return <ErrorNote error={error} />;
  if (!data) return <Loading />;
  if (data.error) return <Card><Empty>{data.error}</Empty></Card>;
  const d = data.data!, c = data.candidate!;
  const rows = Object.entries(data.strategies?.[tf] ?? {}).sort((a, b) => (b[1].fixed?.[sort] ?? -1e9) - (a[1].fixed?.[sort] ?? -1e9));
  const cc = c[tf];
  return (
    <>
      <Card title="Verdict">
        <p>{data.verdict}</p>
        <div className="tiles">
          <Tile label="Strategies × filters × exits">{d.strategies} · {d.combos.toLocaleString("en-IN")} combos</Tile>
          <Tile label="1-hour trades">{d.trades_60m.toLocaleString("en-IN")} <span className="muted small">{d.symbols_60m} stocks from {d.from_60m}</span></Tile>
          <Tile label="5-minute trades">{d.trades_5m.toLocaleString("en-IN")} <span className="muted small">{d.symbols_5m} stocks from {d.from_5m}</span></Tile>
          <Tile label="Round-trip cost" hint="brokerage, STT, exchange, SEBI, stamp, GST and slippage">stocks {data.costs?.stock_pct}% · index {data.costs?.index_pct}%</Tile>
        </div>
        <div className="muted small">Built {data.built} IST from this platform's history.</div>
      </Card>
      <div className="grid grid-2">
        <Card title={`Candidate: ${c.label}`} actions={<div className="seg">{(["h60", "m5"] as const).map((k) => <button key={k} className={k === tf ? "seg-on" : ""} onClick={() => setTf(k)}>{k === "h60" ? "1-hour" : "5-minute"}</button>)}</div>}>
          <div className="tiles">
            <Tile label="Trades">{cc.stats.n}</Tile>
            <Tile label="Win rate">{n2(cc.stats.win, 1)}%</Tile>
            <Tile label="Avg R after costs"><span className={toneNum(cc.stats.avgR)}>{signed(cc.stats.avgR, 3)}</span></Tile>
            <Tile label="Profit factor">{n2(cc.stats.PF)}</Tile>
            <Tile label="Max drawdown">{n2(cc.maxDD_R, 1)} R</Tile>
            <Tile label="Gross / cost per trade">{n2(cc.gross, 3)} / {n2(cc.cost, 3)} R</Tile>
          </div>
          {cc.curve.length > 1 && <LinesChart dates={cc.curve.map((p) => p[0])} lines={[{ label: "Cumulative R", values: cc.curve.map((p) => p[1]), color: cssVar("--info") }]} height={180} />}
          <div className="muted small">By year: {Object.entries(cc.years).map(([y, v]) => `${y} ${signed(v.R, 1)} R (${v.n})`).join(" · ")}</div>
          <ul className="small">{c.rules.map((r) => <li key={r}>{r}</li>)}</ul>
          <Link to="/markets/chart?symbol=NIFTY%2050&tf=5m&trades=intraday">See its trades on the Nifty chart →</Link>
        </Card>
        <Card title="Findings" actions={<Badge tone="neutral">market-lab's text</Badge>}>
          <div className="muted small" style={{ marginBottom: 8 }}>market-lab's written conclusions from its own research, kept as it wrote them; the numbers in the tables on this page are from this platform's run.</div>
          {data.findings?.map(([h, t]) => <div key={h} style={{ marginBottom: 8 }}><b>{h}.</b> <span className="small">{t}</span></div>)}
        </Card>
      </div>
      <Card title={`All ${rows.length} strategies on ${tf === "h60" ? "1-hour" : "5-minute"} bars, after costs`}
        actions={<div className="seg">{(["avgR", "win", "n"] as const).map((k) => <button key={k} className={k === sort ? "seg-on" : ""} onClick={() => setSort(k)}>{{ avgR: "Avg R", win: "Win %", n: "Trades" }[k]}</button>)}</div>}>
        <div className="muted small">Daily and intraday trend filter. Main columns: with market-lab's fixes (skip setups where costs exceed 0.2R, no entries after 13:15) and a trailing-stop exit. Raw: every signal, 2R target.</div>
        <div className="table-wrap"><table className="table">
          <thead><tr><th>Strategy</th><th className="num">Trades</th><th className="num">Win %</th><th className="num">Avg R</th><th className="num">PF</th><th className="num">Total R</th><th className="num">Gross R</th><th className="num">Cost R</th><th>By year (avg R)</th><th className="num" title="Every signal, 2R target, costs included">Raw avg R</th><th /></tr></thead>
          <tbody>{rows.map(([name, s]) => (
            <tr key={name}>
              <td>{name}</td>
              <td className="num">{s.fixed?.n?.toLocaleString("en-IN") ?? "–"}</td>
              <td className="num">{n2(s.fixed?.win, 1)}</td>
              <td className={`num ${toneNum(s.fixed?.avgR)}`}>{signed(s.fixed?.avgR, 3)}</td>
              <td className="num">{n2(s.fixed?.PF)}</td>
              <td className={`num ${toneNum(s.fixed?.totR)}`}>{signed(s.fixed?.totR, 0)}</td>
              <td className="num">{n2(s.fixed?.gross, 3)}</td>
              <td className="num">{n2(s.fixed?.cost, 3)}</td>
              <td className="small">{Object.entries(s.fixed?.years ?? {}).map(([y, v]) => <span key={y} className={toneNum(v)}>{y} {signed(v, 3)} </span>)}</td>
              <td className={`num ${toneNum(s.raw?.avgR)}`}>{signed(s.raw?.avgR, 3)}</td>
              <td><Link to={`/markets/chart?symbol=NIFTY%2050&tf=${tf === "h60" ? "1h" : "5m"}&trades=intraday&strat=${encodeURIComponent(name)}`}>chart</Link></td>
            </tr>))}</tbody>
        </table></div>
      </Card>
    </>
  );
}

// ---------------------------------------------------------------------- swing lab
interface Metrics { "CAGR%": number; "maxDD%": number; Sharpe: number; "years%": Record<string, number> }
interface SwingTrade { sym: string; t_in: number; p_in: number; stop: number; target: number | null; R?: number | null; pct?: number; days?: number; status: string; rs63?: number; p_out?: number | null }
interface Forming { sym: string; close: number; dist_pct: number; atr_pct: number; rs63: number; from_high: number; state: string; trigger?: number }
interface SwingSummary {
  error?: string; built?: string; cost_pct?: number; stocks?: number; trades?: number;
  strategies?: Record<string, { exit: string; exit_name: string; n: number; win: number; net: number; excess: number; days: number; IS: number; OOS: number; OOS_exc: number; years: Record<string, number> }>;
  removed?: string[]; profile?: Record<string, { k: string; n: number; avg: number; win: number }[]>;
  best_stocks?: { sym: string; n: number; avg: number; tot: number; win: number; sector: string }[];
  candidate?: { strat: string; exit: string; label: string; rules: string[]; metrics: Metrics; nifty: Metrics; ew: Metrics; nofilter: Metrics;
    curve: [string, number][]; curve_nifty: [string, number][]; curve_ew: [string, number][]; skipped: { n: number; avg: number } };
  live?: { time: number; nifty: number; nifty_200: number; mkt_up: boolean; signals: SwingTrade[]; open: SwingTrade[]; forming: Forming[]; recent: SwingTrade[] } | null;
  exits?: Record<string, string>;
}

function SwingLab() {
  const { data, error } = useAsync(() => api<SwingSummary>("/strategies/lab/swing"));
  const [prof, setProf] = useState<string>("Sector");
  if (error) return <ErrorNote error={error} />;
  if (!data) return <Loading />;
  if (data.error) return <Card><Empty>{data.error}</Empty></Card>;
  const c = data.candidate!;
  const live = data.live;
  const strats = Object.entries(data.strategies ?? {}).sort((a, b) => b[1].excess - a[1].excess);
  const m = (x: Metrics) => <>{signed(x["CAGR%"], 1, "%")} <span className="muted small">DD {n2(x["maxDD%"], 1)}% · Sharpe {n2(x.Sharpe)}</span></>;
  const chartLink = (s: string) => `/markets/chart?symbol=${encodeURIComponent(s)}&tf=1d&trades=swing`;
  return (
    <>
      <div className="grid grid-2">
        <Card title={`System: ${c.label}`}>
          <div className="tiles">
            <Tile label="Model portfolio">{m(c.metrics)}</Tile>
            <Tile label="Nifty 50">{m(c.nifty)}</Tile>
            <Tile label="Equal-weight universe" hint="every stock in the universe, equal weight, rebalanced">{m(c.ew)}</Tile>
            <Tile label="Without the Nifty filter">{m(c.nofilter)}</Tile>
          </div>
          <LinesChart dates={c.curve.map((p) => p[0])} height={200} lines={[
            { label: "System", values: c.curve.map((p) => p[1]), color: cssVar("--info") },
            { label: "Nifty 50", values: c.curve_nifty.map((p) => p[1]), color: cssVar("--muted") },
            { label: "Equal weight", values: c.curve_ew.map((p) => p[1]), color: cssVar("--warn") }]} />
          <div className="muted small">By year: {Object.entries(c.metrics["years%"]).map(([y, v]) => `${y} ${signed(v, 1, "%")}`).join(" · ")} · {data.trades?.toLocaleString("en-IN")} backtest trades on {data.stocks} stocks · cost {data.cost_pct}% round trip · built {data.built} IST</div>
          <ul className="small">{c.rules.map((r) => <li key={r}>{r}</li>)}</ul>
        </Card>
        <Card title="Today's radar" actions={live ? <Badge tone={live.mkt_up ? "good" : "bad"}>Nifty {live.nifty} {live.mkt_up ? "above" : "below"} 200-DMA {live.nifty_200}</Badge> : undefined}>
          {!live && <Empty>The radar is scanned shortly after the platform starts and again after each close (16:00 IST).</Empty>}
          {live && <>
            <h4>Buy tomorrow ({live.signals.length})</h4>
            {live.signals.length ? <TradeTable rows={live.signals} link={chartLink} /> : <div className="muted small">No signals today.</div>}
            <h4>Forming ({live.forming.length})</h4>
            <div className="table-wrap"><table className="table"><thead><tr><th>Stock</th><th className="num">Close</th><th className="num">To trigger</th><th className="num">ATR %</th><th className="num">RS 3m</th></tr></thead>
              <tbody>{live.forming.slice(0, 15).map((f) => <tr key={f.sym}><td><Link to={chartLink(f.sym)}>{f.sym}</Link></td><td className="num">{n2(f.close)}</td><td className="num">{n2(f.dist_pct, 1)}%</td><td className="num">{n2(f.atr_pct, 1)}</td><td className={`num ${toneNum(f.rs63)}`}>{signed(f.rs63, 1)}</td></tr>)}</tbody></table></div>
            <h4>Open positions ({live.open.length})</h4>
            <TradeTable rows={live.open.slice(0, 20)} link={chartLink} />
            <div className="muted small">Scanned {new Date(live.time * 1000).toLocaleString("en-IN")}</div>
          </>}
        </Card>
      </div>
      <Card title="Strategies (kept)" actions={data.removed?.length ? <span className="muted small">{data.removed.length} removed for not beating buy-and-hold out of sample</span> : undefined}>
        <div className="table-wrap"><table className="table">
          <thead><tr><th>Strategy</th><th>Best exit</th><th className="num">Trades</th><th className="num">Win %</th><th className="num">Net % / trade</th><th className="num" title="vs. holding the stock for the same days">Excess %</th><th className="num">Days</th><th className="num">In-sample</th><th className="num">Out-of-sample</th><th>By year</th></tr></thead>
          <tbody>{strats.map(([k, s]) => (
            <tr key={k} className={k === c.strat ? "row-hi" : ""}><td>{k}{k === c.strat && <> <Badge tone="info">system</Badge></>}</td><td className="small">{s.exit_name}</td><td className="num">{s.n.toLocaleString("en-IN")}</td><td className="num">{n2(s.win, 1)}</td>
              <td className={`num ${toneNum(s.net)}`}>{signed(s.net)}</td><td className={`num ${toneNum(s.excess)}`}>{signed(s.excess)}</td><td className="num">{n2(s.days, 0)}</td>
              <td className="num">{signed(s.IS)}</td><td className={`num ${toneNum(s.OOS_exc)}`}>{signed(s.OOS)} <span className="muted small">({signed(s.OOS_exc)})</span></td>
              <td className="small">{Object.entries(s.years ?? {}).map(([y, v]) => <span key={y} className={toneNum(v)}>{y} {signed(v)} </span>)}</td></tr>))}</tbody>
        </table></div>
        {data.removed?.length ? <div className="muted small">Removed: {data.removed.join(", ")}</div> : null}
      </Card>
      <div className="grid grid-2">
        <Card title="What the system's best trades have in common" actions={<select value={prof} onChange={(e) => setProf(e.target.value)}>{Object.keys(data.profile ?? {}).map((k) => <option key={k}>{k}</option>)}</select>}>
          <table className="table"><thead><tr><th>{prof}</th><th className="num">Trades</th><th className="num">Avg %</th><th className="num">Win %</th></tr></thead>
            <tbody>{(data.profile?.[prof] ?? []).map((r) => <tr key={r.k}><td>{r.k}</td><td className="num">{r.n}</td><td className={`num ${toneNum(r.avg)}`}>{signed(r.avg)}</td><td className="num">{n2(r.win, 1)}</td></tr>)}</tbody></table>
        </Card>
        <Card title="Leaderboard: stocks the system did best on">
          <table className="table"><thead><tr><th>Stock</th><th>Sector</th><th className="num">Trades</th><th className="num">Avg %</th><th className="num">Total %</th><th className="num">Win %</th></tr></thead>
            <tbody>{(data.best_stocks ?? []).slice(0, 20).map((r) => <tr key={r.sym}><td><Link to={chartLink(r.sym)}>{r.sym}</Link></td><td className="small">{r.sector}</td><td className="num">{r.n}</td><td className="num">{signed(r.avg)}</td><td className="num">{signed(r.tot, 1)}</td><td className="num">{n2(r.win, 0)}</td></tr>)}</tbody></table>
        </Card>
      </div>
    </>
  );
}

function TradeTable({ rows, link }: { rows: SwingTrade[]; link: (s: string) => string }) {
  return (
    <div className="table-wrap"><table className="table"><thead><tr><th>Stock</th><th>Since</th><th className="num">Entry</th><th className="num">Stop</th><th className="num">Target</th><th className="num">RS 3m</th></tr></thead>
      <tbody>{rows.map((t) => <tr key={`${t.sym}${t.t_in}`}><td><Link to={link(t.sym)}>{t.sym}</Link></td><td>{istDate(t.t_in)}</td><td className="num">{n2(t.p_in)}</td><td className="num">{n2(t.stop)}</td><td className="num">{n2(t.target)}</td><td className="num">{signed(t.rs63, 1)}</td></tr>)}</tbody></table></div>
  );
}

// ---------------------------------------------------------------------- PyneCore library
interface PyneStatus { corpus: string; corpus_found: boolean; python: string; runtime_found: boolean; version: string | null; catalog: Record<string, number> }

function PyneLibrary() {
  const canRun = useCanRun();
  const st = useAsync(() => api<PyneStatus>("/strategies/pyne/status"));
  const [f, setF] = useState({ kind: "strategy", q: "", category: "", licence: "" });
  const [sel, setSel] = useState<PyneScript | null>(null);
  const query = useMemo(() => {
    const p = new URLSearchParams({ limit: "200" });
    Object.entries(f).forEach(([k, v]) => v && p.set(k, v));
    return p.toString();
  }, [f]);
  const list = useAsync(() => api<{ total: number; items: PyneScript[] }>(`/strategies/pyne/catalog?${query}`), [query]);
  const [idxJob, setIdxJob] = useState<string | null>(null);
  const job = useJob<unknown>(idxJob);
  useEffect(() => { if (job?.state === "done") { st.reload(); list.reload(); } }, [job?.state]); // eslint-disable-line react-hooks/exhaustive-deps
  const s = st.data;
  return (
    <>
      <Card title="PyneCore" actions={<span className="muted small">{s?.version ? `PyneCore ${s.version}` : ""}</span>}>
        <ErrorNote error={st.error} />
        {s && <div className="row small">
          <Badge tone={s.corpus_found ? "good" : "bad"}>{s.corpus_found ? "library found" : "library missing"}</Badge>
          <Badge tone={s.runtime_found ? "good" : "warn"}>{s.runtime_found ? "runtime installed" : "runtime not installed (docs/SETUP.md)"}</Badge>
          <span className="muted">{s.catalog.strategy ?? 0} strategies · {s.catalog.indicator ?? 0} indicators indexed, read in place from {s.corpus}</span>
          {canRun && <button onClick={() => startJob("pyne.catalog").then(setIdxJob).catch(() => undefined)} title="Admins only">Re-index</button>}
        </div>}
        <JobLine job={job} />
        <div className="muted small">Scripts were compiled from TradingView Pine Script; each keeps its author's licence, shown per script ("not stated" where the Pine source names none). PyneSys recompilation is not part of the platform.</div>
      </Card>
      <div className="grid grid-2">
        <Card title={`Scripts${list.data ? ` (${list.data.total})` : ""}`}>
          <div className="row" style={{ marginBottom: 8 }}>
            <div className="seg">{(["strategy", "indicator"] as const).map((k) => <button key={k} className={k === f.kind ? "seg-on" : ""} onClick={() => setF({ ...f, kind: k })}>{k === "strategy" ? "Strategies" : "Indicators"}</button>)}</div>
            <input placeholder="Search title or author" value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} />
            <select value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })}><option value="">All checks</option><option value="bit-exact">bit-exact</option><option value="verified">verified</option></select>
            <select value={f.licence} onChange={(e) => setF({ ...f, licence: e.target.value })}><option value="">Any licence</option><option>MPL-2.0</option><option>CC BY-NC-SA 4.0</option><option>GPL</option><option value="none">not stated</option></select>
          </div>
          <ErrorNote error={list.error} />
          <div className="table-wrap" style={{ maxHeight: 560, overflow: "auto" }}><table className="table">
            <thead><tr><th>Title</th><th>Author</th><th>Check</th><th>Licence</th></tr></thead>
            <tbody>{list.data?.items.map((x) => (
              <tr key={x.id} className={sel?.id === x.id ? "row-hi" : ""} style={{ cursor: "pointer" }} onClick={() => setSel(x)}>
                <td>{x.title}{x.uses_security && <span className="muted small" title="requests other timeframes"> · MTF</span>}</td><td className="small">{x.author ?? "–"}</td>
                <td className="small">{x.category}</td><td className="small">{x.licence ?? "not stated"}</td></tr>))}</tbody>
          </table></div>
        </Card>
        {sel ? <ScriptCard key={sel.id} s={sel} canRun={canRun && !!s?.runtime_found} /> : <Card><Empty>Pick a script to see its inputs and run it on NSE candles.</Empty></Card>}
      </div>
    </>
  );
}

const PYNE_TFS = ["5m", "15m", "1h", "1d", "1w"];

export function ScriptCard({ s, canRun }: { s: PyneScript; canRun: boolean }) {
  const [symbol, setSymbol] = useState("NIFTY 50");
  const [tf, setTf] = useState("1d");
  const [bars, setBars] = useState(3000);
  const [inputs, setInputs] = useState<Record<string, unknown>>({});
  const [jobId, setJobId] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const job = useJob<PyneRun>(jobId);
  const shown = s.inputs.filter((i) => ["int", "float", "bool", "string", "auto"].includes(i.type) && (typeof i.default !== "string" || i.options || i.type === "string"));
  const run = () => {
    setErr(null);
    startJob("pyne.run", { script: s.id, symbol, tf, bars, inputs }).then(setJobId).catch(setErr);
  };
  const r = job?.state === "done" ? job.result : null;
  const field = (i: (typeof s.inputs)[number]) => {
    const v = inputs[i.name] ?? i.default;
    const set = (x: unknown) => setInputs({ ...inputs, [i.name]: x });
    if (i.options) return <select value={String(v)} onChange={(e) => set(e.target.value)}>{i.options.map((o) => <option key={String(o)}>{String(o)}</option>)}</select>;
    if (typeof i.default === "boolean") return <input type="checkbox" checked={Boolean(v)} onChange={(e) => set(e.target.checked)} />;
    if (typeof i.default === "number") return <input type="number" className="num" value={Number(v)} min={i.minval} max={i.maxval} step={i.step ?? (i.type === "int" ? 1 : "any")} onChange={(e) => set(Number(e.target.value))} />;
    return <input value={String(v ?? "")} onChange={(e) => set(e.target.value)} />;
  };
  return (
    <Card title={s.title} actions={s.tv_url ? <a href={s.tv_url} target="_blank" rel="noreferrer">TradingView ↗</a> : undefined}>
      <div className="row small">
        <Badge tone="info">{s.kind}</Badge>{s.category && <Badge tone="neutral">{s.category}</Badge>}
        <span className="muted">by {s.author ?? "unknown"} · {s.licence ?? "licence not stated"} · Pine v{s.pine_version ?? "?"}{s.overlay ? " · draws on price" : ""}{s.libraries.length ? ` · uses ${s.libraries.join(", ")}` : ""}</span>
      </div>
      {s.uses_security && <div className="muted small">Requests other timeframes; the platform supplies those it serves for the same symbol.</div>}
      {shown.length > 0 && <table className="table small" style={{ marginTop: 8 }}><tbody>
        {shown.map((i) => <tr key={i.name}><td title={i.tooltip}>{i.title}</td><td>{field(i)}</td></tr>)}
      </tbody></table>}
      {canRun ? (
        <div className="row" style={{ marginTop: 8 }}>
          <SymbolSearch onPick={(x) => setSymbol(x.key)} />
          <b>{symbol}</b>
          <select value={tf} onChange={(e) => setTf(e.target.value)}>{PYNE_TFS.map((t) => <option key={t}>{t}</option>)}</select>
          <input type="number" className="num" value={bars} min={100} max={20000} onChange={(e) => setBars(Number(e.target.value))} title="bars of history" />
          <button className="primary" disabled={job?.state === "running"} onClick={run}>{s.kind === "strategy" ? "Backtest" : "Run"}</button>
        </div>) : <div className="muted small" style={{ marginTop: 8 }}>A trader or admin can run scripts once the PyneCore runtime is installed.</div>}
      <ErrorNote error={err} />
      <JobLine job={job} />
      {r && <div style={{ marginTop: 8 }}>
        <PyneSummary r={r} />
        <div className="row small">
          <Link to={`/strategies/backtests?run=${r.id}`}>Full results →</Link>
          {s.kind === "indicator" && <Link to={`/markets/chart?symbol=${encodeURIComponent(r.symbol)}&tf=${r.tf}&pyne=${encodeURIComponent(s.id)}`}>On the chart →</Link>}
        </div>
      </div>}
    </Card>
  );
}

export function PyneSummary({ r }: { r: Pick<PyneRun, "summary" | "data" | "trades" | "plot" | "kind" | "security"> }) {
  const s = r.summary;
  return (
    <>
      <div className="tiles">
        {r.kind !== "indicator" && <>
          <Tile label="Trades">{s.trades ?? 0}</Tile>
          <Tile label="Net profit"><span className={toneNum(s.net_profit_pct)}>{signed(s.net_profit_pct, 2, "%")}</span></Tile>
          <Tile label="Win rate">{n2(s.win_pct, 1)}%</Tile>
          <Tile label="Profit factor">{n2(s.profit_factor)}</Tile>
          <Tile label="Max drawdown">{n2(s.max_drawdown_pct, 2)}%</Tile>
          <Tile label="Buy & hold">{signed(s.buy_hold_pct, 1, "%")}</Tile>
        </>}
        {r.kind === "indicator" && <Tile label="Plots">{Object.keys(r.plot.series).join(", ") || "none"}</Tile>}
        <Tile label="Data">{r.data.bars} bars <span className="muted small">{r.data.source}</span></Tile>
      </div>
      {r.security.length > 0 && <div className="muted small">Also supplied: {r.security.map((x) => `${x.tf} (${x.bars} bars)`).join(", ")}</div>}
    </>
  );
}
