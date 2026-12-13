// All Stocks: every NSE and BSE equity (dalal-street-dashboard universe), searchable and pageable.
import { type ReactNode, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import type { StockCard } from "../../api/market";
import { useAuth } from "../../app/auth";
import { Badge, Card, ErrorNote, PageHeader, useAsync } from "../../components/ui";

interface Stats {
  nse: number; bse: number; both: number; nse_only: number; bse_only: number; etfs: number;
  fetched_at: string; errors: string[]; sources: { name: string; url: string }[];
}

const WHERE = [["all", "All"], ["both", "NSE + BSE"], ["nse_only", "NSE only"], ["bse_only", "BSE only"]] as const;

export default function UniversePage() {
  const { can } = useAuth();
  const [where, setWhere] = useState("all");
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  const [etfs, setEtfs] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const stats = useAsync(() => api<Stats>("/market/universe/stats"));
  const list = useAsync(() => api<{ total: number; rows: StockCard[] }>(
    `/market/universe/list?where=${where}&q=${encodeURIComponent(q)}&offset=${offset}&limit=50&etfs=${etfs}`), [where, q, offset, etfs]);
  const s = stats.data;

  return (
    <>
      <PageHeader
        title="All Stocks"
        subtitle="Every equity listed on NSE and BSE, matched into one record per company."
        actions={can("trader") && (
          <button onClick={async () => { await api("/market/universe/refresh", { method: "POST" }); setMsg("Refresh started; see Background Jobs."); }}>
            Refresh list
          </button>
        )}
      />
      {msg && <div className="note note-good">{msg}</div>}
      <ErrorNote error={stats.error} />
      {s && (
        <div className="grid grid-3 stats">
          <Card title="NSE"><div className="stat">{s.nse.toLocaleString("en-IN")}</div></Card>
          <Card title="BSE"><div className="stat">{s.bse.toLocaleString("en-IN")}</div></Card>
          <Card title="On both"><div className="stat">{s.both.toLocaleString("en-IN")}</div>
            <div className="muted small">NSE only {s.nse_only.toLocaleString("en-IN")} · BSE only {s.bse_only.toLocaleString("en-IN")} · ETFs {s.etfs}</div></Card>
        </div>
      )}
      <Card
        title={list.data ? `${list.data.total.toLocaleString("en-IN")} listings` : "Listings"}
        actions={
          <div className="row">
            <input placeholder="Filter by symbol, name or BSE code" value={q} onChange={(e) => { setQ(e.target.value); setOffset(0); }} />
            <select value={where} onChange={(e) => { setWhere(e.target.value); setOffset(0); }}>
              {WHERE.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
            <label className="check"><input type="checkbox" checked={etfs} onChange={(e) => setEtfs(e.target.checked)} /> ETFs</label>
          </div>
        }
      >
        <ErrorNote error={list.error} />
        <table className="table">
          <thead><tr><th>Symbol</th><th>Company</th><th>Exchanges</th><th>BSE code</th><th>ISIN</th><th>Series</th></tr></thead>
          <tbody>
            {list.data?.rows.map((r) => (
              <tr key={r.key}>
                <td><Link to={`/markets/chart?symbol=${encodeURIComponent(r.key)}`}><b>{r.key}</b></Link></td>
                <td>{r.name}{r.etf && <> <Badge tone="info">etf</Badge></>}</td>
                <td>{r.exchanges.join(" · ")}</td>
                <td>{r.bse_code ?? "—"}</td>
                <td className="mono">{r.isin ?? "—"}</td>
                <td>{r.series ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="row pager">
          <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 50))}>Previous</button>
          <span className="muted">{list.data ? `${offset + 1}–${Math.min(offset + 50, list.data.total)}` : ""}</span>
          <button disabled={!list.data || offset + 50 >= list.data.total} onClick={() => setOffset(offset + 50)}>Next</button>
        </div>
        {s && <p className="muted small">Fetched {s.fetched_at}. Sources: {s.sources.map((x) => <a key={x.url} href={x.url} target="_blank" rel="noreferrer">{x.name}</a>).reduce<ReactNode[]>((a, el, i) => (i ? [...a, " · ", el] : [el]), [])}
          {s.errors.length > 0 && <> · <span className="chg-bad">{s.errors.join("; ")}</span></>}</p>}
      </Card>
    </>
  );
}
