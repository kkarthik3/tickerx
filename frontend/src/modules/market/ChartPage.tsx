// Candlestick chart for any stock or index, with a live quote header.
// Candles come from the active provider (persisted to the Parquet bar store); the header updates
// from the shared quote feed. Times are shown in IST.
// Phase 3 overlays: market-intelligence-terminal's no-repaint SMC engine (order blocks, FVGs, BOS/CHoCH
// markers, levels) or market-lab's session read (OB/FVG, PDH/PDL, opening range, VWAP), plus the
// multi-timeframe view.
// Phase 6 layers: market-lab strategy trades (entries, exits, the open trade's stop and target) and a PyneCore
// indicator's plots.
import {
  CandlestickSeries, ColorType, HistogramSeries, LineSeries, LineStyle, createChart, createSeriesMarkers,
  type IChartApi, type SeriesMarker, type Time, type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../../api/client";
import { type CandleSeries, TIMEFRAMES, fmtPct, fmtPrice, statusTone, toneOf, useQuotes } from "../../api/market";
import { Badge, Card, ErrorNote, PageHeader, fmtTime } from "../../components/ui";
import { ZonesPrimitive, type Zone, cssVar } from "../markets/shared";
import SymbolSearch from "./SymbolSearch";
import { AnalysisPanel, type LabRead, type MitSmc, type Mtf, MtfPanel } from "./Overlays";
import { useStrategyLayers } from "../strategies/ChartLayers";
import { LINE_COLORS } from "../strategies/common";
import { Flash, Loading } from "../../components/fx";

const IST = 19800;
type Overlay = "off" | "mit" | "lab";

export default function ChartPage() {
  const [params, setParams] = useSearchParams();
  const symbol = params.get("symbol") || "NIFTY 50";
  const tf = params.get("tf") || "1d";
  const box = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const [series, setSeries] = useState<CandleSeries | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);
  const quote = useQuotes([symbol])[symbol];
  const overlay = (params.get("smc") || "mit") as Overlay;
  const [smc, setSmc] = useState<MitSmc | null>(null);
  const [lab, setLab] = useState<LabRead | null>(null);
  const [mtf, setMtf] = useState<Mtf | null>(null);
  const [ovError, setOvError] = useState<unknown>(null);
  const strat = useStrategyLayers(symbol, tf);
  const { trades, pyne, pyneMeta } = strat.layers;

  useEffect(() => {
    let cancelled = false;
    setSmc(null); setLab(null); setOvError(null);
    if (overlay === "off") return;
    const q = `/analytics/smc/${encodeURIComponent(symbol)}?tf=${tf}&bars=600&engine=${overlay}`;
    api<MitSmc | LabRead>(q)
      .then((r) => { if (cancelled) return; if (overlay === "mit") setSmc(r as MitSmc); else setLab(r as LabRead); })
      .catch((e) => !cancelled && setOvError(e));
    return () => { cancelled = true; };
  }, [symbol, tf, overlay]);

  useEffect(() => {
    let cancelled = false;
    setMtf(null);
    api<Mtf>(`/analytics/mtf/${encodeURIComponent(symbol)}`).then((m) => !cancelled && setMtf(m)).catch(() => undefined);
    return () => { cancelled = true; };
  }, [symbol]);

  // with strategy trades or a PyneCore indicator on, load the history they cover (up to 3000 bars)
  const nBars = params.get("trades") || params.get("pyne") ? 3000 : 600;
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    api<CandleSeries>(`/market/candles/${encodeURIComponent(symbol)}?tf=${tf}&bars=${nBars}`)
      .then((s) => !cancelled && setSeries(s))
      .catch((e) => { if (!cancelled) { setError(e); setSeries(null); } })
      .finally(() => !cancelled && setLoading(false));
    return () => { cancelled = true; };
  }, [symbol, tf, nBars]);

  useEffect(() => {
    if (!box.current || !series) return;
    const c = createChart(box.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: cssVar("--muted") },
      grid: { vertLines: { color: cssVar("--border") }, horzLines: { color: cssVar("--border") } },
      timeScale: { timeVisible: !["1d", "1w", "1M"].includes(series.tf), secondsVisible: false },
      rightPriceScale: { borderColor: cssVar("--border") },
    });
    const up = cssVar("--good"), down = cssVar("--bad");
    const candles = c.addSeries(CandlestickSeries, { upColor: up, downColor: down, borderVisible: false, wickUpColor: up, wickDownColor: down });
    const vol = c.addSeries(HistogramSeries, { priceScaleId: "vol", priceFormat: { type: "volume" }, priceLineVisible: false, lastValueVisible: false });
    c.priceScale("vol").applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
    candles.setData(series.bars.map((b) => ({ time: (b.time + IST) as UTCTimestamp, open: b.open, high: b.high, low: b.low, close: b.close })));
    vol.setData(series.bars.map((b) => ({ time: (b.time + IST) as UTCTimestamp, value: b.volume,
      color: b.close >= b.open ? `${up}66` : `${down}66` })));
    // overlays
    const zones: Zone[] = [];
    const markers: SeriesMarker<Time>[] = [];
    const t = (x: number) => (x + IST) as UTCTimestamp;
    const bull = `${up}22`, bear = `${down}22`;
    if (smc) {
      for (const z of smc.chart_zones) {
        if (z.status === "invalidated") continue;
        zones.push({ top: z.top, bottom: z.bottom, start: z.start_time, end: z.end_time,
          color: z.direction === "bullish" ? bull : bear, label: z.label });
      }
      for (const m of smc.chart_markers) {
        markers.push({ time: t(m.time), position: m.position === "above" ? "aboveBar" : "belowBar", color: m.color,
          shape: m.position === "above" ? "arrowDown" : "arrowUp", text: m.text });
      }
      for (const l of smc.levels.slice(0, 6)) {
        candles.createPriceLine({ price: l.price, color: cssVar("--muted"), lineStyle: LineStyle.Dotted, lineWidth: 1,
          axisLabelVisible: false, title: `${l.type} ×${l.touches}` });
      }
    }
    const read = lab?.read;
    if (read) {
      for (const z of read.chart.obs) zones.push({ top: z.hi, bottom: z.lo, start: z.time, end: z.end, color: z.dir > 0 ? bull : bear, label: z.dir > 0 ? "Bull OB" : "Bear OB" });
      for (const z of read.chart.fvgs) zones.push({ top: z.hi, bottom: z.lo, start: z.time, end: null, color: z.dir > 0 ? `${up}14` : `${down}14`, label: "FVG" });
      for (const e of read.chart.events) {
        const isUp = e.dir === "bull";
        markers.push({ time: t(e.time), position: isUp ? "belowBar" : "aboveBar", color: isUp ? up : down, shape: isUp ? "arrowUp" : "arrowDown", text: e.type });
      }
      const liq = read.liquidity;
      for (const [k, v] of [["PDH", liq.pdh], ["PDL", liq.pdl], ["PDC", liq.pdc], ["OR high", liq.or_hi], ["OR low", liq.or_lo]] as const) {
        if (v) candles.createPriceLine({ price: v, color: cssVar("--muted"), lineStyle: LineStyle.Dashed, lineWidth: 1, axisLabelVisible: true, title: k });
      }
      if (read.chart.vwap.length) {
        const vw = c.addSeries(LineSeries, { color: cssVar("--info"), lineWidth: 1, priceLineVisible: false, lastValueVisible: false, title: "VWAP" });
        vw.setData(read.chart.vwap.map((p) => ({ time: t(p.time), value: p.value })));
      }
    }
    // strategy trades: entry arrows, exit dots with the result in R, and the live trade's stop / target
    if (trades?.trades?.length) {
      const first = series.bars[0]?.time ?? 0;
      for (const x of trades.trades) {
        if (x.t_in < first) continue;
        const long = x.side > 0;
        markers.push({ time: t(x.t_in), position: long ? "belowBar" : "aboveBar", color: long ? up : down,
          shape: long ? "arrowUp" : "arrowDown", text: x.status === "SIGNAL" ? "signal" : long ? "buy" : "sell" });
        if (x.t_out && x.R != null) markers.push({ time: t(x.t_out), position: long ? "aboveBar" : "belowBar",
          color: x.R >= 0 ? up : down, shape: "circle", text: `${x.R >= 0 ? "+" : ""}${x.R.toFixed(1)}R` });
      }
      const live = [...trades.trades].reverse().find((x) => x.status === "OPEN" || x.status === "SIGNAL");
      if (live) {
        candles.createPriceLine({ price: live.stop, color: down, lineStyle: LineStyle.Dashed, lineWidth: 1, axisLabelVisible: true, title: "stop" });
        if (live.target) candles.createPriceLine({ price: live.target, color: up, lineStyle: LineStyle.Dashed, lineWidth: 1, axisLabelVisible: true, title: "target" });
      }
    }
    // PyneCore indicator plots: on the price scale when the script draws on price, else in a lower pane scale
    if (pyne?.plot) {
      const over = pyneMeta?.overlay ?? true;
      if (!over) c.priceScale("pyne").applyOptions({ scaleMargins: { top: 0.72, bottom: 0.02 } });
      Object.entries(pyne.plot.series).slice(0, 6).forEach(([name, vals], i) => {
        const ls = c.addSeries(LineSeries, { color: cssVar(LINE_COLORS[i % LINE_COLORS.length]), lineWidth: 1, priceLineVisible: false,
          lastValueVisible: false, title: name, ...(over ? {} : { priceScaleId: "pyne" }) });
        const pts: { time: UTCTimestamp; value: number }[] = [];
        pyne.plot.time.forEach((tm, k) => { const v = vals[k]; if (tm != null && v != null) pts.push({ time: t(tm), value: v }); });
        ls.setData(pts);
      });
    }
    if (zones.length) candles.attachPrimitive(new ZonesPrimitive(zones));
    if (markers.length) createSeriesMarkers(candles, markers.sort((a, b) => (a.time as number) - (b.time as number)));
    c.timeScale().fitContent();
    chart.current = c;
    return () => { c.remove(); chart.current = null; };
  }, [series, smc, lab, trades, pyne, pyneMeta]);

  const set = (k: string, v: string) => { const p = new URLSearchParams(params); p.set(k, v); setParams(p); };
  const last = series?.bars.at(-1);

  return (
    <>
      <PageHeader
        title={symbol}
        subtitle={series ? <>Candles from <b>{series.source}</b> · <Badge tone={statusTone(series.mode)}>{series.mode}</Badge></> : "Price chart"}
        actions={<SymbolSearch onPick={(s) => set("symbol", s.key)} />}
      />
      <div className="quote-strip">
        <span className="quote-big"><Flash value={quote?.ltp ?? last?.close}>{fmtPrice(quote?.ltp ?? last?.close)}</Flash></span>
        {quote && <span className={`chg-${toneOf(quote.change_pct)}`}>{quote.change >= 0 ? "+" : ""}{fmtPrice(quote.change)} ({fmtPct(quote.change_pct)})</span>}
        {quote && <Badge tone={statusTone(quote.status)}>{quote.status}</Badge>}
        {quote && <span className="muted">prev {fmtPrice(quote.prev_close)} · {quote.source} · {fmtTime(quote.exchange_ts ?? quote.received_ts)}</span>}
        <div className="spacer" />
        <div className="seg" title="Smart-money overlay">
          {([["off", "No overlay"], ["mit", "SMC (MIT)"], ["lab", "Session read (lab)"]] as const).map(([k, l]) => (
            <button key={k} className={k === overlay ? "seg-on" : ""} onClick={() => set("smc", k)}>{l}</button>
          ))}
        </div>
        <div className="seg">
          {TIMEFRAMES.map((t) => (
            <button key={t} className={t === tf ? "seg-on" : ""} onClick={() => set("tf", t)}>{t}</button>
          ))}
        </div>
      </div>
      <div className="quote-strip">{strat.controls}</div>
      <Card>
        <ErrorNote error={error} />
        {loading && !series && <Loading lines={6}>Loading candles…</Loading>}
        <div ref={box} className="chart-box" />
        {series && <div className="muted small">{series.bars.length} bars · last {fmtTime(last?.time)} IST
          {smc && <> · SMC trend <b>{smc.trend}</b> (no-repaint: zones and breaks appear only once confirmed)</>}
          {lab?.error && <> · session read: {lab.error}</>}</div>}
        <ErrorNote error={ovError} />
      </Card>
      {strat.panel}
      <div className="grid grid-2">
        <AnalysisPanel smc={smc} lab={lab} />
        <MtfPanel mtf={mtf} />
      </div>
    </>
  );
}
