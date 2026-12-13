// Command palette logic (Phase 9), kept free of React so it can be unit-tested.
import { NAV, ROLE_RANK } from "./nav";

export type Role = keyof typeof ROLE_RANK;
export interface PaletteItem {
  id: string;
  kind: "page" | "action" | "symbol";
  label: string;
  hint?: string;
  keywords?: string;
  path?: string;
  action?: string;
}

/**
 * Fuzzy score of `query` against `text`: every query character must appear in order. Higher is better;
 * null means no match. Prefix, word-start and consecutive matches score more; long gaps score less.
 */
export function fuzzyScore(query: string, text: string): number | null {
  const q = query.trim().toLowerCase();
  if (!q) return 0;
  const t = text.toLowerCase();
  if (t.startsWith(q)) return 1000 - t.length;
  const at = t.indexOf(q);
  if (at >= 0) return 800 - at - t.length / 10;
  let score = 0, ti = 0, last = -1;
  for (const ch of q) {
    if (ch === " ") continue;
    const i = t.indexOf(ch, ti);
    if (i < 0) return null;
    const wordStart = i === 0 || /[\s/&\-·(]/.test(t[i - 1]);
    score += (wordStart ? 12 : 4) + (i === last + 1 ? 8 : 0) - Math.min(6, i - ti);
    last = i;
    ti = i + 1;
  }
  return score;
}

/** Pages the role may open, as palette items ("Markets › Sector Map"). */
export function pageItems(role: Role | undefined): PaletteItem[] {
  const rank = role ? ROLE_RANK[role] : -1;
  return NAV.flatMap((g) => g.items
    .filter((i) => !i.minRole || rank >= ROLE_RANK[i.minRole])
    .map((i) => ({ id: `page:${i.path}`, kind: "page" as const, label: i.label, hint: g.label, path: i.path,
                   keywords: `${g.label} ${i.sources.join(" ")}` })));
}

export const ACTIONS: PaletteItem[] = [
  { id: "act:theme", kind: "action", label: "Switch light / dark theme", action: "theme", keywords: "colour color mode" },
  { id: "act:motion", kind: "action", label: "Turn animations on / off", action: "motion", keywords: "motion reduce accessibility" },
  { id: "act:alerts", kind: "action", label: "Open alerts", path: "/portfolio/alerts", keywords: "bell notifications" },
  { id: "act:logout", kind: "action", label: "Sign out", action: "logout", keywords: "log out exit" },
];

/** Symbol results become two entries each: open the chart, or the stock analysis. */
export function symbolItems(results: { symbol: string; name?: string }[]): PaletteItem[] {
  return results.slice(0, 8).flatMap((r) => [
    { id: `sym:chart:${r.symbol}`, kind: "symbol" as const, label: r.symbol, hint: `Chart · ${r.name ?? ""}`.trim(),
      path: `/markets/chart?symbol=${encodeURIComponent(r.symbol)}` },
    { id: `sym:stock:${r.symbol}`, kind: "symbol" as const, label: r.symbol, hint: "Stock analysis",
      path: `/research/stock?symbol=${encodeURIComponent(r.symbol)}` },
  ]);
}

/** Score at or above which a match is "strong" (the query is a prefix or a substring of the name). */
export const STRONG = 500;

/** Static items with their score for a query, best first; unmatched items are dropped. */
export function scored(items: PaletteItem[], query: string, recent: string[] = []): { i: PaletteItem; s: number }[] {
  return items
    .map((i) => {
      const s = Math.max(fuzzyScore(query, i.label) ?? -Infinity, (fuzzyScore(query, `${i.hint ?? ""} ${i.keywords ?? ""}`) ?? -Infinity) - 200);
      return { i, s: s + (recent.includes(i.id) ? 50 : 0) };
    })
    .filter((x) => Number.isFinite(x.s))
    .sort((a, b) => b.s - a.s);
}

/** Ranks static items for a query; with no query, recent items first, then pages in menu order. */
export function rank(items: PaletteItem[], query: string, recent: string[] = []): PaletteItem[] {
  if (!query.trim()) {
    const byId = new Map(items.map((i) => [i.id, i]));
    const rec = recent.map((id) => byId.get(id)).filter(Boolean) as PaletteItem[];
    return [...rec, ...items.filter((i) => !recent.includes(i.id))];
  }
  return scored(items, query, recent).map((x) => x.i);
}

/** What the palette lists for a query: strong page/action matches, then stocks, then a few weak matches. */
export function merge(items: PaletteItem[], symbols: PaletteItem[], query: string, recent: string[] = []): PaletteItem[] {
  if (!query.trim()) return rank(items, query, recent).slice(0, 14);
  const sc = scored(items, query, recent);
  const strong = sc.filter((x) => x.s >= STRONG).map((x) => x.i);
  const weak = sc.filter((x) => x.s < STRONG).map((x) => x.i);
  return [...strong.slice(0, 6), ...symbols, ...weak.slice(0, symbols.length ? 3 : 8)];
}

/** Most-recent-first list of item ids, capped. */
export function pushRecent(recent: string[], id: string, max = 6): string[] {
  return [id, ...recent.filter((r) => r !== id)].slice(0, max);
}
