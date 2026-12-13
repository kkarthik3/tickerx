# Ported from market-intelligence-terminal backend/app/analytics/scanner.py (logic unchanged; imports adapted).
"""Scanner: condition-match scores (NOT profit predictions).

score = 100 × Σ(weight of matched conditions) / Σ(weight of conditions that could be evaluated)
Conditions that cannot be evaluated (e.g. no news feed, index with no volume) are listed as such
and excluded from the denominator.
"""
from __future__ import annotations

import numpy as np

from app.market_data.models import Candles
from .smc import analyze

CONDITIONS = {
    "unusual_volume": 2.0,
    "breakout": 2.0,
    "breakdown": 2.0,
    "fresh_ob_proximity": 1.5,
    "liquidity_sweep": 1.5,
    "mtf_alignment": 2.0,
    "relative_strength": 1.0,
    "relative_weakness": 1.0,
    "news_reaction": 1.5,
}


def scan_symbol(c: Candles, bench: Candles | None, mtf: dict | None, news_items: list[dict] | None,
                lookback: int = 20) -> dict:
    cl, h, l, v = c.c, c.h, c.l, c.v
    matched, reasons, not_eval = [], [], []
    evaluated = 0.0

    def check(name: str, ok: bool | None, why: str):
        nonlocal evaluated
        if ok is None:
            not_eval.append({"condition": name, "reason": why})
            return
        evaluated += CONDITIONS[name]
        if ok:
            matched.append(name)
            reasons.append({"condition": name, "detail": why})

    if len(cl) < lookback + 5:
        return {"symbol": c.symbol, "score": None, "error": "not enough bars"}

    prior_v = v[-lookback - 1:-1]
    if prior_v.sum() == 0:
        check("unusual_volume", None, "volume not available for this instrument")
    else:
        ratio = v[-1] / prior_v.mean()
        check("unusual_volume", ratio >= 2.0, f"last-bar volume {ratio:.1f}× its {lookback}-bar average (threshold 2.0×)")

    hh, ll_ = h[-lookback - 1:-1].max(), l[-lookback - 1:-1].min()
    check("breakout", cl[-1] > hh, f"close {cl[-1]:.2f} > prior {lookback}-bar high {hh:.2f}")
    check("breakdown", cl[-1] < ll_, f"close {cl[-1]:.2f} < prior {lookback}-bar low {ll_:.2f}")

    smc = analyze(c)
    fresh = [z for z in smc["order_blocks"] if z["status"] == "fresh" and z["distance_atr"] is not None and abs(z["distance_atr"]) <= 1.0]
    z = fresh[-1] if fresh else None
    check("fresh_ob_proximity", bool(z),
          f"price within 1×ATR of fresh {z['direction']} OB {z['bottom']:.2f}–{z['top']:.2f} ({z['distance_atr']:+.2f} ATR)" if z
          else "no fresh order block within 1×ATR")
    recent_sweeps = [s for s in smc["sweeps"] if s["idx"] >= len(cl) - 3]
    s = recent_sweeps[-1] if recent_sweeps else None
    check("liquidity_sweep", bool(s), f"{s['side']} sweep of {s['level']:.2f} in the last 3 bars" if s else "no sweep in last 3 bars")

    if mtf is None:
        check("mtf_alignment", None, "multi-timeframe analysis not requested")
    else:
        views = [x for x in mtf["timeframes"] if x.get("available")]
        signs = {int(np.sign(x["score"])) for x in views if abs(x["score"]) >= 0.2}
        aligned = len(views) == 4 and len(signs) == 1 and all(abs(x["score"]) >= 0.2 for x in views)
        check("mtf_alignment", aligned, f"all 4 timeframes {'bullish' if signs == {1} else 'bearish'} (|score| ≥ 0.2)" if aligned
              else "timeframes not all aligned")

    if bench is None or len(bench) < lookback + 1:
        check("relative_strength", None, "benchmark unavailable")
        check("relative_weakness", None, "benchmark unavailable")
    else:
        rs = (cl[-1] / cl[-lookback - 1] - bench.c[-1] / bench.c[-lookback - 1]) * 100
        check("relative_strength", rs >= 5, f"{lookback}-bar return beats benchmark by {rs:+.1f} pp (threshold +5)")
        check("relative_weakness", rs <= -5, f"{lookback}-bar return trails benchmark by {rs:+.1f} pp (threshold −5)")

    if not news_items:
        check("news_reaction", None, "no authorised news feed items for this symbol")
    else:
        hits = [n for n in news_items if n.get("reaction") and abs(n["reaction"].get("return_pct") or 0) >= 2
                and (n["reaction"].get("volume_ratio") or 0) >= 2]
        check("news_reaction", bool(hits), f"news '{hits[0]['title'][:60]}' followed by ≥2% move on ≥2× volume" if hits
              else "no significant post-news reaction")

    score = round(100 * sum(CONDITIONS[m] for m in matched) / evaluated) if evaluated else None
    return {"symbol": c.symbol, "tf": c.tf, "mode": c.mode, "score": score, "matched": matched, "reasons": reasons,
            "not_evaluated": not_eval, "last_close": float(cl[-1]),
            "change_pct": round(float(cl[-1] / cl[-2] * 100 - 100), 2), "volume": int(v[-1])}
