// Spike radar and screeners (Phase 12): types and the pure filter / sort helpers the pages use (unit-tested).

export type Kind = "move" | "day" | "volume" | "breakout" | "oi";
export interface Spike { kind: Kind; dir: string; value: number; text: string }
export interface BoardRow {
  sym: string; name: string; ltp: number | null; pct: number | null; m5: number | null; volume: number; rvol: number | null;
  hi20: number | null; lo20: number | null; high52: number | null; low52: number | null; breakout: string | null;
  oi_pct: number | null; oi_15m: number | null; spikes: Spike[];
}
export interface SpikeEvent { ts: number; sym: string; name: string; kind: Kind; label: string; dir: string; value: number; text: string; ltp: number | null; pct: number | null }

export const KIND_TONE: Record<Kind, "good" | "bad" | "warn" | "info" | "neutral"> = {
  move: "warn", day: "info", volume: "neutral", breakout: "good", oi: "info",
};
/** Up moves green, down moves red; OI and volume by the price's direction. */
export const spikeTone = (s: { kind: Kind; dir: string }): "good" | "bad" | "warn" | "info" =>
  s.dir === "up" ? "good" : s.dir === "down" ? "bad" : "info";

export function pickBoard(rows: BoardRow[], o: { kind: Kind | "all"; only: boolean; q: string }): BoardRow[] {
  const q = o.q.trim().toUpperCase();
  return rows.filter((r) => (!o.only || r.spikes.length > 0)
    && (o.kind === "all" || r.spikes.some((s) => s.kind === o.kind))
    && (!q || r.sym.includes(q) || r.name.toUpperCase().includes(q)));
}

/** Newest events first, merged with live pushes without duplicates (same stock, kind, direction and time). */
export function mergeEvents(have: SpikeEvent[], add: SpikeEvent[], max = 300): SpikeEvent[] {
  const seen = new Set<string>();
  return [...add, ...have]
    .filter((e) => { const k = `${e.sym}|${e.kind}|${e.dir}|${e.ts}`; if (seen.has(k)) return false; seen.add(k); return true; })
    .sort((a, b) => b.ts - a.ts)
    .slice(0, max);
}

// ---------------------------------------------------------------------- screeners
export interface RsiRow { sym: string; name: string; ltp: number | null; pct: number | null; rsi: number | null; rsi_prev: number | null; zone: string | null; cross: string | null; hv20: number | null }
export type RsiView = "all" | "overbought" | "oversold" | "crossed";
export function pickRsi(rows: RsiRow[], view: RsiView, q: string): RsiRow[] {
  const s = q.trim().toUpperCase();
  const keep = rows.filter((r) => (view === "all" || (view === "crossed" ? !!r.cross : r.zone === view))
    && (!s || r.sym.includes(s) || r.name.toUpperCase().includes(s)));
  return view === "oversold" ? [...keep].sort((a, b) => (a.rsi ?? 101) - (b.rsi ?? 101)) : keep;
}

export interface IvRow { sym: string; spot: number | null; atm_iv: number | null; hv20: number | null; iv_hv: number | null; iv_pctl: number | null; days: number; pcr: number | null; em_pct: number | null; dte: number | null; expiry: string | null; view: string | null }
export type IvSort = "atm_iv" | "iv_hv" | "iv_pctl" | "pcr";
export function sortIv(rows: IvRow[], by: IvSort, q: string): IvRow[] {
  const s = q.trim().toUpperCase();
  return rows.filter((r) => !s || r.sym.includes(s)).sort((a, b) => (b[by] ?? -1) - (a[by] ?? -1));
}

export interface BasisRow {
  sym: string; kind: "stock" | "index"; when: "live" | "close"; expiry: string; fut: number | null; underlying: number | null;
  basis: number | null; basis_pct: number | null; ann_pct: number | null; dte: number | null;
  next: { expiry: string; close: number | null; basis_pct: number | null; ann_pct: number | null }[];
  fut_oi: number; fut_oi_chg: number; fut_oi_pct: number | null;
}
export type BasisView = "premium" | "discount" | "indices";
export function pickBasis(rows: BasisRow[], view: BasisView, q: string): BasisRow[] {
  const s = q.trim().toUpperCase();
  const keep = rows.filter((r) => (view === "indices" ? r.kind === "index" : r.kind === "stock")
    && (!s || r.sym.includes(s)));
  return view === "discount" ? [...keep].sort((a, b) => (a.ann_pct ?? 1e9) - (b.ann_pct ?? 1e9)) : keep;
}

/** RSI as a position on a 0–100 track, with the 30 / 70 bands. */
export const rsiLeft = (v: number | null): number => (v == null ? 0 : Math.max(0, Math.min(100, v)));
