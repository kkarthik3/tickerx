"""tredye-noti's tape engines, line for line:
- ``tape-flow.js``: POC, CVD (bar tick rule), buy % and volume from a stock's own 1-minute candles,
  used when the Tredye feed is from an older session;
- ``intraday-path.js``: a compact path of today's candles for the funnel lanes;
- ``aggressor.js``: trade-side (aggressor) volume from a broker's full quote feed (quote rule, then
  tick rule) and its volume-at-price split;
- ``live-path.js``: one intraday tape per symbol for the current session, from live ticks plus
  backfilled candles, aggregated to 3- and 5-minute views.
"""
from __future__ import annotations

import json
import math
import time
from datetime import date, datetime, timedelta, timezone
from functools import cmp_to_key
from typing import Any

from app.core import market_hours as mh

from .js import fixed, jnum, jround, truthy
from .orderblocks import to_candle_tuple

IST = timezone(timedelta(hours=5, minutes=30))
IST_MS = 5.5 * 3600 * 1000
OPEN_MIN, CLOSE_MIN = 9 * 60 + 15, 15 * 60 + 30


def _fin(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def now_ms() -> int:
    return int(time.time() * 1000)


# ---------------------------------------------------------------------- tape-flow.js
def tape_flow_stats(candles: Any, bins: int = 60, min_bars: int = 5) -> dict | None:
    if not isinstance(candles, list):
        return None
    bars = [c for c in candles if isinstance(c, (list, tuple)) and _fin(c[2]) and _fin(c[3]) and _fin(c[4])
            and len(c) > 5 and c[5] is not None and c[5] > 0]
    if len(bars) < min_bars:
        return None
    lo, hi, volume, up, down, cvd = math.inf, -math.inf, 0.0, 0.0, 0.0, 0.0
    prev = None
    for c in bars:
        lo, hi = min(lo, c[3]), max(hi, c[2])
        volume += c[5]
        if c[4] > c[1]:
            d = 1
        elif c[4] < c[1]:
            d = -1
        elif prev is None:
            d = 0
        else:
            d = 1 if c[4] > prev else -1 if c[4] < prev else 0
        if d > 0:
            up += c[5]
        elif d < 0:
            down += c[5]
        cvd += d * c[5]
        prev = c[4]
    span = hi - lo
    if not span > 0:
        poc = lo
    else:
        vap = [0.0] * bins
        step = span / bins
        for c in bars:
            a, b = (c[3] - lo) / step, (c[2] - lo) / step
            if b - a < 1e-9:
                vap[min(bins - 1, math.floor(a))] += c[5]
                continue
            for k in range(max(0, math.floor(a)), min(bins - 1, math.floor(b)) + 1):
                ov = min(b, k + 1) - max(a, k)
                if ov > 0:
                    vap[k] += c[5] * ov / (b - a)
        best = 0
        for k in range(1, bins):
            if vap[k] > vap[best]:
                best = k
        poc = lo + (best + 0.5) * step
    return {"poc": jround(poc * 100) / 100, "cvd": jround(cvd),
            "buyPct": jround((up / (up + down)) * 10000) / 100 if up + down > 0 else None,
            "volume": jround(volume), "bars": len(bars)}


# ---------------------------------------------------------------------- intraday-path.js
def _ist_date(sec: float) -> str:
    return datetime.fromtimestamp(sec, tz=IST).strftime("%Y-%m-%d")


def _ist_minute_sec(sec: float) -> int:
    t = datetime.fromtimestamp(sec, tz=IST)
    return t.hour * 60 + t.minute


def compact_intraday_path(candles: Any, prev_close: Any, interval_min: Any = 3, day: str | None = None) -> dict | None:
    prev = jnum(prev_close)
    if not isinstance(candles, list) or not candles or not prev > 0:
        return None
    tuples = [c for c in (to_candle_tuple(x) for x in candles)
              if c and _fin(c[0]) and _fin(c[1]) and _fin(c[4]) and c[4] > 0]
    tuples.sort(key=cmp_to_key(lambda a, b: (a[0] > b[0]) - (a[0] < b[0])))
    if not tuples:
        return None
    session = day or _ist_date(tuples[-1][0])
    today = [c for c in tuples if _ist_date(c[0]) == session and OPEN_MIN <= _ist_minute_sec(c[0]) < CLOSE_MIN]
    if not today:
        return None

    def bp(p: float) -> float:
        return jround((p / prev - 1) * 10000)
    return {"iv": jnum(interval_min) or 3, "t0": _ist_minute_sec(today[0][0]), "o": bp(today[0][1]),
            "c": [bp(c[4]) for c in today]}


# ---------------------------------------------------------------------- aggressor.js
def ist_date_key(ms: float) -> str:
    return datetime.fromtimestamp(jnum(ms) / 1000, tz=IST).strftime("%Y-%m-%d")


def _num(v: Any) -> float | None:
    n = jnum(v) if v is not None else None
    return n if n is not None and math.isfinite(n) else None


class AggressorTracker:
    def __init__(self, min_samples: int = 20) -> None:
        self.min_samples = min_samples
        self.by_symbol: dict[str, dict] = {}

    @staticmethod
    def _fresh(date_key: str, vtt: float) -> dict:
        return {"dateKey": date_key, "lastVtt": vtt, "lastLtp": None, "lastBid": None, "lastAsk": None, "lastDir": 0,
                "buyVol": 0.0, "sellVol": 0.0, "unclassifiedVol": 0.0, "samples": 0, "levels": {}, "firstTs": None}

    def update(self, symbol: str, tick: dict | None = None) -> dict | None:
        tick = tick or {}
        ltp, vtt = _num(tick.get("ltp")), _num(tick.get("vtt"))
        if not symbol or not ltp or ltp <= 0 or vtt is None:
            return self.get(symbol)
        dk = ist_date_key(tick.get("ts") or now_ms())
        st = self.by_symbol.get(symbol)
        if not st or st["dateKey"] != dk or vtt < st["lastVtt"]:
            st = self._fresh(dk, vtt)
            st["lastLtp"], st["lastBid"], st["lastAsk"] = ltp, _num(tick.get("bid")), _num(tick.get("ask"))
            self.by_symbol[symbol] = st
            return self.get(symbol)
        dvol = vtt - st["lastVtt"]
        if dvol > 0:
            d = 0
            bid, ask = st["lastBid"], st["lastAsk"]
            if ask and ask > 0 and ltp >= ask:
                d = 1
            elif bid and bid > 0 and ltp <= bid:
                d = -1
            elif bid and ask and bid > 0 and ask > bid:
                mid = (bid + ask) / 2
                d = 1 if ltp > mid else -1 if ltp < mid else 0
            if d == 0 and st["lastLtp"]:
                d = 1 if ltp > st["lastLtp"] else -1 if ltp < st["lastLtp"] else st["lastDir"]
            if d > 0:
                st["buyVol"] += dvol
            elif d < 0:
                st["sellVol"] += dvol
            else:
                st["unclassifiedVol"] += dvol
            if d != 0:
                st["lastDir"] = d
            st["samples"] += 1
            key = jround(ltp * 100)
            cell = st["levels"].setdefault(key, [0.0, 0.0, 0.0])
            cell[0 if d > 0 else 1 if d < 0 else 2] += dvol
            if st["firstTs"] is None:
                st["firstTs"] = jnum(tick.get("ts")) or now_ms()
        st["lastVtt"], st["lastLtp"] = vtt, ltp
        nb, na = _num(tick.get("bid")), _num(tick.get("ask"))
        if nb and nb > 0:
            st["lastBid"] = nb
        if na and na > 0:
            st["lastAsk"] = na
        return self.get(symbol)

    def get(self, symbol: str) -> dict | None:
        st = self.by_symbol.get(symbol)
        if not st:
            return None
        classified = st["buyVol"] + st["sellVol"]
        buy_pct = fixed((st["buyVol"] / classified) * 100, 2) if classified > 0 else None
        return {"buyVol": st["buyVol"], "sellVol": st["sellVol"], "unclassifiedVol": st["unclassifiedVol"],
                "delta": st["buyVol"] - st["sellVol"], "buyPct": buy_pct, "samples": st["samples"],
                "coveragePct": fixed((classified / st["lastVtt"]) * 100, 1) if st["lastVtt"] > 0 else 0,
                "reliable": buy_pct is not None and st["samples"] >= self.min_samples, "dateKey": st["dateKey"]}

    def profile(self, symbol: str, bins: int = 48, now: float | None = None) -> dict | None:
        st = self.by_symbol.get(symbol)
        if not st or not st["levels"]:
            return None
        if st["dateKey"] != ist_date_key(now if now is not None else now_ms()):
            return None
        lo, hi = min(st["levels"]), max(st["levels"])
        n = max(1, math.floor(bins)) if hi > lo else 1
        step = (hi - lo) / n if hi > lo else 0
        b, s, u = [0.0] * n, [0.0] * n, [0.0] * n
        for key, cell in st["levels"].items():
            i = min(n - 1, math.floor((key - lo) / step)) if step > 0 else 0
            b[i] += cell[0]
            s[i] += cell[1]
            u[i] += cell[2]
        classified = st["buyVol"] + st["sellVol"]
        return {"lo": lo / 100, "hi": hi / 100, "b": b, "s": s, "u": u, "since": st["firstTs"],
                "coveragePct": fixed((classified / st["lastVtt"]) * 100, 1) if st["lastVtt"] > 0 else 0}

    def reset(self) -> None:
        self.by_symbol.clear()


# ---------------------------------------------------------------------- live-path.js
def _ist_day_ms(ms: float) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=IST).strftime("%Y-%m-%d")


def _ist_min_ms(ms: float) -> int:
    t = datetime.fromtimestamp(ms / 1000, tz=IST)
    return t.hour * 60 + t.minute


def session_day(ms: float | None = None) -> str:
    """Today once 09:15 has passed on a trading day, else the last trading day before it."""
    ms = now_ms() if ms is None else ms
    day = date.fromisoformat(_ist_day_ms(ms))
    if mh.is_trading_day(day) and _ist_min_ms(ms) >= OPEN_MIN:
        return day.isoformat()
    for _ in range(15):
        day = day - timedelta(days=1)
        if mh.is_trading_day(day):
            return day.isoformat()
    return day.isoformat()


def session_live(ms: float | None = None) -> bool:
    ms = now_ms() if ms is None else ms
    m = _ist_min_ms(ms)
    return session_day(ms) == _ist_day_ms(ms) and OPEN_MIN <= m < CLOSE_MIN


def session_close_ms(day: str) -> float:
    return datetime.fromisoformat(f"{day}T15:30:00+05:30").timestamp() * 1000


class LivePathTracker:
    def __init__(self, interval_min: int = 1) -> None:
        self.iv = interval_min
        self.by_symbol: dict[str, dict] = {}
        self.dirty = False

    def _slot(self, ms: float) -> int:
        m = _ist_min_ms(ms)
        if m < OPEN_MIN or m >= CLOSE_MIN:
            return -1
        return math.floor((m - OPEN_MIN) / self.iv)

    def _state(self, sym: str, day: str) -> dict:
        st = self.by_symbol.get(sym)
        if not st or st["day"] != day:
            st = {"day": day, "seeded": False, "seededAt": 0, "bars": {}}
            self.by_symbol[sym] = st
        return st

    def seed(self, sym: str, candles: list | None, now: float | None = None) -> None:
        now = now_ms() if now is None else now
        day = session_day(now)
        st = self._state(sym, day)
        for raw in candles or []:
            c = to_candle_tuple(raw)
            if not c or not _fin(c[4]):
                continue
            ms = c[0] * 1000
            if _ist_day_ms(ms) != day:
                continue
            slot = self._slot(ms)
            if slot < 0:
                continue
            live = st["bars"].get(slot)
            v = c[5] if len(c) > 5 and truthy(c[5]) else 0
            if live:
                st["bars"][slot] = [c[1], max(c[2], live[1]), min(c[3], live[2]), live[3], max(v, live[4])]
            else:
                st["bars"][slot] = [c[1], c[2], c[3], c[4], v]
        st["seeded"], st["seededAt"] = True, now
        self.dirty = True

    def is_seeded(self, sym: str, now: float | None = None) -> bool:
        st = self.by_symbol.get(sym)
        return bool(st and st["day"] == session_day(now) and st["seeded"])

    def needs_refresh(self, sym: str, now: float | None = None, refresh_ms: float = 15 * 60000) -> bool:
        now = now_ms() if now is None else now
        st = self.by_symbol.get(sym)
        day = session_day(now)
        if not st or st["day"] != day or not st["seeded"]:
            return True
        if session_live(now):
            return now - (st["seededAt"] or 0) >= refresh_ms
        return (st["seededAt"] or 0) < session_close_ms(day)

    def tick(self, sym: str, ltp: Any, now: float | None = None, vtt: Any = None) -> None:
        now = now_ms() if now is None else now
        p = jnum(ltp)
        if not sym or not p > 0:
            return
        slot = self._slot(now)
        if slot < 0 or session_day(now) != _ist_day_ms(now):
            return
        st = self._state(sym, _ist_day_ms(now))
        cum = jnum(vtt)
        dv = 0.0
        if math.isfinite(cum) and cum > 0:
            last = st.get("lastVtt")
            if isinstance(last, (int, float)) and math.isfinite(last) and cum >= last:
                dv = cum - last
            st["lastVtt"] = cum
        b = st["bars"].get(slot)
        if not b:
            st["bars"][slot] = [p, p, p, p, dv]
        else:
            b[1], b[2], b[3] = max(b[1], p), min(b[2], p), p
            b[4] += dv
        self.dirty = True

    def to_json(self, now: float | None = None) -> dict:
        day = session_day(now)
        syms = {}
        for sym, st in self.by_symbol.items():
            if st["day"] != day:
                continue
            syms[sym] = {"seeded": st["seeded"], "seededAt": st["seededAt"] or 0, "lastVtt": st.get("lastVtt"),
                         "bars": [[slot, *b] for slot, b in st["bars"].items()]}
        return {"day": day, "iv": self.iv, "symbols": syms}

    def restore(self, saved: dict | None, now: float | None = None) -> int:
        if not saved or saved.get("day") != session_day(now) or saved.get("iv") != self.iv or not saved.get("symbols"):
            return 0
        n = 0
        for sym, s in saved["symbols"].items():
            st = self._state(sym, saved["day"])
            for row in s.get("bars") or []:
                slot, b = row[0], list(row[1:])
                st["bars"].setdefault(slot, b)
            st["seeded"] = st["seeded"] or bool(s.get("seeded"))
            st["seededAt"] = max(st["seededAt"] or 0, jnum(s.get("seededAt")) or 0)
            if isinstance(s.get("lastVtt"), (int, float)):
                st["lastVtt"] = s["lastVtt"]
            n += 1
        return n

    def candles(self, sym: str, now: float | None = None, iv: int | None = None) -> list[list]:
        iv = self.iv if iv is None else iv
        day = session_day(now)
        st = self.by_symbol.get(sym)
        if not st or st["day"] != day or not st["bars"]:
            return []
        step = max(1, jround(iv / self.iv))
        base = datetime.fromisoformat(f"{day}T09:15:00+05:30").timestamp() * 1000
        agg: dict[int, list] = {}
        for slot, b in sorted(st["bars"].items()):
            k = math.floor(slot / step)
            a = agg.get(k)
            if not a:
                agg[k] = [b[0], b[1], b[2], b[3], b[4]]
            else:
                a[1], a[2], a[3] = max(a[1], b[1]), min(a[2], b[2]), b[3]
                a[4] += b[4]
        k0, k1 = min(agg), max(agg)
        out, prev = [], None
        for k in range(k0, k1 + 1):
            b = agg.get(k) or [prev[3], prev[3], prev[3], prev[3], 0]
            out.append([math.floor((base + k * step * self.iv * 60000) / 1000), *b])
            prev = b
        return out

    def dumps(self) -> str:
        return json.dumps(self.to_json())
