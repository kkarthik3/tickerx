"""Order-block retest backtest (tredye-noti ``src/engine/ob-backtest.js`` and ``scripts/backtest-ob.js``).

The engine (``find_blocks_causal``, ``simulate``, ``backtest_day``, ``summarize_events``, ``mulberry32``) is a
line-by-line port, checked against tredye's JavaScript by a Node parity test. Block detection is causal: a
block exists only from the first bar its rule is met from closed candles. A trade is a limit at the zone's near
edge; conservative fills; target / stop / close; every trade has a random-entry control with the same side and
risk.

Differences from tredye's runner, all forced by data and labelled in the result:
- Candles come from the platform candle service: 3-minute bars when a live broker is connected (tredye used
  Upstox 3-minute history), otherwise Yahoo 5-minute bars (60 days). ``tf`` scales the bar-based constants that
  the original hard-coded for 3-minute bars (minute of day, the 30-minute horizon, the minimum session length);
  at 3 minutes they are tredye's values.
- Results are stored as a backtest run instead of printed.
"""
from __future__ import annotations

import math
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from .js import jstr, jsum

IMPULSE_K = 1.8
ATR_LOOKBACK = 14
HORIZON_BARS = 10  # 30 minutes on 3-minute candles
TARGETS = (1, 1.5, 2)
IST = timezone(timedelta(hours=5, minutes=30))


def trailing_avg(arr, end, n, pick):
    start = max(0, end - n)
    if end <= start:
        return 0
    return jsum(pick(arr[i]) for i in range(start, end)) / (end - start)


def _range(c):
    return max(0, c[2] - c[3])


def find_blocks_causal(day):
    out = []
    n = len(day)
    for l in range(3, n - 1):
        r = day[l]
        avg_range = trailing_avg(day, l, ATR_LOOKBACK, _range)
        if not avg_range > 0:
            avg_range = max(1e-6, abs(r[4]) * 0.0005)
        prev = day[max(0, l - 6):l + 1]
        prev_hi = max(c[2] for c in prev)
        prev_lo = min(c[3] for c in prev)
        for bull in (True, False):
            if (r[4] >= r[1]) if bull else (r[4] <= r[1]):
                continue
            born = -1
            extreme = -math.inf if bull else math.inf
            for k in range(l + 1, min(l + 3, n - 1) + 1):
                extreme = max(extreme, day[k][4]) if bull else min(extreme, day[k][4])
                broke = extreme > prev_hi if bull else extreme < prev_lo
                move = extreme - r[3] if bull else r[2] - extreme
                if broke and move >= IMPULSE_K * avg_range:
                    born = k
                    break
            if born < 0:
                continue
            move = extreme - r[3] if bull else r[2] - extreme
            avg_vol = trailing_avg(day, l, ATR_LOOKBACK, lambda c: c[5]) or 0
            imp_vol = jsum(c[5] for c in day[l:born + 1]) / (born - l + 1)
            fvg = born >= l + 2 and (day[l + 2][3] > r[2] if bull else day[l + 2][2] < r[3])
            out.append({"side": "BULL" if bull else "BEAR", "bull": bull, "i": l, "born": born,
                        "wickTop": r[2], "wickBot": r[3], "bodyTop": max(r[1], r[4]), "bodyBot": min(r[1], r[4]),
                        "str": move / avg_range, "volRatio": imp_vol / avg_vol if avg_vol > 0 else None,
                        "fvg": fvg, "atrAtBirth": avg_range})
    return out


def session_vwap_before(day, j):
    pv = 0
    v = 0
    for i in range(j):
        c = day[i]
        pv += ((c[2] + c[3] + c[4]) / 3) * c[5]
        v += c[5]
    return pv / v if v > 0 else None


def simulate(day, j, bull, entry, stop, horizon=HORIZON_BARS):
    R = abs(entry - stop)
    d = 1 if bull else -1
    n = len(day)
    first = {jstr(t): None for t in TARGETS}
    res: dict[str, Any] = {"R": R, "firstHit": first, "mfeR": 0, "maeR": 0}
    stopped = False
    stop_bar = -1
    for b in range(j, n):
        c = day[b]
        fav = d * (c[4] - entry) if b == j else (c[2] - entry if bull else entry - c[3])
        adv = entry - c[3] if bull else c[2] - entry
        stop_hit = c[3] <= stop if bull else c[2] >= stop
        if not stopped:
            if b > j:
                for t in TARGETS:
                    if first[jstr(t)] is None and not stop_hit and fav >= t * R:
                        first[jstr(t)] = "T"
            res["mfeR"] = max(res["mfeR"], (min(fav, 0) if stop_hit else fav) / R)
            res["maeR"] = max(res["maeR"], min(adv, R) / R)
            if stop_hit:
                stopped = True
                stop_bar = b
                for t in TARGETS:
                    if first[jstr(t)] is None:
                        first[jstr(t)] = "S"
        if b == j + horizon:
            res["ret30R"] = (d * (c[4] - entry)) / R
    last = day[n - 1][4]
    res["eodR"] = -1 if stopped else (d * (last - entry)) / R
    res["eodPct"] = (-R / entry) * 100 if stopped else ((d * (last - entry)) / entry) * 100
    for t in TARGETS:
        if first[jstr(t)] is None:
            first[jstr(t)] = "N"
    res["exp"] = {jstr(t): (t if first[jstr(t)] == "T" else -1 if first[jstr(t)] == "S" else res["eodR"]) for t in TARGETS}
    res["stopBar"] = stop_bar
    return res


def backtest_day(day, symbol="", date="", zones=("wick", "body"), stops=("zone25", "atr50"), max_touches=2,
                 rng=None, tf=3):
    """Every retest of every block in one session, for each zone / stop variant (tredye ``backtestDay``)."""
    import random
    rng = rng or random.random
    horizon = round(30 / tf)
    if not isinstance(day, list) or len(day) < 20:
        return []
    blocks = find_blocks_causal(day)
    events = []
    n = len(day)
    open0 = day[0][1]
    for zone_kind in zones:
        active = []
        for blk in blocks:
            top = blk["bodyTop"] if zone_kind == "body" else blk["wickTop"]
            bot = blk["bodyBot"] if zone_kind == "body" else blk["wickBot"]
            if not top > bot:
                continue
            overlaps = any(a["bull"] == blk["bull"] and a["deadAt"] > blk["born"] and bot <= a["top"] and top >= a["bot"]
                           and a["born"] <= blk["born"] for a in active)
            rec = {**blk, "top": top, "bot": bot, "deadAt": n}
            if overlaps:
                continue
            active.append(rec)
            bull = blk["bull"]
            touches = 0
            in_zone_prev = False
            excursion = 0
            j = blk["born"] + 1
            while j < n and touches < max_touches:
                c = day[j]
                touch = c[3] <= top if bull else c[2] >= bot
                if not touch:
                    in_zone_prev = False
                    away = c[2] - top if bull else bot - c[3]
                    excursion = max(excursion, away / blk["atrAtBirth"])
                    j += 1
                    continue
                if in_zone_prev:
                    j += 1
                    continue
                in_zone_prev = True
                touches += 1
                atr = trailing_avg(day, j, ATR_LOOKBACK, _range) or blk["atrAtBirth"]
                entry = min(top, c[1]) if bull else max(bot, c[1])
                vwap = session_vwap_before(day, j)
                prev_close = day[j - 1][4]
                feats = {"symbol": symbol, "date": date, "side": blk["side"], "zoneKind": zone_kind, "touch": touches,
                         "barOfDay": j, "minuteOfDay": 555 + j * tf, "barsSinceBirth": j - blk["born"],
                         "zonePct": ((top - bot) / entry) * 100, "zoneAtr": (top - bot) / atr, "str": blk["str"],
                         "volRatio": blk["volRatio"], "fvg": blk["fvg"], "excursionAtr": excursion,
                         "withVwap": None if vwap is None else (prev_close > vwap if bull else prev_close < vwap),
                         "dayMovePct": ((prev_close - open0) / open0) * 100 * (1 if bull else -1)}
                for stop_kind in stops:
                    if bull:
                        stop = bot - 0.5 * atr if stop_kind == "atr50" else bot - 0.25 * max(top - bot, entry * 0.0015)
                    else:
                        stop = top + 0.5 * atr if stop_kind == "atr50" else top + 0.25 * max(top - bot, entry * 0.0015)
                    if (not entry > stop) if bull else (not entry < stop):
                        continue
                    sim = simulate(day, j, bull, entry, stop, horizon)
                    cj = min(n - 2, blk["born"] + 1 + math.floor(rng() * max(1, n - blk["born"] - 2)))
                    c_entry = day[cj][1]
                    risk_frac = abs(entry - stop) / entry
                    c_stop = c_entry * (1 - risk_frac) if bull else c_entry * (1 + risk_frac)
                    control = simulate(day, cj, bull, c_entry, c_stop, horizon)
                    events.append({**feats, "stopKind": stop_kind, "riskPct": risk_frac * 100, **sim,
                                   "control": {"exp": control["exp"], "eodR": control["eodR"]}})
                close_beyond = c[4] < bot if bull else c[4] > top
                if close_beyond:
                    rec["deadAt"] = j
                    break
                excursion = 0
                j += 1
    return events


# ---------------------------------------------------------------------- aggregation
def _finite(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def mean(a):
    v = [x for x in a if _finite(x)]
    return jsum(v) / len(v) if v else None


def median(a):
    v = sorted(x for x in a if _finite(x))
    if not v:
        return None
    m = len(v) >> 1
    return v[m] if len(v) % 2 else (v[m - 1] + v[m]) / 2


def summarize_events(evs, target=1.5, cost_pct=0.05):
    n = len(evs)
    if not n:
        return {"n": 0}
    k = jstr(target)

    def pct(f):
        return (100 * len([e for e in evs if f(e)])) / n
    return {"n": n, "tFirstPct": pct(lambda e: e["firstHit"][k] == "T"), "sFirstPct": pct(lambda e: e["firstHit"][k] == "S"),
            "expR": mean([e["exp"][k] for e in evs]),
            "netR": mean([e["exp"][k] - cost_pct / e["riskPct"] for e in evs]),
            "netPct": mean([e["exp"][k] * e["riskPct"] - cost_pct for e in evs]),
            "ctrlExpR": mean([e["control"]["exp"][k] for e in evs]),
            "ret30R": mean([e.get("ret30R") for e in evs]), "eodR": mean([e["eodR"] for e in evs]),
            "mfeR": median([e["mfeR"] for e in evs]), "maeR": median([e["maeR"] for e in evs]),
            "riskPct": median([e["riskPct"] for e in evs])}


def mulberry32(a):
    """tredye's deterministic RNG for the random-entry control (32-bit integer arithmetic as in JS)."""
    m = 0xFFFFFFFF
    state = [a & m]

    def imul(x, y):
        return (x * y) & m

    def nxt():
        state[0] = (state[0] + 0x6D2B79F5) & m
        a_ = state[0]
        t = imul(a_ ^ (a_ >> 15), 1 | a_)
        t = ((t + imul(t ^ (t >> 7), 61 | t)) & m) ^ t
        return ((t ^ (t >> 14)) & m) / 4294967296
    return nxt


# ---------------------------------------------------------------------- the runner (scripts/backtest-ob.js)
def split_days(candles, tf=3):
    """Regular-session bars per IST date; only sessions that start at 09:15 and are nearly complete."""
    days: dict[str, list] = {}
    for c in candles:
        t = datetime.fromtimestamp(c[0], IST)
        mod = t.hour * 60 + t.minute
        if mod < 555 or mod >= 930:
            continue
        days.setdefault(t.date().isoformat(), []).append(c)
    need = round(0.8 * 375 / tf)   # tredye: 100 bars of 3 minutes
    out = []
    for d, bars in days.items():
        t0 = datetime.fromtimestamp(bars[0][0], IST)
        if len(bars) >= need and t0.hour * 60 + t0.minute == 555:
            out.append((d, bars))
    return out


def bucket(v, edges, fmt=lambda x: x):
    if v is None or not _finite(v):
        return "n/a"
    for i, e in enumerate(edges):
        if v < e:
            return f"{i} <{fmt(e)}"
    return f"{len(edges)} ≥{fmt(edges[-1])}"


def _hm(m):
    return f"{int(m // 60):02d}:{int(m % 60):02d}"


def _row(label, evs, halves, cost):
    s = summarize_events(evs, 1.5, cost)
    if not s["n"]:
        return {"label": label, "n": 0}
    return {"label": label, **s, "halves": [summarize_events([e for e in evs if h(e)], 1.5, cost).get("expR") for h in halves]}


def _table(title, evs, key, halves, cost):
    g: dict[str, list] = {}
    for e in evs:
        g.setdefault(str(key(e)), []).append(e)
    import re

    def natural(k):
        return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", k)]
    return {"title": title, "rows": [_row(k, g[k], halves, cost) for k in sorted(g, key=natural)]}


def report(events, cost=0.05) -> dict:
    """The tables of tredye's ``scripts/backtest-ob.js``, as data."""
    dates = sorted({e["date"] for e in events})
    if not dates:
        return {"tables": [], "dates": [], "baseline": None}
    mid = dates[len(dates) // 2]
    halves = [lambda e: e["date"] < mid, lambda e: e["date"] >= mid]
    base = [e for e in events if e["zoneKind"] == "wick" and e["stopKind"] == "zone25"]
    t1 = [e for e in base if e["touch"] == 1]
    tables = [
        _table("Zone × stop variant (all touches)", events, lambda e: f"{e['zoneKind']} / {e['stopKind']}", halves, cost),
        _table("Touch number (baseline)", base, lambda e: f"touch {e['touch']}", halves, cost),
        _table("Side (baseline, 1st touch)", t1, lambda e: e["side"], halves, cost),
        _table("Zone width % of price (1st touch)", t1, lambda e: bucket(e["zonePct"], [0.15, 0.25, 0.4, 0.6, 1]), halves, cost),
        _table("Zone width in ATR (1st touch)", t1, lambda e: bucket(e["zoneAtr"], [0.5, 1, 1.5, 2.5]), halves, cost),
        _table("Impulse strength str (1st touch)", t1, lambda e: bucket(e["str"], [2.5, 3.5, 5, 8]), halves, cost),
        _table("Impulse volume vs avg (1st touch)", t1, lambda e: bucket(e["volRatio"], [1, 1.5, 2.5, 4]), halves, cost),
        _table("Fair-value gap in impulse (1st touch)", t1, lambda e: "FVG" if e["fvg"] else "no FVG", halves, cost),
        _table("Excursion before retest, ATR (1st touch)", t1, lambda e: bucket(e["excursionAtr"], [1, 2, 4, 8]), halves, cost),
        _table("Bars from birth to retest (1st touch)", t1, lambda e: bucket(e["barsSinceBirth"], [3, 10, 30, 60]), halves, cost),
        _table("Time of retest IST (1st touch)", t1, lambda e: bucket(e["minuteOfDay"], [600, 690, 810, 870], _hm), halves, cost),
        _table("Price vs session VWAP at retest (1st touch)", t1,
               lambda e: "n/a" if e["withVwap"] is None else "with VWAP" if e["withVwap"] else "against VWAP", halves, cost),
        _table("Day move in trade direction % (1st touch)", t1, lambda e: bucket(e["dayMovePct"], [-1, 0, 1, 2]), halves, cost),
    ]
    return {"tables": tables, "dates": [dates[0], dates[-1]], "split": mid,
            "baseline": {"n": len(t1), "expR": mean([e["exp"]["1.5"] for e in t1])}}


def run(symbols: list[str] | None = None, days: int = 90, cost: float = 0.05, job: Any = None) -> dict:
    """Fetch candles for the F&O universe (or ``symbols``) and backtest every session (tredye ``main``)."""
    from app.core import aio
    from app.market_data import bars as barstore
    from app.market_data.models import ProviderError
    from app.market_data.registry import REGISTRY

    broker = REGISTRY.get()
    tf_name = "3m" if broker.mode == "live" else "5m"
    tf = 3 if tf_name == "3m" else 5
    if symbols is None:
        from app.smartmoney.feed import fno_list
        symbols = sorted(fno_list())
    since = time.time() - days * 86400
    rng = mulberry32(42)
    events: list[dict] = []
    sessions, errors, sources = 0, [], set()
    for i, sym in enumerate(symbols):
        try:
            c = aio.run(barstore.get_candles(sym, tf_name, 5000), timeout=120)
        except (ProviderError, TimeoutError) as e:
            errors.append(f"{sym}: {str(e)[:80]}")
            continue
        if c.mode == "demo":
            raise ProviderError("The demo provider has no real history; choose a real data source first.")
        sources.add(c.source)
        candles = [[int(t), float(o), float(h), float(lo), float(cl), float(v)]
                   for t, o, h, lo, cl, v in zip(c.t, c.o, c.h, c.l, c.c, c.v) if t >= since]
        for date, bars in split_days(candles, tf):
            sessions += 1
            events.extend(backtest_day(bars, symbol=sym, date=date, rng=rng, tf=tf))
        if job is not None:
            job.progress(i + 1, len(symbols), f"{sym}: {len(events):,} retests")
    rep = report(events, cost)
    return {"symbols": len(symbols), "sessions": sessions, "events": len(events), "tf": tf_name, "cost_pct": cost,
            "days": days, "sources": sorted(sources), "errors": errors[:20], "error_count": len(errors),
            "note": None if tf == 3 else "No live broker connected: Yahoo 5-minute bars (60 days) instead of tredye's "
                                         "3-minute bars, so results are not directly comparable with tredye's report.",
            **rep}


def job(symbols: list[str] | None = None, days: int = 90, cost: float = 0.05, job: Any = None) -> dict:
    """``run`` as a platform job; the report is stored in ``backtest_runs`` (tredye printed it to the console)."""
    from app.strategies import runs
    if not (1 <= int(days) <= 730):
        from app.core.errors import AppError
        raise AppError("days must be between 1 and 730", code="bad_days")
    if not (0 <= float(cost) <= 2):
        from app.core.errors import AppError
        raise AppError("cost must be between 0 and 2 (% round trip)", code="bad_cost")
    syms = [s.strip().upper() for s in symbols] if symbols else None
    title = f"Order-block retests · {', '.join(syms[:3]) + ('…' if len(syms) > 3 else '') if syms else 'F&O universe'} · {days} d"
    with runs.recorded("orderblock", title, {"symbols": syms, "days": days, "cost": cost}, job) as rec:
        res = run(syms, days, cost, job)
        rec["summary"] = {"symbols": res["symbols"], "sessions": res["sessions"], "events": res["events"],
                          "tf": res["tf"], "baseline": res.get("baseline")}
        rec["result"] = res
    return {"id": rec["id"], **res}
