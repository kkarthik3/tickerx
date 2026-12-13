"""DEMO provider: deterministic SYNTHETIC data (market-intelligence-terminal ``providers/demo.py``).

Prices are a seeded random walk. They do not represent, approximate or track any real security.
Every candle and quote is stamped ``mode="demo"`` and the UI shows a DEMO badge.
"""
from __future__ import annotations

import time
import zlib

import numpy as np

from app.core.market_hours import SESSION_MINUTES, last_sessions, session_open_epoch

from ..models import INTRADAY, Candles, ProviderError, Quote
from ..resample import resample_calendar, resample_daily, resample_intraday
from .base import MarketDataProvider

INTRADAY_SESSIONS = 40
DAILY_HISTORY_SESSIONS = 760
INDEX_LIKE = {"NIFTY 50", "NIFTY BANK", "SENSEX", "NIFTY FIN SERVICE", "NIFTY IT", "NIFTY AUTO", "NIFTY PHARMA",
              "NIFTY FMCG", "NIFTY METAL", "NIFTY REALTY", "NIFTY ENERGY", "NIFTY MIDCAP 100",
              "NIFTY SMLCAP 100", "INDIA VIX", "NIFTY NEXT 50", "NIFTY 500", "NIFTY PSU BANK"}


class DemoProvider(MarketDataProvider):
    name = "demo"
    label = "Demo (synthetic)"
    mode = "demo"
    poll_interval = 1.0

    def __init__(self, index_symbols: set[str] | None = None, seed: int = 12345):
        self._index = index_symbols or INDEX_LIKE
        self._cache: dict[str, tuple[Candles, Candles]] = {}
        self._ltp: dict[str, float] = {}
        self._vol: dict[str, int] = {}
        self._rng = np.random.default_rng(seed)

    def _gen(self, symbol: str) -> tuple[Candles, Candles]:
        if symbol in self._cache:
            return self._cache[symbol]
        seed = zlib.crc32(symbol.encode())
        rng = np.random.default_rng(seed)
        is_index = symbol in self._index
        price = float(8_000 + seed % 40_000) if is_index else float(80 + seed % 4_900)
        dsig = 0.010 if is_index else 0.017
        base_vol = 0 if is_index else int(2e5 + seed % 5_000_000)

        sessions = last_sessions(DAILY_HISTORY_SESSIONS + INTRADAY_SESSIONS)
        old, recent = sessions[:DAILY_HISTORY_SESSIONS], sessions[DAILY_HISTORY_SESSIONS:]

        n = len(old)
        drift = np.zeros(n)
        i = 0
        while i < n:
            span = int(rng.integers(15, 90))
            drift[i:i + span] = rng.normal(0.0004, dsig * 0.15)
            i += span
        r = drift + rng.normal(0, dsig, n) * np.where(rng.random(n) < 0.03, 2.5, 1.0)
        c = price * np.exp(np.cumsum(r))
        o = np.concatenate([[price], c[:-1]]) * (1 + rng.normal(0, dsig * 0.2, n))
        h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, dsig * 0.45, n)))
        lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0, dsig * 0.45, n)))
        spikes = np.where(rng.random(n) < 0.05, rng.uniform(2, 4, n), 1.0)
        v = (base_vol * rng.lognormal(0, 0.35, n) * spikes).astype(np.int64)
        t = np.array([session_open_epoch(d) for d in old], dtype=np.int64)

        m = SESSION_MINUTES
        total = len(recent) * m
        msig = dsig / np.sqrt(m)
        drift = np.zeros(total)
        i = 0
        while i < total:
            span = int(rng.integers(60, 700))
            drift[i:i + span] = rng.normal(0, msig * 0.05)
            i += span
        r1 = drift + rng.normal(0, msig, total)
        for k in range(len(recent)):  # overnight gaps
            r1[k * m] += rng.normal(0, dsig * 0.35)
        c1 = c[-1] * np.exp(np.cumsum(r1))
        o1 = np.concatenate([[c[-1]], c1[:-1]])
        h1 = np.maximum(o1, c1) * (1 + np.abs(rng.normal(0, msig * 0.5, total)))
        l1 = np.minimum(o1, c1) * (1 - np.abs(rng.normal(0, msig * 0.5, total)))
        minute = np.tile(np.arange(m), len(recent))
        profile = 1 + 2.0 * np.exp(-minute / 25) + 1.2 * np.exp(-(m - minute) / 25)
        spikes = np.where(rng.random(total) < 0.004, rng.uniform(3, 8, total), 1.0)
        v1 = (base_vol / m * profile / 1.6 * rng.lognormal(0, 0.4, total) * spikes).astype(np.int64)
        t1 = np.concatenate([session_open_epoch(d) + 60 * np.arange(m) for d in recent]).astype(np.int64)

        c1m = Candles(symbol, "1m", t1, o1, h1, l1, c1, v1, source="demo (synthetic)", mode="demo")
        drec = resample_daily(c1m)
        daily = Candles(symbol, "1d",
                        np.concatenate([t, drec.t]), np.concatenate([o, drec.o]), np.concatenate([h, drec.h]),
                        np.concatenate([lo, drec.l]), np.concatenate([c, drec.c]), np.concatenate([v, drec.v]),
                        source="demo (synthetic)", mode="demo")
        self._cache[symbol] = (c1m, daily)
        return c1m, daily

    async def candles(self, symbol: str, tf: str, bars: int = 500) -> Candles:
        c1m, daily = self._gen(symbol)
        if tf == "1m":
            out = c1m
        elif tf in INTRADAY:
            out = resample_intraday(c1m, INTRADAY[tf], tf)
        elif tf == "1d":
            out = daily
        elif tf in ("1w", "1M"):
            out = resample_calendar(daily, tf)
        else:
            raise ProviderError(f"unsupported timeframe {tf}")
        return out.tail(bars)

    def _ensure(self, s: str) -> None:
        if s not in self._ltp:
            c1m, daily = self._gen(s)
            self._ltp[s] = float(c1m.c[-1])
            self._vol[s] = int(daily.v[-1])

    async def quotes(self, symbols: list[str]) -> dict[str, Quote]:
        out = {}
        now = time.time()
        for s in symbols:
            self._ensure(s)
            _, daily = self._gen(s)
            out[s] = Quote(s, self._ltp[s], float(daily.c[-2]), self._vol[s], exchange_ts=now,
                           received_ts=now, mode="demo", source="demo (synthetic)")
        return out

    def tick(self, symbols: list[str]) -> None:
        """Advance the random walk (called by the QuoteHub on each poll)."""
        for s in symbols:
            self._ensure(s)
            self._ltp[s] *= float(np.exp(self._rng.normal(0, 0.0006)))
            self._vol[s] += int(self._rng.integers(0, 2000)) if self._vol[s] else 0

    async def check(self) -> dict:
        return {"ok": True, "latency_ms": 0, "note": "synthetic data, always available"}
