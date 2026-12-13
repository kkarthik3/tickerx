"""tredye-noti ``src/engine/orderblocks.js``, line for line: Tredye's order-block detector (trailing
ATR, no look-ahead), block quality rules from tredye's retest backtest, closed-candle filter and the
actionable block per flow side with its reference levels (for review only; nothing is executed)."""
from __future__ import annotations

import math
from functools import cmp_to_key
from typing import Any

from .js import UNDEF, cmp_num, first, fixed, ist_hhmm, ist_minute, jnum, jsum, locale_in, nz, truthy

OB_RULES = {"maxDistPct": 1.5, "maxZoneAtr": 2.5, "idealZoneAtr": [0.5, 1.5], "staleBars": 60, "agingBars": 30,
            "strongImpulse": 5, "extremeImpulse": 8, "stopAtr": 0.5, "lateMinuteIST": 14 * 60 + 30, "atrLookback": 14}


def to_candle_tuple(c: Any) -> list | None:
    if isinstance(c, (list, tuple)):
        return list(c)
    if not isinstance(c, dict):
        return None
    if "ts" in c:
        t = math.floor(jnum(c["ts"]) / 1000)
    else:
        t = jnum(nz(c.get("t"), nz(c.get("time"), 0)))

    def g(a: str, b: str) -> float:
        v = c.get(a)
        if v is None:
            v = c[b] if b in c else UNDEF
        return jnum(v)
    return [t, g("o", "open"), g("h", "high"), g("l", "low"), g("c", "close"), jnum(nz(c.get("v"), nz(c.get("volume"), 0)))]


def _finite(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def detect_order_blocks(raw: list | None = None, options: dict | None = None) -> list[dict]:
    options = options or {}
    if not isinstance(raw, list) or len(raw) < 8:
        return []
    candles = [c for c in (to_candle_tuple(x) for x in raw) if c and _finite(c[2]) and _finite(c[3])]
    if len(candles) < 8:
        return []
    max_blocks = nz(options.get("maxBlocks"), 4)
    atr_lb = max(1, nz(options.get("atrLookback"), 14))
    prefix = [0.0]
    for c in candles:
        prefix.append(prefix[-1] + max(0, c[2] - c[3]))

    def trailing(l: int) -> float:
        start = max(0, l - atr_lb)
        count = l - start
        avg = (prefix[l] - prefix[start]) / count if count > 0 else 0
        return avg if avg > 0 else max(1e-6, abs(candles[l][4]) * 0.0005)

    cands = []
    for l in range(3, len(candles) - 1):
        r = candles[l]
        avg_range = trailing(l)
        prev_w = candles[max(0, l - 6):l + 1]
        next_w = candles[l + 1:l + 4]
        for bull in (True, False):
            if (r[4] >= r[1]) if bull else (r[4] <= r[1]):
                continue
            closes = [c[4] for c in next_w]
            extreme = max(closes) if bull else min(closes)
            broke = extreme > max(c[2] for c in prev_w) if bull else extreme < min(c[3] for c in prev_w)
            move = extreme - r[3] if bull else r[2] - extreme
            if not broke or move < 1.8 * avg_range:
                continue
            break_idx = l + 1 + next((i for i, c in enumerate(next_w) if c[4] == extreme), -1)
            top, bot = r[2], r[3]
            post = candles[break_idx + 1:]
            mit = any((c[3] <= top) if bull else (c[2] >= bot) for c in post)
            invalidated = any((c[4] < bot) if bull else (c[4] > top) for c in post)
            vol = r[5]
            for c in next_w[:break_idx - l]:
                vol = vol + c[5]
            cands.append({"bull": bull, "side": "BULL" if bull else "BEAR", "action": "BUY" if bull else "SELL", "i": l,
                          "t": r[0], "timeIST": ist_hhmm(r[0]), "top": fixed(top), "bot": fixed(bot),
                          "mid": fixed((top + bot) / 2), "vol": vol, "str": fixed(move / avg_range), "mit": mit,
                          "invalidated": invalidated, "breakIdx": break_idx})
    cands.sort(key=cmp_to_key(lambda a, b: cmp_num(first(int(a["mit"]) - int(b["mit"]), b["str"] - a["str"]))))
    selected: list[dict] = []
    for ob in cands:
        overlaps = any(e["bull"] == ob["bull"] and ob["bot"] <= e["top"] and ob["top"] >= e["bot"] for e in selected)
        if not overlaps and len(selected) < max_blocks:
            selected.append(ob)
    return selected


def compute_ob_distance(ltp: Any, ob: dict | None) -> float | None:
    if not truthy(ltp) or not ob:
        return None
    if ob["bot"] <= ltp <= ob["top"]:
        return 0
    if ltp > ob["top"]:
        return fixed(((ltp - ob["top"]) / ltp) * 100, 3)
    return fixed(((ob["bot"] - ltp) / ltp) * 100, 3)


def score_ob_quality(ob: dict, ctx: dict) -> dict:
    q = 100
    notes = []
    atr = ctx.get("atr") or 0
    zone_atr = (ob["top"] - ob["bot"]) / atr if atr > 0 else None
    if zone_atr is not None:
        if zone_atr < OB_RULES["idealZoneAtr"][0]:
            q -= 10
            notes.append("thin zone")
        elif zone_atr >= OB_RULES["idealZoneAtr"][1]:
            q -= 10
            notes.append("wide zone")
    age = ctx.get("ageBars", 0)
    if age >= OB_RULES["staleBars"]:
        q -= 25
        notes.append("stale")
    elif age >= OB_RULES["agingBars"]:
        q -= 10
        notes.append("aging")
    if ob["str"] >= OB_RULES["extremeImpulse"]:
        q -= 35
        notes.append("extreme impulse")
    elif ob["str"] >= OB_RULES["strongImpulse"]:
        q -= 20
        notes.append("strong impulse")
    vwap, ltp = ctx.get("vwap") or 0, ctx.get("ltp") or 0
    if vwap > 0 and ltp > 0:
        with_vwap = ltp > vwap if ob["bull"] else ltp < vwap
        if not with_vwap:
            q -= 15
            notes.append("against VWAP")
    if truthy(ctx.get("nowMs")) and ist_minute(ctx["nowMs"]) >= OB_RULES["lateMinuteIST"]:
        q -= 15
        notes.append("after 14:30")
    return {"quality": max(0, q), "notes": notes, "zoneAtr": None if zone_atr is None else fixed(zone_atr)}


def closed_candles(candles: list | None, candle_min: Any, now_ms: Any) -> list:
    tuples = [t for t in (to_candle_tuple(c) for c in (candles or [])) if t]
    if not tuples or not truthy(now_ms):
        return tuples
    last = tuples[-1]
    closes_at = (jnum(last[0]) + jnum(candle_min or 3) * 60) * 1000
    return tuples[:-1] if closes_at > now_ms else tuples


def _g(d: dict | None, k: str) -> Any:
    return None if d is None else d.get(k)


def locate_actionable_ob(stock: dict | None, detail: dict | None, flow: dict | None, opts: dict | None = None) -> dict:
    import time
    opts = opts or {}
    ltp = nz(_g(stock, "ltp"), nz(_g(detail, "ltp"), 0))
    now_ms = nz(opts.get("nowMs"), int(time.time() * 1000))
    candles = closed_candles(_g(detail, "candles") or [], _g(detail, "candle_min"), now_ms)
    all_obs = detect_order_blocks(candles, {"maxBlocks": 6})
    levels = _g(detail, "levels") or _g(stock, "levels") or []
    max_dist = nz(opts.get("maxDistPct"), OB_RULES["maxDistPct"])
    vwap = jnum(nz(_g(stock, "vwap"), nz(_g(detail, "vwap"), 0)))
    tail = candles[-OB_RULES["atrLookback"]:]
    atr = jsum(max(0, c[2] - c[3]) for c in tail) / len(tail) if tail else 0

    enriched = []
    for ob in all_obs:
        dist = compute_ob_distance(ltp, ob)
        in_zone = ob["bot"] <= ltp <= ob["top"]
        valid_side = ltp >= ob["bot"] if ob["bull"] else ltp <= ob["top"]
        if in_zone and not ob["invalidated"]:
            status = "IN_ZONE"
        elif not ob["mit"]:
            status = "UNTESTED"
        elif ob["mit"] and not ob["invalidated"] and valid_side:
            status = "RETESTED_HELD"
        else:
            status = "MITIGATED"
        age = len(candles) - 1 - ob["breakIdx"] if _finite(ob["breakIdx"]) else 0
        sq = score_ob_quality(ob, {"atr": atr, "ageBars": age, "ltp": ltp, "vwap": vwap, "nowMs": now_ms})
        enriched.append({**ob, "distPct": dist, "inZone": in_zone, "onValidSide": valid_side, "status": status,
                         "ageBars": age, "zoneAtr": sq["zoneAtr"], "quality": sq["quality"], "qualityNotes": sq["notes"]})

    def rank_status(s: str) -> int:
        return 0 if s == "IN_ZONE" else 1 if s == "UNTESTED" else 2

    def best(is_bull: bool) -> dict | None:
        valid = [ob for ob in enriched if ob["bull"] == is_bull and ob["onValidSide"] and not ob["invalidated"]
                 and ob["status"] != "MITIGATED" and (ob["distPct"] is None or ob["distPct"] <= max_dist)
                 and (ob["zoneAtr"] is None or ob["zoneAtr"] < OB_RULES["maxZoneAtr"])]
        valid.sort(key=cmp_to_key(lambda a, b: cmp_num(first(
            rank_status(a["status"]) - rank_status(b["status"]), b["quality"] - a["quality"],
            nz(a["distPct"], 999) - nz(b["distPct"], 999)))))
        return valid[0] if valid else None
    best_bull, best_bear = best(True), best(False)
    side = _g(flow, "side")
    want = True if side == "BULL" else False if side == "BEAR" else None
    primary = best_bull if want is True else best_bear if want is False else (enriched[0] if enriched else None)

    def find_level(label: str) -> Any:
        lv = next((x for x in levels if x.get("label") == label), None)
        return nz(lv.get("price") if lv else None, None)

    def sd(k: str) -> Any:
        return nz(_g(stock, k), nz(_g(detail, k), None))
    key_levels = {"s1": find_level("S1"), "s2": find_level("S2"), "r1": find_level("R1"), "r2": find_level("R2"),
                  "vah": sd("vah"), "val": sd("val"), "vwap": sd("vwap"), "poc": sd("poc")}

    plan = None
    sob = _g(stock, "ob")
    if primary and truthy(ltp):
        is_buy = primary["bull"]
        zw = max(primary["top"] - primary["bot"], ltp * 0.0015)
        pad = atr * OB_RULES["stopAtr"] if atr > 0 else zw * 0.25
        inv = fixed(primary["bot"] - pad) if is_buy else fixed(primary["top"] + pad)
        if is_buy:
            t1 = key_levels["r1"] if truthy(key_levels["r1"]) else _g(stock, "vah") if truthy(_g(stock, "vah")) else fixed(primary["top"] + zw * 2)
            t2 = key_levels["r2"] if truthy(key_levels["r2"]) else fixed(primary["top"] + zw * 3.5)
        else:
            t1 = key_levels["s1"] if truthy(key_levels["s1"]) else _g(stock, "val") if truthy(_g(stock, "val")) else fixed(primary["bot"] - zw * 2)
            t2 = key_levels["s2"] if truthy(key_levels["s2"]) else fixed(primary["bot"] - zw * 3.5)
        plan = {"action": "BUY ZONE (Bullish OB)" if is_buy else "SELL ZONE (Bearish OB)",
                "shortAction": "BUY OB" if is_buy else "SELL OB",
                "zoneText": f"₹{locale_in(primary['bot'], 2, 2)}–₹{locale_in(primary['top'], 2, 2)}",
                "bot": primary["bot"], "top": primary["top"], "mid": primary["mid"], "invalidation": fixed(inv),
                "target1": fixed(jnum(t1)) if truthy(t1) else None, "target2": fixed(jnum(t2)) if truthy(t2) else None,
                "vwap": key_levels["vwap"], "poc": key_levels["poc"]}
    elif sob and (jnum(sob.get("bull") or 0) > 0 or jnum(sob.get("bear") or 0) > 0):
        is_buy = side != "BEAR"
        near = nz(sob.get("near"), None)
        est = fixed(ltp * (1 - near / 100) if is_buy else ltp * (1 + near / 100)) if near is not None and truthy(ltp) else None

        def lvl(label: str) -> Any:
            lv = next((x for x in levels if x.get("label") == label), None)
            return nz(lv.get("price") if lv else None, None)
        plan = {"action": "BUY ZONE (Bullish OB)" if is_buy else "SELL ZONE (Bearish OB)",
                "shortAction": "BUY OB" if is_buy else "SELL OB",
                "zoneText": f"~₹{locale_in(est)}" if truthy(est) else "Fetching OB zone…",
                "bot": est, "top": est, "mid": est, "invalidation": None,
                "target1": lvl("R1" if is_buy else "S1"), "target2": lvl("R2" if is_buy else "S2"),
                "vwap": stock.get("vwap"), "poc": stock.get("poc")}
    return {"allOBs": enriched[:4], "primaryOB": primary, "bestBullOB": best_bull, "bestBearOB": best_bear,
            "keyLevels": key_levels, "referencePlan": plan, "summaryOB": sob or None}
