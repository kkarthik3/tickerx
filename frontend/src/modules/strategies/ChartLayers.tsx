// Chart layers from the strategies (Phase 6), drawn by the Chart page:
// - market-lab strategy trades (/api/lab/trades): stocks get the swing system on the daily chart, indices the
//   intraday system on 1m–1H charts; any strategy, trend filter and exit can be picked;
// - a PyneCore indicator run on the chart's symbol and timeframe, its plots drawn as lines.
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../../api/client";
import { Badge, Card, ErrorNote } from "../../components/ui";
import { type JobView, useJob } from "../markets/shared";
import {
  JobLine, type LabTrades, type Lists, type PyneRun, type PyneScript, istTime, n2, signed, startJob, toneNum, useCanRun,
} from "./common";

export type TradeSystem = "off" | "auto" | "swing" | "intraday";

export interface StrategyLayers {
  trades: LabTrades | null;
  pyne: PyneRun | null;
  pyneMeta: PyneScript | null;
}

export function useStrategyLayers(symbol: string, tf: string) {
  const [params, setParams] = useSearchParams();
  const system = (params.get("trades") || "off") as TradeSystem;
  const strat = params.get("strat") || "candidate";
  const trend = params.get("trend") || "";
  const exit = params.get("exit") || "";
  const pyneId = params.get("pyne") || "";
  const canRun = useCanRun();
  const set = (kv: Record<string, string | null>) => {
    const p = new URLSearchParams(params);
    for (const [k, v] of Object.entries(kv)) { if (v) p.set(k, v); else p.delete(k); }
    setParams(p);
  };

  const [lists, setLists] = useState<Lists | null>(null);
  useEffect(() => { api<Lists>("/strategies/lab/lists").then(setLists).catch(() => undefined); }, []);

  const [trades, setTrades] = useState<LabTrades | null>(null);
  const [err, setErr] = useState<unknown>(null);
  useEffect(() => {
    let cancelled = false;
    setTrades(null); setErr(null);
    if (system === "off") return;
    const q = new URLSearchParams({ symbol, tf, system });
    if (strat) q.set("strat", strat);
    if (trend) q.set("trend", trend);
    if (exit) q.set("exit", exit);
    api<LabTrades>(`/strategies/lab/trades?${q}`).then((r) => !cancelled && setTrades(r)).catch((e) => !cancelled && setErr(e));
    return () => { cancelled = true; };
  }, [symbol, tf, system, strat, trend, exit]);

  const [indicators, setIndicators] = useState<PyneScript[]>([]);
  const [pyneMeta, setPyneMeta] = useState<PyneScript | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const job = useJob<PyneRun>(jobId) as JobView<PyneRun> | null;
  const loadIndicators = () => {
    if (!indicators.length) api<{ items: PyneScript[] }>("/strategies/pyne/catalog?kind=indicator&limit=1000").then((r) => setIndicators(r.items)).catch(() => undefined);
  };
  useEffect(() => { if (pyneId) loadIndicators(); }, [pyneId]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    setJobId(null); setPyneMeta(null);
    if (!pyneId) return;
    api<PyneScript>(`/strategies/pyne/catalog/${encodeURIComponent(pyneId)}`).then(setPyneMeta).catch(setErr);
    if (canRun) startJob("pyne.run", { script: pyneId, symbol, tf, bars: 3000 }).then(setJobId).catch(setErr);
  }, [pyneId, symbol, tf, canRun]);
  const pyne = job?.state === "done" ? job.result : null;

  const isIdx = !!lists?.indices.length && (lists.indices.includes(symbol) || /^NIFTY|SENSEX|INDIA VIX/.test(symbol));
  const effective: TradeSystem = system === "auto" ? (isIdx ? "intraday" : "swing") : system;
  const stratList = effective === "intraday" ? lists?.intraday : lists?.swing;
  const exitList = effective === "intraday" ? lists?.intraday_exits : lists?.swing_exits;

  const controls = (
    <div className="row small">
      <span className="muted">Strategy trades</span>
      <div className="seg">{([["off", "Off"], ["swing", "Swing"], ["intraday", "Intraday"]] as const).map(([k, l]) => (
        <button key={k} className={k === system || (system === "auto" && k === effective) ? "seg-on" : ""} onClick={() => set({ trades: k === "off" ? null : k, strat: null, trend: null, exit: null })}>{l}</button>))}</div>
      {system !== "off" && <>
        <select value={strat} onChange={(e) => set({ strat: e.target.value })}>
          <option value="candidate">{effective === "intraday" ? "Candidate (index ORB)" : "System (VCP)"}</option>
          {stratList?.map((s) => <option key={s}>{s}</option>)}
        </select>
        {effective === "intraday" && <select value={trend} onChange={(e) => set({ trend: e.target.value || null })} title="trend filter">
          <option value="">trend: default</option>{lists?.intraday_trends.map((t) => <option key={t} value={t}>{{ D: "daily trend", I: "intraday trend", DI: "daily + intraday" }[t] ?? t}</option>)}</select>}
        <select value={exit} onChange={(e) => set({ exit: e.target.value || null })}>
          <option value="">exit: default</option>{exitList?.map((x) => <option key={x} value={x}>{lists?.swing_exit_names[x] ?? x}</option>)}</select>
      </>}
      <span className="muted" style={{ marginLeft: 12 }}>PyneCore indicator</span>
      <select value={pyneId} onFocus={loadIndicators}
        onChange={(e) => set({ pyne: e.target.value || null })} style={{ maxWidth: 260 }}>
        <option value="">none</option>
        {pyneId && !indicators.some((i) => i.id === pyneId) && <option value={pyneId}>{pyneMeta?.title ?? pyneId}</option>}
        {indicators.map((i) => <option key={i.id} value={i.id}>{i.title}{i.overlay ? "" : " (pane)"}</option>)}
      </select>
    </div>
  );

  const panel = (system !== "off" || pyneId) ? (
    <Card title={system !== "off" ? `Strategy trades${trades?.strat ? `: ${trades.strat}` : ""}` : `PyneCore: ${pyneMeta?.title ?? pyneId}`}>
      <ErrorNote error={err} />
      {pyneId && <div className="small">
        <b>{pyneMeta?.title ?? pyneId}</b> <span className="muted">by {pyneMeta?.author ?? "?"} · {pyneMeta?.licence ?? "licence not stated"}</span>{" "}
        {!canRun && <span className="muted">A trader or admin runs PyneCore indicators.</span>}
        <JobLine job={job} />
        {pyne && <span className="muted">{Object.keys(pyne.plot.series).join(", ") || "no plots"} · {pyne.data.bars} bars · {pyne.seconds} s</span>}
      </div>}
      {trades && <TradeList t={trades} />}
    </Card>
  ) : null;

  return { layers: { trades, pyne, pyneMeta } as StrategyLayers, controls, panel };
}

function TradeList({ t }: { t: LabTrades }) {
  if (t.error) return <div className="note note-bad">{t.error}</div>;
  if (t.note) return <div className="muted small">{t.note}</div>;
  const s = t.summary;
  const rows = [...t.trades].reverse().slice(0, 25);
  return (
    <>
      <div className="row small">
        {t.candidate && <Badge tone="info">{t.swing ? "system" : "candidate"}</Badge>}
        <span>{t.exit_name ?? t.exit}{t.trend ? ` · trend ${t.trend}` : ""} · costs {t.cost_pct}%</span>
        {s && <span>{s.n} trades · win {n2(s.win, 1)}% · avg <span className={toneNum(s.avgR)}>{signed(s.avgR, 3)} R</span> · total <span className={toneNum(s.totR)}>{signed(s.totR, 1)} R</span>{s.pct != null ? ` · ${signed(s.pct, 1, "%")}` : ""}</span>}
      </div>
      {rows.length ? <div className="table-wrap" style={{ maxHeight: 320, overflow: "auto" }}><table className="table small">
        <thead><tr><th>Entry (IST)</th><th>Side</th><th className="num">Entry</th><th className="num">Stop</th><th className="num">Target</th><th>Exit</th><th className="num">Exit price</th><th className="num">R</th><th>Status</th></tr></thead>
        <tbody>{rows.map((x) => <tr key={`${x.t_in}${x.side}`}><td>{istTime(x.t_in)}</td><td><Badge tone={x.side > 0 ? "good" : "bad"}>{x.side > 0 ? "long" : "short"}</Badge></td>
          <td className="num">{n2(x.p_in)}</td><td className="num">{n2(x.stop)}</td><td className="num">{n2(x.target)}</td><td>{x.t_out ? istTime(x.t_out) : "–"}{x.reason ? <span className="muted"> {x.reason}</span> : ""}</td>
          <td className="num">{n2(x.p_out)}</td><td className={`num ${toneNum(x.R)}`}>{signed(x.R, 2)}</td><td>{x.status}</td></tr>)}</tbody></table></div> : <div className="muted small">No trades in this history.</div>}
    </>
  );
}
