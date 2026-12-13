// Backtests (Phase 6): every PyneCore run, order-block retest backtest (tredye-noti scripts/backtest-ob.js) and
// strategy-lab research run, kept in backtest_runs; start an order-block backtest here.
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../../api/client";
import { Badge, Card, Empty, ErrorNote, PageHeader, useAsync } from "../../components/ui";
import { LinesChart, cssVar, useJob } from "../markets/shared";
import { JobLine, LINE_COLORS, type PyneRun, Tile, istDate, n2, signed, startJob, toneNum, useCanRun } from "./common";
import { PyneSummary } from "./LibraryPage";
import { Loading } from "../../components/fx";

interface RunRow { id: number; kind: string; title: string; params: Record<string, unknown>; status: string; summary: Record<string, unknown>; error: string | null; seconds: number | null; user_id: number | null; created_at: string }
interface RunFull extends RunRow { result: Record<string, unknown> }

const KINDS: [string, string][] = [["", "All"], ["pyne", "PyneCore"], ["orderblock", "Order block"], ["lab_swing", "Swing lab"], ["lab_intraday", "Intraday lab"]];
const KIND_LABEL = Object.fromEntries(KINDS);

export default function BacktestsPage() {
  const [params, setParams] = useSearchParams();
  const kind = params.get("kind") || "";
  const runId = params.get("run");
  const set = (k: string, v: string | null) => { const p = new URLSearchParams(params); if (v) p.set(k, v); else p.delete(k); setParams(p); };
  const list = useAsync(() => api<{ runs: RunRow[] }>(`/strategies/runs?limit=100${kind ? `&kind=${kind}` : ""}`), [kind]);
  return (
    <>
      <PageHeader title="Backtests" subtitle="PyneCore runs, order-block retest backtests and strategy-lab research, kept with their results"
        actions={<div className="seg">{KINDS.map(([k, l]) => <button key={k} className={k === kind ? "seg-on" : ""} onClick={() => set("kind", k || null)}>{l}</button>)}</div>} />
      <ObForm onDone={(id) => { list.reload(); set("run", String(id)); }} />
      <div className="grid" style={{ gridTemplateColumns: "minmax(280px, 1fr) 2.4fr" }}>
        <Card title="Runs">
          <ErrorNote error={list.error} />
          {list.data && !list.data.runs.length && <Empty>No runs yet. Run a backtest here, from the Strategy Library or the PyneCore library.</Empty>}
          <div style={{ maxHeight: 720, overflow: "auto" }}><table className="table small"><tbody>
            {list.data?.runs.map((r) => (
              <tr key={r.id} className={String(r.id) === runId ? "row-hi" : ""} style={{ cursor: "pointer" }} onClick={() => set("run", String(r.id))}>
                <td><div>{r.title}</div><div className="muted">{KIND_LABEL[r.kind]} · {new Date(r.created_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}</div></td>
                <td>{r.status === "done" ? <RunHeadline r={r} /> : <Badge tone="bad">error</Badge>}</td>
              </tr>))}
          </tbody></table></div>
        </Card>
        {runId ? <RunDetail key={runId} id={runId} onDeleted={() => { set("run", null); list.reload(); }} /> : <Card><Empty>Pick a run to see its results.</Empty></Card>}
      </div>
    </>
  );
}

function RunHeadline({ r }: { r: RunRow }) {
  const s = r.summary as Record<string, number>;
  if (r.kind === "pyne") return s.net_profit_pct != null ? <span className={toneNum(s.net_profit_pct)}>{signed(s.net_profit_pct, 1, "%")}</span> : <span className="muted">{s.trades ?? 0} trades</span>;
  if (r.kind === "orderblock") { const b = (r.summary as { baseline?: { expR: number } }).baseline; return <span className={toneNum(b?.expR)}>{signed(b?.expR, 3)} R</span>; }
  return <span className="muted">{(s.trades as number)?.toLocaleString?.("en-IN") ?? ""}</span>;
}

// ---------------------------------------------------------------------- start an order-block backtest
function ObForm({ onDone }: { onDone: (id: number) => void }) {
  const canRun = useCanRun();
  const [f, setF] = useState({ symbols: "", days: 60, cost: 0.05 });
  const [jobId, setJobId] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const job = useJob<{ id: number }>(jobId);
  useEffect(() => { if (job?.state === "done" && job.result) onDone(job.result.id); }, [job?.state]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!canRun) return null;
  const go = () => {
    setErr(null);
    const symbols = f.symbols.split(/[,\s]+/).map((x) => x.trim().toUpperCase()).filter(Boolean);
    startJob("orderflow.ob_backtest", { symbols: symbols.length ? symbols : null, days: f.days, cost: f.cost }).then(setJobId).catch(setErr);
  };
  return (
    <Card title="Order-block retest backtest" actions={<span className="muted small">tredye-noti scripts/backtest-ob.js</span>}>
      <div className="row">
        <input style={{ width: 320 }} placeholder="Symbols, comma-separated (empty: the whole F&O universe)" value={f.symbols} onChange={(e) => setF({ ...f, symbols: e.target.value })} />
        <label className="small">Days <input type="number" className="num" value={f.days} min={1} max={730} onChange={(e) => setF({ ...f, days: Number(e.target.value) })} /></label>
        <label className="small">Cost % round trip <input type="number" className="num" step={0.01} value={f.cost} min={0} max={2} onChange={(e) => setF({ ...f, cost: Number(e.target.value) })} /></label>
        <button className="primary" disabled={job?.state === "running"} onClick={go}>Run</button>
      </div>
      <div className="muted small">Every causal order block in each session, its first two retests, three stop variants and three targets, against a random-entry control. With a live broker it uses 3-minute bars as tredye did; without one, Yahoo's 5-minute bars (60 days).</div>
      <ErrorNote error={err} />
      <JobLine job={job} />
    </Card>
  );
}

// ---------------------------------------------------------------------- run detail
function RunDetail({ id, onDeleted }: { id: string; onDeleted: () => void }) {
  const { data, error } = useAsync(() => api<RunFull>(`/strategies/runs/${id}`), [id]);
  const canRun = useCanRun();
  const [err, setErr] = useState<unknown>(null);
  if (error) return <ErrorNote error={error} />;
  if (!data) return <Loading />;
  const del = () => { if (window.confirm("Delete this run from the history?")) api(`/strategies/runs/${id}`, { method: "DELETE" }).then(onDeleted).catch(setErr); };
  return (
    <div>
      <Card title={data.title} actions={<div className="row small"><Badge tone="neutral">{KIND_LABEL[data.kind]}</Badge><span className="muted">{n2(data.seconds, 1)} s</span>{canRun && <button onClick={del}>Delete</button>}</div>}>
        <ErrorNote error={err} />
        {data.status === "error" && <div className="note note-bad">{data.error}</div>}
        {data.status === "done" && data.kind === "pyne" && <PyneDetail r={{ ...(data.result as unknown as PyneRun), summary: data.summary as Record<string, number> }} params={data.params} />}
        {data.status === "done" && data.kind === "orderblock" && <ObDetail r={data.result as unknown as ObResult} />}
        {data.status === "done" && data.kind.startsWith("lab_") && <LabDetail run={data} />}
      </Card>
    </div>
  );
}

function PyneDetail({ r, params }: { r: PyneRun; params: Record<string, unknown> }) {
  const [tab, setTab] = useState<"trades" | "stats" | "plots" | "log">(r.kind === "indicator" ? "plots" : "trades");
  const inputs = Object.entries((params.inputs as Record<string, unknown>) ?? {});
  const names = Object.keys(r.plot?.series ?? {});
  return (
    <>
      <PyneSummary r={r} />
      <div className="muted small">
        {String(params.symbol)} · {String(params.tf)} · {r.data.from ? `${istDate(r.data.from)} → ${istDate(r.data.to)}` : ""}
        {inputs.length ? ` · inputs: ${inputs.map(([k, v]) => `${k}=${String(v)}`).join(", ")}` : " · default inputs"}
        {" · "}<Link to={`/markets/chart?symbol=${encodeURIComponent(String(params.symbol))}&tf=${String(params.tf)}${r.kind === "indicator" ? `&pyne=${encodeURIComponent(String(params.script))}` : ""}`}>chart →</Link>
      </div>
      <div className="seg" style={{ margin: "8px 0" }}>{(["trades", "stats", "plots", "log"] as const).map((k) => <button key={k} className={k === tab ? "seg-on" : ""} onClick={() => setTab(k)}>{{ trades: `Trades (${r.trades.length})`, stats: "Statistics", plots: `Plots (${names.length})`, log: "Log" }[k]}</button>)}</div>
      {tab === "trades" && (r.trades.length ? <div className="table-wrap" style={{ maxHeight: 520, overflow: "auto" }}><table className="table small">
        <thead><tr><th>#</th><th>Side</th><th>Entry</th><th className="num">Price</th><th>Signal</th><th>Exit</th><th className="num">Price</th><th>Signal</th><th className="num">Qty</th><th className="num">P&L</th><th className="num">%</th></tr></thead>
        <tbody>{r.trades.map((t) => <tr key={t.n}><td>{t.n}</td><td><Badge tone={t.side === "long" ? "good" : "bad"}>{t.side}</Badge></td><td>{t.entry_time?.slice(0, 16).replace("T", " ")}</td><td className="num">{n2(t.entry_price)}</td><td>{t.entry_signal}</td>
          <td>{t.exit_time ? t.exit_time.slice(0, 16).replace("T", " ") : <Badge tone="info">open</Badge>}</td><td className="num">{n2(t.exit_price)}</td><td>{t.exit_signal}</td><td className="num">{t.qty}</td>
          <td className={`num ${toneNum(t.profit)}`}>{signed(t.profit)}</td><td className={`num ${toneNum(t.profit_pct)}`}>{signed(t.profit_pct)}</td></tr>)}</tbody></table></div> : <Empty>No trades.</Empty>)}
      {tab === "stats" && <StatsTable stats={r.stats} />}
      {tab === "plots" && (names.length ? <LinesChart height={240} dates={r.plot.time.map((t) => (t ? istDate(t) : ""))}
        lines={names.slice(0, 6).map((n, i) => ({ label: n, values: r.plot.series[n], color: cssVar(LINE_COLORS[i % LINE_COLORS.length]) }))} /> : <Empty>The script plots nothing.</Empty>)}
      {tab === "log" && <pre className="small" style={{ whiteSpace: "pre-wrap" }}>{r.log}</pre>}
    </>
  );
}

function StatsTable({ stats }: { stats: Record<string, Record<string, number>> }) {
  const cols = Array.from(new Set(Object.values(stats).flatMap((r) => Object.keys(r))));
  if (!cols.length) return <Empty>No statistics (indicators have none).</Empty>;
  return (
    <div className="table-wrap"><table className="table small">
      <thead><tr><th>Metric</th>{cols.map((c) => <th key={c} className="num">{c}</th>)}</tr></thead>
      <tbody>{Object.entries(stats).map(([k, r]) => <tr key={k}><td>{k}</td>{cols.map((c) => <td key={c} className="num">{r[c] == null ? "" : Math.abs(r[c]) >= 1000 ? r[c].toLocaleString("en-IN", { maximumFractionDigits: 0 }) : n2(r[c], c.includes("%") ? 2 : 3)}</td>)}</tr>)}</tbody>
    </table></div>
  );
}

interface ObRow { label: string; n: number; tFirstPct?: number; sFirstPct?: number; expR?: number; netR?: number; netPct?: number; ctrlExpR?: number; ret30R?: number; eodR?: number; mfeR?: number; maeR?: number; riskPct?: number; halves?: (number | null)[] }
interface ObResult { symbols: number; sessions: number; events: number; tf: string; cost_pct: number; days: number; sources: string[]; errors: string[]; error_count: number; note: string | null; tables: { title: string; rows: ObRow[] }[]; dates: string[]; split: string; baseline: { n: number; expR: number } | null }

function ObDetail({ r }: { r: ObResult }) {
  return (
    <>
      <div className="tiles">
        <Tile label="Stocks · sessions">{r.symbols} · {r.sessions.toLocaleString("en-IN")}</Tile>
        <Tile label="Retests found">{r.events.toLocaleString("en-IN")}</Tile>
        <Tile label="1st-touch baseline" hint="expected R at a 1.5R target before costs, ultimate stop, first touch">{r.baseline ? <span className={toneNum(r.baseline.expR)}>{signed(r.baseline.expR, 3)} R</span> : "–"} <span className="muted small">n {r.baseline?.n ?? 0}</span></Tile>
        <Tile label="Bars">{r.tf} · {r.dates?.[0]} → {r.dates?.[1]}</Tile>
        <Tile label="Cost">{r.cost_pct}% round trip</Tile>
      </div>
      {r.note && <div className="note note-warn small">{r.note}</div>}
      {r.error_count > 0 && <div className="muted small">{r.error_count} symbols had no candles: {r.errors.slice(0, 5).join("; ")}</div>}
      <div className="muted small">At a 1.5R target. T-first / S-first: target or stop hit first within 30 minutes. Exp R: expected R before costs; Net R and Net %: after costs; Control: random entries in the same sessions; Halves: Exp R before and after {r.split}.</div>
      {r.tables.map((t) => (
        <div key={t.title}>
          <h4>{t.title}</h4>
          <div className="table-wrap"><table className="table small">
            <thead><tr><th /><th className="num">n</th><th className="num">T-first %</th><th className="num">S-first %</th><th className="num">Exp R</th><th className="num">Net R</th><th className="num">Net %</th><th className="num">Control R</th><th className="num">30-min R</th><th className="num">EOD R</th><th className="num">MFE R</th><th className="num">MAE R</th><th className="num">Risk %</th><th className="num">Halves</th></tr></thead>
            <tbody>{t.rows.map((x) => <tr key={x.label}><td>{x.label}</td><td className="num">{x.n}</td><td className="num">{n2(x.tFirstPct, 1)}</td><td className="num">{n2(x.sFirstPct, 1)}</td>
              <td className={`num ${toneNum(x.expR)}`}>{signed(x.expR, 3)}</td><td className={`num ${toneNum(x.netR)}`}>{signed(x.netR, 3)}</td><td className={`num ${toneNum(x.netPct)}`}>{signed(x.netPct, 3)}</td>
              <td className="num">{signed(x.ctrlExpR, 3)}</td><td className="num">{signed(x.ret30R, 3)}</td><td className="num">{signed(x.eodR, 3)}</td><td className="num">{n2(x.mfeR, 2)}</td><td className="num">{n2(x.maeR, 2)}</td><td className="num">{n2(x.riskPct, 2)}</td>
              <td className="num small">{x.halves?.map((h) => signed(h, 2)).join(" / ")}</td></tr>)}</tbody>
          </table></div>
        </div>))}
    </>
  );
}

function LabDetail({ run }: { run: RunFull }) {
  const s = run.summary as Record<string, unknown>;
  const cand = (run.result as { candidate?: { label?: string } }).candidate;
  const tiles = Object.entries(s).filter(([, v]) => typeof v === "number" || (v && typeof v === "object"));
  return (
    <>
      <div className="tiles">{tiles.map(([k, v]) => <Tile key={k} label={k}>{typeof v === "number" ? v.toLocaleString("en-IN") : Object.entries(v as Record<string, number>).map(([a, b]) => `${a} ${b.toLocaleString("en-IN")}`).join(" · ")}</Tile>)}</div>
      {cand?.label && <div>Candidate: <b>{cand.label}</b></div>}
      <Link to={`/strategies/library?tab=${run.kind === "lab_swing" ? "swing" : "intraday"}`}>Open the latest research →</Link>
    </>
  );
}
