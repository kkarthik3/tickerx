"""Candle service with a Parquet bar store.

market-lab kept bars as pickles (``bars/{1d,5m,60m}/*.pkl``), market-intelligence-terminal only
in memory, tredye-noti in memory per poll. Here every series fetched from a real provider is
merged into ``<data_dir>/bars/<provider>/<tf>/<SYMBOL>.parquet`` so history accumulates beyond a
provider's window (Yahoo serves only 7 days of 1-minute bars) and the last known bars remain
available, labelled ``mode="cache"``, when the provider is down. Demo data is never stored.
"""
from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from urllib.parse import quote

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from app.core.config import get_settings
from app.core.logging import get_logger

from .models import TIMEFRAMES, Candles, ProviderError
from .registry import REGISTRY

log = get_logger("app.market_data.bars")
MAX_ROWS = {"1m": 200_000, "3m": 100_000, "5m": 100_000, "15m": 60_000, "1h": 40_000, "4h": 20_000,
            "1d": 20_000, "1w": 5_000, "1M": 2_000}
_file_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock_for(path: Path) -> threading.Lock:
    with _locks_guard:
        return _file_locks.setdefault(str(path), threading.Lock())


class BarStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or (get_settings().data_dir / "bars")

    def path(self, provider: str, tf: str, symbol: str) -> Path:
        return self.root / provider / tf / f"{quote(symbol, safe='')}.parquet"

    def read(self, provider: str, tf: str, symbol: str) -> Candles | None:
        p = self.path(provider, tf, symbol)
        if not p.exists():
            return None
        with _lock_for(p):
            try:
                t = pq.read_table(p)
            except (OSError, pa.ArrowException) as e:
                log.warning("unreadable bar file %s: %s", p, e)
                return None
        d = t.to_pydict()
        meta = t.schema.metadata or {}
        return Candles(symbol, tf, np.array(d["t"], dtype=np.int64), np.array(d["o"]), np.array(d["h"]),
                       np.array(d["l"]), np.array(d["c"]), np.array(d["v"], dtype=np.int64),
                       source=meta.get(b"source", b"").decode() or provider, mode="cache")

    def merge(self, provider: str, c: Candles) -> Candles:
        """Merge ``c`` into the stored series (new bars win) and return the combined series."""
        p = self.path(provider, c.tf, c.symbol)
        p.parent.mkdir(parents=True, exist_ok=True)
        old = self.read(provider, c.tf, c.symbol)
        if old is not None and len(old):
            keep = old.t < (c.t[0] if len(c) else np.iinfo(np.int64).max)  # provider data wins from its first bar
            t = np.concatenate([old.t[keep], c.t])
            cols = [np.concatenate([getattr(old, k)[keep], getattr(c, k)]) for k in ("o", "h", "l", "c", "v")]
        else:
            t, cols = c.t, [c.o, c.h, c.l, c.c, c.v]
        order = np.argsort(t, kind="stable")
        t = t[order]
        cols = [x[order] for x in cols]
        uniq = np.concatenate([np.diff(t) != 0, [True]]) if len(t) else np.zeros(0, dtype=bool)
        t, cols = t[uniq], [x[uniq] for x in cols]
        cap = MAX_ROWS.get(c.tf, 50_000)
        t, cols = t[-cap:], [x[-cap:] for x in cols]
        table = pa.table({"t": t.astype(np.int64), "o": cols[0].astype(float), "h": cols[1].astype(float),
                          "l": cols[2].astype(float), "c": cols[3].astype(float), "v": cols[4].astype(np.int64)},
                         metadata={"source": c.source, "symbol": c.symbol, "tf": c.tf})
        tmp = p.with_suffix(".tmp")
        with _lock_for(p):
            pq.write_table(table, tmp, compression="zstd")
            tmp.replace(p)
        return Candles(c.symbol, c.tf, t, cols[0], cols[1], cols[2], cols[3], cols[4], c.source, c.mode, c.adjusted)

    def inventory(self) -> list[dict]:
        out = []
        if not self.root.exists():
            return out
        for f in self.root.glob("*/*/*.parquet"):
            out.append({"provider": f.parent.parent.name, "tf": f.parent.name, "file": f.name,
                        "bytes": f.stat().st_size})
        return out


_store: BarStore | None = None


def store() -> BarStore:
    global _store
    if _store is None:
        _store = BarStore()
    return _store


def reset_store() -> None:
    global _store
    _store = None


async def get_candles(symbol: str, tf: str, bars: int = 500) -> Candles:
    """Candles from the active provider, persisted to the bar store.

    Order of preference: active provider -> Yahoo fallback (when the active broker can't serve
    candles) -> stored bars (mode ``cache``). Each result says where it came from.
    """
    if tf not in TIMEFRAMES:
        raise ProviderError(f"unsupported timeframe {tf}; use one of {', '.join(TIMEFRAMES)}")
    bars = max(1, min(int(bars), 5000))
    chain = [REGISTRY.get(), REGISTRY.fallback()]
    errors: list[str] = []
    for p in chain:
        if p is None:
            continue
        try:
            c = await p.candles(symbol, tf, max(bars, 500))
        except ProviderError as e:
            errors.append(f"{p.name}: {e}")
            continue
        if p.mode == "demo":
            return c.tail(bars)
        try:
            merged = await asyncio.to_thread(store().merge, p.name, c)
            return merged.tail(bars)
        except OSError as e:  # disk problems must not hide fresh data
            log.warning("bar store write failed: %s", e)
            return c.tail(bars)
    for p in chain:
        if p is None or p.mode == "demo":
            continue
        cached = await asyncio.to_thread(store().read, p.name, tf, symbol)
        if cached is not None and len(cached):
            cached.source = f"{cached.source} (stored; live fetch failed)"
            return cached.tail(bars)
    raise ProviderError("; ".join(errors) or f"no candles for {symbol} {tf}")
