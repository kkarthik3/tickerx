"""Phase 6 parity: the order-block retest backtest (tredye-noti ``src/engine/ob-backtest.js``) gives the same
events and summaries in Python as tredye's JavaScript run read-only with ``node``, on generated sessions with
impulses (so blocks form and are retested), with the same deterministic random-entry control."""
from __future__ import annotations

import numpy as np

from tests.test_parity_phase5_flow import DAY0, norm, node


def sessions(seed: int = 11, days: int = 6, bars: int = 125) -> list[list[list]]:
    """3-minute sessions: a random walk with occasional 1–3 bar impulses and pullbacks."""
    rng = np.random.default_rng(seed)
    out, p = [], 1000.0
    for d in range(days):
        t0 = DAY0 - 600 + d * 86400   # DAY0 is 09:25 IST; sessions start at 09:15
        day = []
        for i in range(bars):
            o = p
            drift = 0.0
            if rng.random() < 0.06:
                drift = float(rng.choice([-1, 1])) * float(rng.uniform(0.006, 0.014))
            c = max(1.0, o * (1 + drift + rng.normal(0, 0.0025)))
            h = max(o, c) * (1 + abs(rng.normal(0, 0.001)))
            lo = min(o, c) * (1 - abs(rng.normal(0, 0.001)))
            day.append([t0 + i * 180, round(o, 2), round(h, 2), round(lo, 2), round(c, 2), int(rng.integers(500, 60000))])
            p = c
        out.append(day)
    return out


def test_ob_backtest_matches_tredye():
    from app.flow import ob_backtest as ob
    days = sessions()
    js = node("""
const B = require(E + '/ob-backtest.js');
function mulberry32(a) { return () => { a |= 0; a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
const r0 = mulberry32(7); const seq = Array.from({length: 50}, () => r0());
const rng = mulberry32(42);
const blocks = inp.days.map(d => B.findBlocksCausal(d));
const events = [];
inp.days.forEach((d, i) => events.push(...B.backtestDay(d, { symbol: 'S', date: 'D' + i, rng })));
const sum = [1, 1.5, 2].map(t => B.summarizeEvents(events, t, 0.05));
const sim = B.simulate(inp.days[0], 40, true, inp.days[0][40][1], inp.days[0][40][1] * 0.996);
const out = { seq, blocks, events, sum, sim, med: B.median([3, 1, 2, 5]), mean: B.mean([1, null, 2, NaN, 4]) };
""", {"days": days})
    r0 = ob.mulberry32(7)
    assert [r0() for _ in range(50)] == js["seq"]
    rng = ob.mulberry32(42)
    py_blocks = [ob.find_blocks_causal(d) for d in days]
    events = []
    for i, d in enumerate(days):
        events.extend(ob.backtest_day(d, symbol="S", date=f"D{i}", rng=rng))
    assert len(events) > 50 and any(e["firstHit"]["1.5"] == "T" for e in events)   # the data exercises the engine
    assert norm(py_blocks) == norm(js["blocks"])
    assert norm(events) == norm(js["events"])
    assert norm([ob.summarize_events(events, t, 0.05) for t in (1, 1.5, 2)]) == norm(js["sum"])
    d0 = days[0]
    assert norm(ob.simulate(d0, 40, True, d0[40][1], d0[40][1] * 0.996)) == norm(js["sim"])
    assert ob.median([3, 1, 2, 5]) == js["med"] and ob.mean([1, None, 2, float("nan"), 4]) == js["mean"]


def test_ob_report_tables_and_session_split():
    from app.flow import ob_backtest as ob
    days = sessions(seed=3, days=8)
    rng = ob.mulberry32(42)
    candles = [c for d in days for c in d]
    split = ob.split_days(candles, 3)
    assert len(split) == 8 and all(len(b) == 125 for _, b in split)
    events = [e for date, bars in split for e in ob.backtest_day(bars, symbol="S", date=date, rng=rng)]
    rep = ob.report(events)
    titles = [t["title"] for t in rep["tables"]]
    assert titles[0] == "Zone × stop variant (all touches)" and len(titles) == 13
    variants = {r["label"] for r in rep["tables"][0]["rows"]}
    assert variants <= {"wick / zone25", "wick / atr50", "body / zone25", "body / atr50"}
    assert rep["baseline"]["n"] == len([e for e in events if e["zoneKind"] == "wick" and e["stopKind"] == "zone25" and e["touch"] == 1])
    assert ob.bucket(0.3, [0.15, 0.25, 0.4]) == "2 <0.4" and ob.bucket(None, [1]) == "n/a" and ob.bucket(9, [1, 2]) == "2 ≥2"
