// Phase 9: command palette ranking and role filtering, live-value flash direction, count-up easing.
import { describe, expect, it } from "vitest";
import { ACTIONS, fuzzyScore, pageItems, pushRecent, rank, symbolItems } from "../app/palette";
import { easeOut, flashDir } from "../components/fx";

describe("fuzzyScore", () => {
  it("prefers prefix, then substring, then in-order letters", () => {
    const pre = fuzzyScore("sec", "Sector Map")!, sub = fuzzyScore("map", "Sector Map")!, fz = fuzzyScore("smp", "Sector Map")!;
    expect(pre).toBeGreaterThan(sub);
    expect(sub).toBeGreaterThan(fz);
    expect(fuzzyScore("xyz", "Sector Map")).toBeNull();
    expect(fuzzyScore("pm", "Map")).toBeNull();  // order matters
  });
});

describe("pageItems", () => {
  const paths = (r?: "viewer" | "trader" | "admin") => pageItems(r).map((i) => i.path);
  it("hides pages above the role", () => {
    expect(paths("viewer")).not.toContain("/settings/users");
    expect(paths("viewer")).not.toContain("/trading/day-trade");
    expect(paths("trader")).toContain("/trading/day-trade");
    expect(paths("trader")).not.toContain("/settings/secrets");
    expect(paths("admin")).toContain("/settings/secrets");
    expect(paths(undefined).every((p) => !["/settings/users", "/trading/day-trade"].includes(p!))).toBe(true);
  });
});

describe("rank", () => {
  const items = [...pageItems("admin"), ...ACTIONS];
  it("finds pages by name and by group or source keywords", () => {
    expect(rank(items, "options")[0].path).toBe("/trading/options");
    expect(rank(items, "sector")[0].label).toBe("Sector Map");
    expect(rank(items, "tredye").some((i) => i.path === "/trading/order-flow")).toBe(true);
    expect(rank(items, "theme")[0].action).toBe("theme");
  });
  it("puts recent items first when the query is empty", () => {
    const r = rank(items, "", ["page:/portfolio/alerts", "act:theme"]);
    expect(r[0].id).toBe("page:/portfolio/alerts");
    expect(r[1].id).toBe("act:theme");
    expect(new Set(r.map((i) => i.id)).size).toBe(r.length);
  });
  it("keeps a recent list unique, newest first, capped", () => {
    let rec: string[] = [];
    for (const id of ["a", "b", "c", "a", "d", "e", "f", "g"]) rec = pushRecent(rec, id);
    expect(rec).toEqual(["g", "f", "e", "d", "a", "c"]);
  });
  it("turns a stock into chart and analysis entries with encoded symbols", () => {
    const s = symbolItems([{ symbol: "M&M", name: "Mahindra & Mahindra" }]);
    expect(s.map((i) => i.path)).toEqual(["/markets/chart?symbol=M%26M", "/research/stock?symbol=M%26M"]);
  });
});

describe("flash and easing", () => {
  it("flashes only on a real change", () => {
    expect(flashDir(100, 101)).toBe("up");
    expect(flashDir(100, 99.5)).toBe("down");
    expect(flashDir(100, 100)).toBeNull();
    expect(flashDir(null, 100)).toBeNull();
    expect(flashDir(100, Number.NaN)).toBeNull();
  });
  it("eases from 0 to 1 and clamps", () => {
    expect(easeOut(0)).toBe(0);
    expect(easeOut(1)).toBe(1);
    expect(easeOut(2)).toBe(1);
    expect(easeOut(0.5)).toBeGreaterThan(0.5);
  });
});

describe("merge", () => {
  const items = [...pageItems("admin"), ...ACTIONS];
  it("puts stocks above weak page matches, strong page matches stay first", async () => {
    const { merge } = await import("../app/palette");
    const syms = symbolItems([{ symbol: "RELIANCE", name: "Reliance Industries" }]);
    const m = merge(items, syms, "reli");
    expect(m[0].label).toBe("RELIANCE");
    const n = merge(items, symbolItems([{ symbol: "SECTORX" }]), "sector");
    expect(n[0].label).toBe("Sector Map");
  });
});
