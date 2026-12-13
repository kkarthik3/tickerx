// Ideas by size (dalal-street-dashboard): rank the large / mid / small-cap index by the long-term
// rule score, and flag the strong ones with a near-term trigger (pullback or breakout).
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { fmtPrice } from "../../api/market";
import { Badge, Card, Empty, ErrorNote, PageHeader } from "../../components/ui";
import { Pct, num, useJob } from "../markets/shared";
import { SourceLink, toneFor, type Src } from "./common";

interface Row {
  symbol: string; name: string | null; score: number | null; verdict: string | null; price: number | null; pe: number | null; roce: number | null;
  mcap_cr: number | null; de: number | null; peg: number | null; ret_1y: number | null; from_high: number | null; above_200: boolean | null;
  rsi: number | null; breakout: boolean | null; errors: string[] | null;
}
interface Ideas { bucket: string; index: string; index_source: Src; total: number; offset: number; results: Row[]; watch: string[] }

export default function IdeasPage() {
  const [bucket, setBucket] = useState("large");
  const [limit, setLimit] = useState(25);
  const [offset, setOffset] = useState(0);
  const [jobId, setJobId] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const job = useJob<Ideas>(jobId);
  const run = (off = offset) => {
    setErr(null); setOffset(off);
    api<{ id: string }>("/research/ideas", { method: "POST", json: { bucket, limit, offset: off } }).then((j) => setJobId(j.id)).catch(setErr);
  };
  const d = job?.state === "done" ? job.result : null;
  return (
    <>
      <PageHeader title="Ideas by size" subtitle="Large, mid and small caps ranked by the long-term rule score"
        actions={<div className="row">
          <select value={bucket} onChange={(e) => setBucket(e.target.value)}>
            <option value="large">Large caps (NIFTY 100)</option><option value="mid">Mid caps (MIDCAP 150)</option><option value="small">Small caps (SMALLCAP 250)</option>
          </select>
          <select value={limit} onChange={(e) => setLimit(Number(e.target.value))}>{[10, 25, 50, 100].map((n) => <option key={n} value={n}>{n} stocks</option>)}</select>
          <button className="primary" disabled={job?.state === "running"} onClick={() => run(0)}>Rank</button>
        </div>} />
      <ErrorNote error={err} />
      {!jobId && <Empty>Pick a size and press Rank. Each stock's Screener.in page and price history is read, so 25 stocks take about a minute.</Empty>}
      {job?.state === "running" && <Empty>Ranking… {job.progress ? `${job.progress.done}/${job.progress.total} ${job.progress.what}` : ""}</Empty>}
      {job?.state === "error" && <div className="note note-bad">{job.error}</div>}
      {d && (
        <Card title={`${d.index}: stocks ${d.offset + 1}–${d.offset + d.results.length} of ${d.total}`}
          actions={<div className="row">
            <button disabled={d.offset === 0} onClick={() => run(Math.max(0, d.offset - limit))}>Previous</button>
            <button disabled={d.offset + limit >= d.total} onClick={() => run(d.offset + limit)}>Next {limit}</button>
          </div>}>
          {d.watch.length ? <div className="note">Worth watching (score ≥ 55 with a pullback or breakout now): {d.watch.join(", ")}</div> : null}
          <div style={{ overflowX: "auto" }}><table className="table small">
            <thead><tr><th>Stock</th><th className="num">Score</th><th>Verdict</th><th className="num">Price</th><th className="num">P/E</th><th className="num">ROCE</th>
              <th className="num">D/E</th><th className="num">PEG</th><th className="num">1y</th><th className="num">From high</th><th className="num">RSI</th><th>Trend</th></tr></thead>
            <tbody>{d.results.map((r) => (
              <tr key={r.symbol} style={d.watch.includes(r.symbol) ? { background: "var(--info-bg)" } : undefined}>
                <td><Link to={`/research/stock?symbol=${encodeURIComponent(r.symbol)}`}>{r.symbol}</Link> <span className="muted">{r.name}</span></td>
                <td className="num">{r.score ?? "—"}</td><td>{r.verdict ? <Badge tone={toneFor(r.verdict)}>{r.verdict}</Badge> : <span className="muted small">{r.errors?.[0]}</span>}</td>
                <td className="num">{r.price ? fmtPrice(r.price) : "—"}</td><td className="num">{num(r.pe, 1)}</td><td className="num">{num(r.roce, 1)}</td>
                <td className="num">{num(r.de)}</td><td className="num">{num(r.peg)}</td><td className="num"><Pct v={r.ret_1y} digits={1} /></td>
                <td className="num"><Pct v={r.from_high} digits={1} /></td><td className="num">{num(r.rsi, 0)}</td>
                <td>{r.breakout ? <Badge tone="good">breakout</Badge> : r.above_200 ? <Badge tone="neutral">above 200-day</Badge> : r.above_200 === false ? <Badge tone="warn">below 200-day</Badge> : null}</td>
              </tr>
            ))}</tbody></table></div>
          <SourceLink s={d.index_source} />
          <p className="small muted">Screening rules on public data (Screener.in, Yahoo, NSE), not advice.</p>
        </Card>
      )}
    </>
  );
}
