// Pulse (Phase 11): the market today on one screen. Mood from five readings of the tape, each linking to the page
// it comes from; indices, sectors, F&O build-up, movers, FII/DII and global cues. Refreshes every 30 s while the
// market is open. The mood is a description of the day so far, not a forecast.
import { useEffect } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { fmtPrice } from "../../api/market";
import { AnimatedNumber, Flash, Loading } from "../../components/fx";
import { Badge, Card, Empty, ErrorNote, PageHeader, fmtTime, useAsync } from "../../components/ui";
import { Sources, type Src } from "../research/common";
import { CLASSES, CLS_COLOR, CLS_WHAT, ClsBadge, centreBar, moodTone, needleDeg, type Cls, type OiSummary } from "./oi";
import { Pct, num } from "./shared";

interface Part { key: string; label: string; score: number | null; value: string; path: string; how: string }
interface Mover { sym: string; name: string; ltp: number | null; pct: number | null; oi_pct: number | null; cls: Cls }
interface Pulse {
  mood: { score: number | null; label: string | null; parts: Part[]; used: number; note: string };
  strip: { name: string; last: number | null; pct: number | null; chg: number | null }[];
  breadth: { index: string; adv: number | null; dec: number | null };
  sectors: { name: string; index: string; group: string; pct: number; adv: number | null; dec: number | null }[];
  oi: { summary: OiSummary | null; top: Record<string, Mover[]>; as_of: string | null };
  movers: { up: Mover[]; down: Mover[] };
  fiidii: { rows: { category: string; date: string; net_cr: number | null }[]; unit: string } | null;
  global: { rows: { name: string; note: string; price: number | null; change_pct: number | null }[] } | null;
  sources: Src[]; errors: string[];
  clock: { now_ist: string; phase: string; is_open: boolean; next_open: string | null };
}

const chart = (s: string) => `/markets/chart?symbol=${encodeURIComponent(s)}`;

function Gauge({ score, label }: { score: number | null; label: string | null }) {
  const tone = moodTone(score);
  return (
    <div className={`gauge gauge-${tone}`} role="img" aria-label={score == null ? "Mood not available" : `Mood ${score} of 100, ${label}`}>
      <svg viewBox="0 0 200 112" aria-hidden="true">
        <defs>
          <linearGradient id="gauge-grad" x1="0" x2="1">
            <stop offset="0%" stopColor="var(--bad)" /><stop offset="50%" stopColor="var(--warn)" /><stop offset="100%" stopColor="var(--good)" />
          </linearGradient>
        </defs>
        <path d="M 16 100 A 84 84 0 0 1 184 100" className="gauge-track" />
        <path d="M 16 100 A 84 84 0 0 1 184 100" className="gauge-arc" />
        <g className="gauge-needle" style={{ transform: `rotate(${needleDeg(score)}deg)` }}>
          <line x1="100" y1="100" x2="100" y2="30" /><circle cx="100" cy="100" r="6" />
        </g>
      </svg>
      <div className="gauge-read">
        <div className="gauge-score"><AnimatedNumber value={score} format={(v) => String(Math.round(v))} /></div>
        <Badge tone={tone}>{label ?? "not enough data"}</Badge>
      </div>
    </div>
  );
}

function Reading({ p }: { p: Part }) {
  const b = centreBar(p.score);
  const tone = p.score == null ? "neutral" : p.score > 0.05 ? "good" : p.score < -0.05 ? "bad" : "warn";
  return (
    <Link to={p.path} className="reading" title={p.how}>
      <span className="reading-label">{p.label}</span>
      <span className="reading-value small muted">{p.value}</span>
      <span className="reading-track"><span className={`reading-bar bar-${tone}`} style={{ left: `${b.left}%`, width: `${b.width}%` }} /></span>
      <span className="reading-go" aria-hidden="true">→</span>
    </Link>
  );
}

function heat(pct: number): string {
  const a = Math.min(1, Math.abs(pct) / 2.5) * 0.55 + 0.08;
  return pct >= 0 ? `rgba(47,182,124,${a.toFixed(2)})` : `rgba(229,83,75,${a.toFixed(2)})`;
}

export default function PulsePage() {
  const { data: d, error, loading, reload } = useAsync(() => api<Pulse>("/markets/pulse"), []);
  const open = !!d?.clock.is_open;
  useEffect(() => {
    if (!open) return;
    const t = window.setInterval(() => { if (!document.hidden) void reload(); }, 30_000);
    return () => window.clearInterval(t);
  }, [open, reload]);
  const s = d?.oi.summary;
  return (
    <>
      <PageHeader title="Pulse"
        subtitle={d ? <>Market {d.clock.phase.toLowerCase().replace("_", " ")} · {fmtTime(d.clock.now_ist)} IST{open ? " · refreshes every 30 s" : d.clock.next_open ? <> · next open {fmtTime(d.clock.next_open)}</> : null}</> : "The market today on one screen"}
        actions={<button onClick={() => void reload()} disabled={loading}>{loading ? "Loading…" : "Refresh"}</button>} />
      <ErrorNote error={error} />
      {loading && !d && <Loading lines={6}>Reading indices, breadth, sectors, F&O open interest and flows…</Loading>}
      {d?.errors.length ? <div className="note">Some sources failed: {d.errors.join(" · ")}</div> : null}
      {d && (
        <>
          <div className="pulse-top">
            <Card title="Mood">
              <Gauge score={d.mood.score} label={d.mood.label} />
              <p className="small muted">{d.mood.note} Readings used: {d.mood.used} of 5.</p>
            </Card>
            <Card title="What it is made of">
              <div className="readings">{d.mood.parts.map((p) => <Reading key={p.key} p={p} />)}</div>
              <p className="small muted">Each bar runs from −1 (left) to +1 (right). Hover a reading for how it is worked out; click it to open its page.</p>
            </Card>
          </div>

          <div className="pulse-strip">
            {d.strip.map((x) => (
              <Link key={x.name} to={chart(x.name)} className="pulse-index">
                <span className="muted small">{x.name}</span>
                <Flash value={x.last}><b>{num(x.last)}</b></Flash>
                <Pct v={x.pct} />
              </Link>
            ))}
          </div>

          <Card title="Sectors today" actions={<Link to="/markets/sectors" className="small">Sector Map →</Link>}>
            {d.sectors.length ? (
              <div className="heat">
                {d.sectors.map((x) => (
                  <Link key={x.name} to={`/markets/sectors?sector=${encodeURIComponent(x.name)}`} className="heat-tile"
                    style={{ background: heat(x.pct) }} title={`${x.index}: ${x.adv ?? "?"} up, ${x.dec ?? "?"} down`}>
                    <span>{x.name}</span><b>{x.pct > 0 ? "+" : ""}{x.pct.toFixed(2)}%</b>
                  </Link>
                ))}
              </div>
            ) : <Empty>Sector indices not available.</Empty>}
          </Card>

          <div className="pulse-bottom">
            <Card title="F&O build-up" actions={<Link to="/trading/oi-flow" className="small">OI Flow →</Link>}>
              {s && s.stocks ? (
                <>
                  <div className="quad">
                    {CLASSES.slice(0, 4).map((c) => (
                      <Link key={c} to={`/trading/oi-flow?cls=${encodeURIComponent(c)}`} className="quad-cell" style={{ borderColor: CLS_COLOR[c] }} title={CLS_WHAT[c]}>
                        <span className="small">{c}</span>
                        <b style={{ color: CLS_COLOR[c] }}><AnimatedNumber value={s.counts[c]} /></b>
                        <span className="small muted">{(d.oi.top[c] ?? []).slice(0, 3).map((m) => m.sym).join(", ") || "—"}</span>
                      </Link>
                    ))}
                  </div>
                  <p className="small muted">{s.stocks} F&O stocks; {s.counts["—"]} without a clear build-up. NSE OI Spurts, {d.oi.as_of ?? "time unknown"}.</p>
                </>
              ) : <Empty>Open interest not available.</Empty>}
            </Card>
            <Card title="F&O movers">
              <div className="movers">
                {(["up", "down"] as const).map((k) => (
                  <table key={k} className="table small">
                    <thead><tr><th>{k === "up" ? "Gainers" : "Losers"}</th><th className="num">%</th><th>Build-up</th></tr></thead>
                    <tbody>{d.movers[k].map((m) => (
                      <tr key={m.sym}><td><Link to={chart(m.sym)}><b>{m.sym}</b></Link></td><td className="num"><Pct v={m.pct} /></td><td><ClsBadge cls={m.cls} /></td></tr>
                    ))}</tbody>
                  </table>
                ))}
              </div>
            </Card>
            <div className="pulse-side">
            <Card title="FII / DII (cash)" actions={<Link to="/markets/today" className="small">Market Today →</Link>}>
              {d.fiidii?.rows.length ? (
                <table className="table small"><tbody>{d.fiidii.rows.map((r) => (
                  <tr key={r.category}><td>{r.category}</td><td className="muted">{r.date}</td>
                    <td className={`num chg-${(r.net_cr ?? 0) >= 0 ? "good" : "bad"}`}>{num(r.net_cr, 0)} cr</td></tr>
                ))}</tbody></table>
              ) : <Empty>Not available.</Empty>}
              <p className="small muted">Net buying, ₹ crore, NSE provisional. Shown for context; not part of the mood.</p>
            </Card>
            <Card title="Global cues">
              {d.global?.rows.length ? (
                <table className="table small"><tbody>{d.global.rows.map((g) => (
                  <tr key={g.name}><td>{g.name}</td><td className="num">{fmtPrice(g.price)}</td><td className="num"><Pct v={g.change_pct} /></td></tr>
                ))}</tbody></table>
              ) : <Empty>Not available.</Empty>}
              <p className="small muted">Yahoo Finance (unofficial). Shown for context; not part of the mood.</p>
            </Card>
            </div>
          </div>
          <Sources list={d.sources} />
        </>
      )}
    </>
  );
}
