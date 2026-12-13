"""Market-data value types (ported from market-intelligence-terminal ``providers/base.py``).

Every candle series and quote carries its ``source`` and ``mode`` (live | delayed | demo | cache)
so the UI can label data honestly; demo data is never presented as real.
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field

import numpy as np

from app.core.errors import UpstreamError

TIMEFRAMES = ["1m", "3m", "5m", "15m", "1h", "4h", "1d", "1w", "1M"]
INTRADAY = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "1h": 60, "4h": 240}


@dataclass
class Candles:
    symbol: str
    tf: str
    t: np.ndarray  # epoch seconds (UTC) of bar open
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray  # noqa: E741
    c: np.ndarray
    v: np.ndarray
    source: str
    mode: str
    adjusted: bool = True

    def __len__(self) -> int:
        return len(self.t)

    def _slice(self, s: slice) -> "Candles":
        return Candles(self.symbol, self.tf, self.t[s], self.o[s], self.h[s], self.l[s], self.c[s], self.v[s],
                       self.source, self.mode, self.adjusted)

    def tail(self, n: int) -> "Candles":
        return self._slice(slice(-n, None) if 0 < n < len(self) else slice(None))

    def head(self, n: int) -> "Candles":
        return self._slice(slice(0, n))

    @classmethod
    def empty(cls, symbol: str, tf: str, source: str = "", mode: str = "cache") -> "Candles":
        z = np.zeros(0)
        return cls(symbol, tf, z.astype(np.int64), z, z, z, z, z.astype(np.int64), source, mode)

    @classmethod
    def from_rows(cls, symbol: str, tf: str, rows: list, source: str, mode: str, adjusted: bool = True) -> "Candles":
        """rows: [(epoch, o, h, l, c, v), ...] in any order; sorted, de-duplicated by time."""
        if not rows:
            return cls.empty(symbol, tf, source, mode)
        a = np.array(rows, dtype=float)
        a = a[np.argsort(a[:, 0], kind="stable")]
        keep = np.concatenate([np.diff(a[:, 0]) != 0, [True]])  # last row wins for a duplicate time
        a = a[keep]
        return cls(symbol, tf, a[:, 0].astype(np.int64), a[:, 1], a[:, 2], a[:, 3], a[:, 4],
                   np.nan_to_num(a[:, 5]).astype(np.int64), source, mode, adjusted)

    def to_json(self) -> dict:
        return {
            "symbol": self.symbol, "tf": self.tf, "source": self.source, "mode": self.mode,
            "adjusted": self.adjusted,
            "bars": [
                {"time": int(t), "open": round(float(o), 2), "high": round(float(h), 2),
                 "low": round(float(lo), 2), "close": round(float(c), 2), "volume": int(v)}
                for t, o, h, lo, c, v in zip(self.t, self.o, self.h, self.l, self.c, self.v)
            ],
        }


@dataclass
class Quote:
    symbol: str
    ltp: float
    prev_close: float
    volume: int
    exchange_ts: float | None  # epoch seconds from the exchange; None if the provider gives none
    received_ts: float = field(default_factory=time.time)
    mode: str = "demo"  # live | delayed | demo
    delay_seconds: int = 0
    source: str = ""
    extra: dict = field(default_factory=dict)  # provider extras: open/high/low/vwap/oi/tbq/tsq/depth…

    @property
    def change(self) -> float:
        return self.ltp - self.prev_close

    @property
    def change_pct(self) -> float:
        return (self.change / self.prev_close * 100.0) if self.prev_close else 0.0

    def freshness(self, now: float, market_open: bool, stale_after: float = 60.0) -> str:
        if self.mode == "demo":
            return "demo"
        ref = self.exchange_ts or self.received_ts
        if market_open and now - ref > stale_after + self.delay_seconds:
            return "stale"
        return self.mode

    def to_json(self, now: float | None = None, market_open: bool = False) -> dict:
        d = asdict(self)
        extra = d.pop("extra") or {}
        d.update(change=round(self.change, 2), change_pct=round(self.change_pct, 2),
                 ltp=round(self.ltp, 2), prev_close=round(self.prev_close, 2),
                 status=self.freshness(now or time.time(), market_open))
        d.update({k: v for k, v in extra.items() if k not in d})
        return d


class ProviderError(UpstreamError):
    """A provider could not answer (credentials missing, upstream error, unknown symbol).
    Leaves the API as HTTP 502 ``provider_error`` through the standard error envelope."""
    code = "provider_error"
