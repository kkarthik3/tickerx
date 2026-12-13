"""tredye-noti ``src/engine/orderblock-ranking.js``, line for line: the order-block funnel's per-stock
chart payload (zone, stop, targets, ATR, VWAP, displacement / origin / retest candles, fair value gap),
flow metrics in a chosen direction, the 0-100 setup score and the three sort modes."""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Any

from .js import cmp_num, first, jnum, jround, jsum, or_, truthy

IST_OFFSET_MS = 5.5 * 3600 * 1000


def round2(n: Any) -> float:
    return jround(jnum(n) * 100) / 100


def ist_bar_date(bar: dict | None) -> str:
    if not bar:
        return ""
    iso = bar.get("iso")
    if isinstance(iso, str) and re.match(r"^\d{4}-\d{2}-\d{2}", iso):
        return iso[:10]
    ts = jnum(bar["ts"]) if "ts" in bar else float("nan")
    if math.isfinite(ts) and ts > 0:
        return datetime.fromtimestamp((ts + IST_OFFSET_MS) / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
    return ""


def build_order_block_real_data(raw: list | None, is_bull: bool = False, ltp: Any = None, prev_close: Any = None,
                                quote_date: Any = None) -> dict | None:
    if not isinstance(raw, list) or len(raw) < 2:
        return None
    last_date = ist_bar_date(raw[-1])
    if truthy(quote_date) and last_date and last_date < quote_date:
        return None
    bars = [{"o": jnum(b.get("o")), "h": jnum(b.get("h")), "l": jnum(b.get("l")), "c": jnum(b.get("c")),
             "v": jnum(b.get("v") or 0)} for b in raw[-75:]]
    n = len(bars)
    last_close = bars[-1]["c"]
    live = jnum(or_(ltp, last_close))
    prev = jnum(prev_close or 0)
    if prev > 0 and n >= 60 and abs(last_close - prev) <= max(0.05, prev * 0.0025) \
            and abs(live - last_close) > max(0.5, last_close * 0.008):
        return None
    bars[-1]["c"] = live
    bars[-1]["h"] = max(bars[-1]["h"], live)
    bars[-1]["l"] = min(bars[-1]["l"], live)

    o, h, l, c, v, w, trs = [], [], [], [], [], [], []
    day_h, day_l = -math.inf, math.inf
    cum_pv = cum_v = 0.0
    for i, bar in enumerate(bars):
        o.append(round2(bar["o"]))
        h.append(round2(bar["h"]))
        l.append(round2(bar["l"]))
        c.append(round2(bar["c"]))
        v.append(jround(bar["v"]))
        day_h = max(day_h, bar["h"])
        day_l = min(day_l, bar["l"])
        vol = bar["v"] if bar["v"] > 0 else 1
        tp = (bar["h"] + bar["l"] + bar["c"]) / 3
        cum_pv += tp * vol
        cum_v += vol
        w.append(round2(cum_pv / cum_v))
        tr = bar["h"] - bar["l"] if i == 0 else max(bar["h"] - bar["l"], abs(bar["h"] - bars[i - 1]["c"]),
                                                    abs(bar["l"] - bars[i - 1]["c"]))
        trs.append(tr)
    sl_ = trs[-14:]
    raw_atr = jsum(sl_) / max(1, len(sl_))
    range_fb = max((day_h - day_l) / 10, live * 0.003)
    atr = max(0.05, round2(raw_atr if raw_atr > 0 else range_fb))

    best = -math.inf
    kb = max(0, min(n - 3, math.floor(n * 0.55)))
    for i in range(1, max(1, n - 2) + 1):
        disp = bars[i]["c"] - bars[i]["o"] if is_bull else bars[i]["o"] - bars[i]["c"]
        nd = (bars[i + 1]["c"] - bars[i + 1]["o"] if is_bull else bars[i + 1]["o"] - bars[i + 1]["c"]) if i + 1 < n else 0
        base = bars[i - 1]
        opp = atr * 0.35 if (base["c"] <= base["o"] if is_bull else base["c"] >= base["o"]) else 0
        rec = (i / n) * atr * 0.25
        score = disp + max(0, nd) * 0.5 + opp + rec
        if score > best:
            best = score
            kb = i - 1
    kb = max(0, min(n - 2, kb))
    ob_lo, ob_hi = bars[kb]["l"], bars[kb]["h"]
    if ob_hi - ob_lo < atr * 0.15:
        mid = (ob_lo + ob_hi) / 2
        ob_lo, ob_hi = mid - atr * 0.15, mid + atr * 0.15

    kub = ko = -1
    early_end = min(kb - 2, math.floor(n * 0.45))
    if early_end >= 2:
        early_best = 0
        for i in range(1, early_end + 1):
            d = bars[i]["c"] - bars[i]["o"] if is_bull else bars[i]["o"] - bars[i]["c"]
            if d > early_best:
                early_best = d
                kub = i
        if kub >= 1:
            for j in range(kub - 1, max(0, kub - 6) - 1, -1):
                if (bars[j]["c"] < bars[j]["o"]) if is_bull else (bars[j]["c"] > bars[j]["o"]):
                    ko = j
                    break

    kd, nearest = n - 1, math.inf
    for i in range(kb + 2, n):
        dist = abs(bars[i]["l"] - ob_hi) if is_bull else abs(bars[i]["h"] - ob_lo)
        if dist <= nearest:
            nearest, kd = dist, i

    f: list = [0, 0, -1, kd]
    if kb + 2 < n:
        if is_bull and bars[kb + 2]["l"] > bars[kb]["h"]:
            f = [round2(bars[kb]["h"]), round2(bars[kb + 2]["l"]), kb + 1, kd]
        elif not is_bull and bars[kb + 2]["h"] < bars[kb]["l"]:
            f = [round2(bars[kb + 2]["h"]), round2(bars[kb]["l"]), kb + 1, kd]

    vwap_end = w[-1] if truthy(w[-1]) else round2(live)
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
    return {"z": [e_lo, e_hi], "e": [e_lo, e_hi, e], "sl": sl, "t": [t1, t2], "op": [op_lo, op_hi], "a": atr,
            "hl": [round2(max(day_h, or_(prev_close, day_h))), round2(min(day_l, or_(prev_close, day_l)))],
            "vw": vwap_end, "k": {"iv": 5, "o": o, "h": h, "l": l, "c": c, "v": v, "w": w, "b": kb, "g": ko, "u": kub, "f": f}}


def directional_flow_metrics(c: dict, is_bull: bool) -> dict:
    want = "BULL" if is_bull else "BEAR"
    side = c.get("side")
    aligned = not truthy(side) or side == want
    checks = c.get("checks")
    total = jnum(or_(len(checks) if isinstance(checks, list) else None, or_(c.get("totalChecks"), 5)))
    if isinstance(checks, list) and checks:
        agree = sum(1 for ch in checks if ((ch.get("state") == want) if truthy(ch.get("state"))
                                            else (truthy(ch.get("bull")) if is_bull else not truthy(ch.get("bull")))))
    elif side == want:
        agree = jnum(c.get("agree") or 0)
    elif truthy(side) and side != "FLAT":
        agree = max(0, total - jnum(c.get("agree") or 0))
    else:
        agree = min(total, jnum(c.get("agree") or 0))
    strength = max(0, min(100, jnum(c.get("strengthScore") or 0))) if aligned else 0
    return {"aligned": aligned, "agreeInDir": agree, "strengthInDir": strength, "total": total}


def compute_setup_score(c: dict, is_bull: bool) -> float:
    flow_pts = directional_flow_metrics(c, is_bull)["strengthInDir"] * 0.6
    mom_pts = min(1, abs(jnum(c.get("chgPct") or 0)) / 5) * 20
    p = c.get("primaryOB")
    if is_bull:
        ob = c.get("bestBullOB") or (p if p and truthy(p.get("bull")) else None)
    else:
        ob = c.get("bestBearOB") or (p if p and not truthy(p.get("bull")) else None)
    pts = 0.0
    if ob and not truthy(ob.get("invalidated")) and ob.get("status") != "MITIGATED":
        dist = ob.get("distPct")
        if ob.get("status") == "IN_ZONE" or dist == 0:
            pts = 20
        elif ob.get("status") == "RETESTED_HELD":
            pts = 17 if dist is not None and dist <= 0.5 else 9 if dist is not None and dist <= 1.5 else 4
        elif dist is not None and dist <= 0.5:
            pts = 15
        elif dist is not None and dist <= 1.5:
            pts = 10
        else:
            pts = 5
        q = ob.get("quality")
        if isinstance(q, (int, float)) and not isinstance(q, bool) and math.isfinite(q):
            pts *= q / 100
    return jround((flow_pts + mom_pts + pts) * 10) / 10


def compare_order_block_candidates(a: dict, b: dict, is_bull: bool, sort: str = "MAX_GAINS") -> int:
    d = 1 if is_bull else -1
    ca, cb = abs(jnum(a.get("chgPct") or 0)), abs(jnum(b.get("chgPct") or 0))
    fa, fb = jnum(a.get("rupeeFlowCr") or 0) * d, jnum(b.get("rupeeFlowCr") or 0) * d
    da, db = directional_flow_metrics(a, is_bull), directional_flow_metrics(b, is_bull)
    if sort == "SETUP_SCORE":
        return cmp_num(first(int(db["aligned"]) - int(da["aligned"]),
                             compute_setup_score(b, is_bull) - compute_setup_score(a, is_bull),
                             db["agreeInDir"] - da["agreeInDir"], db["strengthInDir"] - da["strengthInDir"],
                             fb - fa, cb - ca))
    if sort == "FLOW_SCORE":
        return cmp_num(first(int(db["aligned"]) - int(da["aligned"]), db["agreeInDir"] - da["agreeInDir"],
                             db["strengthInDir"] - da["strengthInDir"], fb - fa, cb - ca))
    return cmp_num(first(cb - ca, int(db["aligned"]) - int(da["aligned"]),
                         db["strengthInDir"] - da["strengthInDir"], fb - fa))
