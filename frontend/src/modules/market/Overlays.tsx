// Text panels beside the chart: the SMC read (MIT engine or market-lab session read) and the
// multi-timeframe view (MIT). Everything is rule-based structure analysis, not a recommendation.
import { fmtPrice } from "../../api/market";
import { Badge, Card, Empty, fmtTime } from "../../components/ui";
import { Pct } from "../markets/shared";
import { Loading } from "../../components/fx";

export interface MitZone { kind: string; direction: string; top: number; bottom: number; start_time: number; end_time: number | null; status: string; label: string }
export interface MitSmc {
  symbol: string; tf: string; mode: string; source: string; trend: string; last_close: number; atr14: number;
  structure_events: { time: number; type: string; direction: string; level: number; volume_confirmed: boolean }[];
  order_blocks: { direction: string; top: number; bottom: number; status: string; distance_pct: number; confirmation: string; invalidation: string; has_fvg: boolean }[];
  fvgs: { direction: string; top: number; bottom: number; status: string; distance_pct: number }[];
  sweeps: { time: number; description: string }[];
  liquidity_pools: { type: string; level: number; status: string }[];
  premium_discount: { zone: string; position_pct: number; equilibrium: number } | null;
  levels: { price: number; touches: number; type: string }[];
  chart_zones: MitZone[];
  chart_markers: { time: number; position: string; text: string; color: string }[];
  range52: { high: number; low: number; sessions: number } | null;
}
export interface LabRead {
  symbol: string; tf: string; mode: string; source: string; error: string | null;
  read: null | {
    price: number; bias: string; atr: number; vwap: number | null; buyers_pct: number | null;
    structure: { last: { type: string; dir: string; level: number; time: string; today: boolean } | null; breaks_today: number };
    order_blocks: { dir: number; lo: number; hi: number; dist_pct: number; tested: boolean }[];
    fvgs: { dir: number; lo: number; hi: number; dist_pct: number; status: string }[];
    liquidity: { pdh: number | null; pdl: number | null; pdc: number | null; or_hi: number | null; or_lo: number | null; swept: string[] };
    events: { time: string; text: string }[];
    chart: {
      events: { time: number; type: string; dir: string; level: number }[];
      obs: { dir: number; lo: number; hi: number; time: number; end: number | null }[];
      fvgs: { dir: number; lo: number; hi: number; time: number }[];
      vwap: { time: number; value: number }[];
    };
  };
}
export interface MtfView {
  tf: string; name: string; available: boolean; reason?: string; score?: number; direction?: string; confidence?: number;
  structure?: { trend: string; last_swings: string[] };
  momentum?: { rsi14: number | null; roc10_pct: number | null };
  volatility?: { atr_pct: number | null };
  support?: { price: number } | null; resistance?: { price: number } | null;
  nearest_fresh_ob?: { direction: string; top: number; bottom: number; distance_pct: number } | null;
}
export interface Mtf { symbol: string; timeframes: MtfView[]; combined: { status: string; score: number; explanation: string; conflicted: boolean; missing_timeframes: string[] } }

const tone = (s: string | undefined) => (s?.includes("bull") ? "good" : s?.includes("bear") ? "bad" : "neutral");

export function AnalysisPanel({ smc, lab }: { smc: MitSmc | null; lab: LabRead | null }) {
  if (smc) {
    const obs = smc.order_blocks.filter((o) => o.status !== "invalidated").slice(-5).reverse();
    const fv = smc.fvgs.filter((f) => f.status !== "invalidated").slice(-4).reverse();
    return (
      <Card title={<>Smart-money structure <span className="muted small">market-intelligence-terminal engine · {smc.tf}</span></>}>
        <div className="row">
          <Badge tone={tone(smc.trend)}>{smc.trend}</Badge>
          {smc.premium_discount && <span className="small">Price in <b>{smc.premium_discount.zone}</b> ({smc.premium_discount.position_pct.toFixed(0)}% of range, eq {fmtPrice(smc.premium_discount.equilibrium)})</span>}
          {smc.range52 && <span className="small muted">52w {fmtPrice(smc.range52.low)} – {fmtPrice(smc.range52.high)}</span>}
        </div>
        <h3 className="small muted">Recent breaks</h3>
        <table className="table small"><tbody>
          {smc.structure_events.slice(-5).reverse().map((e) => (
            <tr key={e.time + e.type}><td>{fmtTime(e.time)}</td><td><Badge tone={tone(e.direction)}>{e.type} {e.direction}</Badge></td>
              <td className="num">{fmtPrice(e.level)}</td><td>{e.volume_confirmed ? "volume confirmed" : ""}</td></tr>
          ))}
        </tbody></table>
        <h3 className="small muted">Order blocks and gaps still open</h3>
        {obs.length + fv.length === 0 ? <Empty>None open.</Empty> : (
          <table className="table small"><tbody>
            {obs.map((o, i) => (
              <tr key={`ob${i}`}><td>OB</td><td><Badge tone={tone(o.direction)}>{o.direction}</Badge> {o.status}{o.has_fvg ? " · with FVG" : ""}</td>
                <td className="num">{fmtPrice(o.bottom)} – {fmtPrice(o.top)}</td><td className="num"><Pct v={o.distance_pct} /></td></tr>
            ))}
            {fv.map((f, i) => (
              <tr key={`fv${i}`}><td>FVG</td><td><Badge tone={tone(f.direction)}>{f.direction}</Badge> {f.status}</td>
                <td className="num">{fmtPrice(f.bottom)} – {fmtPrice(f.top)}</td><td className="num"><Pct v={f.distance_pct} /></td></tr>
            ))}
          </tbody></table>
        )}
        {smc.sweeps.length > 0 && <p className="small">Last sweep: {smc.sweeps.at(-1)?.description}</p>}
        <p className="small muted">Rule-based structure from {smc.source}; distance is from the last close. Not a trade signal.</p>
      </Card>
    );
  }
  const r = lab?.read;
  if (r) {
    return (
      <Card title={<>Session read <span className="muted small">market-lab engine · {lab?.tf}</span></>}>
        <div className="row">
          <Badge tone={tone(r.bias)}>{r.bias}</Badge>
          {r.structure.last && <span className="small">Last break: <b>{r.structure.last.type} {r.structure.last.dir}</b> at {fmtPrice(r.structure.last.level)} ({r.structure.last.time})</span>}
          <span className="small muted">{r.structure.breaks_today} breaks today</span>
        </div>
        <div className="row small">
          {r.vwap !== null && <span>VWAP {fmtPrice(r.vwap)}</span>}
          {r.buyers_pct !== null && <span>Buyers {r.buyers_pct}% of volume</span>}
          <span>PDH {fmtPrice(r.liquidity.pdh)} · PDL {fmtPrice(r.liquidity.pdl)}</span>
          <span>OR {fmtPrice(r.liquidity.or_lo)} – {fmtPrice(r.liquidity.or_hi)}</span>
          {r.liquidity.swept.length > 0 && <span>Swept: {r.liquidity.swept.join(", ")}</span>}
        </div>
        <table className="table small"><tbody>
          {r.order_blocks.map((o, i) => (
            <tr key={`o${i}`}><td>OB</td><td><Badge tone={o.dir > 0 ? "good" : "bad"}>{o.dir > 0 ? "bull" : "bear"}</Badge>{o.tested ? " tested" : ""}</td>
              <td className="num">{fmtPrice(o.lo)} – {fmtPrice(o.hi)}</td><td className="num"><Pct v={o.dist_pct} /></td></tr>
          ))}
          {r.fvgs.map((f, i) => (
            <tr key={`f${i}`}><td>FVG</td><td><Badge tone={f.dir > 0 ? "good" : "bad"}>{f.dir > 0 ? "bull" : "bear"}</Badge> {f.status}</td>
              <td className="num">{fmtPrice(f.lo)} – {fmtPrice(f.hi)}</td><td className="num"><Pct v={f.dist_pct} /></td></tr>
          ))}
        </tbody></table>
        <h3 className="small muted">The session so far</h3>
        <div className="small">{r.events.map((e, i) => <div key={i}><span className="mono">{e.time}</span> {e.text}</div>)}</div>
      </Card>
    );
  }
  return <Card title="Smart-money structure"><Empty>{lab?.error ? `Session read unavailable: ${lab.error}` : "Choose an overlay above to see the structure read."}</Empty></Card>;
}

export function MtfPanel({ mtf }: { mtf: Mtf | null }) {
  if (!mtf) return <Card title="Multi-timeframe view"><Loading /></Card>;
  return (
    <Card title={<>Multi-timeframe view <span className="muted small">market-intelligence-terminal</span></>}>
      <div className="row"><Badge tone={tone(mtf.combined.status)}>{mtf.combined.status}</Badge><span className="small">{mtf.combined.explanation}</span></div>
      <table className="table small">
        <thead><tr><th>Timeframe</th><th>Direction</th><th className="num">Score</th><th>Structure</th><th className="num">RSI</th><th>Nearest fresh OB</th></tr></thead>
        <tbody>
          {mtf.timeframes.map((v) => (
            <tr key={v.tf}>
              <td>{v.name}</td>
              {v.available ? (<>
                <td><Badge tone={tone(v.direction)}>{v.direction}</Badge></td>
                <td className="num">{v.score?.toFixed(2)}</td>
                <td>{v.structure?.trend} {v.structure?.last_swings.join(" ")}</td>
                <td className="num">{v.momentum?.rsi14?.toFixed(0) ?? "—"}</td>
                <td>{v.nearest_fresh_ob ? <>{v.nearest_fresh_ob.direction} {fmtPrice(v.nearest_fresh_ob.bottom)}–{fmtPrice(v.nearest_fresh_ob.top)}</> : "—"}</td>
              </>) : <td colSpan={5} className="muted">{v.reason || "unavailable"}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}
