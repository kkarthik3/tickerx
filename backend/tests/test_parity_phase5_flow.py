"""Phase 5 parity: the Python port of tredye-noti's order-flow engine gives the same answers as the
original Node modules (``src/engine/*.js``, run read-only with ``node``) on the same generated data:
confluence + ranking, order blocks + actionable block, funnel chart payload + setup score + sort modes,
tape flow, intraday path, aggressor split, live 1-minute tape, signal engine and outcomes / Edge Report."""
from __future__ import annotations

import json
import math
import shutil
import subprocess
from functools import cmp_to_key

import numpy as np
import pytest

from tests.test_parity import TREDYE

NODE = shutil.which("node")
ENGINE = TREDYE / "src" / "engine"
DAY0 = 1796961300  # 2026-12-11 09:15 IST (a Friday, a trading day in both holiday lists)
NOW = (DAY0 + 4 * 3600) * 1000  # 13:15 IST
SECTORS = ["Bank", "IT", "Auto", "Metal", "Pharma", "Energy"]


def node(script: str, payload: dict) -> dict:
    if not NODE or not ENGINE.exists():
        pytest.skip("node or tredye-noti not available")
    prog = f"const E = {json.dumps(str(ENGINE).replace(chr(92), '/'))};\n" \
           "const inp = JSON.parse(require('fs').readFileSync(0, 'utf8'));\n" + script + \
           "\nprocess.stdout.write(JSON.stringify(out));"
    r = subprocess.run([NODE, "-e", prog], input=json.dumps(payload), capture_output=True, text=True, timeout=60,
                       encoding="utf-8")
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


def norm(x):
    """JSON round trip; drop null / undefined fields (JS omits undefined); NaN -> null."""
    if isinstance(x, dict):
        return {k: norm(v) for k, v in x.items() if v is not None and not (isinstance(v, float) and math.isnan(v))}
    if isinstance(x, (list, tuple)):
        return [norm(v) for v in x]
    if isinstance(x, float):
        return None if math.isnan(x) else (int(x) if x == int(x) and abs(x) < 1e15 else x)
    if isinstance(x, bool) or x is None:
        return x
    return x


def candles(rng, n: int, start: float, t0: int = DAY0, step: int = 180) -> list[list]:
    out, p = [], start
    for i in range(n):
        o = p
        c = max(1.0, o * (1 + rng.normal(0, 0.004)))
        h = max(o, c) * (1 + abs(rng.normal(0, 0.0015)))
        lo = min(o, c) * (1 - abs(rng.normal(0, 0.0015)))
        out.append([t0 + i * step, round(o, 2), round(h, 2), round(lo, 2), round(c, 2), int(rng.integers(1000, 90000))])
        p = c
    return out


def universe(seed: int = 5, n: int = 120) -> list[dict]:
    rng = np.random.default_rng(seed)
    out = []
    for i in range(n):
        ltp = round(float(rng.uniform(80, 4000)), 2)
        s = {"symbol": f"S{i:03d}", "name": f"Stock {i}", "sector": SECTORS[i % len(SECTORS)], "ltp": ltp,
             "prev": round(ltp / (1 + rng.normal(0, 0.015)), 2), "chg_pct": round(float(rng.normal(0, 1.5)), 2),
             "vwap": round(ltp * (1 + rng.normal(0, 0.004)), 2), "poc": round(ltp * (1 + rng.normal(0, 0.005)), 2),
             "buy_pct": round(float(rng.uniform(30, 70)), 2), "cvd": int(rng.normal(0, 400000)),
             "tv": round(float(rng.uniform(1, 400)), 1), "volume": int(rng.integers(100000, 9000000))}
        k = i % 7
        if k == 0:
            s["imb"] = round(float(rng.normal(0, 30)), 1)
        elif k == 1:
            s["imb"] = round(float(rng.normal(0, 0.3)), 3)
        elif k == 2:
            s["depth"] = {"tbq": int(rng.integers(0, 90000)), "tsq": int(rng.integers(0, 90000))}
        elif k == 3:
            s["flowScore"] = round(float(rng.normal(0, 30)), 2)
        elif k == 4:
            s["buy_pct"] = None
            s["vwap"] = ltp  # exact tie -> neutral
        if i % 11 == 0:
            s["levels"] = [{"label": "S1", "price": round(ltp * 0.99, 2)}, {"label": "R1", "price": round(ltp * 1.01, 2)},
                           {"label": "R2", "price": round(ltp * 1.02, 2)}, {"label": "S2", "price": round(ltp * 0.98, 2)}]
        if i % 9 == 0:
            s["ob"] = {"bull": 1, "bear": 0, "str": 2.4, "near": 0.4}
        out.append(s)
    return out


def test_confluence_ranking_matches_tredye():
    from app.flow.confluence import evaluate_confluence, score_and_rank_universe, trailing_range_pct
    rng = np.random.default_rng(3)
    stocks = universe()
    vol = {s["symbol"]: trailing_range_pct(candles(rng, 30, s["ltp"])) for s in stocks[::2]}
    opts = [{}, {"topN": 8, "minPrice": 200, "volPctBySymbol": vol},
            {"topN": 5, "sectors": ["it", "Bank"], "ignoreSymbols": ["s001"], "volPctBySymbol": vol},
            {"watchlist": [s["symbol"] for s in stocks[:40]], "neutralBands": {"pricePct": 0.1, "buyPct": 3}}]
    orig = node("""
const F = require(E + '/flow.js');
out = inp.opts.map(o => { const r = F.scoreAndRankUniverse(inp.stocks, o);
  return { by: r.bySymbol, top: [r.topBull.map(x => x.stock.symbol), r.topBear.map(x => x.stock.symbol)],
           ranked: r.rankedStocks.map(x => x.stock.symbol), sectors: r.sectors }; });
out.push(inp.stocks.map(s => F.evaluateConfluence(s)));
out.push(inp.candles.map(c => F.trailingRangePct(c, 14)));
""", {"stocks": stocks, "opts": opts, "candles": [candles(rng, 20, 500), []]})
    mine = []
    for o in opts:
        r = score_and_rank_universe(stocks, o)
        mine.append({"by": r["bySymbol"], "top": [[x["stock"]["symbol"] for x in r["topBull"]], [x["stock"]["symbol"] for x in r["topBear"]]],
                     "ranked": [x["stock"]["symbol"] for x in r["rankedStocks"]], "sectors": r["sectors"]})
    mine.append([evaluate_confluence(s) for s in stocks])
    rng2 = np.random.default_rng(3)
    for s in stocks[::2]:
        candles(rng2, 30, s["ltp"])
    mine.append([trailing_range_pct(candles(rng2, 20, 500), 14), trailing_range_pct([], 14)])
    assert norm(mine) == norm(orig)


def ob_fixture(seed: int = 11) -> list[dict]:
    rng = np.random.default_rng(seed)
    out = []
    for i in range(40):
        p = float(rng.uniform(100, 3000))
        cs = candles(rng, int(rng.integers(10, 80)), p)
        # an impulse to make blocks: a down candle followed by a strong push (and the mirror)
        j = len(cs) // 2
        o, c = cs[j][1], cs[j][1] * 0.996
        cs[j][1:5] = [round(o, 2), round(o * 1.001, 2), round(c * 0.999, 2), round(c, 2)]
        for k in range(1, 3):
            if j + k < len(cs):
                b = cs[j + k - 1][4]
                cs[j + k][1:5] = [round(b, 2), round(b * 1.012, 2), round(b * 0.999, 2), round(b * 1.011, 2)]
        ltp = cs[-1][4] * (1 + rng.normal(0, 0.003))
        stock = {"symbol": f"O{i}", "ltp": round(ltp, 2), "vwap": round(ltp * (1 + rng.normal(0, 0.003)), 2),
                 "vah": round(ltp * 1.01, 2), "val": round(ltp * 0.99, 2), "poc": round(ltp, 2),
                 "chg_pct": round(float(rng.normal(0, 1)), 2)}
        if i % 3 == 0:
            stock["levels"] = [{"label": "R1", "price": round(ltp * 1.015, 2)}, {"label": "S1", "price": round(ltp * 0.985, 2)}]
        if i % 8 == 0:
            stock["ob"] = {"bull": 1, "bear": 1, "near": 0.3, "str": 3}
        detail = {"candles": cs if i % 5 else [{"ts": c[0] * 1000, "o": c[1], "h": c[2], "l": c[3], "c": c[4], "v": c[5]} for c in cs],
                  "candle_min": 3}
        if i % 10 == 7:
            detail = {"candles": cs[:5], "candle_min": 3}
        side = ["BULL", "BEAR", "FLAT"][i % 3]
        out.append({"stock": stock, "detail": detail, "flow": {"side": side}})
    return out


def test_order_blocks_match_tredye():
    from app.flow.orderblocks import detect_order_blocks, locate_actionable_ob
    fx = ob_fixture()
    now = (fx[0]["detail"]["candles"][0][0] + 60 * 180) * 1000 if isinstance(fx[0]["detail"]["candles"][0], list) else NOW
    orig = node("""
const O = require(E + '/orderblocks.js');
out = { det: inp.fx.map(x => O.detectOrderBlocks(x.detail.candles, { maxBlocks: 6 })),
        loc: inp.fx.map(x => O.locateActionableOB(x.stock, x.detail, x.flow, { nowMs: inp.now })),
        late: inp.fx.map(x => O.locateActionableOB(x.stock, x.detail, x.flow, { nowMs: inp.late, maxDistPct: 3 })) };
""", {"fx": fx, "now": now, "late": NOW + 2 * 3600 * 1000})
    mine = {"det": [detect_order_blocks(x["detail"]["candles"], {"maxBlocks": 6}) for x in fx],
            "loc": [locate_actionable_ob(x["stock"], x["detail"], x["flow"], {"nowMs": now}) for x in fx],
            "late": [locate_actionable_ob(x["stock"], x["detail"], x["flow"], {"nowMs": NOW + 2 * 3600 * 1000, "maxDistPct": 3}) for x in fx]}
    assert sum(len(d) for d in mine["det"]) > 20  # the fixture really makes blocks
    assert norm(mine) == norm(orig)


def test_funnel_payload_setup_score_and_sorts_match_tredye():
    from app.flow.confluence import score_and_rank_universe
    from app.flow.orderblocks import locate_actionable_ob
    from app.flow.ranking import build_order_block_real_data, compare_order_block_candidates, compute_setup_score
    rng = np.random.default_rng(21)
    stocks = universe(8, 60)
    flows = score_and_rank_universe(stocks, {})["bySymbol"]
    fx = ob_fixture(13)
    cards = []
    for i, s in enumerate(stocks):
        f = flows[s["symbol"]]
        x = fx[i % len(fx)]
        ob = locate_actionable_ob({**x["stock"], "ltp": x["stock"]["ltp"]}, x["detail"], f, {"nowMs": NOW})
        cards.append({"symbol": s["symbol"], "chgPct": s["chg_pct"], "rupeeFlowCr": f["rupeeFlowCr"], "side": f["side"],
                      "agree": f["agree"], "strengthScore": f["strengthScore"], "checks": f["checks"] if i % 4 else [],
                      "totalChecks": f["n"], "primaryOB": ob["primaryOB"], "bestBullOB": ob["bestBullOB"],
                      "bestBearOB": ob["bestBearOB"]})
    bars = []
    for i in range(25):
        n = int(rng.integers(2, 90))
        cs = candles(rng, n, float(rng.uniform(100, 2000)), step=300)
        bars.append({"bars": [{"ts": c[0] * 1000, "o": c[1], "h": c[2], "l": c[3], "c": c[4], "v": c[5]} for c in cs],
                     "isBull": bool(i % 2), "ltp": round(cs[-1][4] * (1 + rng.normal(0, 0.004)), 2) if i % 3 else None,
                     "prevClose": round(cs[0][1] * (1 + rng.normal(0, 0.01)), 2) if i % 4 else None,
                     "quoteDate": "2026-12-11" if i % 5 else "2026-12-12"})
    orig = node("""
const R = require(E + '/orderblock-ranking.js');
const sorted = (bull, mode) => [...inp.cards].sort((a, b) => R.compareOrderBlockCandidates(a, b, bull, mode)).map(c => c.symbol);
out = { real: inp.bars.map(b => R.buildOrderBlockRealData(b.bars, b)),
        setup: inp.cards.map(c => [R.computeSetupScore(c, true), R.computeSetupScore(c, false)]),
        sorts: [true, false].flatMap(bull => ['MAX_GAINS', 'SETUP_SCORE', 'FLOW_SCORE'].map(m => sorted(bull, m))) };
""", {"cards": cards, "bars": bars})
    mine = {"real": [build_order_block_real_data(b["bars"], b["isBull"], b["ltp"], b["prevClose"], b["quoteDate"]) for b in bars],
            "setup": [[compute_setup_score(c, True), compute_setup_score(c, False)] for c in cards],
            "sorts": [[c["symbol"] for c in sorted(cards, key=cmp_to_key(lambda a, b, bl=bull, m=mode: compare_order_block_candidates(a, b, bl, m)))]
                      for bull in (True, False) for mode in ("MAX_GAINS", "SETUP_SCORE", "FLOW_SCORE")]}
    assert norm(mine) == norm(orig)


def test_tape_path_aggressor_livepath_match_tredye():
    from app.flow.tape import AggressorTracker, LivePathTracker, compact_intraday_path, tape_flow_stats
    rng = np.random.default_rng(31)
    one = [candles(rng, int(rng.integers(3, 200)), float(rng.uniform(100, 3000)), step=60) for _ in range(12)]
    for c in one[3]:
        c[5] = 0
    one[4][0][1] = one[4][0][4]  # flat bar
    ticks = []
    p, vtt = 500.0, 1000
    for i in range(300):
        p = round(p * (1 + rng.normal(0, 0.001)), 2)
        vtt += int(rng.integers(0, 500)) if i != 150 else -900
        bid = round(p - 0.05, 2) if i % 4 else None
        ticks.append({"sym": "A" if i % 3 else "B", "ltp": p, "vtt": vtt, "bid": bid,
                      "ask": round(p + 0.05, 2) if i % 5 else None, "ts": (DAY0 + 600 + i * 7) * 1000})
    seed = candles(rng, 120, 800.0, t0=DAY0 - 300, step=60)
    live_ticks = [[(DAY0 + 3000 + i * 13) * 1000, round(800 * (1 + rng.normal(0, 0.002)), 2), 10000 + i * 37] for i in range(200)]
    payload = {"one": one, "ticks": ticks, "seed": seed, "live": live_ticks, "now": NOW}
    orig = node("""
const T = require(E + '/tape-flow.js'), P = require(E + '/intraday-path.js');
const { AggressorTracker } = require(E + '/aggressor.js'), { LivePathTracker } = require(E + '/live-path.js');
const ag = new AggressorTracker();
const agOut = inp.ticks.map(t => ag.update(t.sym, t));
const lp = new LivePathTracker({ intervalMin: 1 });
lp.seed('X', inp.seed, inp.now);
inp.live.forEach(([ms, p, v]) => lp.tick('X', p, ms, v));
lp.seed('X', inp.seed.slice(0, 30), inp.now);
const lp2 = new LivePathTracker({ intervalMin: 1 });
lp2.restore(lp.toJSON(inp.now), inp.now);
out = { tape: inp.one.map(c => T.tapeFlowStats(c)), path: inp.one.map((c, i) => P.compactIntradayPath(c, c[0][1] * (i % 2 ? 1.01 : 0.99), 3)),
        pathDay: P.compactIntradayPath(inp.one[0], 100, 5, { day: '2026-12-10' }),
        ag: agOut, prof: [ag.profile('A', { bins: 24, now: inp.now }), ag.profile('B', { now: inp.now })],
        lp: [1, 3, 5].map(iv => lp.candles('X', inp.now, iv)), lp2: lp2.candles('X', inp.now, 5),
        need: [lp.needsRefresh('X', inp.now), lp.needsRefresh('X', inp.now + 20 * 60000), lp.isSeeded('X', inp.now)] };
""", payload)
    ag = AggressorTracker()
    ag_out = [ag.update(t["sym"], t) for t in ticks]
    lp = LivePathTracker(1)
    lp.seed("X", seed, NOW)
    for ms, px, v in live_ticks:
        lp.tick("X", px, ms, v)
    lp.seed("X", seed[:30], NOW)
    lp2 = LivePathTracker(1)
    lp2.restore(json.loads(json.dumps(lp.to_json(NOW))), NOW)
    mine = {"tape": [tape_flow_stats(c) for c in one],
            "path": [compact_intraday_path(c, c[0][1] * (1.01 if i % 2 else 0.99), 3) for i, c in enumerate(one)],
            "pathDay": compact_intraday_path(one[0], 100, 5, day="2026-12-10"),
            "ag": ag_out, "prof": [ag.profile("A", 24, NOW), ag.profile("B", now=NOW)],
            "lp": [lp.candles("X", NOW, iv) for iv in (1, 3, 5)], "lp2": lp2.candles("X", NOW, 5),
            "need": [lp.needs_refresh("X", NOW), lp.needs_refresh("X", NOW + 20 * 60000), lp.is_seeded("X", NOW)]}
    assert norm(mine) == norm(orig)


def test_signals_outcomes_edge_report_match_tredye():
    from app.flow.confluence import score_and_rank_universe
    from app.flow.orderblocks import locate_actionable_ob
    from app.flow.outcomes import advance_outcome, build_edge_report, create_outcome_seed
    from app.flow.signals import SignalEngine
    rng = np.random.default_rng(41)
    fx = ob_fixture(17)
    polls = []
    for k in range(4):
        stocks = universe(50 + (k if k != 1 else 0), 40)
        for s in stocks:
            s["chg_pct"] = round(abs(s["chg_pct"]) * (1 if k % 2 == 0 or int(s["symbol"][1:]) % 3 else -1), 2)
        polls.append(stocks)
    cfg = {"minAgree": 3, "confirmPolls": 2, "obProximityPct": 1.5, "cooldownMinutes": 5}

    def cycle_py(stocks, now):
        r = score_and_rank_universe(stocks, {"topN": 6})
        cands = []
        for i, it in enumerate(r["topBull"] + r["topBear"]):
            x = fx[i % len(fx)]
            st = {**it["stock"], "ltp": x["stock"]["ltp"], "vwap": x["stock"]["vwap"]}
            cands.append({"stock": st, "flow": it["flow"], "obInfo": locate_actionable_ob(st, x["detail"], it["flow"], {"nowMs": now})})
        return {"candidates": cands, "bySymbol": r["bySymbol"], "stocksBySymbol": {s["symbol"]: s for s in stocks}}
    times = [NOW + k * 4 * 60000 for k in range(4)]
    alert_rows = []
    eng = SignalEngine()
    py_alerts = []
    for stocks, t in zip(polls, times):
        py_alerts.append(eng.evaluate_poll(cycle_py(stocks, t), cfg, t))
    for i, a in enumerate(a for batch in py_alerts for a in batch):
        alert_rows.append(a)
    # outcomes: seeds from the alerts, then advance with candles through the close
    path = candles(rng, 130, 1000.0, t0=DAY0, step=180)
    seeds_in = [{"symbol": "Z", "side": ["BULL", "BEAR"][i % 2], "type": "IN_ZONE", "ltp": path[20 + i][4],
                 "invalidation": round(path[20 + i][4] * (0.99 if i % 2 == 0 else 1.01), 2),
                 "target1": round(path[20 + i][4] * (1.006 if i % 2 == 0 else 0.994), 2),
                 "target2": round(path[20 + i][4] * (0.9 if i % 4 == 0 else 1.02), 2),
                 "createdAt": (path[20 + i][0] + 30) * 1000} for i in range(30)]
    steps = [(path[40][0] + 200) * 1000, (path[90][0] + 100) * 1000, (DAY0 + 6 * 3600 + 20 * 60) * 1000]
    orig = node("""
const F = require(E + '/flow.js'), O = require(E + '/orderblocks.js');
const { SignalEngine } = require(E + '/signals.js'), OC = require(E + '/outcomes.js');
const eng = new SignalEngine();
const al = inp.polls.map((stocks, k) => {
  const t = inp.times[k], r = F.scoreAndRankUniverse(stocks, { topN: 6 });
  const cands = [...r.topBull, ...r.topBear].map((it, i) => { const x = inp.fx[i % inp.fx.length];
    const st = { ...it.stock, ltp: x.stock.ltp, vwap: x.stock.vwap };
    return { stock: st, flow: it.flow, obInfo: O.locateActionableOB(st, x.detail, it.flow, { nowMs: t }) }; });
  return eng.evaluatePoll({ candidates: cands, bySymbol: r.bySymbol, stocksBySymbol: new Map(stocks.map(s => [s.symbol, s])) }, inp.cfg, t);
});
let rows = inp.seeds.map((a, i) => OC.createOutcomeSeed(i + 1, a, 'UPSTOX_LIVE')).filter(Boolean);
const hist = [];
for (const now of inp.steps) {
  rows = rows.map(r => OC.advanceOutcome(r, { candles: inp.path.filter(c => c[0] * 1000 <= now), candleMin: 3, ltp: inp.path.filter(c => c[0] * 1000 <= now).slice(-1)[0][4], nowMs: now }));
  hist.push(rows);
}
const joined = rows.map((r, i) => ({ ...r, agree: 3 + (i % 3), total_checks: 5, ob_status: ['IN_ZONE', 'UNTESTED', null][i % 3],
  strength_score: 40 + i * 2, sector: ['Bank', 'IT', null][i % 3] }));
out = { al, hist, edge: OC.buildEdgeReport(joined), edge2: OC.buildEdgeReport(joined, { inSession: ms => ms % 2 === 0 }) };
""", {"polls": polls, "times": times, "fx": fx, "cfg": cfg, "seeds": seeds_in, "path": path, "steps": steps})
    rows = [r for r in (create_outcome_seed(i + 1, a, "UPSTOX_LIVE") for i, a in enumerate(seeds_in)) if r]
    hist = []
    for now in steps:
        cs = [c for c in path if c[0] * 1000 <= now]
        rows = [advance_outcome(r, {"candles": cs, "candleMin": 3, "ltp": cs[-1][4], "nowMs": now}) for r in rows]
        hist.append(rows)
    joined = [{**r, "agree": 3 + (i % 3), "total_checks": 5, "ob_status": ["IN_ZONE", "UNTESTED", None][i % 3],
               "strength_score": 40 + i * 2, "sector": ["Bank", "IT", None][i % 3]} for i, r in enumerate(rows)]
    mine = {"al": py_alerts, "hist": hist, "edge": build_edge_report(joined),
            "edge2": build_edge_report(joined, in_session=lambda ms: ms % 2 == 0)}
    assert sum(len(a) for a in py_alerts) >= 5
    assert {r["status"] for r in rows} <= {"DONE", "INCOMPLETE"}
    assert norm(mine) == norm(orig)
