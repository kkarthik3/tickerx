// Options tools (Phase 13): types and pure helpers (tested in __tests__/phase13.test.ts).

export type Side = "CE" | "PE" | "UND";
export interface LegIn { action: "BUY" | "SELL"; type: Side; strike: number | null; lots: number; price?: number | null }
export interface Src { name: string; url: string; fetched_at?: string }

export interface Minute { t: number; ce: number; pe: number; straddle: number; fut: number | null; spot: number | null; iv: number | null }
export interface DailyStraddle { date: string; ce: number; pe: number; straddle: number; und: number; iv: number | null }
export interface StraddleView {
  symbol: string; expiry: string; expiries: string[]; dte: number; strike: number; atm: number; strikes: number[]; spot: number;
  future_expiry: string | null; session: string | null; live: boolean; minutes: Minute[]; daily: DailyStraddle[]; nse_atm_iv: number;
  summary: { open: number; now: number; high: number; low: number; chg: number; chg_pct: number | null; iv_open: number | null; iv_now: number | null } | null;
  lot: number; lot_source: string; errors: string[]; sources: Src[];
}
export interface SmilePt { strike: number; ce_iv: number | null; pe_iv: number | null; otm_iv: number | null }
export interface IvView {
  symbol: string; expiry: string; expiries: string[]; dte: number; spot: number; atm: number; atm_iv: number; timestamp: string;
  smile: SmilePt[]; term: { expiry: string; dte: number; strike: number; atm_iv: number | null }[];
  history: { date: string; strike: number; und: number; straddle: number; iv: number | null }[]; errors: string[]; sources: Src[];
}
export interface OiLive { strike: number; ce_oi: number | null; ce_chg: number | null; ce_ltp: number | null; pe_oi: number | null; pe_chg: number | null; pe_ltp: number | null }
export interface OiView {
  symbol: string; expiry: string; expiries: string[]; dte: number; spot: number; atm: number; strikes: number[]; all_strikes: number[];
  live: OiLive[]; totals: { ce_oi: number; pe_oi: number; ce_chg: number; pe_chg: number; pcr: number | null };
  intraday: { t: number; oi: Record<string, [number | null, number | null] | null> }[];
  recording: { every_s: number; market_open: boolean; samples: number };
  daily: { dates: string[]; strikes: Record<string, { ce: (number | null)[]; pe: (number | null)[] }> };
  timestamp: string; errors: string[]; unit: string; sources: Src[];
}
export interface ChainRow { strike: number; ce: Quote; pe: Quote }
export interface Quote { ltp: number | null; bid: number | null; ask: number | null; iv: number | null; oi: number | null; oi_chg: number | null; volume: number | null }
export interface ChainView {
  symbol: string; spot: number; expiry: string; expiries: string[]; dte: number; atm: number; atm_iv: number; step: number | null;
  lot: number; lot_source: string; em_pct: number; rows: ChainRow[]; timestamp: string; sources: Src[];
}
export interface BuiltLeg extends LegIn { qty: number; price: number; price_from: string; iv: number | null; oi: number | null }
export interface Built {
  symbol: string; expiry: string; spot: number; atm: number; atm_iv: number; em_pct: number; lot: number; lot_source: string; dte: number;
  legs: BuiltLeg[]; premium: number; premium_kind: "credit" | "debit"; breakevens: number[];
  max_profit: number | null; max_loss: number | null; max_profit_note: string | null; max_loss_note: string | null;
  max_loss_at_zero: boolean;
  reward_risk: number | null; pop: number | null; greeks: { delta: number; gamma: number; theta: number; vega: number };
  pnl_now: number; curve: { s: number; expiry: number; today: number }[]; notes: string[]; timestamp: string; sources: Src[];
}

export const skey = (k: number): string => String(Number(k));

/** "BUY:CE:26000:1,SELL:CE:26200:1,BUY:UND::1" → legs; anything malformed is skipped. */
export function parseLegs(raw: string | null | undefined): LegIn[] {
  const out: LegIn[] = [];
  for (const part of (raw || "").split(",")) {
    const [a, t, k, l] = part.split(":");
    if ((a !== "BUY" && a !== "SELL") || !["CE", "PE", "UND"].includes(t)) continue;
    const strike = t === "UND" ? null : Number(k);
    if (t !== "UND" && !(strike && strike > 0)) continue;
    const lots = Math.min(100, Math.max(1, Math.round(Number(l) || 1)));
    out.push({ action: a, type: t as Side, strike, lots });
  }
  return out.slice(0, 8);
}

export function legsParam(legs: LegIn[]): string {
  return legs.map((l) => `${l.action}:${l.type}:${l.type === "UND" ? "" : l.strike}:${l.lots}`).join(",");
}

/** A radar strategy card's legs (plus the shares of a covered call / protective put) as builder legs of one lot. */
export function fromRadar(legs: { action: "BUY" | "SELL"; type: "CE" | "PE"; strike: number }[], withShares: boolean): LegIn[] {
  const out: LegIn[] = legs.map((l) => ({ action: l.action, type: l.type, strike: l.strike, lots: 1 }));
  return withShares ? [{ action: "BUY", type: "UND", strike: null, lots: 1 }, ...out] : out;
}

export const TEMPLATES: [string, string][] = [
  ["bull_call", "Bull call spread"], ["bear_put", "Bear put spread"], ["short_straddle", "Short straddle"],
  ["short_strangle", "Short strangle"], ["iron_condor", "Iron condor"], ["long_straddle", "Long straddle"],
];

/** Legs of a template around the at-the-money strike, using strikes that exist in the chain. */
export function template(kind: string, strikes: number[], atm: number): LegIn[] {
  const i = strikes.indexOf(atm);
  if (i < 0) return [];
  const at = (n: number) => strikes[Math.min(strikes.length - 1, Math.max(0, i + n))];
  const L = (action: "BUY" | "SELL", type: Side, strike: number): LegIn => ({ action, type, strike, lots: 1 });
  switch (kind) {
    case "bull_call": return [L("BUY", "CE", at(0)), L("SELL", "CE", at(4))];
    case "bear_put": return [L("BUY", "PE", at(0)), L("SELL", "PE", at(-4))];
    case "short_straddle": return [L("SELL", "CE", at(0)), L("SELL", "PE", at(0))];
    case "short_strangle": return [L("SELL", "CE", at(4)), L("SELL", "PE", at(-4))];
    case "iron_condor": return [L("BUY", "PE", at(-8)), L("SELL", "PE", at(-4)), L("SELL", "CE", at(4)), L("BUY", "CE", at(8))];
    case "long_straddle": return [L("BUY", "CE", at(0)), L("BUY", "PE", at(0))];
    default: return [];
  }
}

/** Toggle a strike in the multi-strike selection (at most `max`, kept in strike order). */
export function toggleStrike(sel: number[], k: number, max = 12): number[] {
  if (sel.includes(k)) return sel.length > 1 ? sel.filter((x) => x !== k) : sel;
  if (sel.length >= max) return sel;
  return [...sel, k].sort((a, b) => a - b);
}

/** Linear scale with a padded domain; returns the mapping and nice ticks. */
export function scale(lo: number, hi: number, a: number, b: number, pad = 0.05) {
  if (!(isFinite(lo) && isFinite(hi))) { lo = 0; hi = 1; }
  if (hi === lo) { hi = lo + 1; lo = lo - 1; }
  const p = (hi - lo) * pad;
  const d0 = lo - p, d1 = hi + p;
  const f = (v: number) => a + ((v - d0) / (d1 - d0)) * (b - a);
  const raw = (d1 - d0) / 5, mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) || raw;
  const ticks: number[] = [];
  for (let v = Math.ceil(d0 / step) * step; v <= d1 + 1e-9; v += step) ticks.push(Number(v.toFixed(10)));
  return { f, ticks, d0, d1 };
}

/** OI change since the first recorded sample for one strike and side ("ce" / "pe"). */
export function oiSince(intraday: OiView["intraday"], strike: number, side: 0 | 1): (number | null)[] {
  const k = skey(strike);
  const first = intraday.find((s) => s.oi[k]?.[side] != null)?.oi[k]?.[side] ?? null;
  return intraday.map((s) => {
    const v = s.oi[k]?.[side];
    return v == null || first == null ? null : v - first;
  });
}

export const rupees = (v: number | null | undefined): string =>
  v === null || v === undefined || !isFinite(v) ? "—" : `${v < 0 ? "−" : ""}₹${Math.abs(Math.round(v)).toLocaleString("en-IN")}`;
