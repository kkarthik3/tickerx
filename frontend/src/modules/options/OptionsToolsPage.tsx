// Options Tools (Phase 13): straddle and IV charts, multi-strike open interest and a strategy builder, on NSE's live
// option chain, NSE's per-contract intraday charts and NSE's daily F&O file. Tabs: ?tab=straddle|iv|oi|builder, with
// ?symbol=, ?expiry=, ?strike= and (builder) ?legs=BUY:CE:26000:1,... so the Options Radar can open a strategy here.
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ColorType, LineSeries, LineStyle, createChart, type Time } from "lightweight-charts";
import { api } from "../../api/client";
import { Loading } from "../../components/fx";
import { Badge, Card, Empty, ErrorNote, PageHeader, useAsync } from "../../components/ui";
import { LinesChart, cssVar, num } from "../markets/shared";
import { Sources } from "../research/common";
import {
  TEMPLATES, legsParam, oiSince, parseLegs, rupees, scale, skey, template, toggleStrike,
  type Built, type ChainView, type IvView, type LegIn, type OiView, type StraddleView,
} from "./optools";

type Tab = "straddle" | "iv" | "oi" | "builder";
const TABS: [Tab, string][] = [["straddle", "Straddle"], ["iv", "Implied volatility"], ["oi", "Multi-strike OI"], ["builder", "Strategy builder"]];
const q = (o: Record<string, string | number | null | undefined>) =>
  Object.entries(o).filter(([, v]) => v !== null && v !== undefined && v !== "").map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`).join("&");
const COLORS = ["--accent", "--good", "--bad", "--warn", "#8b5cf6", "#06b6d4", "#f472b6", "#a3e635", "#f97316", "#94a3b8", "#22d3ee", "#e879f9"];
const color = (i: number) => (COLORS[i % COLORS.length].startsWith("--") ? cssVar(COLORS[i % COLORS.length]) : COLORS[i % COLORS.length]);
const hhmm = (t: number) => new Date(t * 1000).toISOString().slice(11, 16);

export default function OptionsToolsPage() {
  const [params, setParams] = useSearchParams();
  const tab = (TABS.some(([k]) => k === params.get("tab")) ? params.get("tab") : "straddle") as Tab;
  const symbol = (params.get("symbol") || "NIFTY").toUpperCase();
  const expiry = params.get("expiry") || "";
  const set = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(patch)) (v === null || v === "" ? next.delete(k) : next.set(k, v));
    setParams(next, { replace: true });
  };
  const syms = useAsync(() => api<{ symbols: string[] }>("/options/symbols"), []);
  const [typed, setTyped] = useState(symbol);
  useEffect(() => setTyped(symbol), [symbol]);
  const commit = () => { const s = typed.trim().toUpperCase(); if (s && s !== symbol) set({ symbol: s, expiry: null, strike: null, strikes: null, legs: null }); };
  return (
    <>
      <PageHeader title="Options Tools" subtitle="Straddle and IV charts, open interest by strike and a strategy builder, on NSE's option data"
        actions={<div className="seg">{TABS.map(([k, l]) => <button key={k} className={k === tab ? "seg-on" : ""} onClick={() => set({ tab: k })}>{l}</button>)}</div>} />
      <div className="row optools-bar">
        <label className="small muted" htmlFor="ot-sym">Symbol</label>
        <input id="ot-sym" list="ot-syms" value={typed} onChange={(e) => setTyped(e.target.value)} onBlur={commit}
          onKeyDown={(e) => e.key === "Enter" && commit()} style={{ width: 130 }} />
        <datalist id="ot-syms">{syms.data?.symbols.map((s) => <option key={s} value={s} />)}</datalist>
        <span className="small muted">Indices and F&O stocks, from NSE. <Link to="/trading/options">Options Radar</Link> reads the same chain.</span>
      </div>
      {tab === "straddle" && <StraddleTab symbol={symbol} expiry={expiry} strike={params.get("strike")} set={set} />}
      {tab === "iv" && <IvTab symbol={symbol} expiry={expiry} set={set} />}
      {tab === "oi" && <OiTab symbol={symbol} expiry={expiry} strikes={params.get("strikes")} set={set} />}
      {tab === "builder" && <BuilderTab symbol={symbol} expiry={expiry} legsRaw={params.get("legs")} set={set} />}
    </>
  );
}

type SetFn = (patch: Record<string, string | null>) => void;

function ExpirySelect({ value, list, set }: { value: string; list: string[]; set: SetFn }) {
  return (
    <select aria-label="Expiry" value={value} onChange={(e) => set({ expiry: e.target.value, strike: null, strikes: null, legs: null })}>
      {list.map((e) => <option key={e} value={e}>{e}</option>)}
    </select>
  );
}

function Tile({ label, value, tone }: { label: string; value: ReactNode; tone?: string }) {
  return <div className="tile"><span className="muted small">{label}</span><b className={tone}>{value}</b></div>;
}

// ---------------------------------------------------------------------- time-series chart (lightweight-charts)
interface Series { label: string; color: string; data: { time: number | string; value: number }[]; scale?: "left" | "right"; dashed?: boolean }

/** The page theme, re-read when the theme button changes it, so canvas charts redraw in the new colours. */
function useThemeAttr(): string {
  const [t, setT] = useState(() => document.documentElement.dataset.theme || "");
  useEffect(() => {
    const mo = new MutationObserver(() => setT(document.documentElement.dataset.theme || ""));
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => mo.disconnect();
  }, []);
  return t;
}

function TimeChart({ series, height = 260, intraday = false }: { series: Series[]; height?: number; intraday?: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  const theme = useThemeAttr();
  useEffect(() => {
    if (!box.current || !series.some((s) => s.data.length)) return;
    const left = series.some((s) => s.scale === "left");
    const c = createChart(box.current, {
      height, width: box.current.clientWidth,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: cssVar("--muted") },
      grid: { vertLines: { visible: false }, horzLines: { color: cssVar("--border") } },
      rightPriceScale: { borderColor: cssVar("--border") }, leftPriceScale: { visible: left, borderColor: cssVar("--border") },
      timeScale: { borderColor: cssVar("--border"), timeVisible: intraday, secondsVisible: false },
    });
    for (const s of series) {
      const ser = c.addSeries(LineSeries, { color: s.color.startsWith("--") ? cssVar(s.color) : s.color, lineWidth: 2, priceScaleId: s.scale || "right", priceLineVisible: false,
        lineStyle: s.dashed ? LineStyle.Dashed : LineStyle.Solid, title: s.label });
      ser.setData(s.data.map((p) => ({ time: p.time as Time, value: p.value })));
    }
    c.timeScale().fitContent();
    const ro = new ResizeObserver(() => box.current && c.applyOptions({ width: box.current.clientWidth }));
    ro.observe(box.current);
    return () => { ro.disconnect(); c.remove(); };
  }, [series, height, intraday, theme]);
  return (
    <div>
      <div ref={box} />
      <div className="row small">{series.map((s) => <span key={s.label}><span style={{ color: s.color.startsWith("--") ? `var(${s.color})` : s.color }}>{s.dashed ? "┅" : "■"}</span> {s.label}{s.scale === "left" ? " (left)" : ""}</span>)}</div>
    </div>
  );
}

// ---------------------------------------------------------------------- straddle
function StraddleTab({ symbol, expiry, strike, set }: { symbol: string; expiry: string; strike: string | null; set: SetFn }) {
  const { data: d, error, loading, reload } = useAsync(() => api<StraddleView>(`/options/tools/straddle?${q({ symbol, expiry, strike })}`), [symbol, expiry, strike]);
  useEffect(() => {
    if (!d?.live) return;
    const t = window.setInterval(reload, 60000);
    return () => window.clearInterval(t);
  }, [d?.live, reload]);
  const intraday = useMemo<Series[]>(() => !d ? [] : [
    { label: "Straddle (call + put)", color: "--accent", data: d.minutes.map((m) => ({ time: m.t, value: m.straddle })) },
    { label: "Implied volatility %", color: "--warn", scale: "left", data: d.minutes.filter((m) => m.iv != null).map((m) => ({ time: m.t, value: m.iv as number })) },
  ], [d]);
  const daily = useMemo<Series[]>(() => !d ? [] : [
    { label: "Straddle at close", color: "--accent", data: d.daily.map((x) => ({ time: x.date, value: x.straddle })) },
    { label: "IV % at close", color: "--warn", scale: "left", data: d.daily.filter((x) => x.iv != null).map((x) => ({ time: x.date, value: x.iv as number })) },
  ], [d]);
  if (loading && !d) return <Loading lines={6}>Fetching the call, the put and the future from NSE (the first time also NSE's daily files)…</Loading>;
  if (!d) return <ErrorNote error={error} />;
  const s = d.summary;
  return (
    <>
      <ErrorNote error={error} />
      {d.errors.length ? <div className="note">Some sources failed: {d.errors.join(" · ")}</div> : null}
      <Card title={<>Straddle · {d.symbol} {d.expiry} · {d.strike.toLocaleString("en-IN")} {d.strike === d.atm ? <Badge tone="info">at the money</Badge> : null}</>}
        actions={<div className="row">
          <ExpirySelect value={d.expiry} list={d.expiries} set={set} />
          <select aria-label="Strike" value={d.strike} onChange={(e) => set({ strike: e.target.value })}>
            {d.strikes.map((k) => <option key={k} value={k}>{k.toLocaleString("en-IN")}{k === d.atm ? " (ATM)" : ""}</option>)}
          </select>
          {d.live ? <Badge tone="good">live · every minute</Badge> : <Badge>session {d.session ?? "—"}</Badge>}
        </div>}>
        {s ? (
          <div className="tiles">
            <Tile label="Straddle now" value={num(s.now, 2)} />
            <Tile label="At the open" value={num(s.open, 2)} />
            <Tile label="Change" value={`${s.chg > 0 ? "+" : ""}${num(s.chg, 2)} (${s.chg_pct ?? "—"}%)`} tone={s.chg > 0 ? "chg-good" : s.chg < 0 ? "chg-bad" : ""} />
            <Tile label="High / low" value={`${num(s.high, 2)} / ${num(s.low, 2)}`} />
            <Tile label="IV now (open)" value={`${s.iv_now ?? "—"}% (${s.iv_open ?? "—"}%)`} />
            <Tile label="NSE ATM IV" value={`${d.nse_atm_iv}%`} />
            <Tile label={`One lot (${d.lot})`} value={rupees(s.now * d.lot)} />
          </div>
        ) : null}
        {d.minutes.length ? <TimeChart series={intraday} intraday /> : <Empty>NSE has no intraday prices for this contract yet.</Empty>}
        <p className="small muted">
          The cost of buying the {d.strike.toLocaleString("en-IN")} call and put together, minute by minute ({d.minutes.length} minutes
          {d.minutes.length ? `, ${hhmm(d.minutes[0].t)}–${hhmm(d.minutes[d.minutes.length - 1].t)}` : ""}). A falling straddle means option sellers are
          being paid as time passes and the market stays calm. IV is solved from the straddle with the radar's Black-Scholes; the spot is the
          {d.future_expiry ? ` ${d.future_expiry}` : ""} future discounted at 7%, so it can differ a little from NSE's own IV.
        </p>
      </Card>
      <Card title={`Last ${d.daily.length} sessions at the close`}>
        {d.daily.length ? (
          <>
            <TimeChart series={daily} height={220} />
            <div className="table-wrap">
              <table>
                <thead><tr><th>Session</th><th className="num">Call</th><th className="num">Put</th><th className="num">Straddle</th><th className="num">Underlying</th><th className="num">IV %</th></tr></thead>
                <tbody>{[...d.daily].reverse().map((x) => (
                  <tr key={x.date}><td>{x.date}</td><td className="num">{num(x.ce, 2)}</td><td className="num">{num(x.pe, 2)}</td><td className="num"><b>{num(x.straddle, 2)}</b></td><td className="num">{num(x.und, 2)}</td><td className="num">{x.iv ?? "—"}</td></tr>
                ))}</tbody>
              </table>
            </div>
          </>
        ) : <Empty>No daily closes for this contract in NSE's files yet.</Empty>}
        <Sources list={d.sources} />
      </Card>
    </>
  );
}

// ---------------------------------------------------------------------- IV
function IvTab({ symbol, expiry, set }: { symbol: string; expiry: string; set: SetFn }) {
  const { data: d, error, loading } = useAsync(() => api<IvView>(`/options/tools/iv?${q({ symbol, expiry })}`), [symbol, expiry]);
  const [both, setBoth] = useState(false);
  const hist = useMemo<Series[]>(() => !d ? [] : [
    { label: "ATM IV % at close", color: "--warn", data: d.history.filter((h) => h.iv != null).map((h) => ({ time: h.date, value: h.iv as number })) },
  ], [d]);
  if (loading && !d) return <Loading lines={6}>Reading NSE's option chains…</Loading>;
  if (!d) return <ErrorNote error={error} />;
  return (
    <>
      <ErrorNote error={error} />
      {d.errors.length ? <div className="note">Some sources failed: {d.errors.join(" · ")}</div> : null}
      <div className="grid grid-2">
        <Card title={<>IV smile · {d.symbol} {d.expiry}</>} actions={<div className="row">
          <ExpirySelect value={d.expiry} list={d.expiries} set={set} />
          <label className="small"><input type="checkbox" checked={both} onChange={(e) => setBoth(e.target.checked)} /> calls and puts</label>
        </div>}>
          {d.smile.length ? <Smile pts={d.smile} spot={d.spot} both={both} /> : <Empty>NSE shows no IV for this expiry.</Empty>}
          <p className="small muted">NSE's implied volatility by strike. The line uses the out-of-the-money side (puts below the spot, calls above),
            whose prices are the most traded. Higher IV on the left (a "skew") means protection against a fall costs more.</p>
        </Card>
        <Card title="Term structure: ATM IV by expiry">
          <Term term={d.term} />
          <p className="small muted">IV of the at-the-money call and put for the next {d.term.length} expiries. Near expiries above later ones
            usually mean an event is priced in.</p>
        </Card>
      </div>
      <Card title={`ATM IV, last ${d.history.length} sessions · ${d.expiry}`}>
        {d.history.length ? <TimeChart series={hist} height={220} /> : <Empty>No daily closes for this expiry in NSE's files yet.</Empty>}
        <p className="small muted">Each session's at-the-money straddle at the close (strike nearest the underlying's close), from NSE's F&O bhavcopy,
          with IV solved by Black-Scholes. Today NSE shows {d.atm_iv}%.</p>
        <Sources list={d.sources} />
      </Card>
    </>
  );
}

function Smile({ pts, spot, both }: { pts: IvView["smile"]; spot: number; both: boolean }) {
  const W = 560, H = 240, L = 40, R = 10, T = 10, B = 28;
  const ivs = pts.flatMap((p) => (both ? [p.ce_iv, p.pe_iv] : [p.otm_iv])).filter((v): v is number => v != null);
  const x = scale(pts[0].strike, pts[pts.length - 1].strike, L, W - R, 0.02);
  const y = scale(Math.min(...ivs), Math.max(...ivs), H - B, T, 0.08);
  const path = (key: "otm_iv" | "ce_iv" | "pe_iv") => pts.filter((p) => p[key] != null).map((p, i) => `${i ? "L" : "M"}${x.f(p.strike).toFixed(1)},${y.f(p[key] as number).toFixed(1)}`).join("");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="optools-svg" role="img" aria-label="IV smile">
      {y.ticks.map((t) => <g key={t}><line x1={L} x2={W - R} y1={y.f(t)} y2={y.f(t)} className="ot-grid" /><text x={L - 4} y={y.f(t) + 4} textAnchor="end" className="ot-tick">{t}</text></g>)}
      {x.ticks.map((t) => <text key={t} x={x.f(t)} y={H - 8} textAnchor="middle" className="ot-tick">{t.toLocaleString("en-IN")}</text>)}
      <line x1={x.f(spot)} x2={x.f(spot)} y1={T} y2={H - B} className="ot-spot" />
      <text x={x.f(spot) + 4} y={T + 10} className="ot-tick">spot {spot.toLocaleString("en-IN")}</text>
      {both ? <>
        <path d={path("ce_iv")} className="ot-line" style={{ stroke: "var(--good)" }} />
        <path d={path("pe_iv")} className="ot-line" style={{ stroke: "var(--bad)" }} />
      </> : <path d={path("otm_iv")} className="ot-line" style={{ stroke: "var(--warn)" }} />}
      {both ? <text x={W - R} y={T + 10} textAnchor="end" className="ot-tick"><tspan style={{ fill: "var(--good)" }}>■ calls</tspan> <tspan style={{ fill: "var(--bad)" }}>■ puts</tspan></text> : null}
    </svg>
  );
}

function Term({ term }: { term: IvView["term"] }) {
  const pts = term.filter((t) => t.atm_iv != null);
  if (!pts.length) return <Empty>No IV for the coming expiries.</Empty>;
  const W = 420, H = 200, L = 36, R = 10, T = 14, B = 34;
  const x = scale(0, pts.length - 1, L + 20, W - R - 20, 0);
  const y = scale(Math.min(...pts.map((p) => p.atm_iv as number)), Math.max(...pts.map((p) => p.atm_iv as number)), H - B, T, 0.25);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="optools-svg" role="img" aria-label="IV term structure">
      {y.ticks.map((t) => <g key={t}><line x1={L} x2={W - R} y1={y.f(t)} y2={y.f(t)} className="ot-grid" /><text x={L - 4} y={y.f(t) + 4} textAnchor="end" className="ot-tick">{t}</text></g>)}
      <path d={pts.map((p, i) => `${i ? "L" : "M"}${x.f(i)},${y.f(p.atm_iv as number)}`).join("")} className="ot-line" style={{ stroke: "var(--accent)" }} />
      {pts.map((p, i) => <g key={p.expiry}>
        <circle cx={x.f(i)} cy={y.f(p.atm_iv as number)} r={4} style={{ fill: "var(--accent)" }} />
        <text x={x.f(i)} y={y.f(p.atm_iv as number) - 8} textAnchor="middle" className="ot-val">{p.atm_iv}</text>
        <text x={x.f(i)} y={H - 18} textAnchor="middle" className="ot-tick">{p.expiry.slice(0, 6)}</text>
        <text x={x.f(i)} y={H - 6} textAnchor="middle" className="ot-tick">{p.dte}d</text>
      </g>)}
    </svg>
  );
}

// ---------------------------------------------------------------------- multi-strike OI
function OiTab({ symbol, expiry, strikes, set }: { symbol: string; expiry: string; strikes: string | null; set: SetFn }) {
  const { data: d, error, loading, reload } = useAsync(() => api<OiView>(`/options/tools/oi?${q({ symbol, expiry, strikes })}`), [symbol, expiry, strikes]);
  const [side, setSide] = useState<"ce" | "pe">("pe");
  useEffect(() => {
    if (!d?.recording.market_open) return;
    const t = window.setInterval(reload, d.recording.every_s * 1000);
    return () => window.clearInterval(t);
  }, [d?.recording.market_open, d?.recording.every_s, reload]);
  const lines = useMemo(() => !d ? [] : d.strikes.map((k, i) => ({ label: k.toLocaleString("en-IN"), color: color(i), values: d.daily.strikes[skey(k)]?.[side] ?? [] })), [d, side]);
  const intra = useMemo<Series[]>(() => !d ? [] : d.strikes.map((k, i) => {
    const vals = oiSince(d.intraday, k, side === "ce" ? 0 : 1);
    return { label: k.toLocaleString("en-IN"), color: color(i), data: d.intraday.flatMap((s, j) => (vals[j] == null ? [] : [{ time: s.t + 19800, value: vals[j] as number }])) };
  }), [d, side]);
  if (loading && !d) return <Loading lines={6}>Reading NSE's option chain and daily files…</Loading>;
  if (!d) return <ErrorNote error={error} />;
  const maxAbs = Math.max(1, ...d.live.flatMap((r) => [Math.abs(r.ce_chg ?? 0), Math.abs(r.pe_chg ?? 0)]));
  return (
    <>
      <ErrorNote error={error} />
      {d.errors.length ? <div className="note">Some sources failed: {d.errors.join(" · ")}</div> : null}
      <Card title={<>Open interest by strike · {d.symbol} {d.expiry}</>} actions={<div className="row">
        <ExpirySelect value={d.expiry} list={d.expiries} set={set} />
        <div className="seg">{([["pe", "Puts"], ["ce", "Calls"]] as const).map(([k, l]) => <button key={k} className={side === k ? "seg-on" : ""} onClick={() => setSide(k)}>{l}</button>)}</div>
      </div>}>
        <div className="optools-chips" aria-label="Strikes">
          {d.all_strikes.map((k) => (
            <button key={k} className={`chip ${d.strikes.includes(k) ? "chip-on" : ""}`} aria-pressed={d.strikes.includes(k)}
              onClick={() => set({ strikes: toggleStrike(d.strikes, k).join(",") })}>{k.toLocaleString("en-IN")}{k === d.atm ? " ·ATM" : ""}</button>
          ))}
        </div>
        <div className="tiles">
          <Tile label="Calls OI (selected)" value={num(d.totals.ce_oi, 0)} />
          <Tile label="Calls change today" value={num(d.totals.ce_chg, 0)} tone={d.totals.ce_chg > 0 ? "chg-bad" : "chg-good"} />
          <Tile label="Puts OI (selected)" value={num(d.totals.pe_oi, 0)} />
          <Tile label="Puts change today" value={num(d.totals.pe_chg, 0)} tone={d.totals.pe_chg > 0 ? "chg-good" : "chg-bad"} />
          <Tile label="Put-call ratio" value={d.totals.pcr ?? "—"} />
        </div>
        <div className="table-wrap">
          <table className="ot-oi">
            <thead><tr><th className="num">Calls change</th><th className="num">Calls OI</th><th className="num">Strike</th><th className="num">Puts OI</th><th>Puts change</th></tr></thead>
            <tbody>{d.live.map((r) => (
              <tr key={r.strike} className={r.strike === d.atm ? "ot-atm" : ""}>
                <td className="num"><div className="ot-bar ot-bar-l"><span style={{ width: `${(Math.abs(r.ce_chg ?? 0) / maxAbs) * 100}%`, background: (r.ce_chg ?? 0) >= 0 ? "var(--bad)" : "var(--muted)" }} /><em>{num(r.ce_chg, 0)}</em></div></td>
                <td className="num">{num(r.ce_oi, 0)}</td>
                <td className="num"><b>{r.strike.toLocaleString("en-IN")}</b></td>
                <td className="num">{num(r.pe_oi, 0)}</td>
                <td><div className="ot-bar"><span style={{ width: `${(Math.abs(r.pe_chg ?? 0) / maxAbs) * 100}%`, background: (r.pe_chg ?? 0) >= 0 ? "var(--good)" : "var(--muted)" }} /><em>{num(r.pe_chg, 0)}</em></div></td>
              </tr>
            ))}</tbody>
          </table>
        </div>
        <p className="small muted">In contracts, from NSE's live chain ({d.timestamp}). New call positions above the price tend to act as a ceiling,
          new put positions below as a floor. Pick up to 12 strikes.</p>
      </Card>
      <div className="grid grid-2">
        <Card title={`${side === "pe" ? "Puts" : "Calls"} OI today, change since the first sample`}>
          {d.intraday.length > 1 ? <TimeChart series={intra} height={240} intraday /> : (
            <Empty>{d.recording.market_open
              ? `Recording: a sample every ${d.recording.every_s / 60} minutes while this page has been opened in the last 30 minutes (${d.recording.samples} so far).`
              : "NSE doesn't publish open interest by strike during the day, so the platform records it: every 3 minutes while the market is open and this page has been opened in the last 30 minutes. The market is closed now."}</Empty>
          )}
        </Card>
        <Card title={`${side === "pe" ? "Puts" : "Calls"} OI, last ${d.daily.dates.length} sessions`}>
          {d.daily.dates.length ? <LinesChart dates={d.daily.dates} lines={lines} height={240} /> : <Empty>No daily figures for this expiry yet.</Empty>}
        </Card>
      </div>
      <Sources list={d.sources} />
    </>
  );
}

// ---------------------------------------------------------------------- strategy builder
function BuilderTab({ symbol, expiry, legsRaw, set }: { symbol: string; expiry: string; legsRaw: string | null; set: SetFn }) {
  const chain = useAsync(() => api<ChainView>(`/options/tools/chain?${q({ symbol, expiry })}`), [symbol, expiry]);
  const c = chain.data;
  const strikes = useMemo(() => c?.rows.map((r) => r.strike) ?? [], [c]);
  const [legs, setLegs] = useState<LegIn[]>(() => parseLegs(legsRaw));
  const [lot, setLot] = useState<string>("");
  const [res, setRes] = useState<{ data: Built | null; error: unknown; busy: boolean }>({ data: null, error: null, busy: false });
  useEffect(() => { if (c && !legs.length) setLegs(template("bull_call", strikes, c.atm)); }, [c]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { const p = legsParam(legs); if (p !== (legsRaw || "")) set({ legs: p || null }); }, [legs]);   // eslint-disable-line react-hooks/exhaustive-deps
  const exp = expiry || c?.expiry || "";
  useEffect(() => {
    if (!c || !legs.length) return;
    let live = true;
    setRes((r) => ({ ...r, busy: true }));
    const t = window.setTimeout(() => {
      api<Built>("/options/tools/builder", { method: "POST", json: { symbol, expiry: exp, lot: lot ? Number(lot) : null, legs } })
        .then((data) => live && setRes({ data, error: null, busy: false }))
        .catch((error) => live && setRes((r) => ({ data: r.data, error, busy: false })));
    }, 350);
    return () => { live = false; window.clearTimeout(t); };
  }, [c, legs, lot, symbol, exp]);
  const upd = (i: number, patch: Partial<LegIn>) => setLegs((ls) => ls.map((l, j) => (j === i ? { ...l, ...patch } : l)));
  if (chain.loading && !c) return <Loading lines={6}>Reading NSE's option chain…</Loading>;
  if (!c) return <ErrorNote error={chain.error} />;
  const b = res.data;
  const quote = (l: LegIn) => {
    const r = c.rows.find((x) => x.strike === l.strike);
    const sd = r ? (l.type === "CE" ? r.ce : r.pe) : null;
    return l.type === "UND" ? c.spot : sd ? (l.action === "BUY" ? sd.ask || sd.ltp : sd.bid || sd.ltp) : null;
  };
  return (
    <>
      <ErrorNote error={chain.error} />
      <Card title={<>Strategy builder · {c.symbol} {c.expiry} · spot {num(c.spot, 2)}</>} actions={<div className="row">
        <ExpirySelect value={c.expiry} list={c.expiries} set={set} />
        <label className="small muted">Lot <input type="number" min={1} value={lot} placeholder={String(c.lot)} onChange={(e) => setLot(e.target.value)} style={{ width: 80 }} aria-label="Lot size" /></label>
      </div>}>
        <div className="row optools-templates">
          <span className="small muted">Start from</span>
          {TEMPLATES.map(([k, l]) => <button key={k} className="chip" onClick={() => setLegs(template(k, strikes, c.atm))}>{l}</button>)}
        </div>
        <div className="table-wrap">
          <table className="ot-legs">
            <thead><tr><th>Buy / sell</th><th>Type</th><th>Strike</th><th className="num">Lots</th><th className="num">Price</th><th className="num">IV</th><th></th></tr></thead>
            <tbody>{legs.map((l, i) => {
              const bl = b?.legs[i];
              return (
                <tr key={i}>
                  <td><div className="seg">{(["BUY", "SELL"] as const).map((a) => <button key={a} className={l.action === a ? "seg-on" : ""} onClick={() => upd(i, { action: a })}>{a === "BUY" ? "Buy" : "Sell"}</button>)}</div></td>
                  <td><select aria-label={`Leg ${i + 1} type`} value={l.type} onChange={(e) => upd(i, { type: e.target.value as LegIn["type"], strike: e.target.value === "UND" ? null : l.strike ?? c.atm })}>
                    <option value="CE">Call</option><option value="PE">Put</option><option value="UND">{c.symbol} itself</option></select></td>
                  <td>{l.type === "UND" ? <span className="muted small">at spot</span> : (
                    <select aria-label={`Leg ${i + 1} strike`} value={l.strike ?? ""} onChange={(e) => upd(i, { strike: Number(e.target.value) })}>
                      {strikes.map((k) => <option key={k} value={k}>{k.toLocaleString("en-IN")}{k === c.atm ? " (ATM)" : ""}</option>)}
                    </select>)}</td>
                  <td className="num"><input type="number" min={1} max={100} value={l.lots} onChange={(e) => upd(i, { lots: Math.max(1, Math.min(100, Number(e.target.value) || 1)) })} style={{ width: 64 }} aria-label={`Leg ${i + 1} lots`} /></td>
                  <td className="num">{num(bl?.price ?? quote(l), 2)}<div className="small muted">{bl?.price_from ?? ""}</div></td>
                  <td className="num">{bl?.iv ?? "—"}</td>
                  <td><button className="btn-link" onClick={() => setLegs((ls) => ls.filter((_, j) => j !== i))} aria-label={`Remove leg ${i + 1}`}>✕</button></td>
                </tr>
              );
            })}</tbody>
          </table>
        </div>
        <div className="row">
          <button disabled={legs.length >= 8} onClick={() => setLegs((ls) => [...ls, { action: "BUY", type: "CE", strike: c.atm, lots: 1 }])}>＋ Add leg</button>
          <span className="small muted">Lot {b?.lot ?? c.lot} · {b?.lot_source ?? c.lot_source}. Buys are priced at the ask, sells at the bid.</span>
        </div>
      </Card>
      <ErrorNote error={res.error} />
      {b && (
        <Card title={<>Result {res.busy ? <span className="muted small">updating…</span> : null}</>}>
          <div className="tiles">
            <Tile label={b.premium_kind === "credit" ? "Premium received" : "Premium paid"} value={rupees(Math.abs(b.premium))} tone={b.premium_kind === "credit" ? "chg-good" : ""} />
            <Tile label="Max profit" value={b.max_profit_note ?? rupees(b.max_profit)} tone="chg-good" />
            <Tile label={b.max_loss_at_zero ? `Max loss (if ${b.symbol} fell to 0)` : "Max loss"} value={b.max_loss_note ?? rupees(b.max_loss)} tone="chg-bad" />
            <Tile label="Breakevens" value={b.breakevens.length ? b.breakevens.map((x) => x.toLocaleString("en-IN")).join(" · ") : "none"} />
            <Tile label="Chance of profit" value={b.pop == null ? "—" : `${b.pop}%`} />
            <Tile label="Reward / risk" value={b.reward_risk ?? "—"} />
          </div>
          <Payoff b={b} />
          <div className="tiles">
            <Tile label="Delta (shares)" value={num(b.greeks.delta, 2)} />
            <Tile label="Theta (₹ a day)" value={num(b.greeks.theta, 0)} tone={b.greeks.theta >= 0 ? "chg-good" : "chg-bad"} />
            <Tile label="Vega (₹ per IV point)" value={num(b.greeks.vega, 0)} />
            <Tile label="Gamma" value={num(b.greeks.gamma, 4)} />
            <Tile label="P&L if closed now" value={rupees(b.pnl_now)} tone={b.pnl_now >= 0 ? "chg-good" : "chg-bad"} />
          </div>
          <p className="small muted">Chance of profit uses the radar's expected move (±{b.em_pct}% to expiry, from the at-the-money straddle), so it
            matches the Options Radar's cards. {b.notes.join(" ")} Nothing is placed: this platform does not send orders.</p>
          <Sources list={b.sources} />
        </Card>
      )}
    </>
  );
}

function Payoff({ b }: { b: Built }) {
  const W = 760, H = 280, L = 64, R = 12, T = 12, B = 30;
  const xs = b.curve.map((p) => p.s), ys = b.curve.flatMap((p) => [p.expiry, p.today]);
  const x = scale(Math.min(...xs), Math.max(...xs), L, W - R, 0);
  const y = scale(Math.min(...ys, 0), Math.max(...ys, 0), H - B, T, 0.08);
  const line = (k: "expiry" | "today") => b.curve.map((p, i) => `${i ? "L" : "M"}${x.f(p.s).toFixed(1)},${y.f(p[k]).toFixed(1)}`).join("");
  const z = y.f(0);
  const area = `M${x.f(xs[0])},${z}` + b.curve.map((p) => `L${x.f(p.s).toFixed(1)},${y.f(p.expiry).toFixed(1)}`).join("") + `L${x.f(xs[xs.length - 1])},${z}Z`;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="optools-svg ot-payoff" role="img" aria-label="Payoff chart">
      <defs>
        <clipPath id="ot-above"><rect x={L} y={T} width={W - L - R} height={Math.max(0, z - T)} /></clipPath>
        <clipPath id="ot-below"><rect x={L} y={z} width={W - L - R} height={Math.max(0, H - B - z)} /></clipPath>
      </defs>
      {y.ticks.map((t) => <g key={t}><line x1={L} x2={W - R} y1={y.f(t)} y2={y.f(t)} className="ot-grid" /><text x={L - 4} y={y.f(t) + 4} textAnchor="end" className="ot-tick">{rupees(t)}</text></g>)}
      {x.ticks.map((t) => <text key={t} x={x.f(t)} y={H - 10} textAnchor="middle" className="ot-tick">{t.toLocaleString("en-IN")}</text>)}
      <path d={area} clipPath="url(#ot-above)" style={{ fill: "var(--good-bg)" }} />
      <path d={area} clipPath="url(#ot-below)" style={{ fill: "var(--bad-bg)" }} />
      <line x1={L} x2={W - R} y1={z} y2={z} className="ot-zero" />
      <path d={line("today")} className="ot-line ot-dash" style={{ stroke: "var(--accent)" }} />
      <path d={line("expiry")} className="ot-line" style={{ stroke: "var(--text)" }} />
      <line x1={x.f(b.spot)} x2={x.f(b.spot)} y1={T} y2={H - B} className="ot-spot" />
      <text x={x.f(b.spot) + 4} y={T + 10} className="ot-tick">spot {b.spot.toLocaleString("en-IN")}</text>
      {b.breakevens.filter((v) => v >= xs[0] && v <= xs[xs.length - 1]).map((v) => <g key={v}>
        <circle cx={x.f(v)} cy={z} r={4} style={{ fill: "var(--warn)" }} />
        <text x={x.f(v)} y={z - 8} textAnchor="middle" className="ot-val">{v.toLocaleString("en-IN")}</text>
      </g>)}
      <text x={W - R} y={T + 10} textAnchor="end" className="ot-tick"><tspan style={{ fill: "var(--text)" }}>━ at expiry</tspan>  <tspan style={{ fill: "var(--accent)" }}>┅ today</tspan></text>
    </svg>
  );
}

