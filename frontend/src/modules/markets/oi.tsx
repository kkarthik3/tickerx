// Shared by Pulse and OI Flow (Phase 11): build-up classes, their colours, and the OI Flow table's filter and sort.
import { Badge } from "../../components/ui";

export type Cls = "Long Buildup" | "Short Buildup" | "Short Covering" | "Long Unwinding" | "—";
export const CLASSES: Cls[] = ["Long Buildup", "Short Covering", "Short Buildup", "Long Unwinding", "—"];
export const CLS_TONE: Record<Cls, "good" | "info" | "bad" | "warn" | "neutral"> = {
  "Long Buildup": "good", "Short Covering": "info", "Short Buildup": "bad", "Long Unwinding": "warn", "—": "neutral",
};
export const CLS_WHAT: Record<Cls, string> = {
  "Long Buildup": "price up, OI up: new buying",
  "Short Covering": "price up, OI down: shorts closing",
  "Short Buildup": "price down, OI up: new selling",
  "Long Unwinding": "price down, OI down: longs closing",
  "—": "OI change under 2%: no clear build-up",
};
export const CLS_COLOR: Record<Cls, string> = {
  "Long Buildup": "var(--good)", "Short Covering": "var(--info)", "Short Buildup": "var(--bad)", "Long Unwinding": "var(--warn)", "—": "var(--muted)",
};

export interface OiRow {
  sym: string; name: string; kind: "stock" | "index"; ltp: number | null; pct: number | null;
  oi: number; prev_oi: number; oi_chg: number; oi_pct: number | null; cls: Cls;
  volume: number | null; fut_value_cr: number | null; opt_value_cr: number | null; value_cr: number | null;
}
export interface OiSummary { counts: Record<Cls, number>; stocks: number; bullish: number; bearish: number; lean: number | null }

export function ClsBadge({ cls }: { cls: Cls }) {
  return <span title={CLS_WHAT[cls]} className="nowrap"><Badge tone={CLS_TONE[cls]}>{cls === "—" ? "no build-up" : cls}</Badge></span>;
}

export type OiSort = "oi_pct" | "pct" | "oi_chg" | "value";
export const SORTS: { k: OiSort; label: string }[] = [
  { k: "oi_pct", label: "OI change %" }, { k: "pct", label: "Price change %" },
  { k: "oi_chg", label: "OI change (contracts)" }, { k: "value", label: "F&O value" },
];

const sortKey = (r: OiRow, s: OiSort): number =>
  s === "oi_pct" ? Math.abs(r.oi_pct ?? 0) : s === "pct" ? Math.abs(r.pct ?? 0) : s === "oi_chg" ? Math.abs(r.oi_chg) : (r.fut_value_cr ?? 0) + (r.opt_value_cr ?? 0);

/** Stocks matching the class and search, biggest first by the chosen measure (size of the move, either way). */
export function pickRows(rows: OiRow[], o: { cls: Cls | "all"; q: string; sort: OiSort }): OiRow[] {
  const q = o.q.trim().toUpperCase();
  return rows
    .filter((r) => r.kind === "stock" && (o.cls === "all" || r.cls === o.cls)
      && (!q || r.sym.includes(q) || r.name.toUpperCase().includes(q)))
    .sort((a, b) => sortKey(b, o.sort) - sortKey(a, o.sort) || a.sym.localeCompare(b.sym));
}

/** Mood score (0–100) → tone and the gauge needle's angle (−90° at 0, +90° at 100). */
export const moodTone = (s: number | null | undefined): "good" | "bad" | "warn" | "neutral" =>
  s == null ? "neutral" : s >= 60 ? "good" : s < 40 ? "bad" : "warn";
export const needleDeg = (s: number | null | undefined): number => (s == null ? 0 : (Math.max(0, Math.min(100, s)) - 50) * 1.8);

/** A −1…+1 reading as a bar from the centre: left edge and width, in percent of the track. */
export function centreBar(v: number | null | undefined): { left: number; width: number } {
  if (v == null) return { left: 50, width: 0 };
  const x = Math.max(-1, Math.min(1, v)) * 50;
  return x >= 0 ? { left: 50, width: x } : { left: 50 + x, width: -x };
}
