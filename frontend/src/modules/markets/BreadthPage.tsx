// Breadth & Indices (market-intelligence-terminal): advance/decline, 52-week proximity, leaders,
// and which stocks moved the index (free-float weights from NSE, labelled as an approximation).
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { fmtPrice } from "../../api/market";
import { Badge, Card, Empty, ErrorNote, PageHeader, useAsync } from "../../components/ui";
import { Pct, num } from "./shared";
import { Loading } from "../../components/fx";

const INDICES = ["NIFTY 50", "NIFTY BANK", "NIFTY IT", "NIFTY NEXT 50", "NIFTY AUTO", "NIFTY PHARMA", "NIFTY FMCG", "NIFTY METAL", "NIFTY ENERGY", "NIFTY FINANCIAL SERVICES"];
interface Mover { symbol: string; ltp: number; change_pct: number; volume: number }
interface Breadth {
  universe: string; members: number; quoted: number; provider: string; mode: string; advances: number; declines: number; unchanged: number;
  ad_ratio: number | null; top_gainers: Mover[]; top_losers: Mover[]; volume_leaders: Mover[];
  near_52w_high: { symbol: string; ltp: number; high_52w: number }[]; near_52w_low: { symbol: string; ltp: number; low_52w: number }[]; definition: string;
}
interface Contrib { symbol: string; weight: number; change_pct: number; points: number }
interface IndexView {
  index: string; available: boolean; reason?: string; constituent_count: number; source: string;
  contribution: { method: string; actual_change_points: number | null; estimated_change_points: number; drivers: Contrib[]; draggers: Contrib[] } | null;
}

export default function BreadthPage() {
  const [index, setIndex] = useState("NIFTY 50");
  const b = useAsync(() => api<Breadth>(`/analytics/breadth?index=${encodeURIComponent(index)}`), [index]);
  const ix = useAsync(() => api<IndexView>(`/analytics/index/${encodeURIComponent(index)}`), [index]);
  const d = b.data;
  return (
    <>
      <PageHeader title="Breadth & Indices" subtitle="How many stocks are rising, and which ones moved the index"
        actions={<select value={index} onChange={(e) => setIndex(e.target.value)}>{INDICES.map((i) => <option key={i}>{i}</option>)}</select>} />
      <ErrorNote error={b.error} />
      {b.loading && !d && <Loading>Loading quotes and daily bars for the members…</Loading>}
      {d && (
        <>
          <div className="grid grid-3">
            <Card><div className="muted small">Advances / declines</div><div className="stat"><span className="chg-good">{d.advances}</span> / <span className="chg-bad">{d.declines}</span></div><span className="small muted">{d.unchanged} unchanged · A/D {num(d.ad_ratio)}</span></Card>
            <Card><div className="muted small">Near 52-week high / low</div><div className="stat">{d.near_52w_high.length} / {d.near_52w_low.length}</div><span className="small muted">{d.definition}</span></Card>
            <Card><div className="muted small">Members quoted</div><div className="stat">{d.quoted} / {d.members}</div><span className="small">quotes from {d.provider} <Badge tone={d.mode === "live" ? "good" : "warn"}>{d.mode}</Badge></span></Card>
          </div>
          <div className="grid grid-3">
            {([["Top gainers", d.top_gainers], ["Top losers", d.top_losers], ["Volume leaders", d.volume_leaders]] as const).map(([t, rows]) => (
              <Card key={t} title={t}>
                <table className="table small"><tbody>{rows.map((r) => (
                  <tr key={r.symbol}><td><Link to={`/markets/chart?symbol=${r.symbol}`}>{r.symbol}</Link></td><td className="num">{fmtPrice(r.ltp)}</td><td className="num"><Pct v={r.change_pct} /></td></tr>
                ))}</tbody></table>
              </Card>
            ))}
          </div>
        </>
      )}
      <Card title="Index contribution">
        <ErrorNote error={ix.error} />
        {ix.data && !ix.data.available && <Empty>{ix.data.reason}</Empty>}
        {ix.data?.contribution && (
          <>
            <p className="small">Estimated {num(ix.data.contribution.estimated_change_points)} points vs actual {num(ix.data.contribution.actual_change_points)} · {ix.data.constituent_count} members</p>
            <div className="grid grid-2">
              {([["Pushed it up", ix.data.contribution.drivers], ["Pulled it down", ix.data.contribution.draggers]] as const).map(([t, rows]) => (
                <table key={t} className="table small">
                  <thead><tr><th>{t}</th><th className="num">Weight</th><th className="num">Move</th><th className="num">Points</th></tr></thead>
                  <tbody>{rows.map((r) => <tr key={r.symbol}><td>{r.symbol}</td><td className="num">{r.weight.toFixed(2)}%</td><td className="num"><Pct v={r.change_pct} /></td><td className="num">{num(r.points)}</td></tr>)}</tbody>
                </table>
              ))}
            </div>
            <p className="small muted">{ix.data.contribution.method} · {ix.data.source}</p>
          </>
        )}
      </Card>
    </>
  );
}
