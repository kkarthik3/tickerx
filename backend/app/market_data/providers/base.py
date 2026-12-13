"""Market-data provider contract (market-intelligence-terminal ``MarketDataProvider``).

A provider answers ``candles`` and ``quotes`` asynchronously. Providers with a push feed
(Angel One SmartStream, Upstox V3) also implement ``ticks``; the QuoteHub streams from it and
falls back to polling ``quotes`` when the stream fails. Every value is labelled with its
``source`` and ``mode``.
"""
from __future__ import annotations

import asyncio
import time
from abc import ABC, abstractmethod
from typing import AsyncIterator

from ..models import Candles, ProviderError, Quote


class MarketDataProvider(ABC):
    name: str = "abstract"
    label: str = ""
    mode: str = "demo"  # what the account is entitled to: live | delayed | demo
    delay_seconds: int = 0
    poll_interval: float = 2.0  # QuoteHub polling cadence when no push stream is available
    supports_ticks: bool = False

    @abstractmethod
    async def candles(self, symbol: str, tf: str, bars: int = 500) -> Candles: ...

    @abstractmethod
    async def quotes(self, symbols: list[str]) -> dict[str, Quote]: ...

    async def ticks(self, symbols: list[str]) -> AsyncIterator[dict[str, Quote]]:  # pragma: no cover
        raise ProviderError(f"{self.name} has no streaming feed")
        yield {}

    async def search(self, q: str, limit: int = 15) -> list[str]:
        return []

    async def check(self) -> dict:
        """Cheap connectivity/credential check used by the Data Sources page."""
        t0 = time.monotonic()
        got = await self.quotes(["RELIANCE"])
        return {"ok": bool(got), "latency_ms": round((time.monotonic() - t0) * 1000),
                "sample": {k: v.to_json() for k, v in got.items()}}

    async def aclose(self) -> None:
        for attr in ("client", "master_client"):
            c = getattr(self, attr, None)
            if c is not None and hasattr(c, "aclose"):
                try:
                    await c.aclose()
                except Exception:
                    pass

    def describe(self) -> dict:
        return {"name": self.name, "label": self.label, "mode": self.mode,
                "delay_seconds": self.delay_seconds, "streaming": self.supports_ticks}


class RateLimiter:
    """Minimum gap between calls (market-intelligence-terminal kite.py)."""

    def __init__(self, per_second: float):
        self.min_gap = 1.0 / per_second
        self.last = 0.0
        self.lock = asyncio.Lock()

    async def wait(self) -> None:
        async with self.lock:
            gap = self.last + self.min_gap - time.monotonic()
            if gap > 0:
                await asyncio.sleep(gap)
            self.last = time.monotonic()


__all__ = ["MarketDataProvider", "ProviderError", "RateLimiter", "Candles", "Quote"]
