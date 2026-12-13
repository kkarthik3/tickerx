// Market Today (dalal-street-dashboard): indices and breadth, FII/DII, global cues, movers,
// corporate events (yours first), headlines. Every block names its source; failures are listed.
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { fmtPrice } from "../../api/market";
import { Badge, Card, Empty, ErrorNote, PageHeader, fmtTime, useAsync } from "../../components/ui";
import { Pct, num } from "./shared";
import { Loading } from "../../components/fx";

interface Row { [k: string]: string | number | null | undefined }
interface Today {
  indices: { indices: Row[] } | null;
  bse: { rows: Row[] } | null;
  fiidii: { rows: Row[]; unit: string } | null;
  global: { rows: Row[]; errors: string[] } | null;
  gainers: { rows: Row[] } | null;
  losers: { rows: Row[] } | null;
  news: { time?: string; title: string; link: string; source?: string }[] | null;
  status: Row | null;
  events: { rows: Row[]; mine: Row[] } | null;
  breadth: Row[];
  errors: string[];
  clock: { now_ist: string; phase: string; is_open: boolean; next_open: string | null; holiday: string | null };
}

export default function MarketTodayPage() {
  const { data: d, error, loading, reload } = useAsync(() => api<Today>("/markets/today"), []);
  return (
    <>
      <PageHeader title="Market Today" subtitle={d ? <>Market {d.clock.phase.toLowerCase().replace("_", " ")} · {fmtTime(d.clock.now_ist)} IST{!d.clock.is_open && d.clock.next_open && <> · next open {fmtTime(d.clock.next_open)}</>}</> : "Indian markets at a glance"}
        actions={<button onClick={() => void reload()} disabled={loading}>{loading ? "Loading…" : "Refresh"}</button>} />
      <ErrorNote error={error} />
      {loading && !d && <Loading lines={6}>Reading indices, breadth, FII/DII, global cues and movers…</Loading>}
      {d?.errors.length ? <div className="note">Some sources failed: {d.errors.join(" · ")}</div> : null}
      {d && (
        <>
          <div className="grid grid-3">
            {(d.indices?.indices ?? []).slice(0, 6).map((i) => (
              <Card key={String(i.index)}>
                <div className="muted small">{i.index}</div>
                <div className="stat">{num(i.last as number)}</div>
                <Pct v={i.change_pct as number} />
              </Card>
            ))}
            {(d.bse?.rows ?? []).map((i) => (
              <Card key={String(i.index)}>
                <div className="muted small">{i.index}</div>
                <div className="stat">{num(i.last as number)}</div>
                <Pct v={i.change_pct as number} />
              </Card>
            ))}
          </div>
          <div className="grid grid-2">
            <Card title="Breadth and valuation">
              <table className="table small">
                <thead><tr><th>Index</th><th className="num">Advances</th><th className="num">Declines</th><th className="num">A/D</th><th className="num">P/E</th><th className="num">P/B</th><th className="num">Div yield</th></tr></thead>
                <tbody>{d.breadth.map((b) => (
                  <tr key={String(b.index)}><td>{b.index}</td><td className="num chg-good">{b.advances}</td><td className="num chg-bad">{b.declines}</td>
                    <td className="num">{num(b.ratio as number)}</td><td className="num">{num(b.pe as number)}</td><td className="num">{num(b.pb as number)}</td><td className="num">{num(b.dy as number)}</td></tr>
                ))}</tbody>
              </table>
              <p className="small muted">Source: NSE all-indices. <Link to="/markets/breadth">Breadth and index contribution →</Link></p>
            </Card>
            <Card title="FII / DII cash market">
              {d.fiidii?.rows.length ? (
                <table className="table small">
                  <thead><tr><th>Who</th><th>Date</th><th className="num">Buy</th><th className="num">Sell</th><th className="num">Net (₹ cr)</th></tr></thead>
                  <tbody>{d.fiidii.rows.map((r) => (
                    <tr key={String(r.category)}><td>{r.category}</td><td>{r.date}</td><td className="num">{num(r.buy_cr as number, 0)}</td>
                      <td className="num">{num(r.sell_cr as number, 0)}</td><td className={`num chg-${(r.net_cr as number) >= 0 ? "good" : "bad"}`}>{num(r.net_cr as number, 0)}</td></tr>
                  ))}</tbody>
                </table>
              ) : <Empty>Not available.</Empty>}
              <p className="small muted">Source: NSE provisional FII/DII data. <Link to="/markets/big-players">Big Players →</Link></p>
            </Card>
            <Card title="Global cues">
              <table className="table small"><tbody>
                {(d.global?.rows ?? []).map((g) => (
                  <tr key={String(g.name)}><td>{g.name}</td><td className="muted">{g.note}</td><td className="num">{fmtPrice(g.price as number)}</td><td className="num"><Pct v={g.change_pct as number} /></td></tr>
                ))}
              </tbody></table>
              <p className="small muted">Source: Yahoo Finance chart (unofficial, delayed).</p>
            </Card>
            <Card title="Top movers (NIFTY)">
              <div className="grid grid-2">
                {([["Gainers", d.gainers], ["Losers", d.losers]] as const).map(([t, m]) => (
                  <table key={t} className="table small">
                    <thead><tr><th>{t}</th><th className="num">Price</th><th className="num">%</th></tr></thead>
                    <tbody>{(m?.rows ?? []).slice(0, 8).map((r) => (
                      <tr key={String(r.symbol)}><td><Link to={`/markets/chart?symbol=${r.symbol}`}>{r.symbol}</Link></td><td className="num">{fmtPrice(r.price as number)}</td><td className="num"><Pct v={r.change_pct as number} /></td></tr>
                    ))}</tbody>
                  </table>
                ))}
              </div>
            </Card>
            <Card title="Corporate events (next two weeks)">
              {d.events?.mine.length ? <><h3 className="small muted">In your watchlists</h3><EventTable rows={d.events.mine} /></> : null}
              <h3 className="small muted">All</h3>
              {d.events?.rows.length ? <EventTable rows={d.events.rows.slice(0, 25)} /> : <Empty>None listed.</Empty>}
            </Card>
            <Card title="Headlines">
              {d.news?.length ? d.news.slice(0, 15).map((n) => (
                <div key={n.link} className="small" style={{ marginBottom: 6 }}>
                  <a href={n.link} target="_blank" rel="noreferrer noopener">{n.title}</a>
                  <span className="muted"> · {n.source ?? ""} {n.time ? fmtTime(n.time) : ""}</span>
                </div>
              )) : <Empty>No headlines.</Empty>}
              <p className="small muted"><Link to="/markets/news">More news →</Link></p>
            </Card>
          </div>
          {d.status && <p className="small muted">NSE market status: <Badge tone="info">{String(d.status.status ?? "—")}</Badge></p>}
        </>
      )}
    </>
  );
}

function EventTable({ rows }: { rows: Row[] }) {
  return (
    <table className="table small"><tbody>
      {rows.map((r, i) => <tr key={i}><td>{r.date}</td><td><Link to={`/markets/chart?symbol=${r.symbol}`}>{r.symbol}</Link></td><td>{r.purpose}</td></tr>)}
    </tbody></table>
  );
}
