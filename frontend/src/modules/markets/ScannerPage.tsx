// Scanner (market-intelligence-terminal): transparent, weighted conditions over an index or a
// watchlist, run as a background job. Each match lists its reasons and what could not be evaluated.
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { fmtPrice } from "../../api/market";
import { useAuth } from "../../app/auth";
import { Badge, Card, Empty, ErrorNote, PageHeader, useAsync } from "../../components/ui";
import { Pct, type JobView, useJob } from "./shared";

interface Options { universes: { id: string; label: string }[]; timeframes: string[]; weights: Record<string, number> }
interface Result {
  symbol: string; tf: string; mode: string; score: number; matched: string[]; last_close: number; change_pct: number | null; volume: number;
  reasons: { condition: string; detail: string }[]; not_evaluated: { condition: string; reason: string }[];
}
interface ScanResult { universe: string; tf: string; with_mtf: boolean; results: Result[]; skipped: string[]; errors: string[]; notes: string[]; disclaimer: string }
interface Watchlist { id: number; name: string }

export default function ScannerPage() {
  const { user } = useAuth();
  const opts = useAsync(() => api<Options>("/analytics/scan/options"), []);
  const lists = useAsync(() => api<{ watchlists: Watchlist[] }>("/watchlists"), []);
  const [universe, setUniverse] = useState("nifty50");
  const [tf, setTf] = useState("1d");
  const [withMtf, setWithMtf] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const job = useJob<ScanResult>(jobId);
  const canRun = user?.role !== "viewer";

  const run = async () => {
    setError(null);
    try {
      const body = universe.startsWith("wl:") ? { universe: "watchlist", watchlist_id: Number(universe.slice(3)), tf, with_mtf: withMtf } : { universe, tf, with_mtf: withMtf };
      const j = await api<JobView>("/analytics/scan", { method: "POST", json: body });
      setJobId(j.id);
    } catch (e) { setError(e); }
  };
  const res = job?.result;
  return (
    <>
      <PageHeader title="Scanner" subtitle="Rule-based conditions scored by transparent weights. Scores rank setups; they do not predict returns." />
      <Card title="Run a scan">
        <div className="form-inline">
          <select value={universe} onChange={(e) => setUniverse(e.target.value)}>
            {opts.data?.universes.filter((u) => u.id !== "watchlist").map((u) => <option key={u.id} value={u.id}>{u.label}</option>)}
            {lists.data?.watchlists.map((w) => <option key={w.id} value={`wl:${w.id}`}>Watchlist: {w.name}</option>)}
          </select>
          <select value={tf} onChange={(e) => setTf(e.target.value)}>{(opts.data?.timeframes ?? ["1d"]).map((t) => <option key={t}>{t}</option>)}</select>
          <label className="check"><input type="checkbox" checked={withMtf} onChange={(e) => setWithMtf(e.target.checked)} /> include multi-timeframe alignment (slower)</label>
          <button onClick={() => void run()} disabled={!canRun || job?.state === "running"}>Scan</button>
        </div>
        {!canRun && <p className="small muted">Scans need the trader role.</p>}
        <ErrorNote error={error ?? opts.error} />
        {job?.state === "running" && <p className="small">Scanning… {job.progress ? `${job.progress.done}/${job.progress.total} ${job.progress.what}` : ""}</p>}
        {job?.state === "error" && <div className="note note-bad">{job.error}</div>}
        {opts.data && (
          <p className="small muted">Weights: {Object.entries(opts.data.weights).map(([k, v]) => `${k.replaceAll("_", " ")} ${v}`).join(" · ")}</p>
        )}
      </Card>
      {res && (
        <Card title={`${res.universe} · ${res.tf} · ${res.results.length} stocks`}>
          {res.notes.map((n) => <p key={n} className="small muted">{n}</p>)}
          {res.results.length ? (
            <table className="table small">
              <thead><tr><th>Stock</th><th className="num">Score</th><th className="num">Price</th><th className="num">Change</th><th>Why</th><th>Not evaluated</th></tr></thead>
              <tbody>{res.results.map((r) => (
                <tr key={r.symbol}>
                  <td><Link to={`/markets/chart?symbol=${r.symbol}&tf=${r.tf}`}>{r.symbol}</Link> {r.mode !== "live" && <Badge tone="warn">{r.mode}</Badge>}</td>
                  <td className="num"><b>{r.score}</b></td><td className="num">{fmtPrice(r.last_close)}</td><td className="num"><Pct v={r.change_pct} /></td>
                  <td>{r.reasons.map((x) => <div key={x.condition}><b>{x.condition.replaceAll("_", " ")}</b>: {x.detail}</div>)}</td>
                  <td className="muted">{r.not_evaluated.map((x) => x.condition.replaceAll("_", " ")).join(", ")}</td>
                </tr>
              ))}</tbody>
            </table>
          ) : <Empty>No results.</Empty>}
          {res.skipped.length > 0 && <p className="small muted">Skipped (no data): {res.skipped.join(", ")}</p>}
          {res.errors.length > 0 && <div className="note small">{res.errors.join(" · ")}</div>}
          <p className="small muted">{res.disclaimer}</p>
        </Card>
      )}
    </>
  );
}
