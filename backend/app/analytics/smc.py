# Ported from market-intelligence-terminal backend/app/analytics/smc.py (logic unchanged; imports adapted).
"""Deterministic Smart Money Concepts engine.

Every rule is defined in docs/SMC_RULES.md. Key guarantee: a CONFIRMED item (swing, BOS/CHoCH,
order block, FVG, sweep) found when the engine sees bars [0..n) is reported identically when it
later sees bars [0..n+k). Only its *status* (fresh → mitigated → invalidated) evolves. Items that
can still change are labelled `developing`. tests/test_smc.py checks this property.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict

import numpy as np

from app.market_data.models import Candles
from .indicators import atr as _atr


@dataclass(frozen=True)
class SmcParams:
    left: int = 3              # swing fractal: bars to the left
    right: int = 3             # swing fractal: bars to the right (= confirmation delay)
    disp_mult: float = 1.0     # displacement: candle body >= disp_mult × ATR14
    ob_lookback: int = 10      # bars searched back from the leg extreme for the OB candle
    fvg_min_atr: float = 0.10  # FVG gap must be >= this × ATR14
    eq_tol_atr: float = 0.10   # equal highs/lows tolerance, × ATR14
    vol_mult: float = 1.5      # volume confirmation: v >= vol_mult × SMA20(v) of prior bars
    sr_tol_atr: float = 0.50   # S/R clustering tolerance, × ATR14
    history: int = 300         # bars of zones/events returned to the client


@dataclass
class Swing:
    idx: int
    kind: str          # "high" | "low"
    price: float
    confirm_idx: int
    label: str | None = None  # HH / LH / HL / LL


def find_swings(h: np.ndarray, l: np.ndarray, left: int, right: int) -> tuple[list[Swing], list[Swing]]:
    """Confirmed swings + developing (unconfirmed) candidates in the last `right` bars."""
    n = len(h)
    confirmed: list[Swing] = []
    developing: list[Swing] = []
    for i in range(left, n):
        lh, ll = h[i - left:i].max(), l[i - left:i].min()
        rh = h[i + 1:i + right + 1]
        rl = l[i + 1:i + right + 1]
        complete = i + right < n
        if h[i] > lh and (len(rh) == 0 or h[i] >= rh.max()):
            (confirmed if complete else developing).append(Swing(i, "high", float(h[i]), i + right))
        if l[i] < ll and (len(rl) == 0 or l[i] <= rl.min()):
            (confirmed if complete else developing).append(Swing(i, "low", float(l[i]), i + right))
    prev = {"high": None, "low": None}
    for s in confirmed:
        p = prev[s.kind]
        if p is not None:
            s.label = ("HH" if s.price > p.price else "LH") if s.kind == "high" else ("HL" if s.price > p.price else "LL")
        prev[s.kind] = s
    return confirmed, developing


def _vol_ratio(v: np.ndarray, t: int) -> float | None:
    if t < 5 or v[max(0, t - 20):t].sum() == 0:
        return None
    return float(v[t] / v[max(0, t - 20):t].mean())


def analyze(c: Candles, p: SmcParams = SmcParams()) -> dict:
    o, h, l, cl, v, ts = c.o, c.h, c.l, c.c, c.v, c.t
    n = len(cl)
    if n < p.left + p.right + 5:
        return {"error": "not enough bars", "bars": n}
    a = _atr(h, l, cl, 14)
    swings, developing = find_swings(h, l, p.left, p.right)
    by_confirm: dict[int, list[Swing]] = {}
    for s in swings:
        by_confirm.setdefault(s.confirm_idx, []).append(s)

    # ---------- structure: BOS / CHoCH (close-based, evaluated bar by bar) ----------
    events, obs = [], []
    trend = 0
    act_hi: Swing | None = None
    act_lo: Swing | None = None
    ob_seen: set[int] = set()
    for t in range(n):
        for s in by_confirm.get(t - 1, []):  # swing confirmed at close of t-1 is usable from bar t
            if s.kind == "high":
                act_hi = s
            else:
                act_lo = s
        for direction, sw in ((1, act_hi), (-1, act_lo)):
            if sw is None:
                continue
            broke = cl[t] > sw.price if direction == 1 else cl[t] < sw.price
            if not broke:
                continue
            kind = "CHoCH" if trend == -direction else "BOS"
            vr = _vol_ratio(v, t)
            events.append({
                "idx": t, "time": int(ts[t]), "type": kind,
                "direction": "bullish" if direction == 1 else "bearish",
                "level": sw.price, "swing_time": int(ts[sw.idx]),
                "volume_ratio": None if vr is None else round(vr, 2),
                "volume_confirmed": None if vr is None else vr >= p.vol_mult,
                "initial": trend == 0,
            })
            trend = direction
            ob = _order_block(o, h, l, cl, v, ts, a, sw.idx, t, direction, p)
            if ob and ob["_j"] not in ob_seen:
                ob_seen.add(ob["_j"])
                ob["structure_event"] = kind
                obs.append(ob)
            if direction == 1:
                act_hi = None
            else:
                act_lo = None

    last = float(cl[-1])
    last_atr = float(a[-1])
    for ob in obs:
        _zone_status(ob, h, l, cl, ts, ob["_t"], fvg=False)
        _distance(ob, last, last_atr)
        ob.pop("_j"); ob.pop("_t")

    fvgs = _fvgs(h, l, cl, ts, a, p)
    for z in fvgs:
        _distance(z, last, last_atr)

    pools, sweeps = _liquidity(swings, h, l, cl, ts, a, p)
    pd_zone = _premium_discount(swings, last)
    levels = _sr_levels(swings, last, last_atr, p, n)

    cut = int(ts[max(0, n - p.history)])
    recent = lambda xs, key="time": [x for x in xs if x[key] >= cut]  # noqa: E731

    out = {
        "symbol": c.symbol, "tf": c.tf, "mode": c.mode, "bars": n, "last_close": last, "atr14": round(last_atr, 4),
        "params": asdict(p),
        "trend": {1: "bullish", -1: "bearish", 0: "undefined"}[trend],
        "swings": [_sw(s, ts) for s in swings if ts[s.idx] >= cut],
        "developing_swings": [{**_sw(s, ts), "status": "developing"} for s in developing],
        "structure_events": recent(events),
        "order_blocks": [z for z in obs if z["formation_time"] >= cut or z["status"] != "invalidated"],
        "fvgs": [z for z in fvgs if z["status"] != "invalidated"][-25:],
        "liquidity_pools": pools[-12:],
        "sweeps": recent(sweeps),
        "premium_discount": pd_zone,
        "levels": levels,
    }
    out["chart_zones"] = _chart_zones(out, ts)
    out["chart_markers"] = _chart_markers(out)
    return out


# ---------------------------------------------------------------- order blocks
def _order_block(o, h, l, cl, v, ts, a, s_idx: int, t: int, direction: int, p: SmcParams) -> dict | None:
    """OB = last opposite-colour candle before the displacement leg that broke structure."""
    seg = slice(s_idx, t + 1)
    m = s_idx + int(np.argmin(l[seg]) if direction == 1 else np.argmax(h[seg]))
    j = None
    for k in range(m, max(-1, m - p.ob_lookback - 1), -1):
        if (direction == 1 and cl[k] < o[k]) or (direction == -1 and cl[k] > o[k]):
            j = k
            break
    if j is None:
        return None
    bodies = (cl[j + 1:t + 1] - o[j + 1:t + 1]) * direction
    disp = bodies / a[j + 1:t + 1]
    if len(disp) == 0 or disp.max() < p.disp_mult:
        return None  # no displacement → not an order block
    has_fvg = any(
        (l[k] > h[k - 2]) if direction == 1 else (h[k] < l[k - 2])
        for k in range(max(j + 2, 2), t + 1)
    )
    vr = _vol_ratio(v, t)
    top, bot = float(h[j]), float(l[j])
    bull = direction == 1
    return {
        "_j": j, "_t": t, "kind": "order_block", "direction": "bullish" if bull else "bearish",
        "top": top, "bottom": bot, "origin_time": int(ts[j]), "formation_time": int(ts[t]),
        "displacement_atr": round(float(disp.max()), 2), "has_fvg": bool(has_fvg),
        "volume_confirmed": None if vr is None else vr >= p.vol_mult,
        "confirmation": (f"Confirmed at close of break bar: close beyond swing with displacement body "
                         f"{disp.max():.2f}×ATR14 ≥ {p.disp_mult}×ATR14"),
        "invalidation": f"Close {'below' if bull else 'above'} {bot if bull else top:.2f}",
    }


def _zone_status(z: dict, h, l, cl, ts, start: int, fvg: bool) -> None:
    bull = z["direction"] == "bullish"
    z["status"], z["mitigated_time"], z["invalidated_time"] = "fresh", None, None
    for k in range(start + 1, len(cl)):
        touched = l[k] <= z["top"] if bull else h[k] >= z["bottom"]
        if fvg:
            broken = l[k] <= z["bottom"] if bull else h[k] >= z["top"]  # gap fully filled
        else:
            broken = cl[k] < z["bottom"] if bull else cl[k] > z["top"]
        if touched and z["mitigated_time"] is None:
            z["mitigated_time"] = int(ts[k])
            z["status"] = "mitigated"
        if broken:
            z["invalidated_time"] = int(ts[k])
            z["status"] = "invalidated"
            return


def _distance(z: dict, price: float, a: float) -> None:
    if z["bottom"] <= price <= z["top"]:
        d = 0.0
    elif price > z["top"]:
        d = price - z["top"]
    else:
        d = price - z["bottom"]
    z["distance_pct"] = round(d / price * 100, 2)
    z["distance_atr"] = round(d / a, 2) if a else None
    z["price_inside"] = d == 0.0


# ---------------------------------------------------------------- FVG
def _fvgs(h, l, cl, ts, a, p: SmcParams) -> list[dict]:
    out = []
    for i in range(2, len(cl)):
        for bull in (True, False):
            lo, hi = (h[i - 2], l[i]) if bull else (h[i], l[i - 2])
            if hi - lo <= 0 or hi - lo < p.fvg_min_atr * a[i]:
                continue
            z = {"kind": "fvg", "direction": "bullish" if bull else "bearish", "top": float(hi), "bottom": float(lo),
                 "origin_time": int(ts[i - 1]), "formation_time": int(ts[i]), "size_atr": round(float((hi - lo) / a[i]), 2),
                 "confirmation": "Confirmed at close of the third candle of the 3-bar pattern",
                 "invalidation": f"Gap fully filled: price trades {'below' if bull else 'above'} {lo if bull else hi:.2f}"}
            _zone_status(z, h, l, cl, ts, i, fvg=True)
            out.append(z)
    return out


# ---------------------------------------------------------------- liquidity
def _liquidity(swings: list[Swing], h, l, cl, ts, a, p: SmcParams) -> tuple[list[dict], list[dict]]:
    pools, sweeps = [], []
    n = len(cl)
    for kind in ("high", "low"):
        ss = [s for s in swings if s.kind == kind]
        # sweeps: wick through a confirmed swing level and close back on the original side
        for s in ss:
            for k in range(s.confirm_idx + 1, n):
                through = h[k] > s.price if kind == "high" else l[k] < s.price
                if not through:
                    continue
                closed_back = cl[k] < s.price if kind == "high" else cl[k] > s.price
                if closed_back:
                    sweeps.append({"time": int(ts[k]), "idx": k, "side": "buy-side" if kind == "high" else "sell-side",
                                   "direction": "bearish" if kind == "high" else "bullish", "level": s.price,
                                   "swing_time": int(ts[s.idx]),
                                   "description": (f"Wick {'above' if kind == 'high' else 'below'} swing {kind} "
                                                   f"{s.price:.2f} and close back {'below' if kind == 'high' else 'above'}")})
                break
        # equal highs / lows between consecutive swings of the same kind
        for x, y in zip(ss, ss[1:]):
            tol = p.eq_tol_atr * a[y.idx]
            if abs(x.price - y.price) > tol:
                continue
            level = max(x.price, y.price) if kind == "high" else min(x.price, y.price)
            status, when = "untouched", None
            for k in range(y.confirm_idx + 1, n):
                if (h[k] > level) if kind == "high" else (l[k] < level):
                    back = cl[k] < level if kind == "high" else cl[k] > level
                    status, when = ("swept" if back else "taken"), int(ts[k])
                    break
            pools.append({"type": "equal_highs" if kind == "high" else "equal_lows", "level": level,
                          "times": [int(ts[x.idx]), int(ts[y.idx])], "confirmed_time": int(ts[y.confirm_idx]),
                          "tolerance": round(float(tol), 4), "status": status, "status_time": when})
    pools.sort(key=lambda d: d["confirmed_time"])
    sweeps.sort(key=lambda d: d["time"])
    return pools, sweeps


def _premium_discount(swings: list[Swing], price: float) -> dict | None:
    hi = next((s for s in reversed(swings) if s.kind == "high"), None)
    lo = next((s for s in reversed(swings) if s.kind == "low"), None)
    if not hi or not lo or hi.price <= lo.price:
        return None
    eq = (hi.price + lo.price) / 2
    pos = (price - lo.price) / (hi.price - lo.price) * 100
    zone = "premium" if price > eq else "discount" if price < eq else "equilibrium"
    if pos > 100 or pos < 0:
        zone = "outside range (above)" if pos > 100 else "outside range (below)"
    return {"range_high": hi.price, "range_low": lo.price, "equilibrium": eq, "position_pct": round(pos, 1), "zone": zone}


def _sr_levels(swings: list[Swing], price: float, a: float, p: SmcParams, n: int) -> list[dict]:
    pts = sorted(s.price for s in swings if s.idx >= n - 3 * p.history)
    clusters: list[list[float]] = []
    for x in pts:
        if clusters and x - clusters[-1][0] <= p.sr_tol_atr * a:  # complete-linkage: no chaining
            clusters[-1].append(x)
        else:
            clusters.append([x])
    lv = [{"price": round(float(np.mean(c)), 2), "touches": len(c),
           "type": "resistance" if np.mean(c) > price else "support"} for c in clusters if len(c) >= 2]
    sup = sorted([x for x in lv if x["type"] == "support"], key=lambda x: -x["price"])[:3]
    res = sorted([x for x in lv if x["type"] == "resistance"], key=lambda x: x["price"])[:3]
    return res[::-1] + sup


def _sw(s: Swing, ts) -> dict:
    confirm = int(ts[s.confirm_idx]) if s.confirm_idx < len(ts) else None  # None = not yet confirmed
    return {"time": int(ts[s.idx]), "kind": s.kind, "price": s.price, "label": s.label, "confirm_time": confirm}


def _chart_zones(r: dict, ts) -> list[dict]:
    zones = []
    obs = [z for z in r["order_blocks"] if z["status"] != "invalidated"][-6:]
    for z in obs:
        zones.append({"kind": "ob", "direction": z["direction"], "top": z["top"], "bottom": z["bottom"],
                      "start_time": z["origin_time"], "end_time": z["invalidated_time"], "status": z["status"],
                      "label": f"{'Bull' if z['direction'] == 'bullish' else 'Bear'} OB · {z['status']}"})
    for z in [z for z in r["fvgs"] if z["status"] == "fresh"][-6:]:
        zones.append({"kind": "fvg", "direction": z["direction"], "top": z["top"], "bottom": z["bottom"],
                      "start_time": z["origin_time"], "end_time": None, "status": z["status"], "label": "FVG"})
    return zones


def _chart_markers(r: dict) -> list[dict]:
    ms = []
    for e in r["structure_events"][-12:]:
        bull = e["direction"] == "bullish"
        ms.append({"time": e["time"], "position": "below" if bull else "above", "text": e["type"],
                   "color": "#22c55e" if bull else "#ef4444"})
    for s in r["sweeps"][-4:]:
        ms.append({"time": s["time"], "position": "above" if s["side"] == "buy-side" else "below", "text": "Sweep", "color": "#f59e0b"})
    return ms
