"""Smart Money replay (market-lab ``sm/replay.py``): rebuild the tape for any past session, minute by
minute, from saved 5-minute bars. A frame has the same shape as the live snapshot.

``dates``, ``_prep``, ``_upto``, ``_path`` and ``frame`` are market-lab's, verbatim apart from where the
bars live: market-lab read ``data/bars/<tf>/<SYM>.pkl``; here they come from the platform bar store
(``data/bars/<provider>/<tf>/<SYM>.parquet``), which ``extend_bars`` (a job, and a scheduled task each
evening after the close, as market-lab's ``lab/bars.py``) fills for every F&O stock and the three
indices. Yahoo keeps 60 days of 5-minute bars, so the replayable history starts 60 days before the
first run and then grows every day.
"""
from __future__ import annotations

import threading
from collections import OrderedDict
from datetime import date as Date
from typing import Any

import numpy as np
import pandas as pd

from app.core import aio
from app.core import market_hours as mh
from app.market_data import bars as barstore
from app.market_data.models import ProviderError

from . import feed as F

IDX = ("NIFTY", "BANKNIFTY", "SENSEX")
SKIP_PROVIDERS = {"demo"}  # synthetic bars are never replayed as a real session
_DAY: OrderedDict = OrderedDict()           # date -> prepared day (a few kept)
_FRAME: OrderedDict = OrderedDict()         # (date, minute) -> frame
LOCK = threading.Lock()


def _load(sym, tf):
    """The stored bars of one symbol (the provider whose series reaches furthest), as market-lab's frame."""
    root = barstore.store().root
    best = None
    if root.exists():
        for d in root.iterdir():
            if not d.is_dir() or d.name in SKIP_PROVIDERS:
                continue
            c = barstore.store().read(d.name, tf, F.platform_symbol(sym))
            if c is not None and len(c) and (best is None or (c.t[-1], len(c)) > (best.t[-1], len(best))):
                best = c
    if best is None:
        return None
    return F.candles_frame(best)


def symbols() -> list[str]:
    meta = F.STATE.get("meta") or {}
    if meta:
        return list(meta)
    root = barstore.store().root
    out: set[str] = set()
    for d in (root.glob("*/5m") if root.exists() else []):
        if d.parent.name not in SKIP_PROVIDERS:
            out.update(p.stem for p in d.glob("*.parquet"))
    plat = set(F.PLATFORM_INDEX.values())
    return sorted(s for s in out if s not in plat and "%20" not in s)


def dates():
    """Sessions that can be replayed: every complete day in the saved 5-minute history, newest first."""
    n = _load("NIFTY", "5m")
    if n is None or not len(n):
        return []
    lt = n.index.tz_convert(mh.IST)
    cnt = pd.Series(1, index=n.index).groupby(lt.date).sum()
    today = mh.now_ist().date()
    out = [d for d, c in cnt.items() if c >= 60 and not (d == today and mh.is_open())]
    return [d.isoformat() for d in sorted(out, reverse=True)]


def _minutes(idx):
    lt = idx.tz_convert(mh.IST)
    return (lt.hour - 9) * 60 + lt.minute - 15


def _dates(idx):
    return np.array(idx.tz_convert(mh.IST).date)


def _prep(day):
    """Everything about one session that does not depend on the replay minute."""
    with LOCK:
        if day in _DAY:
            _DAY.move_to_end(day)
            return _DAY[day]
    d0 = Date.fromisoformat(day)
    out = {}
    for s in symbols() + list(IDX):
        b5, b1 = _load(s, "5m"), _load(s, "1d")
        if b5 is None or not len(b5):
            continue
        dd = b5[_dates(b5.index) == d0]
        if len(dd) < 3:
            continue
        dd = dd[~dd.index.duplicated()]
        m = _minutes(dd.index)
        prev = pdh = pdl = rng = None
        if b1 is not None and len(b1):
            past = b1[_dates(b1.index) < d0].tail(25)
            if len(past):
                prev, pdh, pdl = float(past["close"].iloc[-1]), float(past["high"].iloc[-1]), float(past["low"].iloc[-1])
                r = ((past["high"] - past["low"]) / past["close"] * 100).tail(20)
                rng = float(r.mean()) if len(r) >= 5 else None
        if prev is None:                                          # fall back to the last 5-minute close before the day
            before = b5[_dates(b5.index) < d0]
            prev = float(before["close"].iloc[-1]) if len(before) else None
        out[s] = {"bars": dd[["open", "high", "low", "close"]].astype(float), "m": np.asarray(m), "open": float(dd["open"].iloc[0]),
                  "prev": prev, "pdh": pdh, "pdl": pdl, "range": rng}
    with LOCK:
        _DAY[day] = out
        while len(_DAY) > 4:
            _DAY.popitem(last=False)
    return out


def _upto(x, minute):
    """Bars that have closed by `minute` (a 5-minute bar starting at k closes at k+5)."""
    keep = x["m"] + 5 <= max(minute, 5)
    return x["bars"][keep], x["m"][keep]


def _path(bars, mins, base):
    if not len(bars) or not base:
        return []
    pts = [[0, round((float(bars["open"].iloc[0]) / base - 1) * 100, 3)]]
    pts += [[int(min(375, k + 5)), round((float(c) / base - 1) * 100, 3)] for k, c in zip(mins, bars["close"].values)]
    return pts


def frame(day, minute):
    minute = int(max(5, min(375, (int(minute) // 5) * 5)))
    key = (day, minute)
    with LOCK:
        if key in _FRAME:
            _FRAME.move_to_end(key)
            return _FRAME[key]
    P = _prep(day)
    meta = F.STATE.get("meta") or {}
    ind = F.STATE.get("industry") or {}
    stocks = {}
    for s, x in P.items():
        if s in IDX:
            continue
        b, mins = _upto(x, minute)
        if not len(b) or not x["prev"]:
            continue
        ltp, opn = float(b["close"].iloc[-1]), x["open"]
        fo = (ltp / opn - 1) * 100
        nm = (meta.get(s) or {}).get("name") or s
        p = _path(b, mins, opn)
        row = {"sym": s, "name": nm, "sector": F.sector_of(s, ind.get(s, "")), "ltp": round(ltp, 2),
               "pct": round((ltp / x["prev"] - 1) * 100, 2), "from_open": round(fo, 2), "disp": round(fo / (x["range"] or 2.0), 2),
               "path": p, "value_cr": (meta.get(s) or {}).get("value_cr"), "ffmc": (meta.get(s) or {}).get("ffmc", 0),
               "bars": [[round(float(v), 2) for v in r] for r in b.values], "read": None,
               "trail": next((v for mm, v in reversed(p) if mm <= minute - 15), None)}
        if x["pdh"]:
            hi, lo = float(b["high"].max()), float(b["low"].min())
            row["pdh"], row["pdl"] = round(x["pdh"], 2), round(x["pdl"], 2)
            row["liq"] = [k for k, hit in (("PDH", hi > x["pdh"]), ("PDL", lo < x["pdl"])) if hit]
        stocks[s] = row
    bull, bear = F.rank(stocks.values())
    # structure for the 40 stocks in the tiles
    for r in bull[:20] + bear[:20]:
        b, _ = _upto(P[r["sym"]], minute)
        rd = F._read(b.assign(volume=0.0))
        r["read"] = rd and {k: rd[k] for k in ("struct", "ob", "fvg", "ev")}
    idx = {}
    for k in IDX:
        x = P.get(k)
        if not x:
            continue
        b, mins = _upto(x, minute)
        if not len(b):
            continue
        ltp = float(b["close"].iloc[-1])
        idx[k] = {"ltp": round(ltp, 2), "pct": round((ltp / x["prev"] - 1) * 100, 2) if x["prev"] else None,
                  "from_open": round((ltp / x["open"] - 1) * 100, 2), "path": _path(b, mins, x["open"]),
                  "bars": [[round(float(v), 2) for v in r] for r in b.values],
                  "read": F._read(b.assign(volume=0.0)),
                  "expiry": None, "delay": None}
    rows = list(stocks.values())
    hh, mm = divmod(555 + minute, 60)
    out = {"time": f"{day}T{hh:02d}:{mm:02d}:00+05:30", "market": "replay", "replay": {"date": day, "minute": minute},
           "errors": 0, "indices": idx, "stocks": rows, "sectors": F.sector_table(rows),
           "bull": [r["sym"] for r in bull], "bear": [r["sym"] for r in bear]}
    with LOCK:
        _FRAME[key] = out
        while len(_FRAME) > 160:
            _FRAME.popitem(last=False)
    return out


def clear_cache() -> None:
    with LOCK:
        _DAY.clear()
        _FRAME.clear()


# ---------------------------------------------------------------------- bar history (market-lab lab/bars.py)
def extend_bars(job: Any = None) -> dict:
    """Save the latest 5-minute (60 days) and daily bars of every F&O stock and the three indices to the
    bar store, through the platform's candle service (active provider, Yahoo fallback)."""
    import asyncio
    meta = F.STATE.get("meta") or F.fno_list()
    syms = list(meta) + [F.platform_symbol(k) for k in IDX]
    done, errors = 0, []

    async def go() -> None:
        nonlocal done
        sem = asyncio.Semaphore(4)

        async def one(s: str) -> None:
            nonlocal done
            async with sem:
                for tf, n in (("5m", 5000), ("1d", 300)):
                    try:
                        await barstore.get_candles(s, tf, n)
                    except ProviderError as e:
                        errors.append(f"{s} {tf}: {e}")
                done += 1
                if job is not None and done % 10 == 0:
                    job.progress(done, len(syms), s)
                await asyncio.sleep(0.05)
        await asyncio.gather(*(one(s) for s in syms))
    aio.run(go(), timeout=3600)
    clear_cache()
    return {"symbols": len(syms), "errors": errors[:20], "error_count": len(errors), "sessions": len(dates())}


def scheduled_extend() -> None:
    """Each evening after 16:00 IST on a trading day, once (market-lab extended its bars every evening)."""
    from app.core import settings_store
    from app.db.base import session_scope
    now = mh.now_ist()
    if not mh.is_trading_day(now.date()) or now.hour < 16:
        return
    with session_scope() as db:
        if settings_store.get_value(db, "smartmoney", "bars_extended_on") == now.date().isoformat():
            return
    extend_bars()
    with session_scope() as db:
        settings_store.set_value(db, "smartmoney", "bars_extended_on", now.date().isoformat())
