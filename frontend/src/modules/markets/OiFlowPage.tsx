// OI Flow (Phase 11): every F&O stock's build-up class, live from NSE. Open interest from NSE OI Spurts (all of the
// stock's futures and options), price change from NSE market watch, and options-strategy-radar's build-up rule.
// A map of price change against OI change, the four classes as filters, the indices, and the full table.
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../../api/client";
import { fmtPrice } from "../../api/market";
import { AnimatedNumber, Loading } from "../../components/fx";
import { Card, Empty, ErrorNote, PageHeader, fmtTime, useAsync } from "../../components/ui";
import { Sources, type Src } from "../research/common";
import { CLASSES, CLS_COLOR, CLS_WHAT, ClsBadge, SORTS, pickRows, type Cls, type OiRow, type OiSort, type OiSummary } from "./oi";
import { Pct, num } from "./shared";

interface OiFlow {
  rows: OiRow[]; summary: OiSummary; as_of: string | null; date: string | null; prev_date: string | null;
  sources: Src[]; errors: string[]; rule: string;
  clock: { now_ist: string; phase: string; is_open: boolean; next_open: string | null };
}

const chart = (s: string) => `/markets/chart?symbol=${encodeURIComponent(s)}`;
const PX = 5, OIX = 15;   // map axes: price change ±5%, OI change ±15% (beyond sits on the edge)

function FlowMap({ rows, cls, onPick }: { rows: OiRow[]; cls: Cls | "all"; onPick: (s: string) => void }) {
  const [hover, setHover] = useState<OiRow | null>(null);
  const W = 640, H = 360, P = 28;
  const x = (v: number) => P + ((Math.max(-PX, Math.min(PX, v)) + PX) / (2 * PX)) * (W - 2 * P);
  const y = (v: number) => H - P - ((Math.max(-OIX, Math.min(OIX, v)) + OIX) / (2 * OIX)) * (H - 2 * P);
  const pts = rows.filter((r) => r.kind === "stock" && r.pct != null && r.oi_pct != null);
  return (
    <div className="flowmap">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Price change against open-interest change for each F&O stock">
        <text x={W - P} y={P - 10} textAnchor="end" className="fm-q" fill={CLS_COLOR["Long Buildup"]}>Long build-up</text>
        <text x={P} y={P - 10} className="fm-q" fill={CLS_COLOR["Short Buildup"]}>Short build-up</text>
        <text x={P} y={H - 8} className="fm-q" fill={CLS_COLOR["Long Unwinding"]}>Long unwinding</text>
        <text x={W - P} y={H - 8} textAnchor="end" className="fm-q" fill={CLS_COLOR["Short Covering"]}>Short covering</text>
        <line x1={x(0)} x2={x(0)} y1={P} y2={H - P} className="fm-axis" />
        <line x1={P} x2={W - P} y1={y(0)} y2={y(0)} className="fm-axis" />
        <text x={W - P} y={y(0) - 6} textAnchor="end" className="fm-l">price % →</text>
        <text x={x(0) + 6} y={P + 10} className="fm-l">OI % ↑</text>
        {pts.map((r) => {
          const dim = cls !== "all" && r.cls !== cls;
          return (
            <circle key={r.sym} cx={x(r.pct!)} cy={y(r.oi_pct!)} r={hover?.sym === r.sym ? 7 : 4.5}
              fill={CLS_COLOR[r.cls]} opacity={dim ? 0.12 : r.cls === "—" ? 0.35 : 0.85} className="fm-dot"
              onMouseEnter={() => setHover(r)} onMouseLeave={() => setHover(null)} onClick={() => onPick(r.sym)}>
              <title>{`${r.sym}: price ${r.pct}%, OI ${r.oi_pct}% (${r.cls === "—" ? "no build-up" : r.cls})`}</title>
            </circle>
          );
        })}
      </svg>
      <div className="small muted fm-tip">
        {hover ? <><b>{hover.sym}</b> {hover.name} · price <Pct v={hover.pct} /> · OI <Pct v={hover.oi_pct} /> · <ClsBadge cls={hover.cls} /></>
          : <>Each dot is an F&O stock; click one for its chart. Axes stop at ±{PX}% price and ±{OIX}% OI.</>}
      </div>
    </div>
  );
}

export default function OiFlowPage() {
  const { data: d, error, loading, reload } = useAsync(() => api<OiFlow>("/markets/oi-flow"), []);
  const [params, setParams] = useSearchParams();
  const nav = useNavigate();
  const cls = (CLASSES as string[]).includes(params.get("cls") || "") ? (params.get("cls") as Cls) : "all";
  const [q, setQ] = useState("");
  const [sort, setSort] = useState<OiSort>("oi_pct");
  const [all, setAll] = useState(false);
  const open = !!d?.clock.is_open;
  useEffect(() => {
    if (!open) return;
    const t = window.setInterval(() => { if (!document.hidden) void reload(); }, 60_000);
    return () => window.clearInterval(t);
  }, [open, reload]);
  const rows = useMemo(() => (d ? pickRows(d.rows, { cls, q, sort }) : []), [d, cls, q, sort]);
  const shown = all ? rows : rows.slice(0, 60);
  const indices = d?.rows.filter((r) => r.kind === "index") ?? [];
  const setCls = (c: Cls | "all") => setParams(c === "all" ? {} : { cls: c }, { replace: true });
  const s = d?.summary;
  return (
    <>
      <PageHeader title="OI Flow"
        subtitle={d ? <>Build-up of every F&O stock · NSE {d.as_of ?? "time unknown"} vs {d.prev_date ?? "previous day"}{open ? " · refreshes every minute" : ""}</> : "Who is adding and who is closing, stock by stock"}
        actions={<button onClick={() => void reload()} disabled={loading}>{loading ? "Loading…" : "Refresh"}</button>} />
      <ErrorNote error={error} />
      {loading && !d && <Loading lines={6}>Reading open interest for every F&O stock…</Loading>}
      {d?.errors.length ? <div className="note">Some sources failed: {d.errors.join(" · ")}</div> : null}
      {d && !d.rows.length && <Empty>No open-interest data from NSE right now.</Empty>}
      {d && s && d.rows.length > 0 && (
        <>
          <div className="quad quad-wide">
            {CLASSES.map((c) => (
              <button key={c} className={`quad-cell${cls === c ? " active" : ""}`} style={{ borderColor: CLS_COLOR[c] }}
                onClick={() => setCls(cls === c ? "all" : c)} title={CLS_WHAT[c]} aria-pressed={cls === c}>
                <span className="small">{c === "—" ? "No clear build-up" : c}</span>
                <b style={{ color: CLS_COLOR[c] }}><AnimatedNumber value={s.counts[c]} /></b>
                <span className="small muted">{CLS_WHAT[c].split(": ")[c === "—" ? 0 : 1]}</span>
              </button>
            ))}
          </div>
          <div className="grid grid-2">
            <Card title="Price against open interest">
              <FlowMap rows={d.rows} cls={cls} onPick={(sym) => nav(chart(sym))} />
            </Card>
            <Card title="Indices">
              <div className="table-wrap"><table className="table small">
                <thead><tr><th>Index</th><th className="num">Price</th><th className="num">%</th><th className="num">OI chg %</th><th>Build-up</th></tr></thead>
                <tbody>{indices.map((r) => (
                  <tr key={r.sym}><td title={r.name}><b>{r.sym}</b></td><td className="num">{fmtPrice(r.ltp)}</td><td className="num"><Pct v={r.pct} /></td>
                    <td className="num"><Pct v={r.oi_pct} /></td><td><ClsBadge cls={r.cls} /></td></tr>
                ))}</tbody>
              </table></div>
              <p className="small muted">
                Open interest is all of the underlying's futures and options contracts (NSE OI Spurts), against the previous day's close.
                Classic build-up reads use futures OI alone; NSE gives that for every stock only in its end-of-day F&O file.
                Class rule: options-strategy-radar's, where an OI change under 2% (or 100 contracts) counts as no build-up.
              </p>
            </Card>
          </div>
          <Card title={`F&O stocks${cls !== "all" ? ` · ${cls === "—" ? "no clear build-up" : cls}` : ""} (${rows.length})`}
            actions={<div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
              <input placeholder="Search symbol or name" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search F&O stocks" />
              <select value={sort} onChange={(e) => setSort(e.target.value as OiSort)} aria-label="Sort by">
                {SORTS.map((o) => <option key={o.k} value={o.k}>Biggest {o.label}</option>)}
              </select>
              {cls !== "all" && <button onClick={() => setCls("all")}>All classes</button>}
            </div>}>
            {rows.length ? (
              <div className="table-wrap">
                <table className="table small">
                  <thead><tr><th>Symbol</th><th>Name</th><th className="num">Price</th><th className="num">Change</th><th className="num">OI</th>
                    <th className="num">OI change</th><th className="num">OI chg %</th><th>Build-up</th><th className="num">Futures ₹ cr</th><th className="num">Options ₹ cr</th></tr></thead>
                  <tbody>{shown.map((r) => (
                    <tr key={r.sym}>
                      <td><Link to={chart(r.sym)}><b>{r.sym}</b></Link></td><td className="muted">{r.name}</td>
                      <td className="num">{fmtPrice(r.ltp)}</td><td className="num"><Pct v={r.pct} /></td>
                      <td className="num">{num(r.oi, 0)}</td><td className={`num chg-${r.oi_chg >= 0 ? "good" : "bad"}`}>{r.oi_chg > 0 ? "+" : ""}{num(r.oi_chg, 0)}</td>
                      <td className="num"><Pct v={r.oi_pct} /></td><td><ClsBadge cls={r.cls} /></td>
                      <td className="num">{num(r.fut_value_cr, 0)}</td><td className="num">{num(r.opt_value_cr, 0)}</td>
                    </tr>
                  ))}</tbody>
                </table>
                {rows.length > shown.length && <button onClick={() => setAll(true)}>Show all {rows.length}</button>}
              </div>
            ) : <Empty>No stocks match.</Empty>}
          </Card>
          <Sources list={d.sources} />
          <p className="small muted">{fmtTime(d.clock.now_ist)} IST. Open interest shows positions, not their direction: a build-up class is a reading of price and OI together, not a signal or advice.</p>
        </>
      )}
    </>
  );
}
