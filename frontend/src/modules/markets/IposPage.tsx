// IPOs (dalal-street-dashboard): open and upcoming issues with live subscription, and how recent
// listings trade against their issue price.
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { fmtPrice } from "../../api/market";
import { Badge, Card, Empty, ErrorNote, PageHeader, useAsync } from "../../components/ui";
import { Pct, num } from "./shared";
import { Loading } from "../../components/fx";

interface Ipo {
  status: string; symbol: string; company?: string; type?: string; open?: string; close?: string; price_range?: string;
  issue_price?: number | null; listing_date?: string; subscribed_x?: number | null; issue_size?: string;
  subscription?: { category: string; times: number | null }[]; price?: number | null; vs_issue_pct?: number | null; price_mode?: string;
}
interface Ipos { open_upcoming: Ipo[]; listed: Ipo[]; recent_mainboard: Ipo[]; error?: string }

export default function IposPage() {
  const { data: d, error, loading, reload } = useAsync(() => api<Ipos>("/markets/ipos"), []);
  return (
    <>
      <PageHeader title="IPOs" subtitle="Open and upcoming issues, and recent listings against their issue price"
        actions={<button onClick={() => void reload()} disabled={loading}>Refresh</button>} />
      <ErrorNote error={error} />
      {d && (
        <>
          <Card title="Open and upcoming">
            {d.open_upcoming.length ? (
              <table className="table small">
                <thead><tr><th>Company</th><th>Status</th><th>Dates</th><th>Price band</th><th className="num">Shares offered</th><th>Subscribed (times)</th></tr></thead>
                <tbody>{d.open_upcoming.map((i) => (
                  <tr key={i.symbol}>
                    <td><b>{i.symbol}</b> <span className="muted">{i.company}</span> {i.type && <Badge>{i.type}</Badge>}</td>
                    <td><Badge tone={i.status === "open" ? "good" : "info"}>{i.status}</Badge></td>
                    <td>{i.open} → {i.close}</td><td>{i.price_range ?? "—"}</td><td className="num">{i.issue_size ? num(Number(i.issue_size), 0) : "—"}</td>
                    <td><Subscription ipo={i} /></td>
                  </tr>
                ))}</tbody>
              </table>
            ) : <Empty>No open or upcoming issues.</Empty>}
            <p className="small muted">Source: NSE. Subscription is NSE's live bid data while the issue is open.</p>
          </Card>
          <Card title="Recent mainboard listings">
            {d.recent_mainboard.length ? (
              <table className="table small">
                <thead><tr><th>Stock</th><th>Listed</th><th className="num">Issue price</th><th className="num">Now</th><th className="num">vs issue</th></tr></thead>
                <tbody>{d.recent_mainboard.map((i) => (
                  <tr key={i.symbol}>
                    <td><Link to={`/markets/chart?symbol=${i.symbol}`}>{i.symbol}</Link> <span className="muted">{i.company}</span></td>
                    <td>{i.listing_date}</td><td className="num">{fmtPrice(i.issue_price)}</td>
                    <td className="num">{fmtPrice(i.price)} {i.price_mode && i.price_mode !== "live" && <Badge tone="warn">{i.price_mode}</Badge>}</td>
                    <td className="num"><Pct v={i.vs_issue_pct} /></td>
                  </tr>
                ))}</tbody>
              </table>
            ) : <Empty>No recent listings.</Empty>}
          </Card>
        </>
      )}
      {loading && !d && <Loading />}
    </>
  );
}

function Subscription({ ipo }: { ipo: Ipo }) {
  const rows = (ipo.subscription ?? []).filter((s) => s.times !== null && s.times !== undefined);
  if (!rows.length) return <>{ipo.subscribed_x ? `${num(ipo.subscribed_x)}×` : "—"}</>;
  const short = (c: string) => c
    .replace("Qualified Institutional Buyers(QIBs)", "QIB")
    .replace("Retail Individual Investors(RIIs)", "Retail")
    .replace("Non Institutional Investors(Bid amount of more than Ten Lakh Rupees)", "NII above ₹10 lakh")
    .replace("Non Institutional Investors(Bid amount of more than Two Lakh Rupees upto Ten Lakh Rupees)", "NII ₹2–10 lakh")
    .replace("Non Institutional Investors", "NII");
  return <>{rows.map((s, k) => <div key={k} className={s.category.startsWith("Total") ? "" : "small"}>{short(s.category)}: <b>{num(s.times, 2)}×</b></div>)}</>;
}
