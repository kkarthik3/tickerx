// Big Players (dalal-street-dashboard): FII/DII flows, bulk and block deals (yours highlighted),
// and for one stock its deals plus who owns it: promoters, FIIs, DIIs and retail from Screener.in (NSE's
// promoter / public pattern when Screener has no split), with quarter-on-quarter and yearly changes.
import { useState } from "react";
import { api } from "../../api/client";
import { fmtPrice } from "../../api/market";
import { Badge, Card, Empty, ErrorNote, PageHeader, useAsync } from "../../components/ui";
import SymbolSearch from "../market/SymbolSearch";
import { num } from "./shared";
import { Loading } from "../../components/fx";

interface Deal { kind: string; date: string; symbol: string; client: string; side: string; qty: number; price: number; mine?: boolean }
interface BP {
  notes: string[];
  fiidii: { rows: { category: string; date: string; net_cr: number; buy_cr: number; sell_cr: number }[] } | null;
  today?: { as_of: string; rows: Deal[] } | null;
  history?: { rows: Deal[] } | null;
  symbol?: string;
  deals?: { rows: Deal[]; days: number } | null;
  deals_summary?: { buy_value: number; sell_value: number; count: number };
  shareholding?: { quarter: string; promoter_pct: number | null; public_pct: number | null }[];
  changes?: { who: string; now: number; qoq: number | null; yoy: number | null; quarter: string }[];
  links?: Record<string, string>;
  shareholding_split?: "screener" | "nse";
  shareholding_source?: { name: string; url?: string } | null;
  errors?: string[];
}

export default function BigPlayersPage() {
  const [symbol, setSymbol] = useState<string | null>(null);
  const [days, setDays] = useState(30);
  const { data: d, error, loading } = useAsync(() => api<BP>(`/markets/big-players?days=${days}${symbol ? `&symbol=${encodeURIComponent(symbol)}` : ""}`), [symbol, days]);
  return (
    <>
      <PageHeader title="Big Players" subtitle="Institutional flows, bulk and block deals, and who owns a stock"
        actions={<div className="row">
          <SymbolSearch onPick={(s) => setSymbol(s.key)} />
          {symbol && <button onClick={() => setSymbol(null)}>Market-wide</button>}
          <select value={days} onChange={(e) => setDays(Number(e.target.value))}>{[7, 30, 90, 180].map((d) => <option key={d} value={d}>{d} days</option>)}</select>
        </div>} />
      <ErrorNote error={error} />
      {loading && !d && <Loading />}
      {d?.notes.map((n) => <div key={n} className="note">{n}</div>)}
      {d?.errors?.length ? <div className="note">Some sources failed: {d.errors.join(" · ")}</div> : null}
      {d && (
        <div className="grid grid-2">
          <Card title="FII / DII (₹ crore, latest day)">
            <table className="table small"><tbody>{(d.fiidii?.rows ?? []).map((r) => (
              <tr key={r.category}><td>{r.category}</td><td>{r.date}</td><td className={`num chg-${r.net_cr >= 0 ? "good" : "bad"}`}>{num(r.net_cr, 0)}</td></tr>
            ))}</tbody></table>
          </Card>
          {d.symbol ? (
            <>
              <Card title={`${d.symbol}: shareholding`}>
                {d.changes?.length ? (
                  <table className="table small">
                    <thead><tr><th>Holder</th><th className="num">Now %</th><th className="num">vs last quarter</th><th className="num">vs a year ago</th></tr></thead>
                    <tbody>{d.changes.map((c) => (
                      <tr key={c.who}><td>{c.who}</td><td className="num">{num(c.now)}</td><td className="num">{num(c.qoq)}</td><td className="num">{num(c.yoy)}</td></tr>
                    ))}</tbody>
                  </table>
                ) : <Empty>No shareholding data.</Empty>}
                {d.shareholding_source && <p className="small muted">Source: {d.shareholding_source.url ? <a href={d.shareholding_source.url} target="_blank" rel="noreferrer noopener">{d.shareholding_source.name}</a> : d.shareholding_source.name}{d.shareholding_split === "nse" ? " (promoter vs public only)" : ""}</p>}
                <div className="row small">{Object.entries(d.links ?? {}).map(([k, v]) => <a key={k} href={v} target="_blank" rel="noreferrer noopener">{k}</a>)}</div>
              </Card>
              <Card title={`${d.symbol}: bulk and block deals (${days} days)`}>
                {d.deals_summary && <p className="small">Bought ₹{num(d.deals_summary.buy_value / 1e7)} cr · sold ₹{num(d.deals_summary.sell_value / 1e7)} cr · {d.deals_summary.count} deals</p>}
                <Deals rows={d.deals?.rows ?? []} />
              </Card>
            </>
          ) : (
            <>
              <Card title={`Today's deals ${d.today?.as_of ? `(${d.today.as_of})` : ""}`}><Deals rows={d.today?.rows ?? []} /></Card>
              <Card title={`Bulk deals, last ${days} days`}><Deals rows={(d.history?.rows ?? []).slice(0, 80)} /></Card>
            </>
          )}
        </div>
      )}
    </>
  );
}

function Deals({ rows }: { rows: Deal[] }) {
  if (!rows.length) return <Empty>No deals.</Empty>;
  return (
    <table className="table small">
      <thead><tr><th>Date</th><th>Stock</th><th>Client</th><th>Side</th><th className="num">Qty</th><th className="num">Price</th></tr></thead>
      <tbody>{rows.map((r, i) => (
        <tr key={i} style={r.mine ? { background: "var(--info-bg)" } : undefined}>
          <td>{r.date}</td><td>{r.symbol} {r.mine && <Badge tone="info">yours</Badge>}</td><td>{r.client}</td>
          <td className={r.side === "BUY" ? "chg-good" : "chg-bad"}>{r.side}</td><td className="num">{num(r.qty, 0)}</td><td className="num">{fmtPrice(r.price)}</td>
        </tr>
      ))}</tbody>
    </table>
  );
}
