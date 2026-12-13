// Helpers shared by the Phase 3 pages: percentage cells, a small multi-line chart, job polling,
// and a series primitive that draws SMC zones (order blocks, fair-value gaps) as boxes.
import {
  ColorType, LineSeries, createChart,
  type IChartApi, type ISeriesApi, type ISeriesPrimitive, type SeriesType, type Time, type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import { fmtPct, toneOf } from "../../api/market";

export const IST = 19800;

export function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#888";
}

export function Pct({ v, digits = 2 }: { v: number | null | undefined; digits?: number }) {
  if (v === null || v === undefined) return <span className="muted">—</span>;
  return <span className={`chg-${toneOf(v)}`}>{v > 0 ? "+" : ""}{v.toFixed(digits)}%</span>;
}

export const num = (v: number | null | undefined, d = 2) =>
  v === null || v === undefined ? "—" : v.toLocaleString("en-IN", { maximumFractionDigits: d });

export const crore = (v: number | null | undefined) =>
  v === null || v === undefined ? "—" : `₹${(v / 1e7).toLocaleString("en-IN", { maximumFractionDigits: 0 })} cr`;

export { fmtPct };

// ---------------------------------------------------------------------- background jobs
export interface JobView<R = unknown> {
  id: string;
  name: string;
  label: string;
  state: "running" | "done" | "error" | "cancelled";
  progress: { done: number; total: number; what: string } | null;
  error: string | null;
  result: R | null;
}

/** Poll a background job until it finishes. */
export function useJob<R>(id: string | null): JobView<R> | null {
  const [job, setJob] = useState<JobView<R> | null>(null);
  useEffect(() => {
    if (!id) { setJob(null); return; }
    let stop = false;
    const tick = async () => {
      try {
        const j = await api<JobView<R>>(`/jobs/${id}`);
        if (stop) return;
        setJob(j);
        if (j.state === "running") window.setTimeout(tick, 1000);
      } catch { if (!stop) window.setTimeout(tick, 3000); }
    };
    void tick();
    return () => { stop = true; };
  }, [id]);
  return job;
}

// ---------------------------------------------------------------------- lines (rebased performance charts)
export interface Line { label: string; values: (number | null)[]; color: string }

export function LinesChart({ dates, lines, height = 220 }: { dates: string[]; lines: Line[]; height?: number }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!box.current || !dates.length) return;
    const c = createChart(box.current, {
      height,
      autoSize: false,
      width: box.current.clientWidth,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: cssVar("--muted") },
      grid: { vertLines: { visible: false }, horzLines: { color: cssVar("--border") } },
      rightPriceScale: { borderColor: cssVar("--border") },
      timeScale: { borderColor: cssVar("--border") },
    });
    for (const l of lines) {
      const s = c.addSeries(LineSeries, { color: l.color, lineWidth: 2, priceLineVisible: false, lastValueVisible: true, title: l.label });
      s.setData(dates.flatMap((d, i) => (l.values[i] === null || l.values[i] === undefined ? [] : [{ time: d as Time, value: l.values[i] as number }])));
    }
    c.timeScale().fitContent();
    const ro = new ResizeObserver(() => box.current && c.applyOptions({ width: box.current.clientWidth }));
    ro.observe(box.current);
    return () => { ro.disconnect(); c.remove(); };
  }, [dates, lines, height]);
  return (
    <div>
      <div ref={box} />
      <div className="row small">
        {lines.map((l) => <span key={l.label}><span style={{ color: l.color }}>■</span> {l.label}</span>)}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------- SMC zones as boxes
export interface Zone { top: number; bottom: number; start: number; end: number | null; color: string; label?: string }

/** Draws rectangles from `start` (bar time, UTC epoch secs) to `end` (or the right edge). */
export class ZonesPrimitive implements ISeriesPrimitive<Time> {
  private chart: IChartApi | null = null;
  private series: ISeriesApi<SeriesType> | null = null;
  private request: (() => void) | null = null;
  constructor(private zones: Zone[]) {}

  attached(p: { chart: IChartApi; series: ISeriesApi<SeriesType>; requestUpdate: () => void }) {
    this.chart = p.chart;
    this.series = p.series;
    this.request = p.requestUpdate;
  }

  detached() { this.chart = null; this.series = null; }

  setZones(z: Zone[]) { this.zones = z; this.request?.(); }

  paneViews() {
    const self = this;
    return [{
      zOrder: () => "bottom" as const,
      renderer: () => ({
        draw: (target: { useBitmapCoordinateSpace: (f: (s: { context: CanvasRenderingContext2D; bitmapSize: { width: number }; horizontalPixelRatio: number; verticalPixelRatio: number }) => void) => void }) => {
          const chart = self.chart, series = self.series;
          if (!chart || !series) return;
          target.useBitmapCoordinateSpace(({ context: ctx, bitmapSize, horizontalPixelRatio: hr, verticalPixelRatio: vr }) => {
            for (const z of self.zones) {
              const x1 = chart.timeScale().timeToCoordinate((z.start + IST) as UTCTimestamp);
              const x2 = z.end ? chart.timeScale().timeToCoordinate((z.end + IST) as UTCTimestamp) : null;
              const y1 = series.priceToCoordinate(z.top), y2 = series.priceToCoordinate(z.bottom);
              if (y1 === null || y2 === null) continue;
              const left = x1 === null ? 0 : x1 * hr;
              const right = x2 === null ? bitmapSize.width : x2 * hr;
              if (right <= left) continue;
              ctx.fillStyle = z.color;
              ctx.fillRect(left, Math.min(y1, y2) * vr, right - left, Math.max(1, Math.abs(y2 - y1) * vr));
              if (z.label) {
                ctx.fillStyle = cssVar("--muted");
                ctx.font = `${11 * vr}px system-ui, sans-serif`;
                ctx.fillText(z.label, left + 4 * hr, Math.min(y1, y2) * vr + 12 * vr);
              }
            }
          });
        },
      }),
    }];
  }
}
