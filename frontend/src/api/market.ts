// Market-data types and hooks shared by the Phase 2 pages.
import { useEffect, useMemo, useState } from "react";
import { api } from "./client";
import { realtime } from "./realtime";

export interface QuoteView {
  symbol: string;
  ltp: number;
  prev_close: number;
  change: number;
  change_pct: number;
  volume: number;
  exchange_ts: number | null;
  received_ts: number;
  mode: "live" | "delayed" | "demo" | "cache";
  status: "live" | "delayed" | "demo" | "stale";
  source: string;
  open?: number | null;
  high?: number | null;
  low?: number | null;
  vwap?: number | null;
}

export interface Bar {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface CandleSeries {
  symbol: string;
  tf: string;
  source: string;
  mode: string;
  bars: Bar[];
}

export interface StockCard {
  key: string;
  symbol: string;
  name: string;
  exchanges: string[];
  kind: "equity" | "index";
  bse_code?: string | null;
  isin?: string | null;
  series?: string | null;
  etf?: boolean;
}

export const TIMEFRAMES = ["1m", "3m", "5m", "15m", "1h", "4h", "1d", "1w", "1M"] as const;

/** Live quotes for `symbols` via the shared WebSocket feed (one upstream subscription per symbol). */
export function useQuotes(symbols: string[]): Record<string, QuoteView> {
  const key = useMemo(() => [...new Set(symbols)].sort().join("|"), [symbols]);
  const [quotes, setQuotes] = useState<Record<string, QuoteView>>({});
  useEffect(() => {
    const syms = key ? key.split("|") : [];
    const offs = syms.map((s) =>
      realtime.subscribe(`quotes:${s}`, (d) => {
        const q = d as QuoteView;
        setQuotes((prev) => ({ ...prev, [q.symbol]: q }));
      }),
    );
    return () => offs.forEach((off) => off());
  }, [key]);
  return quotes;
}

export function searchStocks(q: string): Promise<StockCard[]> {
  return api<{ results: StockCard[] }>(`/market/universe/search?q=${encodeURIComponent(q)}&limit=12`).then((r) => r.results);
}

export function fmtPrice(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function fmtPct(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  return `${v > 0 ? "+" : ""}${v.toFixed(2)}%`;
}

export function toneOf(v: number | null | undefined): "good" | "bad" | "neutral" {
  if (!v) return "neutral";
  return v > 0 ? "good" : "bad";
}

export function statusTone(s: string | undefined): "good" | "warn" | "bad" | "info" | "neutral" {
  return s === "live" ? "good" : s === "delayed" ? "info" : s === "stale" ? "bad" : s === "demo" ? "warn" : "neutral";
}
