// Paper Trading: options strategies tracked from the Options Radar (options-strategy-radar paper positions,
// now kept on the server with live P&L for every position) and market-lab's index ORB paper journal (the
// intraday system's trades on five indices, logged every minute while NSE trades).
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../../api/client";
import { fmtPrice } from "../../api/market";
import { Badge, Card, Empty, ErrorNote, PageHeader, useAsync } from "../../components/ui";
import { num } from "../markets/shared";
import { istTime, n2, signed, toneNum, useCanRun } from "../strategies/common";
import { rupee } from "./HoldingsPage";
import { SourceLink, type Src } from "../research/common";
import { Loading } from "../../components/fx";

interface Leg { action: "BUY" | "SELL"; type: "CE" | "PE"; strike: number; price: number }
interface Pos {
  id: number; symbol: string; expiry: string; key: string; name: string; unit: string; net: number; lot: number; legs: Leg[];
  spot: number; stock_leg: boolean; status: string; close_pnl: number | null; entry_value: number; opened_at: string; closed_at: string | null;
  pnl?: number | null; spot_now?: number | null; note?: string | null;
}
interface Paper { open: Pos[]; closed: Pos[]; open_pnl: number; closed_pnl: number; source?: Src | null }
interface JTrade { sym: string; side: number; t_in: number; p_in: number; stop: number; target: number | null; t_out?: number; p_out?: number; R?: number; reason: string; status: string; risk_pct?: number }
interface Journal { trades: JTrade[]; updated?: number; symbols: string[]; summary: { n: number; win: number | null; avgR: number | null; totR: number } }

export default function PaperPage() {
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") === "orb" ? "orb" : "options";
  return (
    <>
      <PageHeader title="Paper Trading" subtitle="Practice positions priced from live data. Nothing is ever sent to a broker." />
      <div className="seg" style={{ marginBottom: 12 }}>
        <button className={tab === "options" ? "seg-on" : ""} onClick={() => setParams({ tab: "options" })}>Options positions</button>
        <button className={tab === "orb" ? "seg-on" : ""} onClick={() => setParams({ tab: "orb" })}>Index ORB journal</button>
      </div>
      {tab === "options" ? <Options /> : <OrbJournal />}
    </>
  );
}

function Legs({ p }: { p: Pos }) {
  return (
    <span className="small muted">
      {p.stock_leg && "BUY stock · "}
      {p.legs.map((l) => `${l.action} ${num(l.strike, 0)} ${l.type} @${l.price}`).join(" · ")}
    </span>
  );
}

function Options() {
  const canTrade = useCanRun();
  const st = useAsync(() => api<Paper>("/portfolio/paper"), []);
  const [err, setErr] = useState<unknown>(null);
  const act = (path: string, method: string) => api(path, { method }).then(() => st.reload()).catch(setErr);
  const d = st.data;
  return (
    <>
      <ErrorNote error={st.error || err} />
      <Card title={<>Open positions {d && <span className={`small ${toneNum(d.open_pnl)}`}>{rupee(d.open_pnl)}</span>}</>}
        actions={<button className="small" onClick={() => st.reload()} disabled={st.loading}>Refresh prices</button>}>
        {st.loading && !d && <Loading>Pricing positions from NSE's option chain…</Loading>}
        {d && !d.open.length && <Empty>No open positions. Track a strategy with "＋ Track" on the <Link to="/trading/options">Options Radar</Link>.</Empty>}
        {d && d.open.length > 0 && (
          <div className="table-wrap"><table className="table small">
            <thead><tr><th>Opened</th><th>Symbol</th><th>Expiry</th><th>Strategy</th><th>Legs</th><th className="num">Lot</th><th className="num">Entry net</th><th className="num">Spot then → now</th><th className="num">Live P&amp;L</th><th /></tr></thead>
            <tbody>{d.open.map((p) => (
              <tr key={p.id}>
                <td className="muted">{new Date(p.opened_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}</td>
                <td><Link to={`/trading/options`}><b>{p.symbol}</b></Link></td><td>{p.expiry}</td><td>{p.name}</td><td><Legs p={p} /></td>
                <td className="num">{p.lot}</td>
                <td className="num">{p.unit === "DEBIT" ? "−" : "+"}{rupee(Math.abs(p.entry_value))}</td>
                <td className="num">{fmtPrice(p.spot)} → {fmtPrice(p.spot_now)}</td>
                <td className={`num ${toneNum(p.pnl)}`}>{p.pnl == null ? <span className="muted" title={p.note ?? ""}>—</span> : rupee(p.pnl)}</td>
                <td>{canTrade && <><button className="small" onClick={() => act(`/portfolio/paper/${p.id}/close`, "POST")}>Close</button>
                  <button className="ghost danger small" title="Delete" onClick={() => act(`/portfolio/paper/${p.id}`, "DELETE")}>✕</button></>}</td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
        {d?.open.some((p) => p.note) && <div className="small muted">{[...new Set(d.open.filter((p) => p.note).map((p) => `${p.symbol} ${p.expiry}: ${p.note}`))].join(" · ")}</div>}
        <p className="small muted">Entry prices are the radar's when tracked (ask to buy, bid to sell). Live P&amp;L uses the chain's mid prices, as the radar did, refreshed at most once a minute. Covered call and protective put include the stock leg.</p>
        <SourceLink s={d?.source} />
      </Card>
      {d && d.closed.length > 0 && (
        <Card title={<>Closed <span className={`small ${toneNum(d.closed_pnl)}`}>{rupee(d.closed_pnl)}</span></>}>
          <table className="table small">
            <thead><tr><th>Closed</th><th>Symbol</th><th>Expiry</th><th>Strategy</th><th className="num">Lot</th><th className="num">P&amp;L at close</th><th /></tr></thead>
            <tbody>{d.closed.map((p) => (
              <tr key={p.id}><td className="muted">{p.closed_at ? new Date(p.closed_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : ""}</td>
                <td>{p.symbol}</td><td>{p.expiry}</td><td>{p.name}</td><td className="num">{p.lot}</td>
                <td className={`num ${toneNum(p.close_pnl)}`}>{p.close_pnl == null ? "not priced" : rupee(p.close_pnl)}</td>
                <td>{canTrade && <button className="ghost danger small" title="Delete" onClick={() => act(`/portfolio/paper/${p.id}`, "DELETE")}>✕</button>}</td></tr>
            ))}</tbody>
          </table>
        </Card>
      )}
    </>
  );
}

function OrbJournal() {
  const st = useAsync(() => api<Journal>("/strategies/lab/journal"), []);
  const j = st.data;
  const trades = [...(j?.trades ?? [])].reverse();
  return (
    <>
      <ErrorNote error={st.error} />
      {j && (
        <div className="tiles" style={{ marginBottom: 12 }}>
          <div className="tile"><span className="muted small">Closed trades</span><b>{j.summary.n}</b></div>
          <div className="tile"><span className="muted small">Win rate</span><b>{j.summary.win == null ? "–" : `${j.summary.win}%`}</b></div>
          <div className="tile"><span className="muted small">Average R</span><b className={toneNum(j.summary.avgR)}>{signed(j.summary.avgR, 3)}</b></div>
          <div className="tile"><span className="muted small">Total R</span><b className={toneNum(j.summary.totR)}>{signed(j.summary.totR, 1)}</b></div>
        </div>
      )}
      <Card title="Index ORB paper journal" actions={<button className="small" onClick={() => st.reload()}>Refresh</button>}>
        <p className="small muted">market-lab's intraday candidate system on {(j?.symbols ?? []).join(", ")}: each trade it takes on the 5-minute chart is logged every minute from 09:15 to 15:35 IST on trading days, with costs.
          {j?.updated ? ` Last update ${new Date(j.updated * 1000).toLocaleString("en-IN")}.` : " Nothing logged yet: the journal fills while NSE trades."} See it on the <Link to="/markets/chart?symbol=NIFTY%2050&tf=5m&trades=1">NIFTY 5m chart</Link>.</p>
        {!trades.length ? <Empty>No journal entries yet.</Empty> : (
          <div className="table-wrap"><table className="table small">
            <thead><tr><th>Index</th><th>Side</th><th>Entry (IST)</th><th className="num">Entry</th><th className="num">Stop</th><th className="num">Target</th><th>Exit</th><th className="num">Exit price</th><th className="num">R after costs</th><th>Status</th></tr></thead>
            <tbody>{trades.map((t) => (
              <tr key={`${t.sym}-${t.t_in}-${t.side}`}>
                <td><b>{t.sym}</b></td><td>{t.side > 0 ? <Badge tone="good">long</Badge> : <Badge tone="bad">short</Badge>}</td>
                <td>{istTime(t.t_in)}</td><td className="num">{fmtPrice(t.p_in)}</td><td className="num">{fmtPrice(t.stop)}</td><td className="num">{fmtPrice(t.target)}</td>
                <td className="muted">{t.t_out ? istTime(t.t_out) : "–"} {t.reason}</td><td className="num">{fmtPrice(t.p_out)}</td>
                <td className={`num ${toneNum(t.R)}`}>{t.R == null ? "–" : n2(t.R)}</td>
                <td>{t.status === "OPEN" ? <Badge tone="info">open</Badge> : <span className="muted">closed</span>}</td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
      </Card>
    </>
  );
}
