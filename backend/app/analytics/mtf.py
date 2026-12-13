# Ported from market-intelligence-terminal backend/app/analytics/mtf.py (logic unchanged; imports adapted).
"""Multi-timeframe trend engine with transparent weights.

Per timeframe score s ∈ [-1, 1]:
    s = 0.5·structure + 0.3·ema_alignment + 0.2·momentum
      structure      = +1 if last BOS/CHoCH bullish, −1 if bearish, 0 if none
      ema_alignment  = +1 close>EMA20>EMA50, −1 close<EMA20<EMA50, ±0.5 if only close vs EMA50 agrees, else 0
      momentum       = clip((RSI14 − 50)/25, −1, 1)
    confidence     = 100·|s|·agreement, agreement = share of non-zero components with sign(s)
Combined C = Σ w_tf·s_tf with w = {15m: .15, 1h: .20, 1d: .35, 1w: .30}
    ≥ .6 strong bullish · ≥ .2 bullish · ≤ −.6 strong bearish · ≤ −.2 bearish · else neutral
If one timeframe is ≥ +.2 and another ≤ −.2 the result is flagged `conflicted` and explained;
a conflicted result is never reported as "strong".
"""
from __future__ import annotations

import numpy as np

from app.market_data.models import Candles
from .indicators import atr, ema, rsi
from .smc import analyze

WEIGHTS = {"15m": 0.15, "1h": 0.20, "1d": 0.35, "1w": 0.30}
NAMES = {"15m": "15-minute", "1h": "1-hour", "1d": "Daily", "1w": "Weekly"}


def label(x: float) -> str:
    if x >= 0.6:
        return "strong bullish"
    if x >= 0.2:
        return "bullish"
    if x <= -0.6:
        return "strong bearish"
    if x <= -0.2:
        return "bearish"
    return "neutral"


def timeframe_view(c: Candles) -> dict:
    if len(c) < 60:
        return {"tf": c.tf, "available": False, "reason": f"only {len(c)} bars"}
    smc = analyze(c)
    cl = c.c
    e20, e50 = ema(cl, 20), ema(cl, 50)
    r = rsi(cl, 14)
    a = atr(c.h, c.l, cl, 14)
    last = float(cl[-1])
    ev = smc["structure_events"][-1] if smc["structure_events"] else None
    structure = 0 if ev is None else (1 if ev["direction"] == "bullish" else -1)
    if last > e20[-1] > e50[-1]:
        ema_al = 1.0
    elif last < e20[-1] < e50[-1]:
        ema_al = -1.0
    else:
        ema_al = 0.5 if last > e50[-1] else -0.5
    mom = float(np.clip((r[-1] - 50) / 25, -1, 1))
    s = 0.5 * structure + 0.3 * ema_al + 0.2 * mom
    comps = [x for x in (structure, ema_al, mom) if abs(x) > 1e-9]
    agree = (sum(1 for x in comps if np.sign(x) == np.sign(s)) / len(comps)) if comps and s != 0 else 0
    atr_pct = a / cl * 100
    pctile = float((atr_pct[-100:] < atr_pct[-1]).mean() * 100)
    fresh_obs = [z for z in smc["order_blocks"] if z["status"] == "fresh"]
    nearest_ob = min(fresh_obs, key=lambda z: abs(z["distance_pct"]), default=None)
    sup = next((lv for lv in smc["levels"] if lv["type"] == "support"), None)
    res = next((lv for lv in reversed(smc["levels"]) if lv["type"] == "resistance"), None)
    return {
        "tf": c.tf, "name": NAMES.get(c.tf, c.tf), "available": True,
        "score": round(s, 3), "direction": label(s), "confidence": round(100 * abs(s) * agree),
        "components": {"structure": structure, "ema_alignment": ema_al, "momentum": round(mom, 2)},
        "structure": {"trend": smc["trend"], "last_event": ev and {k: ev[k] for k in ("type", "direction", "level", "time")},
                      "last_swings": [s_["label"] for s_ in smc["swings"][-4:] if s_["label"]]},
        "momentum": {"rsi14": round(float(r[-1]), 1), "roc10_pct": round(float(cl[-1] / cl[-11] * 100 - 100), 2)},
        "volatility": {"atr14": round(float(a[-1]), 2), "atr_pct": round(float(atr_pct[-1]), 2),
                       "atr_pct_percentile_100": round(pctile)},
        "support": sup, "resistance": res,
        "nearest_fresh_ob": nearest_ob and {k: nearest_ob[k] for k in ("direction", "top", "bottom", "distance_pct", "distance_atr")},
    }


def combine(views: list[dict]) -> dict:
    avail = [v for v in views if v.get("available")]
    if not avail:
        return {"status": "unavailable", "score": None, "conflicted": False, "explanation": "No timeframe had enough data."}
    wsum = sum(WEIGHTS[v["tf"]] for v in avail)
    score = sum(WEIGHTS[v["tf"]] * v["score"] for v in avail) / wsum
    bulls = [v["name"] for v in avail if v["score"] >= 0.2]
    bears = [v["name"] for v in avail if v["score"] <= -0.2]
    conflicted = bool(bulls and bears)
    status = label(score)
    if conflicted and status.startswith("strong"):
        status = status.replace("strong ", "")
    if conflicted:
        higher = {"Daily", "Weekly"}
        if set(bulls) & higher and not set(bears) & higher:
            why = f"Higher timeframes ({', '.join(bulls)}) are bullish while {', '.join(bears)} is bearish — reads as a pullback inside an uptrend, not a confirmed reversal."
        elif set(bears) & higher and not set(bulls) & higher:
            why = f"Higher timeframes ({', '.join(bears)}) are bearish while {', '.join(bulls)} is bullish — reads as a bounce inside a downtrend, not a confirmed reversal."
        else:
            why = f"Bullish: {', '.join(bulls)}; bearish: {', '.join(bears)}. Timeframes disagree; no directional signal is forced."
    else:
        why = f"{len(avail)} of {len(views)} timeframes available; weighted score {score:+.2f} → {status}."
    missing = [v["tf"] for v in views if not v.get("available")]
    return {"status": status + (" (conflicted)" if conflicted else ""), "score": round(score, 3), "conflicted": conflicted,
            "explanation": why, "weights": WEIGHTS, "missing_timeframes": missing}
