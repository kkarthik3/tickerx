// Spike radar (Phase 12): sudden moves, heavy volume, breakouts and OI jumps across every F&O stock. A live feed of
// today's spikes (pushed as they are found) beside the board of stocks showing a spike now. Thresholds are listed.
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { fmtPrice } from "../../api/market";
import { realtime } from "../../api/realtime";
import { AnimatedNumber, Loading } from "../../components/fx";
import { Badge, Card, Empty, ErrorNote, PageHeader, fmtTime, useAsync } from "../../components/ui";
import { Pct, num, useJob } from "../markets/shared";
import { Sources, type Src } from "../research/common";
import { mergeEvents, pickBoard, spikeTone, type BoardRow, type Kind, type SpikeEvent } from "./scan";

interface Board {
  rows: BoardRow[]; events: SpikeEvent[]; counts: Record<Kind, number>; kinds: Record<Kind, string>;
  thresholds: Record<string, number>; sampling: boolean; samples: number;
  daily: { built_for: string | null; built_at: string | null; stocks: number; progress: string; profile: string | null; fresh: boolean; job: string | null; errors: string[] };
  sources: Src[]; errors: string[];
  clock: { now_ist: string; phase: string; is_open: boolean; next_open: string | null };
}

const chart = (s: string) => `/markets/chart?symbol=${encodeURIComponent(s)}`;
const clockOf = (ts: number) => new Date(ts * 1000).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false, timeZone: "Asia/Kolkata" });

export default function SpikeRadarPage() {
  const { data: d, error, loading, reload } = useAsync(() => api<Board>("/scan/spikes"), []);
  const [kind, setKind] = useState<Kind | "all">("all");
  const [only, setOnly] = useState(true);
  const [q, setQ] = useState("");
  const [events, setEvents] = useState<SpikeEvent[]>([]);
  const [fresh, setFresh] = useState<Set<string>>(new Set());
  const job = useJob<{ stocks: number }>(d?.daily.job ?? null);
  const open = !!d?.clock.is_open;

  useEffect(() => { if (d) setEvents((e) => mergeEvents(e, d.events)); }, [d]);
  useEffect(() => realtime.subscribe("scan:spikes", (m) => {
    const add = ((m as { events?: SpikeEvent[] }).events ?? []);
    setEvents((e) => mergeEvents(e, add));
    setFresh(new Set(add.map((e) => `${e.sym}|${e.kind}|${e.dir}|${e.ts}`)));
  }), []);
  useEffect(() => {
    if (!open) return;
    const t = window.setInterval(() => { if (!document.hidden) void reload(); }, 30_000);
    return () => window.clearInterval(t);
  }, [open, reload]);
  useEffect(() => { if (job?.state === "done") void reload(); }, [job?.state, reload]);

  const rows = useMemo(() => (d ? pickBoard(d.rows, { kind, only, q }) : []), [d, kind, only, q]);
  const feed = kind === "all" ? events : events.filter((e) => e.kind === kind);
  const th = d?.thresholds;
  return (
    <>
      <PageHeader title="Spike Radar"
        subtitle={d ? <>{open ? (d.sampling ? `Live: sampling every 30 s (${d.samples} samples in memory)` : "Live: first sample within 30 s") : `Market ${d.clock.phase.toLowerCase().replace("_", " ")}: showing the last session's day-level spikes`} · {fmtTime(d.clock.now_ist)} IST</> : "Sudden moves, heavy volume, breakouts and OI jumps across F&O stocks"}
        actions={<button onClick={() => void reload()} disabled={loading}>{loading ? "Loading…" : "Refresh"}</button>} />
      <ErrorNote error={error} />
      {loading && !d && <Loading lines={6}>Reading prices, volume and open interest for every F&O stock…</Loading>}
      {d?.errors.length ? <div className="note">Some sources failed: {d.errors.join(" · ")}</div> : null}
      {d && !d.daily.fresh && (
        <div className="note">
          {job?.state === "running" ? <>Building today's daily statistics: {job.progress?.what} {job.progress ? `${job.progress.done}/${job.progress.total}` : ""}…</>
            : d.daily.progress ? <>Building today's daily statistics: {d.daily.progress}…</>
              : <>Daily statistics are from {d.daily.built_for ?? "nowhere yet"}; today's are being built.</>}
          {" "}Volume, 20-day breakouts and RSI need them; price and OI spikes work meanwhile.
        </div>
      )}
      {d && (
        <>
          <div className="spike-kinds">
            <button className={`spike-kind${kind === "all" ? " active" : ""}`} onClick={() => setKind("all")} aria-pressed={kind === "all"}>
              <span className="small">All spikes</span><b><AnimatedNumber value={d.rows.filter((r) => r.spikes.length).length} /></b><span className="small muted">stocks</span>
            </button>
            {(Object.keys(d.kinds) as Kind[]).map((k) => (
              <button key={k} className={`spike-kind k-${k}${kind === k ? " active" : ""}`} onClick={() => setKind(kind === k ? "all" : k)} aria-pressed={kind === k}>
                <span className="small">{d.kinds[k]}</span><b><AnimatedNumber value={d.counts[k]} /></b><span className="small muted">stocks</span>
              </button>
            ))}
          </div>
          <div className="spike-layout">
            <Card title={`Today's spikes (${feed.length})`}>
              {feed.length ? (
                <ul className="spike-feed">
                  {feed.slice(0, 120).map((e) => {
                    const key = `${e.sym}|${e.kind}|${e.dir}|${e.ts}`;
                    return (
                      <li key={key} className={fresh.has(key) ? "spike-new" : ""}>
                        <span className="muted small mono">{clockOf(e.ts)}</span>
                        <Link to={chart(e.sym)}><b>{e.sym}</b></Link>
                        <Badge tone={spikeTone(e)}>{e.label}</Badge>
                        <span className="small">{e.text}</span>
                      </li>
                    );
                  })}
                </ul>
              ) : <Empty>{open ? "No spikes yet today. New ones appear here as they are found." : "Spikes are recorded while the market is open and this page has been opened in the last 30 minutes."}</Empty>}
            </Card>
            <Card title={`Stocks ${only ? "with a spike now" : ""} (${rows.length})`}
              actions={<div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                <input placeholder="Search" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search stocks" />
                <label className="ob-check"><input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} /> Only with spikes</label>
              </div>}>
              {rows.length ? (
                <div className="table-wrap">
                  <table className="table small">
                    <thead><tr><th>Stock</th><th className="num">Price</th><th className="num">Today</th><th className="num">5 min</th>
                      <th className="num" title="Volume ÷ (20-day average × share of a normal day traded by now)">Rel. volume</th><th className="num">OI vs yday</th><th className="num">OI 15 min</th><th>Spikes</th></tr></thead>
                    <tbody>{rows.slice(0, 150).map((r) => (
                      <tr key={r.sym}>
                        <td><Link to={chart(r.sym)}><b>{r.sym}</b></Link></td>
                        <td className="num">{fmtPrice(r.ltp)}</td><td className="num"><Pct v={r.pct} /></td><td className="num"><Pct v={r.m5} /></td>
                        <td className={`num${(r.rvol ?? 0) >= (th?.rvol ?? 2) ? " chg-warn" : ""}`}>{r.rvol == null ? "—" : `${num(r.rvol, 1)}×`}</td>
                        <td className="num"><Pct v={r.oi_pct} /></td><td className="num"><Pct v={r.oi_15m} /></td>
                        <td><div className="spike-chips">{r.spikes.map((s, i) => <span key={i} title={s.text}><Badge tone={spikeTone(s)}>{s.kind === "breakout" ? s.text : d.kinds[s.kind]}</Badge></span>)}</div></td>
                      </tr>
                    ))}</tbody>
                  </table>
                </div>
              ) : <Empty>No stocks match.</Empty>}
            </Card>
          </div>
          {th && (
            <Card title="What counts as a spike">
              <ul className="small spike-rules">
                <li><b>Sudden move:</b> {th.move_5m}% or more within 5 minutes (needs the live samples taken while the market is open; may repeat after 15 minutes).</li>
                <li><b>Big day:</b> the day's change reaches {th.day_move}%.</li>
                <li><b>Heavy volume:</b> {th.rvol}× normal or more after 09:30. Normal = 20-day average volume × the share of a day traded by this time ({d.daily.profile ?? "profile not built yet"}). market-lab calls 1.5× "busy".</li>
                <li><b>Breakout:</b> above the 20-day high or below the 20-day low (sessions before today), or at a 52-week high or low.</li>
                <li><b>OI jump:</b> open interest up {th.oi_15m}% within 15 minutes, or {th.oi_day}% against the previous day (all futures and options, NSE OI Spurts).</li>
              </ul>
              <p className="small muted">Each spike is reported once a day per stock and direction. Spikes describe what happened; they are not signals or advice. Daily statistics: {d.daily.stocks} stocks, for the session of {d.daily.built_for ?? "—"}.</p>
            </Card>
          )}
          <Sources list={d.sources} />
        </>
      )}
    </>
  );
}
