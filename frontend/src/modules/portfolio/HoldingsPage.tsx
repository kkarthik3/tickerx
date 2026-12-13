// Holdings (dalal-street-dashboard portfolio): your positions valued at current prices, dalal's signals per
// holding (Trim / Book partial profit / Review / Add on dips / Hold) with their reasons, and dalal's edit lock.
// Kite holdings can be peeked at or imported read-only by an admin (one Kite login per machine).
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { fmtPrice } from "../../api/market";
import { useAuth } from "../../app/auth";
import { Badge, Card, Empty, ErrorNote, PageHeader, useAsync } from "../../components/ui";
import { num, useJob } from "../markets/shared";
import { JobLine, startJob } from "../strategies/common";
import { Loading } from "../../components/fx";

interface Position { symbol: string; qty: number; avg: number }
interface Pf { cash: number; source: string | null; updated_at: string | null; edits_allowed: boolean; positions: Position[] }
interface Signal { action: string; reasons: string[]; gain_pct: number | null; review_below: number | null }
interface Row {
  symbol: string; qty: number; avg: number; price: number | null; change_pct: number | null; value: number; cost: number;
  weight_pct: number | null; cap: string | null; quote_source?: { name?: string } | null;
  signal?: Signal; score?: { score: number | null; rules_checked?: number } | null; errors?: string[] | null;
  tech?: { rsi14?: number; above_200?: boolean; from_high_pct?: number; ret_6m?: number } | null;
}
interface View { portfolio: Pf; rows: Row[]; errors: string[]; total: number | null; deep?: boolean; max_position_pct?: number | null }
interface KiteHolding { symbol: string; exchange: string; qty: number; avg: number; price: number; pnl: number; day_change_pct: number }
interface Peek { holdings: KiteHolding[]; mf_holdings: { fund: string; units: number; nav: number; pnl: number }[]; mf_error: string | null }

export const rupee = (v: number | null | undefined, d = 0) => {
  if (v == null || Number.isNaN(v)) return "—";
  const s = `₹${Math.abs(v).toLocaleString("en-IN", { maximumFractionDigits: d })}`;
  return v < 0 ? `−${s}` : s;
};
const tone = (v: number | null | undefined) => (v == null ? "" : v > 0 ? "chg-good" : v < 0 ? "chg-bad" : "");
const ACTION_TONE: Record<string, "good" | "bad" | "warn" | "info" | "neutral"> = {
  "Add on dips": "good", Hold: "neutral", "Book partial profit": "info", "Review / consider exit": "bad", "Trim (too big)": "warn",
};

export default function HoldingsPage() {
  const { can } = useAuth();
  const st = useAsync(() => api<View>("/portfolio"), []);
  const [edit, setEdit] = useState<{ cash: string; rows: { symbol: string; qty: string; avg: string }[] } | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const job = useJob<View>(jobId);
  const [peek, setPeek] = useState<Peek | null>(null);
  const [busy, setBusy] = useState(false);

  const v = job?.state === "done" && job.result ? job.result : st.data;
  const pf = st.data?.portfolio;

  const setLock = (allowed: boolean) => api<{ portfolio: Pf }>("/portfolio/lock", { method: "PUT", json: { allowed } })
    .then((r) => st.setData(st.data ? { ...st.data, portfolio: r.portfolio } : st.data)).catch(setErr);
  const startEdit = () => pf && setEdit({
    cash: String(pf.cash ?? 0),
    rows: [...pf.positions.map((p) => ({ symbol: p.symbol, qty: String(p.qty), avg: String(p.avg) })), { symbol: "", qty: "", avg: "" }],
  });
  const save = () => edit && api("/portfolio", { method: "PUT", json: { cash: edit.cash, positions: edit.rows } })
    .then(() => { setEdit(null); setJobId(null); void st.reload(); }).catch(setErr);
  const signals = () => { setErr(null); startJob("portfolio.signals").then(setJobId).catch(setErr); };
  const doPeek = () => { setBusy(true); setErr(null); api<Peek>("/portfolio/kite/peek").then(setPeek).catch(setErr).finally(() => setBusy(false)); };
  const doImport = () => { setBusy(true); setErr(null); api("/portfolio/kite/import", { method: "POST" })
    .then(() => { setPeek(null); setJobId(null); void st.reload(); }).catch(setErr).finally(() => setBusy(false)); };

  const rows = v?.rows ?? [];
  const cost = rows.reduce((a, r) => a + r.cost, 0);
  const value = rows.reduce((a, r) => a + r.value, 0);
  const day = rows.reduce((a, r) => a + (r.price != null && r.change_pct != null ? r.value - r.value / (1 + r.change_pct / 100) : 0), 0);

  return (
    <>
      <PageHeader title="Holdings" subtitle="Your portfolio at current prices, with a signal per holding. Kept on this platform only: no broker account is ever changed." />
      <ErrorNote error={st.error || err} />
      {pf && (
        <div className="grid grid-3">
          <Card title="Value">
            <div className="stat">{rupee(value)}</div>
            <div className="small">Cost {rupee(cost)} · <span className={tone(value - cost)}>{rupee(value - cost)} ({cost ? num(((value - cost) / cost) * 100, 1) : "–"}%)</span></div>
            <div className="small">Today <span className={tone(day)}>{rupee(day)}</span> · cash {rupee(pf.cash)}</div>
          </Card>
          <Card title="Portfolio">
            <div className="small">{pf.positions.length} holdings · source: {pf.source ?? "none yet"}</div>
            <div className="small muted">{pf.updated_at ? `Changed ${new Date(pf.updated_at).toLocaleString("en-IN")}` : "Not saved yet"}</div>
            <label className="small check" style={{ marginTop: 8 }}>
              <input type="checkbox" checked={pf.edits_allowed} onChange={(e) => setLock(e.target.checked)} /> Allow portfolio edits
            </label>
            <div className="small muted">Edits and imports are locked until this is on (dalal's safety switch).</div>
          </Card>
          <Card title="Signals">
            <button className="primary" onClick={signals} disabled={!pf.positions.length || job?.state === "running"}>Check signals</button>
            <JobLine job={job} />
            <div className="small muted" style={{ marginTop: 6 }}>Each stock's trend, RSI, 6-month return, distance from its high and long-term rule score
              {v?.max_position_pct != null ? `, and your ${v.max_position_pct}% position cap (Day Trade risk settings)` : ""}.</div>
          </Card>
        </div>
      )}

      {edit ? (
        <Card title="Edit holdings" actions={<><button onClick={() => setEdit(null)}>Cancel</button> <button className="primary" onClick={save}>Save</button></>}>
          {!pf?.edits_allowed && <div className="note note-warn">Turn on "Allow portfolio edits" to save.</div>}
          <table className="table small"><thead><tr><th>Symbol</th><th className="num">Quantity</th><th className="num">Average price ₹</th><th /></tr></thead>
            <tbody>{edit.rows.map((r, i) => (
              <tr key={i}>
                <td><input value={r.symbol} placeholder="RELIANCE or BSE:NSDL" onChange={(e) => setEdit({ ...edit, rows: edit.rows.map((x, j) => j === i ? { ...x, symbol: e.target.value.toUpperCase() } : x) })} /></td>
                <td className="num"><input style={{ width: 100 }} value={r.qty} onChange={(e) => setEdit({ ...edit, rows: edit.rows.map((x, j) => j === i ? { ...x, qty: e.target.value } : x) })} /></td>
                <td className="num"><input style={{ width: 110 }} value={r.avg} onChange={(e) => setEdit({ ...edit, rows: edit.rows.map((x, j) => j === i ? { ...x, avg: e.target.value } : x) })} /></td>
                <td><button className="ghost danger small" onClick={() => setEdit({ ...edit, rows: edit.rows.filter((_, j) => j !== i) })}>✕</button></td>
              </tr>
            ))}</tbody></table>
          <div className="row" style={{ gap: 12, marginTop: 8 }}>
            <button className="small" onClick={() => setEdit({ ...edit, rows: [...edit.rows, { symbol: "", qty: "", avg: "" }] })}>+ Row</button>
            <label className="small">Cash ₹ <input style={{ width: 120 }} value={edit.cash} onChange={(e) => setEdit({ ...edit, cash: e.target.value })} /></label>
          </div>
        </Card>
      ) : (
        <Card title="Positions" actions={<>
          <button className="small" onClick={startEdit} disabled={!pf}>Edit</button>
          {can("admin") && <button className="small" onClick={doPeek} disabled={busy}>Kite holdings</button>}
        </>}>
          {st.loading && !v && <Loading>Reading prices…</Loading>}
          {pf && !pf.positions.length && <Empty>No holdings yet. Turn on "Allow portfolio edits", then Edit to add them{can("admin") ? ", or import them from Kite" : ""}.</Empty>}
          {rows.length > 0 && (
            <div className="table-wrap">
              <table className="table small">
                <thead><tr><th>Symbol</th><th className="num">Qty</th><th className="num">Avg</th><th className="num">Price</th><th className="num">Today</th>
                  <th className="num">Value</th><th className="num">P&amp;L</th><th className="num">Weight</th><th>Cap</th>
                  {v?.deep && <><th>Signal</th><th>Why</th><th className="num">Review below</th><th className="num">Score</th></>}</tr></thead>
                <tbody>{rows.map((r) => (
                  <tr key={r.symbol}>
                    <td><Link to={`/research/stock?symbol=${encodeURIComponent(r.symbol)}`}><b>{r.symbol}</b></Link></td>
                    <td className="num">{num(r.qty, 0)}</td><td className="num">{fmtPrice(r.avg)}</td>
                    <td className="num">{fmtPrice(r.price)}{r.price == null && <span className="muted"> (avg)</span>}</td>
                    <td className={`num ${tone(r.change_pct)}`}>{r.change_pct == null ? "–" : `${num(r.change_pct)}%`}</td>
                    <td className="num">{rupee(r.value)}</td>
                    <td className={`num ${tone(r.value - r.cost)}`}>{rupee(r.value - r.cost)}<span className="muted"> {r.cost ? `${num(((r.value - r.cost) / r.cost) * 100, 1)}%` : ""}</span></td>
                    <td className="num">{r.weight_pct == null ? "–" : `${num(r.weight_pct, 1)}%`}</td>
                    <td className="muted">{r.cap ?? "–"}</td>
                    {v?.deep && <>
                      <td>{r.signal ? <Badge tone={ACTION_TONE[r.signal.action] ?? "neutral"}>{r.signal.action}</Badge> : "–"}</td>
                      <td className="small">{r.signal?.reasons.join(" · ")}{r.errors?.length ? <div className="muted">{r.errors.join(" · ")}</div> : null}</td>
                      <td className="num">{fmtPrice(r.signal?.review_below)}</td>
                      <td className="num">{r.score?.score ?? "–"}</td>
                    </>}
                  </tr>
                ))}</tbody>
              </table>
            </div>
          )}
          {(v?.errors ?? []).length > 0 && <div className="small muted">{v!.errors.join(" · ")}</div>}
          <p className="small muted">Mutual funds are on <Link to="/research/mutual-funds">Mutual Funds</Link>. Signals are rules of thumb, not advice.</p>
        </Card>
      )}

      {peek && (
        <Card title="Kite holdings (read-only)" actions={<>
          <button onClick={() => setPeek(null)}>Close</button>
          <button className="primary" onClick={doImport} disabled={busy || !pf?.edits_allowed} title={pf?.edits_allowed ? "" : "Allow portfolio edits first"}>Import as my portfolio</button>
        </>}>
          <table className="table small"><thead><tr><th>Symbol</th><th className="num">Qty</th><th className="num">Avg</th><th className="num">Price</th><th className="num">P&amp;L</th></tr></thead>
            <tbody>{peek.holdings.map((h) => (
              <tr key={h.symbol}><td>{h.symbol} <span className="muted">{h.exchange}</span></td><td className="num">{h.qty}</td><td className="num">{fmtPrice(h.avg)}</td>
                <td className="num">{fmtPrice(h.price)}</td><td className={`num ${tone(h.pnl)}`}>{rupee(h.pnl)}</td></tr>
            ))}</tbody></table>
          {peek.mf_holdings.length > 0 && <div className="small muted">Also {peek.mf_holdings.length} mutual funds on Kite (enter them on Mutual Funds).</div>}
          {peek.mf_error && <div className="small muted">Mutual funds: {peek.mf_error}</div>}
          <p className="small muted">Importing replaces this portfolio with Kite's holdings and cash. Nothing is sent to Kite.</p>
        </Card>
      )}
    </>
  );
}
