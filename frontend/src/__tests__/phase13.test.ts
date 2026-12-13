// Phase 13: builder legs in the URL, radar cards to builder legs, templates, strike selection, chart scale, OI since
// the first sample, and the new page in navigation.
import { describe, expect, it } from "vitest";
import { pageItems } from "../app/palette";
import { fromRadar, legsParam, oiSince, parseLegs, rupees, scale, template, toggleStrike, type OiView } from "../modules/options/optools";

describe("builder legs in the URL", () => {
  it("round-trips and skips anything malformed", () => {
    const legs = parseLegs("BUY:CE:26000:1,SELL:CE:26200:2,BUY:UND::1,HOLD:CE:1:1,BUY:CE:-5:1,SELL:PE:25800:500");
    expect(legs).toEqual([
      { action: "BUY", type: "CE", strike: 26000, lots: 1 },
      { action: "SELL", type: "CE", strike: 26200, lots: 2 },
      { action: "BUY", type: "UND", strike: null, lots: 1 },
      { action: "SELL", type: "PE", strike: 25800, lots: 100 },
    ]);
    expect(legsParam(legs)).toBe("BUY:CE:26000:1,SELL:CE:26200:2,BUY:UND::1,SELL:PE:25800:100");
    expect(parseLegs(null)).toEqual([]);
  });
  it("turns a radar card into one-lot legs, with the shares for a covered call", () => {
    const legs = fromRadar([{ action: "SELL", type: "CE", strike: 1300 }], true);
    expect(legsParam(legs)).toBe("BUY:UND::1,SELL:CE:1300:1");
  });
});

describe("templates", () => {
  const ks = Array.from({ length: 21 }, (_, i) => 25500 + 50 * i);   // ATM 26000 at index 10
  it("builds around the at-the-money strike with strikes that exist", () => {
    expect(legsParam(template("bull_call", ks, 26000))).toBe("BUY:CE:26000:1,SELL:CE:26200:1");
    expect(legsParam(template("iron_condor", ks, 26000))).toBe("BUY:PE:25600:1,SELL:PE:25800:1,SELL:CE:26200:1,BUY:CE:26400:1");
    expect(legsParam(template("short_strangle", ks.slice(8, 13), 26000))).toBe("SELL:CE:26100:1,SELL:PE:25900:1");   // clamped to the chain
    expect(template("nope", ks, 26000)).toEqual([]);
    expect(template("bull_call", ks, 1)).toEqual([]);
  });
});

describe("strike selection", () => {
  it("toggles in order, keeps at least one and at most the cap", () => {
    expect(toggleStrike([100, 300], 200)).toEqual([100, 200, 300]);
    expect(toggleStrike([100, 200], 100)).toEqual([200]);
    expect(toggleStrike([100], 100)).toEqual([100]);
    expect(toggleStrike([1, 2, 3], 4, 3)).toEqual([1, 2, 3]);
  });
});

describe("chart scale", () => {
  it("maps the padded domain and gives round ticks", () => {
    const s = scale(0, 100, 0, 200, 0);
    expect(s.f(50)).toBe(100);
    expect(s.ticks).toEqual([0, 20, 40, 60, 80, 100]);
    const flat = scale(5, 5, 0, 10);
    expect(isFinite(flat.f(5))).toBe(true);
  });
});

describe("intraday OI", () => {
  it("is the change since the first sample that has the strike", () => {
    const intraday: OiView["intraday"] = [
      { t: 1, oi: { "26000": null } },
      { t: 2, oi: { "26000": [100, 50] } },
      { t: 3, oi: { "26000": [130, 40] } },
    ];
    expect(oiSince(intraday, 26000, 0)).toEqual([null, 0, 30]);
    expect(oiSince(intraday, 26000, 1)).toEqual([null, 0, -10]);
    expect(oiSince(intraday, 25000, 0)).toEqual([null, null, null]);
  });
  it("formats rupees", () => {
    expect(rupees(-4449.25)).toBe("−₹4,449");
    expect(rupees(null)).toBe("—");
  });
});

describe("navigation", () => {
  it("lists Options Tools", () => {
    expect(pageItems("viewer").map((i) => i.path)).toContain("/trading/options-tools");
  });
});
