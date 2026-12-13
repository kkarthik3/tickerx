// Shared types and helpers for the Strategies pages (Phase 6).
import type { ReactNode } from "react";
import { api } from "../../api/client";
import { useAuth } from "../../app/auth";
import type { JobView } from "../markets/shared";

export const IST = 19800;

/** Start a platform job; resolves to its id. */
export async function startJob(name: string, params: Record<string, unknown> = {}): Promise<string> {
  const j = await api<{ id: string }>("/jobs", { method: "POST", json: { name, params } });
  return j.id;
}

export function useCanRun(): boolean {
  const { user } = useAuth();
  return user?.role === "trader" || user?.role === "admin";
}

export function JobLine({ job }: { job: JobView<unknown> | null }) {
  if (!job) return null;
  if (job.state === "running") {
    const p = job.progress;
    return <div className="muted small">Running{p && p.total ? ` · ${p.done}/${p.total}` : ""}{p?.what ? ` · ${p.what}` : ""}…</div>;
  }
  if (job.state === "error") return <div className="note note-bad">{job.error}</div>;
  return null;
}

export const n2 = (v: number | null | undefined, d = 2) => (v == null || Number.isNaN(v) ? "–" : v.toFixed(d));
export const signed = (v: number | null | undefined, d = 2, suffix = "") =>
  v == null || Number.isNaN(v) ? "–" : `${v > 0 ? "+" : ""}${v.toFixed(d)}${suffix}`;
export const toneNum = (v: number | null | undefined) => (v == null ? "" : v > 0 ? "chg-good" : v < 0 ? "chg-bad" : "");

export function Tile({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return <div className="tile" title={hint}><span className="muted small">{label}</span><b>{children}</b></div>;
}

export const istDate = (t: number) => new Date((t + IST) * 1000).toISOString().slice(0, 10);
export const istTime = (t: number) => new Date((t + IST) * 1000).toISOString().slice(0, 16).replace("T", " ");

// ---------------------------------------------------------------------- strategy lab (market-lab)
export interface LabTrade {
  side: 1 | -1; t_in: number; p_in: number; stop: number; target: number | null; t_out: number | null; p_out: number | null;
  R: number | null; pct?: number; gross?: number; days?: number; reason?: string; status: string; mkt_up?: boolean; rs63?: number; risk_pct?: number;
}
export interface LabTrades {
  sym?: string; tf?: string; strat?: string; trend?: string; exit?: string; exit_name?: string; swing?: boolean; candidate?: boolean;
  cost_pct?: number; trades: LabTrade[]; summary?: { n: number; win: number; avgR: number; totR: number; pct?: number };
  state?: Record<string, unknown> | null; note?: string; error?: string;
}
export interface Lists {
  intraday: string[]; intraday_trends: string[]; intraday_exits: string[]; research_exits: string[];
  swing: string[]; swing_exits: string[]; swing_exit_names: Record<string, string>; indices: string[];
}

// ---------------------------------------------------------------------- PyneCore
export interface PyneInput { name: string; type: string; default: unknown; title: string; minval?: number; maxval?: number; step?: number; options?: unknown[]; tooltip?: string; group?: string }
export interface PyneScript {
  id: string; kind: "strategy" | "indicator"; title: string; shorttitle: string | null; category: string | null; tv_id: string | null; tv_url: string | null;
  author: string | null; licence: string | null; pine_version: number | null; overlay: boolean; inputs: PyneInput[]; libraries: string[]; uses_security: boolean;
}
export interface PynePlot { time: (number | null)[]; series: Record<string, (number | null)[]> }
export interface PyneTrade {
  n: number; side: "long" | "short"; entry_time: string; entry_price: number; entry_signal: string; qty: number; entry_bar: number;
  exit_time?: string; exit_price?: number; exit_signal?: string; exit_bar?: number; profit: number | null; profit_pct: number | null;
}
export interface PyneRun {
  id: number; script: string; title: string; symbol: string; tf: string; seconds: number; kind: string;
  summary: Record<string, number>; data: { name: string; bars: number; source: string; mode: string; from: number; to: number };
  security: { tf: string; name: string; bars: number }[]; trades: PyneTrade[]; stats: Record<string, Record<string, number>>; plot: PynePlot; log: string;
}

export const LINE_COLORS = ["--info", "--warn", "--accent", "--good", "--bad", "--muted"];
