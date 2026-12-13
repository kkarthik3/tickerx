// Sector Map (market-lab): 20 NSE sectors ranked by move (today / week / month / 3 months), grouped
// as market-lab grouped them; open a sector for its stocks, breadth and relative chart vs Nifty;
// open a stock for its peers and how it compares with its sector. Live numbers refresh every 15 s.
import { useEffect, useMemo } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../../api/client";
import { fmtPrice } from "../../api/market";
import { useAuth } from "../../app/auth";
import { Badge, Card, Empty, ErrorNote, PageHeader, fmtTime, useAsync } from "../../components/ui";
import { LinesChart, Pct, cssVar, num, useJob } from "./shared";
import { Loading } from "../../components/fx";

interface Status { ready: boolean; progress: string; stocks: number; classified: number; history: number; live_time: string | null; market: string; history_source: string | null; build_job?: string }
interface Sec { name: string; index: string; group: string; v: number | null; size: number; n: number; rank: number | null; rank_open: number | null; trail: number | null; live: boolean }
interface Headline { time: string; title: string; source: string; link: string; tag: string; sector?: string; since?: number | null }
interface RelChart { dates: string[]; a: (number | null)[]; b?: (number | null)[] }
interface Horizon {
  status: Status; range: string; nifty: { v: number | null; last: number | null }; sectors: Sec[]; groups: string[];
  climb: { name: string; from: number; to: number }[]; themes: { name: string; parent: string; n: number; beat: number; pct: number }[];
  news: Headline[]; chart: RelChart | null;
}
interface StockRow { sym: string; name: string; group: string; ltp: number | null; pct: number | null; mcap: number; w1: number | null; m1: number | null; m3: number | null; above50: boolean | null; near_high: boolean; vol_ratio: number | null; live: boolean }
interface SectorView {
  status: Status; name: string; index: string; group: string;
  ix: { last: number | null; pct: number | null; w1: number | null; m1: number | null; m3: number | null; pe: number | null };
  nifty: { pct: number | null; w1: number | null; m1: number | null; m3: number | null; pe: number | null };
  rank: number | null; rank_open: number | null; n: number; middle: number | null;
  groups: { name: string; n: number; mid: number | null; above50: number; stocks: StockRow[] }[];
  others: { sym: string; sector: string; pct: number | null }[]; rank_hist: { date: string; rank: number }[];
  inside: { above50: number; above50_wk: number; rose_week: number; near_high: number; busy: number; n: number };
  movers: StockRow[]; laggards: StockRow[]; news: Headline[]; chart: RelChart | null;
}
interface StockView {
  sym: string; row: StockRow; cls: Record<string, string | number | null>; sector: { name: string; index: string } | null; peers: StockRow[];
  against: { label: string; stock: number | null; sector: number | null; gap: number | null }[]; rank: { pos: number | null; of: number } | null;
  lines: { dates: string[]; stock: (number | null)[]; nifty?: (number | null)[]; sector?: (number | null)[] } | null;
  news: Headline[]; volume: { today: number | null; normal: number | null; ratio: number | null }; dma50: number | null;
}

const RANGES = [["today", "Today"], ["w1", "Week"], ["m1", "Month"], ["m3", "3 months"]] as const;

function heat(v: number | null | undefined): string {
  if (v === null || v === undefined) return "var(--panel-2)";
  const a = Math.min(1, Math.abs(v) / 3) * 0.55 + 0.08;
  return v >= 0 ? `rgba(47,182,124,${a})` : `rgba(229,83,75,${a})`;
}

export default function SectorMapPage() {
  const [params, setParams] = useSearchParams();
  const range = params.get("range") || "today";
  const sector = params.get("sector");
  const stock = params.get("stock");
  const go = (p: Record<string, string | null>) => {
    const n = new URLSearchParams(params);
    for (const [k, v] of Object.entries(p)) { if (v === null) n.delete(k); else n.set(k, v); }
    setParams(n);
  };
  return (
    <>
      <PageHeader title="Sector Map" subtitle={<>
        <a onClick={() => go({ sector: null, stock: null })} style={{ cursor: "pointer" }}>All sectors</a>
        {sector && <> › <a onClick={() => go({ stock: null })} style={{ cursor: "pointer" }}>{sector}</a></>}
        {stock && <> › {stock}</>}
      </>} actions={!stock && (
        <div className="seg">{RANGES.map(([k, l]) => <button key={k} className={k === range ? "seg-on" : ""} onClick={() => go({ range: k })}>{l}</button>)}</div>
      )} />
      {stock ? <StockPanel sym={stock} onSector={(s) => go({ sector: s, stock: null })} onStock={(s) => go({ stock: s })} />
        : sector ? <SectorPanel name={sector} range={range} onStock={(s) => go({ stock: s })} />
          : <HorizonPanel range={range} onSector={(s) => go({ sector: s })} />}
    </>
  );
}

function BuildState({ st, onDone }: { st: Status; onDone: () => void }) {
  const { user } = useAuth();
  const job = useJob<{ stocks: number }>(st.build_job ?? null);
  useEffect(() => { if (job && job.state !== "running") onDone(); }, [job?.state]); // eslint-disable-line react-hooks/exhaustive-deps
  if (st.ready) return null;
  return (
    <div className="note">
      Building the sector map: Nifty 500 list, NSE classification (weekly) and a year of daily prices. The first build takes a few minutes.
      {job?.progress && <> · {job.progress.what} {job.progress.done}/{job.progress.total}</>}
      {st.progress && <> · {st.progress}</>}
      {job?.state === "error" && <div className="note-bad">{job.error}</div>}
      {!st.build_job && user?.role !== "admin" && <div className="small">An admin can start the build from this page.</div>}
    </div>
  );
}

function StatusLine({ st }: { st: Status }) {
  return (
    <p className="small muted">
      {st.stocks} stocks · {st.classified} classified · history for {st.history} ({st.history_source ?? "—"}) · live data {st.live_time ? fmtTime(st.live_time) : "—"} · market {st.market.toLowerCase()}
      {" "}· sources: NSE indices and market-watch, NSE classification; sector moves for week/month use NSE's index figures, 3 months the index history or the median of member stocks.
    </p>
  );
}

function useTick(enabled: boolean, reload: () => void) {
  useEffect(() => {
    if (!enabled) return;
    const id = window.setInterval(reload, 15000);
    return () => window.clearInterval(id);
  }, [enabled, reload]);
}

function HorizonPanel({ range, onSector }: { range: string; onSector: (s: string) => void }) {
  const { data: d, error, loading, reload } = useAsync(() => api<Horizon>(`/markets/sectors?range=${range}`), [range]);
  useTick(range === "today" && !!d?.status.ready && d.status.market === "OPEN", reload);
  const byGroup = useMemo(() => {
    const m: Record<string, Sec[]> = {};
    for (const s of d?.sectors ?? []) (m[s.group] ??= []).push(s);
    return m;
  }, [d]);
  if (error) return <ErrorNote error={error} />;
  if (!d) return loading ? <Loading /> : <Empty>{""}</Empty>;
  return (
    <>
      <BuildState st={d.status} onDone={reload} />
      <div className="row" style={{ marginBottom: 12 }}>
        <span className="pill">NIFTY 50 {num(d.nifty.last)} <Pct v={d.nifty.v} /></span>
        {d.climb.filter((c) => c.from - c.to >= 3).slice(0, 5).map((c) => <span key={c.name} className="pill pill-good">{c.name} climbed #{c.from} → #{c.to}</span>)}
      </div>
      <div className="grid grid-3">
        {d.groups.map((g) => (
          <Card key={g} title={g}>
            {(byGroup[g] ?? []).sort((a, b) => (a.rank ?? 99) - (b.rank ?? 99)).map((s) => (
              <div key={s.name} onClick={() => onSector(s.name)} style={{ cursor: "pointer", background: heat(s.v), borderRadius: 6, padding: "8px 10px", marginBottom: 6 }}>
                <div className="row"><b>{s.name}</b><span className="spacer" /><Pct v={s.v} />{s.live && <Badge tone="good">live</Badge>}</div>
                <div className="small muted">#{s.rank ?? "—"}{s.rank_open ? ` (opened #${s.rank_open})` : ""} · {s.n} stocks{s.trail !== null ? ` · 30 min ago ${s.trail.toFixed(2)}%` : ""}</div>
              </div>
            ))}
          </Card>
        ))}
      </div>
      <div className="grid grid-2">
        {d.themes.length > 0 && (
          <Card title="Themes beating Nifty today">
            <table className="table small"><tbody>{d.themes.map((t) => (
              <tr key={t.name}><td>{t.name}<div className="muted">{t.parent}</div></td><td className="num"><Pct v={t.pct} /></td><td className="num">{t.beat}/{t.n} beat Nifty</td></tr>
            ))}</tbody></table>
          </Card>
        )}
        <Card title="Sector headlines">
          {d.news.length ? d.news.map((h) => (
            <div key={h.link} className="small" style={{ marginBottom: 6 }}>
              <Badge tone="info">{h.sector}</Badge> <Badge>{h.tag.toLowerCase()}</Badge>{" "}
              <a href={h.link} target="_blank" rel="noreferrer noopener">{h.title}</a>
              <span className="muted"> · {h.source} · {fmtTime(h.time)}{h.since !== null && h.since !== undefined ? ` · sector since ${h.since > 0 ? "+" : ""}${h.since}%` : ""}</span>
            </div>
          )) : <Empty>Headlines load in the background once the map is in use.</Empty>}
        </Card>
        {d.chart && <Card title="Nifty 50, last 60 sessions"><LinesChart dates={d.chart.dates} lines={[{ label: "NIFTY 50", values: d.chart.a, color: cssVar("--info") }]} /></Card>}
      </div>
      <StatusLine st={d.status} />
    </>
  );
}

function SectorPanel({ name, range, onStock }: { name: string; range: string; onStock: (s: string) => void }) {
  const { data: d, error, reload } = useAsync(() => api<SectorView>(`/markets/sectors/view/${encodeURIComponent(name)}?range=${range}`), [name, range]);
  useTick(!!d?.status.ready && d.status.market === "OPEN", reload);
  const lines = useMemo(() => d?.chart ? [
    { label: name, values: d.chart.a, color: cssVar("--info") },
    { label: "NIFTY 50", values: d.chart.b ?? [], color: cssVar("--muted") },
  ] : [], [d, name]);
  if (error) return <ErrorNote error={error} />;
  if (!d) return <Loading />;
  return (
    <>
      <BuildState st={d.status} onDone={reload} />
      <div className="grid grid-3">
        <Card><div className="muted small">{d.index}</div><div className="stat">{num(d.ix.last)}</div><Pct v={d.ix.pct} /> <span className="small muted">rank #{d.rank ?? "—"}{d.rank_open ? ` (opened #${d.rank_open})` : ""}</span></Card>
        <Card>
          <table className="table small"><thead><tr><th /><th className="num">Sector</th><th className="num">Nifty</th></tr></thead><tbody>
            {([["Week", "w1"], ["Month", "m1"], ["3 months", "m3"]] as const).map(([l, k]) => <tr key={k}><td>{l}</td><td className="num"><Pct v={d.ix[k]} /></td><td className="num"><Pct v={d.nifty[k]} /></td></tr>)}
            <tr><td>P/E</td><td className="num">{num(d.ix.pe)}</td><td className="num">{num(d.nifty.pe)}</td></tr>
          </tbody></table>
        </Card>
        <Card>
          <div className="small">Middle stock today <Pct v={d.middle} /></div>
          <div className="small">{d.inside.above50}/{d.inside.n} above their 50-day average (a week ago {d.inside.above50_wk})</div>
          <div className="small">{d.inside.rose_week} rose this week · {d.inside.near_high} near 52-week high · {d.inside.busy} trading 1.5× normal volume</div>
        </Card>
      </div>
      <div className="grid grid-2">
        {d.chart && <Card title={`${name} vs Nifty (rebased to 100)`}><LinesChart dates={d.chart.dates} lines={lines} /></Card>}
        <Card title="Rank among the 20 sectors (trailing month, weekly)">
          <div className="row small">{d.rank_hist.map((r) => <span key={r.date} className="pill" title={r.date}>#{r.rank}</span>)}</div>
          <h3 className="small muted">Best this week</h3>
          <div className="row small">{d.movers.map((r) => <a key={r.sym} className="pill" onClick={() => onStock(r.sym)} style={{ cursor: "pointer" }}>{r.sym} <Pct v={r.w1} /></a>)}</div>
          <h3 className="small muted">Worst this week</h3>
          <div className="row small">{d.laggards.map((r) => <a key={r.sym} className="pill" onClick={() => onStock(r.sym)} style={{ cursor: "pointer" }}>{r.sym} <Pct v={r.w1} /></a>)}</div>
        </Card>
      </div>
      {d.groups.map((g) => (
        <Card key={g.name} title={<>{g.name} <span className="muted small">{g.n} stocks · middle {g.mid ?? "—"}% · {g.above50} above 50-DMA</span></>}>
          <table className="table small">
            <thead><tr><th>Stock</th><th className="num">Price</th><th className="num">Today</th><th className="num">Week</th><th className="num">Month</th><th className="num">3 months</th><th className="num">Vol × normal</th><th /></tr></thead>
            <tbody>{g.stocks.map((r) => (
              <tr key={r.sym}>
                <td><a onClick={() => onStock(r.sym)} style={{ cursor: "pointer" }}><b>{r.sym}</b></a> <span className="muted">{r.name}</span></td>
                <td className="num">{fmtPrice(r.ltp)}</td><td className="num"><Pct v={r.pct} /></td><td className="num"><Pct v={r.w1} /></td>
                <td className="num"><Pct v={r.m1} /></td><td className="num"><Pct v={r.m3} /></td><td className="num">{num(r.vol_ratio)}</td>
                <td>{r.above50 && <Badge tone="good">&gt; 50-DMA</Badge>} {r.near_high && <Badge tone="info">near high</Badge>}</td>
              </tr>
            ))}</tbody>
          </table>
        </Card>
      ))}
      {d.others.length > 0 && <p className="small muted">In the {d.index} index but classified elsewhere: {d.others.map((o) => `${o.sym} (${o.sector})`).join(", ")}</p>}
      <Card title="Headlines">
        {d.news.length ? d.news.map((h) => (
          <div key={h.link} className="small" style={{ marginBottom: 6 }}>
            <Badge>{h.tag.toLowerCase()}</Badge> <a href={h.link} target="_blank" rel="noreferrer noopener">{h.title}</a>
            <span className="muted"> · {h.source} · {fmtTime(h.time)}{h.since !== null && h.since !== undefined ? ` · sector since ${h.since > 0 ? "+" : ""}${h.since}%` : ""}</span>
          </div>
        )) : <Empty>No headlines.</Empty>}
      </Card>
      <StatusLine st={d.status} />
    </>
  );
}

function StockPanel({ sym, onSector, onStock }: { sym: string; onSector: (s: string) => void; onStock: (s: string) => void }) {
  const { data: d, error } = useAsync(() => api<StockView>(`/markets/sectors/stock/${encodeURIComponent(sym)}`), [sym]);
  const lines = useMemo(() => d?.lines ? [
    { label: sym, values: d.lines.stock, color: cssVar("--info") },
    ...(d.lines.sector ? [{ label: d.sector?.name ?? "Sector", values: d.lines.sector, color: cssVar("--warn") }] : []),
    ...(d.lines.nifty ? [{ label: "NIFTY 50", values: d.lines.nifty, color: cssVar("--muted") }] : []),
  ] : [], [d, sym]);
  if (error) return <ErrorNote error={error} />;
  if (!d) return <Loading />;
  return (
    <>
      <div className="grid grid-3">
        <Card>
          <div className="muted small">{d.row.name}</div>
          <div className="stat">{fmtPrice(d.row.ltp)}</div><Pct v={d.row.pct} />
          <div className="small">{d.sector ? <>Sector: <a onClick={() => onSector(d.sector!.name)} style={{ cursor: "pointer" }}>{d.sector.name}</a></> : "Not in a mapped sector"}{d.rank?.pos ? ` · #${d.rank.pos} of ${d.rank.of} this week` : ""}</div>
          <div className="small"><Link to={`/markets/chart?symbol=${sym}`}>Chart →</Link> · <Link to={`/markets/news?tab=stock&symbol=${sym}`}>News →</Link></div>
        </Card>
        <Card>
          <table className="table small"><thead><tr><th /><th className="num">Stock</th><th className="num">Sector</th><th className="num">Gap</th></tr></thead><tbody>
            {d.against.map((a) => <tr key={a.label}><td>{a.label}</td><td className="num"><Pct v={a.stock} /></td><td className="num"><Pct v={a.sector} /></td><td className="num"><Pct v={a.gap} /></td></tr>)}
          </tbody></table>
        </Card>
        <Card>
          <div className="small">{String(d.cls.industry ?? "")} · {String(d.cls.basic ?? "")}</div>
          <div className="small">P/E {num(d.cls.pe as number)} · 50-DMA {fmtPrice(d.dma50)} · 52w {fmtPrice(d.cls.low52 as number)}–{fmtPrice(d.cls.high52 as number)}</div>
          <div className="small">Volume {num(d.volume.today, 0)} vs normal {num(d.volume.normal, 0)} ({num(d.volume.ratio)}×){d.cls.delivery ? ` · delivery ${d.cls.delivery}%` : ""}</div>
        </Card>
      </div>
      <div className="grid grid-2">
        {d.lines && <Card title="Last 3 months (rebased to 100)"><LinesChart dates={d.lines.dates} lines={lines} /></Card>}
        <Card title="Peers in the same industry">
          <table className="table small"><tbody>{d.peers.map((p) => (
            <tr key={p.sym} style={p.sym === sym ? { background: "var(--info-bg)" } : undefined}>
              <td><a onClick={() => onStock(p.sym)} style={{ cursor: "pointer" }}>{p.sym}</a></td><td className="num">{fmtPrice(p.ltp)}</td>
              <td className="num"><Pct v={p.pct} /></td><td className="num"><Pct v={p.w1} /></td><td className="num"><Pct v={p.m3} /></td>
            </tr>
          ))}</tbody></table>
        </Card>
      </div>
      <Card title="Headlines">
        {d.news.length ? d.news.map((h) => (
          <div key={h.link} className="small" style={{ marginBottom: 6 }}>
            <Badge>{h.tag.toLowerCase()}</Badge> <a href={h.link} target="_blank" rel="noreferrer noopener">{h.title}</a>
            <span className="muted"> · {h.source} · {fmtTime(h.time)}</span>
          </div>
        )) : <Empty>No headlines.</Empty>}
      </Card>
    </>
  );
}
