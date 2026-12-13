"""market-lab's order blocks beside Tredye's, for the Order Flow view (Phase 10).

Runs market-lab's own detector (``app.analytics.lab``: swing structure, then for each break the last
opposite-colour candle before the move, kept while no close goes through it), unchanged, on the same
5-minute session candles the view draws for a stock. Picks the unbroken block on the stock's side that
is nearest the price (market-lab's own "nearest" rule), and says whether it overlaps Tredye's block.

The view can show either block, or both. When it shows market-lab's, the reference levels around it
(zone band, S / R lines, the opposing zone) are drawn with Tredye's level geometry
(``ranking.build_order_block_real_data``), applied to market-lab's zone; ``levels_for_zone`` is that
geometry and a test checks that it reproduces Tredye's levels exactly for Tredye's own zone. The setup
score, the ranking and the alerts stay Tredye's. Nothing here places or suggests an order."""
from __future__ import annotations

import math
from typing import Any

import pandas as pd

from app.analytics.lab import smc as lab_smc
from app.analytics.lab import structure as lab_structure
from .js import jnum, or_, truthy
from .ranking import round2

MODES = ("tredye", "lab", "both")
SWING = 2          # market-lab reads 5-minute charts with 2-bar swings (analytics.service, smartmoney.feed)
MIN_BARS = 10


def _tail(raw: list[dict]) -> list[dict]:
    """The candles ``build_order_block_real_data`` keeps (the last 75), so block indexes line up."""
    return raw[-75:]


def _frame(bars: list[dict]) -> pd.DataFrame:
    idx = pd.to_datetime([int(jnum(b.get("ts"))) for b in bars], unit="ms", utc=True)
    return pd.DataFrame({"open": [jnum(b.get("o")) for b in bars], "high": [jnum(b.get("h")) for b in bars],
                         "low": [jnum(b.get("l")) for b in bars], "close": [jnum(b.get("c")) for b in bars],
                         "volume": [jnum(b.get("v") or 0) for b in bars]}, index=idx)


def lab_block(raw: list[dict] | None, is_bull: bool, ltp: Any = None) -> dict | None:
    """market-lab's nearest unbroken block on this side, on the view's candles; None when there is none."""
    if not isinstance(raw, list) or len(raw) < MIN_BARS:
        return None
    bars = _tail(raw)
    df = _frame(bars)
    if df.index.has_duplicates or not df.index.is_monotonic_increasing:
        return None
    a = lab_structure.analyse(df, SWING)
    want = 1 if is_bull else -1
    obs = [z for z in lab_smc.order_blocks(a["df"], a["events"]) if not z["broken"] and z["dir"] == want]
    if not obs:
        return None
    last = jnum(or_(ltp, bars[-1]["c"]))
    z = min(obs, key=lambda z: abs((z["lo"] + z["hi"]) / 2 - last))
    pos = {t: i for i, t in enumerate(df.index)}
    return {"z": [round2(z["lo"]), round2(z["hi"])], "b": pos[z["time"]], "formed": pos[z["formed"]],
            "type": z["type"], "tested": bool(z["tested"]), "events": int(len(a["events"]))}


def overlap(a: list | None, b: list | None) -> bool | None:
    """Do two [lo, hi] zones share any price? None when either is missing."""
    if not a or not b:
        return None
    return min(a[1], b[1]) >= max(a[0], b[0])


def _day(bars: list[dict], live: float) -> tuple[float, float]:
    """Session high / low as ``build_order_block_real_data`` sees them (the last candle carries the live price)."""
    hs = [jnum(b.get("h")) for b in bars]
    ls = [jnum(b.get("l")) for b in bars]
    hs[-1], ls[-1] = max(hs[-1], live), min(ls[-1], live)
    return max(hs), min(ls)


def levels_for_zone(raw: list[dict], ob_lo: float, ob_hi: float, is_bull: bool, live: float, atr: float) -> dict:
    """Tredye's reference levels (``ranking.build_order_block_real_data``, same arithmetic) around a zone."""
    day_h, day_l = _day(_tail(raw), live)
    zw = ob_hi - ob_lo
    e_lo, e_hi, e = round2(ob_lo), round2(ob_hi), round2((ob_lo + ob_hi) / 2)
    span = max(atr * 3.2, (day_h - day_l) * 0.55, zw * 2.5)
    if is_bull:
        sl = round2(ob_lo - max(atr * 0.4, zw * 0.22))
        r = max(e - sl, atr * 0.5)
        t1 = round2(min(max(live + atr * 0.35, e + r * 1.45), day_h + span * 0.55))
        t2 = round2(min(max(max(day_h + atr * 0.35, e + r * 2.35), t1 + atr * 0.3), max(day_h, live) + span * 0.8))
        op_lo, op_hi = round2(t2 - atr * 0.35), round2(t2 + atr * 0.25)
    else:
        sl = round2(ob_hi + max(atr * 0.4, zw * 0.22))
        r = max(sl - e, atr * 0.5)
        t1 = round2(max(min(live - atr * 0.35, e - r * 1.45), day_l - span * 0.55))
        t2 = round2(max(min(min(day_l - atr * 0.35, e - r * 2.35), t1 - atr * 0.3), min(day_l, live) - span * 0.8))
        op_lo, op_hi = round2(t2 - atr * 0.25), round2(t2 + atr * 0.35)
    return {"z": [e_lo, e_hi], "e": [e_lo, e_hi, e], "sl": sl, "t": [t1, t2], "op": [op_lo, op_hi]}


def _gap_and_retest(k: dict, b: int, is_bull: bool, ob_lo: float, ob_hi: float) -> list:
    """The view's ``k.f`` for a block at candle ``b``: the fair-value gap the next candles left, and the
    candle that came back nearest the block (the same rule ``build_order_block_real_data`` uses)."""
    h, l, n = k["h"], k["l"], len(k["c"])
    kd, nearest = n - 1, math.inf
    for i in range(b + 2, n):
        dist = abs(l[i] - ob_hi) if is_bull else abs(h[i] - ob_lo)
        if dist <= nearest:
            nearest, kd = dist, i
    if b + 2 < n:
        if is_bull and l[b + 2] > h[b]:
            return [round2(h[b]), round2(l[b + 2]), b + 1, kd]
        if not is_bull and h[b + 2] < l[b]:
            return [round2(h[b + 2]), round2(l[b]), b + 1, kd]
    return [0, 0, -1, kd]


def as_lab(x: dict, raw: list[dict], lb: dict, is_bull: bool, ltp: Any) -> dict:
    """Tredye's chart payload with market-lab's block drawn instead (candles, VWAP and day range unchanged)."""
    bars = _tail(raw)
    live = jnum(or_(ltp, bars[-1]["c"]))
    lo, hi = lb["z"]
    y = {**x, **levels_for_zone(raw, lo, hi, is_bull, live, jnum(x["a"]))}
    k = dict(x["k"])
    k["b"], k["g"], k["u"] = lb["b"], -1, -1        # market-lab marks one block; no morning origin block
    k["f"] = _gap_and_retest(k, lb["b"], is_bull, lo, hi)
    y["k"] = k
    y["src"] = "lab"
    return y


def attach(item: dict, raw: list[dict] | None, is_bull: bool, ltp: Any, mode: str) -> None:
    """Adds market-lab's block and the agreement to a funnel item that has a real chart (``item['x']``)."""
    x = item.get("x")
    if not truthy(x) or not raw:
        return
    try:
        lb = lab_block(raw, is_bull, ltp)
    except Exception:          # a frame market-lab cannot read must not break Tredye's view
        lb = None
    item["lab"] = lb
    item["agree"] = overlap(x["z"], lb["z"]) if lb else None
    x["src"] = "tredye"
    if mode == "lab":
        if lb:
            item["x"] = as_lab(x, raw, lb, is_bull, ltp)
        else:
            x["src"] = "tredye-fallback"      # market-lab found no block on this side: Tredye's is shown, and said so
    elif mode == "both" and lb:
        x["lab"] = {"z": lb["z"], "b": lb["b"], "type": lb["type"], "tested": lb["tested"]}
