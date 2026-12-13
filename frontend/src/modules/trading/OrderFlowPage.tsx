// Order Flow (tredye-noti): the F&O universe ranked by 5 order-flow checks (VWAP, POC, buy %, book
// imbalance, CVD), the strongest each way with their actionable order block and a reference plan,
// alerts as setups form (live over the WebSocket), the order-block funnel with each stock's intraday lane
// and setup score, and the Edge Report: what price actually did after every live alert.
// Alerts are for manual review; the platform never places orders.
// Phase 10: "Live view" is tredye-noti's own animated order-block view (served at /orderflow-view/), with a
// switch for whose order block the charts draw (Tredye, market-lab or both) and a "both agree" filter.
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { CandlestickSeries, ColorType, LineStyle, createChart, type UTCTimestamp } from "lightweight-charts";
import { api } from "../../api/client";
import { fmtPrice } from "../../api/market";
import { realtime } from "../../api/realtime";
import { useAuth } from "../../app/auth";
import { getMotion } from "../../app/motion";
import { Badge, Card, Empty, ErrorNote, PageHeader, fmtTime, useAsync } from "../../components/ui";
import { IST, Pct, ZonesPrimitive, cssVar, num, type Zone } from "../markets/shared";

interface Check { key: string; label: string; state: string; dir: number }
interface OB { side: string; t: number; timeIST: string; top: number; bot: number; str: number; distPct: number | null; status: string; quality?: number; qualityNotes?: string[] }
interface Plan { action: string; zoneText: string; invalidation: number | null; target1: number | null; target2: number | null }
interface CardItem {
  symbol: string; name: string; sector: string; ltp: number; chgPct: number; vwap: number; poc: number; buyPct: number | null; buyPctSource: string | null;
  cvd: number; buildup: string; imb: number | null; rupeeFlowCr: number; side: string; agree: number; totalChecks: number; strengthScore: number; rank: number;
  tag: string; checks: Check[]; primaryOB: OB | null; referencePlan: Plan | null; allOBs?: OB[];
}
interface Alert {
  id: number; symbol: string; type: string; priority: string; side: string; action: string; title: string; message: string; ltp: number; chgPct: number;
  obStatus: string | null; invalidation: number | null; target1: number | null; sector: string | null; sourceMode: string; createdAt: number;
}
interface State {
  sourceMode: string; authStatus: string; lastError: string | null; lastPollAt: number | null; nextPollAt: number | null; pollCount: number; alertsPaused: string | null;
  orderflowMeta: { asof: number | null; totalStocks?: number }; topBull: CardItem[]; topBear: CardItem[]; universe: CardItem[];
  sectors: { sector: string; bull: number; bear: number }[]; flowSource: string; feedOrigin: string | null; market: { hm: string; open: boolean };
  hasLogin: boolean; quotes: string | null; alerts: Alert[]; config: Record<string, unknown>;
}
interface Lane { iv: number; t0: number; o: number; c: number[] }
interface LabBlock { z: [number, number]; b: number; type: string; tested: boolean }
interface FunnelItem { s: string; n: string; sec: string; g: "bull" | "bear"; c: number; l: number; flowAgree: number; flowTotal: number; flowCr: number; strengthScore: number; setupScore: number; obStr: number; bu: string; q?: Lane; top: boolean; x?: { z: [number, number] }; lab?: LabBlock | null; agree?: boolean | null }
type Tab = "live" | "desk" | "funnel" | "edge" | "settings";
type Blocks = "tredye" | "lab" | "both";
interface Funnel { meta: { counts: { all: number; bull: number; bear: number }; allSectors: { sec: string; chg: number; adv: number; n: number }[]; flowSource: string; realLanes: number; session: string; sessionLive: boolean; flowAsof: number | null }; stocks: FunnelItem[] }
interface Group { key: string; n: number; nClosed: number; winRatePct: number | null; avgRet15: number | null; avgRet60: number | null; avgRetClose: number | null; avgMfe: number | null; avgMae: number | null; t1FirstPct: number | null; stopFirstPct: number | null }
interface Edge { days: number; minSample: number; excludedOutOfSession: number; overall: Group; counts: { tracking: number; done: number; incomplete: number }; recent: Record<string, unknown>[]; [k: string]: unknown }

const MODE: Record<string, [string, "good" | "warn" | "bad" | "info" | "neutral"]> = {
  LIVE: ["Tredye live feed", "good"], LIVE_QUOTES: ["Saved snapshot + live broker quotes", "good"], SNAPSHOT: ["Saved Tredye snapshot (stale)", "warn"],
  DEMO_REPLAY: ["Demo data", "info"], DEMO_FALLBACK: ["Demo data (feed unavailable)", "warn"], STARTING: ["Starting", "neutral"],
};
const tone = (side: string) => (side === "BULL" ? "good" : side === "BEAR" ? "bad" : "neutral");

export default function OrderFlowPage({ initialTab = "live" }: { initialTab?: Tab } = {}) {
  const { user } = useAuth();
  const trader = user?.role === "trader" || user?.role === "admin";
  const [tab, setTab] = useState<Tab>(initialTab);
  const st = useAsync(() => api<State>("/orderflow/state"), []);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [live, setLive] = useState<Alert[]>([]);
  const [pick, setPick] = useState<string | null>(null);
  const { reload } = st;
  useEffect(() => { const t = window.setInterval(() => void reload(), 15000); return () => window.clearInterval(t); }, [reload]);
  useEffect(() => realtime.subscribe("orderflow:alert", (d) => setLive((a) => [d as Alert, ...a].slice(0, 30))), []);
  useEffect(() => realtime.subscribe("orderflow:state", () => void reload()), [reload]);
  const poll = (demo: boolean) => {
    setBusy(true); setErr(null);
    api<{ state: State }>("/orderflow/poll", { method: "POST", json: { demo } }).then((r) => st.setData(r.state)).catch(setErr).finally(() => setBusy(false));
  };
  const s = st.data;
  const alerts = useMemo(() => {
    const seen = new Set<number>();
    return [...live, ...(s?.alerts ?? [])].filter((a) => (seen.has(a.id) ? false : (seen.add(a.id), true)));
  }, [live, s]);
  const m = s ? MODE[s.sourceMode] ?? [s.sourceMode, "neutral" as const] : null;
  return (
    <>
      <PageHeader title="Order Flow" subtitle="F&O order flow → strongest stocks → their order block → alerts for manual review. The platform never places orders."
        actions={<>
          <div className="seg">{(["live", "desk", "funnel", "edge", "settings"] as const).map((t) => <button key={t} className={t === tab ? "seg-on" : ""} onClick={() => setTab(t)}>{{ live: "Live view", desk: "Desk", funnel: "Funnel", edge: "Edge report", settings: "Settings" }[t]}</button>)}</div>
          {trader && <button onClick={() => poll(false)} disabled={busy}>Poll now</button>}
          {trader && <button onClick={() => poll(true)} disabled={busy}>Demo</button>}
        </>} />
      <ErrorNote error={st.error || err} />
      {s && m && (
        <div className="row small" style={{ gap: 10, flexWrap: "wrap", marginBottom: 10 }}>
          <Badge tone={m[1]}>{m[0]}</Badge>
          {s.alertsPaused && <Badge tone="warn">alerts paused: {s.alertsPaused === "MARKET_CLOSED" ? "market closed" : "stale snapshot"}</Badge>}
          <span className="muted">Flow inputs: {s.flowSource === "UPSTOX_TAPE" ? "today's 1-minute tape where available" : "Tredye feed"}</span>
          <span className="muted">Feed as of {s.orderflowMeta.asof ? fmtTime(s.orderflowMeta.asof) : "—"} · {s.orderflowMeta.totalStocks ?? 0} stocks</span>
          <span className="muted">Quotes: {s.quotes ?? "no live broker connected"}</span>
          <span className="muted">Last poll {s.lastPollAt ? fmtTime(s.lastPollAt / 1000) : "never"} (#{s.pollCount})</span>
        </div>
      )}
      {s?.lastError && <div className="note small">{s.lastError}{!s.hasLogin ? " An admin can store Tredye credentials as the tredye_email / tredye_password (or tredye_cookie) secrets." : ""}</div>}
      {s && s.pollCount === 0 && <Empty>No poll yet. {trader ? "Use “Poll now” (or “Demo” for the sample data)." : "A trader can start one."} Polls run every minute while NSE trades or someone has this page open.</Empty>}
      {s && tab === "desk" && s.pollCount > 0 && (
        <>
          <div className="grid grid-2">
            <Card title="Top bullish flow">{s.topBull.map((c) => <FlowCard key={c.symbol} c={c} onPick={setPick} />)}{!s.topBull.length && <Empty>None.</Empty>}</Card>
            <Card title="Top bearish flow">{s.topBear.map((c) => <FlowCard key={c.symbol} c={c} onPick={setPick} />)}{!s.topBear.length && <Empty>None.</Empty>}</Card>
          </div>
          {pick && <Detail symbol={pick} onClose={() => setPick(null)} />}
          <Card title={`Alerts (${alerts.length})`}>
            {!alerts.length ? <Empty>No alerts yet.</Empty> : alerts.map((a) => (
              <div key={a.id} style={{ borderBottom: `1px solid ${cssVar("--border")}`, padding: "6px 0" }}>
                <div className="row"><Badge tone={a.priority === "HIGH" ? "bad" : a.priority === "MEDIUM" ? "warn" : "neutral"}>{a.priority}</Badge>
                  <b style={{ cursor: "pointer" }} onClick={() => setPick(a.symbol)}>{a.title}</b><span className="spacer" />
                  <span className="small muted">{fmtTime(a.createdAt / 1000)}{a.sourceMode?.startsWith("DEMO") ? " · demo" : ""}</span></div>
                <div className="small">{a.message}</div>
              </div>
            ))}
          </Card>
          <Card title="Universe">
            <table className="table small"><thead><tr><th>#</th><th>Stock</th><th>Sector</th><th className="num">LTP</th><th className="num">Chg</th><th>Flow</th><th className="num">Strength</th><th className="num">₹ flow cr</th><th className="num">Buy %</th><th>Order block</th></tr></thead>
              <tbody>{s.universe.slice(0, 80).map((c) => (
                <tr key={c.symbol} onClick={() => setPick(c.symbol)} style={{ cursor: "pointer" }}>
                  <td className="muted">{c.rank}</td><td><b>{c.symbol}</b></td><td className="muted">{c.sector}</td><td className="num">{fmtPrice(c.ltp)}</td><td className="num"><Pct v={c.chgPct} /></td>
                  <td><Badge tone={tone(c.side)}>{c.agree}/{c.totalChecks} {c.side}</Badge></td><td className="num">{num(c.strengthScore, 0)}</td><td className="num">{num(c.rupeeFlowCr)}</td>
                  <td className="num">{c.buyPct !== null ? num(c.buyPct, 1) : "—"}</td><td>{c.primaryOB ? `${c.primaryOB.status} ${c.primaryOB.distPct !== null ? `${num(c.primaryOB.distPct)}%` : ""}` : "—"}</td></tr>
              ))}</tbody></table>
          </Card>
        </>
      )}
      {s && tab === "live" && s.pollCount > 0 && <LiveView />}
      {s && tab === "funnel" && <FunnelView onPick={(x) => { setPick(x); setTab("desk"); }} />}
      {tab === "edge" && <EdgeView />}
      {s && tab === "settings" && <Settings cfg={s.config} canEdit={trader} onSaved={() => void reload()} />}
    </>
  );
}

function FlowCard({ c, onPick }: { c: CardItem; onPick: (s: string) => void }) {
  const ob = c.primaryOB, p = c.referencePlan;
  return (
    <div style={{ borderBottom: `1px solid ${cssVar("--border")}`, padding: "8px 0" }}>
      <div className="row">
        <b style={{ cursor: "pointer" }} onClick={() => onPick(c.symbol)}>{c.symbol}</b><span className="muted small">{c.sector}</span>
        <span className="spacer" /><span>{fmtPrice(c.ltp)}</span><Pct v={c.chgPct} /><Badge tone={tone(c.side)}>{c.tag}</Badge>
      </div>
      <div className="row small" style={{ flexWrap: "wrap", gap: 4, margin: "4px 0" }}>
        {c.checks.map((k) => <Badge key={k.key} tone={k.state === "BULL" ? "good" : k.state === "BEAR" ? "bad" : "neutral"}>{k.label}</Badge>)}
        <span className="muted">· strength {num(c.strengthScore, 0)}/100 · ₹{num(c.rupeeFlowCr)} cr · buy {c.buyPct !== null ? `${num(c.buyPct, 1)}%` : "—"}{c.buyPctSource ? ` (${c.buyPctSource.toLowerCase().replace("_", " ")})` : ""} · {c.buildup.toLowerCase()}</span>
      </div>
      {ob && p ? (
        <div className="small"><Badge tone={ob.status === "IN_ZONE" ? "warn" : "info"}>{ob.status.replace("_", " ")}</Badge> {p.action} {p.zoneText} · {num(ob.str)}× impulse at {ob.timeIST}
          {ob.distPct !== null ? ` · ${num(ob.distPct)}% away` : ""} · ref. invalidation {fmtPrice(p.invalidation)}{p.target1 ? ` · T1 ${fmtPrice(p.target1)}` : ""}{p.target2 ? ` · T2 ${fmtPrice(p.target2)}` : ""}
          {ob.qualityNotes?.length ? <span className="muted"> · {ob.qualityNotes.join(", ")}</span> : null}</div>
      ) : <div className="small muted">No unmitigated order block in this session yet.</div>}
    </div>
  );
}

function Detail({ symbol, onClose }: { symbol: string; onClose: () => void }) {
  const d = useAsync(() => api<{ symbol: string; candles: (number[] | { ts: number; o: number; h: number; l: number; c: number })[]; candleMin: number; obInfo: { allOBs: OB[] | null; referencePlan: Plan | null }; flow: CardItem | null; stock: CardItem }>(`/orderflow/stock/${encodeURIComponent(symbol)}`), [symbol]);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const r = d.data;
    if (!box.current || !r || !r.candles.length) return;
    const c = createChart(box.current, {
      height: 300, autoSize: false, width: box.current.clientWidth,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: cssVar("--muted") },
      grid: { vertLines: { visible: false }, horzLines: { color: cssVar("--border") } }, timeScale: { timeVisible: true },
    });
    const up = cssVar("--good"), down = cssVar("--bad");
    const ser = c.addSeries(CandlestickSeries, { upColor: up, downColor: down, borderVisible: false, wickUpColor: up, wickDownColor: down });
    const rows = r.candles.map((k) => (Array.isArray(k) ? { t: k[0], o: k[1], h: k[2], l: k[3], c: k[4] } : { t: Math.floor(k.ts / 1000), o: k.o, h: k.h, l: k.l, c: k.c }))
      .sort((a, b) => a.t - b.t).filter((x, i, a) => i === 0 || x.t !== a[i - 1].t);
    ser.setData(rows.map((x) => ({ time: (x.t + IST) as UTCTimestamp, open: x.o, high: x.h, low: x.l, close: x.c })));
    const zones: Zone[] = (r.obInfo.allOBs ?? []).map((o) => ({ top: o.top, bottom: o.bot, start: o.t, end: null, color: o.side === "BULL" ? `${up}22` : `${down}22`, label: `${o.side === "BULL" ? "Bull" : "Bear"} OB ${o.status.toLowerCase()}` }));
    if (zones.length) ser.attachPrimitive(new ZonesPrimitive(zones));
    const p = r.obInfo.referencePlan;
    for (const [label, v] of [["invalidation", p?.invalidation], ["T1", p?.target1], ["T2", p?.target2]] as const)
      if (v) ser.createPriceLine({ price: v, color: cssVar("--muted"), lineStyle: LineStyle.Dashed, lineWidth: 1, axisLabelVisible: true, title: label });
    c.timeScale().fitContent();
    return () => c.remove();
  }, [d.data]);
  return (
    <Card title={`${symbol} · ${d.data?.candleMin ?? 3}-minute candles with order blocks`} actions={<button onClick={onClose}>Close</button>}>
      <ErrorNote error={d.error} />
      {d.data && !d.data.candles.length && <Empty>No intraday candles for this stock in the current data.</Empty>}
      <div ref={box} />
    </Card>
  );
}

function Lane({ q, w = 140, h = 26 }: { q?: Lane; w?: number; h?: number }) {
  if (!q || q.c.length < 2) return <span className="muted small">—</span>;
  const vals = [q.o, ...q.c], lo = Math.min(0, ...vals), hi = Math.max(0, ...vals), span = hi - lo || 1;
  const x = (i: number) => ((q.t0 - 555 + i * q.iv) / 375) * w, y = (v: number) => h - 2 - ((v - lo) / span) * (h - 4);
  return (
    <svg width={w} height={h}><line x1={0} x2={w} y1={y(0)} y2={y(0)} stroke={cssVar("--border")} strokeDasharray="3 3" />
      <polyline fill="none" strokeWidth={1.4} stroke={q.c[q.c.length - 1] >= 0 ? cssVar("--good") : cssVar("--bad")} points={q.c.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ")} /></svg>
  );
}

/** Tredye vs market-lab on one stock's chart (only stocks with a real 5-minute chart are compared). */
function Agree({ x }: { x: FunnelItem }) {
  if (!("lab" in x)) return <span className="muted">—</span>;
  const tip = `Tredye ${x.x ? fmtPrice(x.x.z[0]) + "–" + fmtPrice(x.x.z[1]) : "—"} · market-lab ${x.lab ? fmtPrice(x.lab.z[0]) + "–" + fmtPrice(x.lab.z[1]) + " (" + x.lab.type + ")" : "none on this side"}`;
  if (!x.lab) return <span title={tip} className="nowrap"><Badge tone="neutral">lab: none</Badge></span>;
  return <span title={tip} className="nowrap">{x.agree ? <Badge tone="good">both agree</Badge> : <Badge tone="warn">differ</Badge>}</span>;
}

const BLOCKS: [Blocks, string, string][] = [
  ["tredye", "Tredye", "Tredye's order block (tredye-noti's detector), as before"],
  ["lab", "market-lab", "market-lab's order block (structure break → last opposite candle) on the same candles"],
  ["both", "Both", "Tredye's block solid, market-lab's dashed violet"],
];

/** tredye-noti's own animated order-block view, fed by the platform (see backend app/flow/view.py). */
function LiveView() {
  const [blocks, setBlocks] = useState<Blocks>(() => (["tredye", "lab", "both"].includes(localStorage.getItem("utp.ob.blocks") ?? "") ? localStorage.getItem("utp.ob.blocks") as Blocks : "tredye"));
  const [agree, setAgree] = useState(() => localStorage.getItem("utp.ob.agree") === "1");
  const frame = useRef<HTMLIFrameElement>(null);
  useEffect(() => { localStorage.setItem("utp.ob.blocks", blocks); localStorage.setItem("utp.ob.agree", agree ? "1" : "0"); }, [blocks, agree]);
  // the view asks its host page for data (with this user's token), pushes and the Animations setting
  useLayoutEffect(() => {
    const w = window as unknown as { __utpOrderFlow?: unknown };
    w.__utpOrderFlow = {
      funnel: (p: Record<string, string>) => api(`/orderflow/funnel?${new URLSearchParams(p)}`),
      subscribe: (cb: () => void) => realtime.subscribe("orderflow:state", cb),
      motion: () => getMotion(),
    };
    return () => { delete w.__utpOrderFlow; };
  }, []);
  // follow the platform's theme toggle (the view also reads it when it loads)
  useEffect(() => {
    const root = document.documentElement;
    const mo = new MutationObserver(() => frame.current?.contentWindow?.postMessage({ t: "ob-theme", theme: root.dataset.theme }, location.origin));
    mo.observe(root, { attributes: true, attributeFilter: ["data-theme"] });
    return () => mo.disconnect();
  }, []);
  const src = `/orderflow-view/?blocks=${blocks}${agree ? "&agree=1" : ""}`;
  return (
    <>
      <div className="ob-controls">
        <span className="small muted">Order blocks</span>
        <div className="seg" role="group" aria-label="Whose order blocks the charts draw">
          {BLOCKS.map(([k, label, tip]) => <button key={k} title={tip} className={k === blocks ? "seg-on" : ""} onClick={() => setBlocks(k)}>{label}</button>)}
        </div>
        <label className="ob-check"><input type="checkbox" checked={agree} onChange={(e) => setAgree(e.target.checked)} /> Both agree only</label>
        <span className="small muted">Setup score, ranking and alerts stay Tredye's. Levels are chart analysis, not a trade plan.</span>
      </div>
      <iframe ref={frame} key={src} className="ob-frame" title="Order-block live view (tredye-noti)" src={src} />
    </>
  );
}

function FunnelView({ onPick }: { onPick: (s: string) => void }) {
  const [sector, setSector] = useState("ALL");
  const [sort, setSort] = useState("MAX_GAINS");
  const f = useAsync(() => api<Funnel>(`/orderflow/funnel?sector=${encodeURIComponent(sector)}&sort=${sort}`), [sector, sort]);
  const d = f.data;
  const side = (g: "bull" | "bear") => (d?.stocks ?? []).filter((x) => x.g === g);
  const table = (rows: FunnelItem[]) => (
    <table className="table small"><thead><tr><th>Stock</th><th className="num">Chg</th><th>Flow</th><th className="num">Setup</th><th className="num">Strength</th><th className="num">OB ×</th><th>Blocks</th><th>Today</th></tr></thead>
      <tbody>{rows.map((x) => (
        <tr key={x.s} onClick={() => onPick(x.s)} style={{ cursor: "pointer", opacity: x.top ? 1 : 0.65 }}>
          <td><b>{x.s}</b> <span className="muted">{x.sec}</span></td><td className="num"><Pct v={x.c} /></td><td>{x.flowAgree}/{x.flowTotal} · ₹{num(x.flowCr)} cr</td>
          <td className="num"><b>{num(x.setupScore, 0)}</b></td><td className="num">{num(x.strengthScore, 0)}</td><td className="num">{num(x.obStr, 1)}</td><td><Agree x={x} /></td><td><Lane q={x.q} /></td></tr>
      ))}</tbody></table>
  );
  return (
    <>
      <Card>
        <div className="form-inline row" style={{ gap: 12 }}>
          <label>Sector <select value={sector} onChange={(e) => setSector(e.target.value)}><option value="ALL">All</option>{(d?.meta.allSectors ?? []).map((s) => <option key={s.sec} value={s.sec}>{s.sec} ({s.chg >= 0 ? "+" : ""}{s.chg}%)</option>)}</select></label>
          <label>Sort <select value={sort} onChange={(e) => setSort(e.target.value)}><option value="MAX_GAINS">Biggest move</option><option value="SETUP_SCORE">Setup score</option><option value="FLOW_SCORE">Strongest flow</option></select></label>
          {d && <span className="small muted">{d.meta.counts.bull} up · {d.meta.counts.bear} down · session {d.meta.session}{d.meta.sessionLive ? " (live)" : ""} · {d.meta.realLanes} stocks with today's tape</span>}
        </div>
      </Card>
      <ErrorNote error={f.error} />
      {d && <div className="grid grid-2"><Card title="Bullish funnel">{table(side("bull"))}</Card><Card title="Bearish funnel">{table(side("bear"))}</Card></div>}
    </>
  );
}

const GROUPS: [string, string][] = [["byAgree", "Checks agreeing"], ["byObStatus", "Order-block status"], ["byType", "Alert type"], ["bySide", "Side"], ["byStrength", "Strength"], ["byTimeOfDay", "Time of day"], ["bySector", "Sector"]];
const pc = (v: number | null) => (v === null ? "—" : `${v}%`);

function EdgeView() {
  const [days, setDays] = useState(30);
  const [demo, setDemo] = useState(false);
  const e = useAsync(() => api<Edge>(`/orderflow/edge-report?days=${days}${demo ? "&demo=true" : ""}`), [days, demo]);
  const r = e.data;
  const head = <tr><th>Group</th><th className="num">Alerts</th><th className="num">Closed</th><th className="num">Win rate</th><th className="num">Avg 15 m</th><th className="num">Avg 60 m</th><th className="num">Avg to close</th><th className="num">MFE / MAE</th><th className="num">T1 first</th><th className="num">Stop first</th></tr>;
  const row = (g: Group, min: number) => (
    <tr key={g.key} style={{ opacity: g.n < min ? 0.6 : 1 }}><td>{g.key}</td><td className="num">{g.n}</td><td className="num">{g.nClosed}</td><td className="num">{pc(g.winRatePct)}</td>
      <td className="num"><Pct v={g.avgRet15} /></td><td className="num"><Pct v={g.avgRet60} /></td><td className="num"><Pct v={g.avgRetClose} /></td>
      <td className="num">{g.avgMfe ?? "—"} / {g.avgMae ?? "—"}</td><td className="num">{pc(g.t1FirstPct)}</td><td className="num">{pc(g.stopFirstPct)}</td></tr>
  );
  return (
    <>
      <Card>
        <div className="form-inline row" style={{ gap: 12 }}>
          <label>Last <select value={days} onChange={(ev) => setDays(Number(ev.target.value))}>{[7, 30, 90, 365].map((d) => <option key={d} value={d}>{d} days</option>)}</select></label>
          <label className="check"><input type="checkbox" checked={demo} onChange={(ev) => setDemo(ev.target.checked)} /> include demo</label>
          <button onClick={() => void e.reload()}>Refresh</button>
        </div>
        <p className="small muted">Every live, in-session alert is followed to the close: directional returns (positive = moved the alert's way), best and worst excursion, and whether the reference T1 or stop traded first (a candle that touches both counts as the stop). Groups under {r?.minSample ?? 20} alerts are dimmed: too few to judge.</p>
      </Card>
      <ErrorNote error={e.error} />
      {r && (
        <>
          <div className="grid grid-3">
            <Card title="Alerts measured"><div className="stat">{r.overall.n}</div><div className="small">{r.counts.done} complete · {r.counts.tracking} tracking · {r.counts.incomplete} incomplete{r.excludedOutOfSession ? ` · ${r.excludedOutOfSession} outside market hours left out` : ""}</div></Card>
            <Card title="Win rate at the close"><div className="stat">{pc(r.overall.winRatePct)}</div><div className="small">average <Pct v={r.overall.avgRetClose} /> to the close</div></Card>
            <Card title="Reference levels"><div className="stat">{pc(r.overall.t1FirstPct)}</div><div className="small">T1 before the stop · stop first {pc(r.overall.stopFirstPct)}</div></Card>
          </div>
          {r.overall.n === 0 ? <Empty>No measured alerts yet. Outcomes are tracked for live alerts raised while NSE is open.</Empty> : (
            <div className="grid grid-2">
              {GROUPS.map(([k, title]) => (
                <Card key={k} title={title}><table className="table small"><thead>{head}</thead><tbody>{(r[k] as Group[]).map((g) => row(g, r.minSample))}</tbody></table></Card>
              ))}
            </div>
          )}
        </>
      )}
    </>
  );
}

const FIELDS: [string, string, "num" | "list" | "bool"][] = [
  ["pollIntervalSec", "Poll every (s, 15–300)", "num"], ["topN", "Leaders per side (1–15)", "num"], ["minAgree", "Checks that must agree (1–5)", "num"],
  ["confirmPolls", "Polls to confirm a flow alert (1–5)", "num"], ["obProximityPct", "“Approaching OB” within % (0.05–5)", "num"], ["cooldownMinutes", "Cooldown per alert (min, 1–240)", "num"],
  ["minPrice", "Ignore stocks under ₹", "num"], ["sectors", "Only these sectors", "list"], ["watchlist", "Only these symbols", "list"], ["ignoreSymbols", "Ignore symbols", "list"],
  ["pollAlways", "Poll outside market hours too", "bool"],
];

function Settings({ cfg, canEdit, onSaved }: { cfg: Record<string, unknown>; canEdit: boolean; onSaved: () => void }) {
  const [f, setF] = useState<Record<string, unknown>>(() => ({ ...cfg, ...Object.fromEntries(FIELDS.filter(([, , t]) => t === "list").map(([k]) => [k, ((cfg[k] as string[]) ?? []).join(", ")])) }));
  const [err, setErr] = useState<unknown>(null);
  const [ok, setOk] = useState(false);
  const save = () => {
    setErr(null); setOk(false);
    const body: Record<string, unknown> = {};
    for (const [k, , t] of FIELDS) body[k] = t === "list" ? String(f[k] ?? "").split(",").map((x) => x.trim()).filter(Boolean) : t === "num" ? Number(f[k]) : Boolean(f[k]);
    api("/orderflow/config", { method: "PUT", json: body }).then(() => { setOk(true); onSaved(); }).catch(setErr);
  };
  return (
    <Card title="Order-flow settings (shared by everyone)" actions={canEdit ? <button className="primary" onClick={save}>Save</button> : null}>
      <div className="form-inline row" style={{ flexWrap: "wrap", gap: 12 }}>
        {FIELDS.map(([k, label, t]) => (
          <label key={k} className="small">{label}{" "}
            {t === "bool" ? <input type="checkbox" disabled={!canEdit} checked={Boolean(f[k])} onChange={(e) => setF({ ...f, [k]: e.target.checked })} />
              : <input disabled={!canEdit} style={{ width: t === "list" ? 220 : 80 }} value={String(f[k] ?? "")} onChange={(e) => setF({ ...f, [k]: e.target.value })} />}
          </label>
        ))}
      </div>
      <ErrorNote error={err} />
      {ok && <div className="note note-good">Saved. Out-of-range values were clamped to tredye's limits.</div>}
      <p className="small muted">Live prices come from the broker selected in Data Sources. Tredye feed credentials, if you have them, are stored by an admin under Secrets.</p>
    </Card>
  );
}
