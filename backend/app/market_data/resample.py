"""Session-anchored resampling (NSE session starts 09:15 IST).

Ported unchanged in behaviour from market-intelligence-terminal ``analytics/resample.py``.
"""
from __future__ import annotations

from datetime import datetime

import numpy as np

from app.core.market_hours import IST

from .models import Candles

IST_OFFSET = 19800  # +05:30
SESSION_OPEN_MINUTE = 555  # 09:15


def _agg(c: Candles, keys: np.ndarray, tf: str) -> Candles:
    if len(c) == 0:
        return Candles(c.symbol, tf, c.t, c.o, c.h, c.l, c.c, c.v, c.source, c.mode, c.adjusted)
    change = np.flatnonzero(np.diff(keys)) + 1
    starts = np.concatenate([[0], change])
    ends = np.concatenate([change, [len(keys)]])
    return Candles(
        c.symbol, tf,
        t=c.t[starts], o=c.o[starts],
        h=np.maximum.reduceat(c.h, starts), l=np.minimum.reduceat(c.l, starts),
        c=c.c[ends - 1], v=np.add.reduceat(c.v, starts),
        source=c.source, mode=c.mode, adjusted=c.adjusted,
    )


def resample_intraday(c: Candles, minutes: int, tf: str) -> Candles:
    """Bucket intraday bars into N-minute bars anchored at each session's 09:15 open."""
    local = c.t + IST_OFFSET
    day = local // 86400
    minute_of_day = (local % 86400) // 60
    bucket = (minute_of_day - SESSION_OPEN_MINUTE) // minutes
    return _agg(c, day * 10_000 + bucket, tf)


def resample_daily(c: Candles) -> Candles:
    return _agg(c, (c.t + IST_OFFSET) // 86400, "1d")


def resample_calendar(cd: Candles, tf: str) -> Candles:
    """Daily → weekly (ISO week) or monthly."""
    dts = [datetime.fromtimestamp(int(t), IST) for t in cd.t]
    if tf == "1w":
        keys = np.array([d.isocalendar().year * 100 + d.isocalendar().week for d in dts], dtype=np.int64)
    elif tf == "1M":
        keys = np.array([d.year * 100 + d.month for d in dts], dtype=np.int64)
    else:
        raise ValueError(tf)
    return _agg(cd, keys, tf)


def derive(c: Candles, tf: str) -> Candles:
    """Build ``tf`` bars from a finer base series ``c`` (1m→3m/5m/15m/1h/4h, 1h→4h, 1d→1w/1M)."""
    from .models import INTRADAY
    if tf == c.tf:
        return c
    if tf in INTRADAY:
        return resample_intraday(c, INTRADAY[tf], tf)
    if tf == "1d":
        return resample_daily(c)
    if tf in ("1w", "1M"):
        return resample_calendar(c if c.tf == "1d" else resample_daily(c), tf)
    raise ValueError(f"unsupported timeframe {tf}")
