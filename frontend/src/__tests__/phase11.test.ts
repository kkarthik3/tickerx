// Phase 11: OI Flow table filter and sort, the mood gauge's tone and needle, the centre bars, and the new pages in nav.
import { describe, expect, it } from "vitest";
import { pageItems } from "../app/palette";
import { centreBar, moodTone, needleDeg, pickRows, type OiRow } from "../modules/markets/oi";

const row = (sym: string, pct: number | null, oi_pct: number, cls: OiRow["cls"], extra: Partial<OiRow> = {}): OiRow => ({
  sym, name: `${sym} Ltd`, kind: "stock", ltp: 100, pct, oi: 1000, prev_oi: 900, oi_chg: oi_pct * 10, oi_pct, cls,
  volume: 1, fut_value_cr: 10, opt_value_cr: 20, value_cr: 1, ...extra,
});
const ROWS = [row("AAA", 2, 5, "Long Buildup"), row("BBB", -4, 12, "Short Buildup"), row("CCC", 1, -20, "Short Covering"),
  row("DDD", -0.5, 1, "—", { fut_value_cr: 500 }), row("NIFTY", 0.8, 10, "Long Buildup", { kind: "index" })];

describe("pickRows", () => {
  it("keeps stocks only, filters by class and search, biggest move first either way", () => {
    expect(pickRows(ROWS, { cls: "all", q: "", sort: "oi_pct" }).map((r) => r.sym)).toEqual(["CCC", "BBB", "AAA", "DDD"]);
    expect(pickRows(ROWS, { cls: "all", q: "", sort: "pct" }).map((r) => r.sym)).toEqual(["BBB", "AAA", "CCC", "DDD"]);
    expect(pickRows(ROWS, { cls: "all", q: "", sort: "value" })[0].sym).toBe("DDD");
    expect(pickRows(ROWS, { cls: "Short Buildup", q: "", sort: "oi_pct" }).map((r) => r.sym)).toEqual(["BBB"]);
    expect(pickRows(ROWS, { cls: "all", q: "ccc l", sort: "oi_pct" }).map((r) => r.sym)).toEqual(["CCC"]);  // name search
    expect(pickRows(ROWS, { cls: "Long Buildup", q: "", sort: "oi_pct" }).map((r) => r.sym)).toEqual(["AAA"]); // index left out
  });
});

describe("mood gauge", () => {
  it("colours and points the needle by score", () => {
    expect([moodTone(null), moodTone(10), moodTone(39), moodTone(40), moodTone(59), moodTone(60)]).toEqual(["neutral", "bad", "bad", "warn", "warn", "good"]);
    expect([needleDeg(0), needleDeg(50), needleDeg(100), needleDeg(140), needleDeg(null)]).toEqual([-90, 0, 90, 90, 0]);
  });
  it("draws −1…+1 readings from the centre", () => {
    expect(centreBar(0.5)).toEqual({ left: 50, width: 25 });
    expect(centreBar(-1)).toEqual({ left: 0, width: 50 });
    expect(centreBar(-3)).toEqual({ left: 0, width: 50 });
    expect(centreBar(null)).toEqual({ left: 50, width: 0 });
  });
});

describe("navigation", () => {
  it("lists Pulse and OI Flow for every role", () => {
    const paths = pageItems("viewer").map((i) => i.path);
    expect(paths).toContain("/markets/pulse");
    expect(paths).toContain("/trading/oi-flow");
  });
});
