# Ported from market-intelligence-terminal backend/app/analytics/breadth.py (logic unchanged; imports adapted).
"""Market breadth and index-contribution analysis."""
from __future__ import annotations

from app.market_data.models import Candles, Quote


def breadth(quotes: dict[str, Quote], daily: dict[str, Candles], top: int = 5) -> dict:
    qs = list(quotes.values())
    adv = sum(1 for q in qs if q.change > 0)
    dec = sum(1 for q in qs if q.change < 0)
    unch = len(qs) - adv - dec
    by_pct = sorted(qs, key=lambda q: q.change_pct)
    row = lambda q: {"symbol": q.symbol, "ltp": round(q.ltp, 2), "change_pct": round(q.change_pct, 2), "volume": q.volume}  # noqa: E731
    highs, lows = [], []
    for s, c in daily.items():
        if len(c) < 200:
            continue
        w = c.tail(250)
        hi, lo, px = float(w.h.max()), float(w.l.min()), quotes[s].ltp if s in quotes else float(c.c[-1])
        if px >= hi * 0.99:
            highs.append({"symbol": s, "ltp": round(px, 2), "high_52w": round(hi, 2)})
        if px <= lo * 1.01:
            lows.append({"symbol": s, "ltp": round(px, 2), "low_52w": round(lo, 2)})
    return {
        "advances": adv, "declines": dec, "unchanged": unch,
        "ad_ratio": round(adv / dec, 2) if dec else None,
        "top_gainers": [row(q) for q in by_pct[::-1][:top]],
        "top_losers": [row(q) for q in by_pct[:top]],
        "volume_leaders": [row(q) for q in sorted(qs, key=lambda q: -q.volume)[:top]],
        "near_52w_high": highs, "near_52w_low": lows,
        "definition": "52-week proximity: last price within 1% of the 250-session high/low.",
    }


def contribution(index_quote: Quote, constituents: dict[str, Quote], weights: dict[str, float] | None) -> dict:
    """Contribution of each constituent to the index move, in index points.

    points_i = w_i × r_i × index_prev_close, where r_i is the constituent's return.
    Official free-float weights are licensed by NSE Indices. Without them we use EQUAL weights and
    say so — the result is an approximation and its sum will not match the actual index change.
    """
    method = "official weights"
    if not weights:
        weights = {s: 1 / len(constituents) for s in constituents} if constituents else {}
        method = "EQUAL-WEIGHT APPROXIMATION (official free-float weights not licensed)"
    rows = []
    for s, q in constituents.items():
        w = weights.get(s, 0.0)
        r = q.change_pct / 100
        rows.append({"symbol": s, "weight": round(w * 100, 2), "change_pct": round(q.change_pct, 2),
                     "points": round(w * r * index_prev(index_quote), 2)})
    rows.sort(key=lambda x: -x["points"])
    est = round(sum(r["points"] for r in rows), 2)
    return {"index": index_quote.symbol, "method": method, "actual_change_points": round(index_quote.change, 2),
            "estimated_change_points": est, "draggers": rows[::-1][:5], "drivers": rows[:5], "all": rows}


def index_prev(q: Quote) -> float:
    return q.prev_close
