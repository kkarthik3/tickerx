// Phase 12: spike board filter, live event merge, screener filters and sorts, RSI track, and the new pages in nav.
import { describe, expect, it } from "vitest";
import { pageItems } from "../app/palette";
import { mergeEvents, pickBasis, pickBoard, pickRsi, rsiLeft, sortIv, spikeTone, type BasisRow, type BoardRow, type IvRow, type RsiRow, type SpikeEvent } from "../modules/scan/scan";

const b = (sym: string, kinds: BoardRow["spikes"][number]["kind"][]): BoardRow => ({
  sym, name: `${sym} Ltd`, ltp: 1, pct: 1, m5: null, volume: 1, rvol: null, hi20: null, lo20: null, high52: null, low52: null,
  breakout: null, oi_pct: null, oi_15m: null, spikes: kinds.map((k) => ({ kind: k, dir: "up", value: 1, text: k })),
});
const ev = (sym: string, ts: number, kind: SpikeEvent["kind"] = "day"): SpikeEvent => ({ ts, sym, name: sym, kind, label: kind, dir: "up", value: 1, text: "", ltp: 1, pct: 1 });

describe("spike radar", () => {
  const rows = [b("AAA", ["day", "volume"]), b("BBB", ["oi"]), b("CCC", [])];
  it("filters the board by kind, spikes-only and search", () => {
    expect(pickBoard(rows, { kind: "all", only: true, q: "" }).map((r) => r.sym)).toEqual(["AAA", "BBB"]);
    expect(pickBoard(rows, { kind: "all", only: false, q: "" }).map((r) => r.sym)).toEqual(["AAA", "BBB", "CCC"]);
    expect(pickBoard(rows, { kind: "volume", only: true, q: "" }).map((r) => r.sym)).toEqual(["AAA"]);
    expect(pickBoard(rows, { kind: "all", only: false, q: "ccc l" }).map((r) => r.sym)).toEqual(["CCC"]);
  });
  it("merges pushed events newest first without duplicates", () => {
    const m = mergeEvents([ev("A", 10), ev("B", 20)], [ev("B", 20), ev("C", 30), ev("A", 10, "oi")]);
    expect(m.map((e) => `${e.sym}${e.ts}${e.kind}`)).toEqual(["C30day", "B20day", "A10oi", "A10day"]);  // same time: the pushed one first
    expect(mergeEvents([], [ev("A", 1), ev("B", 2), ev("C", 3)], 2).map((e) => e.sym)).toEqual(["C", "B"]);
  });
  it("colours by direction", () => {
    expect([spikeTone({ kind: "day", dir: "up" }), spikeTone({ kind: "day", dir: "down" }), spikeTone({ kind: "oi", dir: "15m" })]).toEqual(["good", "bad", "info"]);
  });
});

describe("screeners", () => {
  const r = (sym: string, rsi: number | null, zone: string | null, cross: string | null = null): RsiRow => ({ sym, name: sym, ltp: 1, pct: 0, rsi, rsi_prev: null, zone, cross, hv20: null });
  it("RSI views; oversold lists the lowest first", () => {
    const rows = [r("A", 80, "overbought"), r("B", 50, "neutral", "out of overbought"), r("C", 25, "oversold"), r("D", 20, "oversold")];
    expect(pickRsi(rows, "overbought", "").map((x) => x.sym)).toEqual(["A"]);
    expect(pickRsi(rows, "oversold", "").map((x) => x.sym)).toEqual(["D", "C"]);
    expect(pickRsi(rows, "crossed", "").map((x) => x.sym)).toEqual(["B"]);
    expect([rsiLeft(null), rsiLeft(55), rsiLeft(120)]).toEqual([0, 55, 100]);
  });
  it("IV sorts with missing values last", () => {
    const iv = (sym: string, atm_iv: number | null, iv_hv: number | null): IvRow => ({ sym, spot: 1, atm_iv, hv20: null, iv_hv, iv_pctl: null, days: 0, pcr: null, em_pct: null, dte: null, expiry: null, view: null });
    const rows = [iv("A", 20, null), iv("B", 40, 1.2), iv("C", null, 2)];
    expect(sortIv(rows, "atm_iv", "").map((x) => x.sym)).toEqual(["B", "A", "C"]);
    expect(sortIv(rows, "iv_hv", "").map((x) => x.sym)).toEqual(["C", "B", "A"]);
  });
  it("basis views: stocks by premium (server order) or discount, indices apart", () => {
    const br = (sym: string, ann: number, kind: "stock" | "index" = "stock"): BasisRow => ({ sym, kind, when: "close", expiry: "", fut: 1, underlying: 1, basis: 0, basis_pct: 0, ann_pct: ann, dte: 1, next: [], fut_oi: 0, fut_oi_chg: 0, fut_oi_pct: null });
    const rows = [br("A", 20), br("N", 8, "index"), br("B", 5), br("C", -9)];
    expect(pickBasis(rows, "premium", "").map((x) => x.sym)).toEqual(["A", "B", "C"]);
    expect(pickBasis(rows, "discount", "").map((x) => x.sym)).toEqual(["C", "B", "A"]);
    expect(pickBasis(rows, "indices", "").map((x) => x.sym)).toEqual(["N"]);
  });
});

describe("navigation", () => {
  it("lists Spike Radar and Screeners", () => {
    const paths = pageItems("viewer").map((i) => i.path);
    expect(paths).toContain("/trading/spikes");
    expect(paths).toContain("/research/screeners");
  });
});
