"""One shared quote feed for every open window (market-intelligence-terminal ``quote_hub.py``).

Browsers subscribe to ``quotes:<SYMBOL>`` topics on the platform WebSocket (Phase 1 hub). A single
loop watches the union of subscribed symbols and publishes updates to those topics:
  - providers with a push feed (Angel SmartStream, Upstox V3) stream tick-by-tick while the market
    is open; if streaming fails the hub polls for 60 s and then retries the stream;
  - otherwise it polls ``quotes`` at the provider's cadence (demo 1 s, broker 2 s, Yahoo 10 s);
  - outside market hours real providers are polled every 30 s at most (tredye-noti polled 24/7 by
    default, which the assessment flagged).
New subscribers get the latest snapshot immediately. Listeners (alerts in Phase 7) see every batch.
"""
from __future__ import annotations

import asyncio
import time
from typing import Callable

from app.core import market_hours
from app.core.logging import get_logger
from app.realtime.hub import HUB, Client

from .models import ProviderError, Quote
from .registry import REGISTRY

log = get_logger("app.market_data.quotes")
PREFIX = "quotes"
CLOSED_POLL = 30.0
STREAM_RETRY = 60.0
SYMBOL_CAP = 500


class QuoteHub:
    def __init__(self) -> None:
        self.latest: dict[str, Quote] = {}
        self.mode = "idle"  # idle | stream | poll
        self.last_tick = 0.0
        self.last_error: str | None = None
        self.listeners: list[Callable[[dict[str, Quote]], None]] = []
        self._wake: asyncio.Event | None = None
        self._task: asyncio.Task | None = None
        self._stream_off_until: dict[str, float] = {}
        self._tick_times: list[float] = []

    # ------------------------------------------------------------------ subscriptions
    def symbols(self) -> set[str]:
        return {t.split(":", 1)[1] for t in HUB.subscribers(PREFIX)}

    def _on_subscribe(self, client: Client, topics: list[str]) -> None:
        snap = {t.split(":", 1)[1]: self.latest[t.split(":", 1)[1]] for t in topics
                if ":" in t and t.split(":", 1)[1] in self.latest}
        now, is_open = time.time(), market_hours.is_open()
        for sym, q in snap.items():
            HUB.send_to(client, f"{PREFIX}:{sym}", q.to_json(now, is_open))
        if self._wake is not None:
            self._wake.set()

    # ------------------------------------------------------------------ publishing
    def publish(self, batch: dict[str, Quote]) -> None:
        if not batch:
            return
        now, is_open = time.time(), market_hours.is_open()
        self.latest.update(batch)
        self.last_tick = now
        self._tick_times.append(now)
        if len(self._tick_times) > 500:
            del self._tick_times[:250]
        for fn in self.listeners:
            try:
                fn(batch)
            except Exception as e:
                log.warning("quote listener failed: %s", e)
        for sym, q in batch.items():
            HUB.publish(f"{PREFIX}:{sym}", q.to_json(now, is_open))

    def snapshot(self, symbols) -> dict[str, dict]:
        now, is_open = time.time(), market_hours.is_open()
        return {s: self.latest[s].to_json(now, is_open) for s in symbols if s in self.latest}

    def status(self) -> dict:
        now = time.time()
        recent = [t for t in self._tick_times if now - t < 60]
        return {"mode": self.mode, "symbols": len(self.symbols()), "last_tick": self.last_tick or None,
                "updates_last_minute": len(recent), "last_error": self.last_error,
                "provider": REGISTRY.active_id, "running": bool(self._task and not self._task.done())}

    def _error(self, message: str) -> None:
        self.last_error = message
        HUB.publish("quotes_status", {"error": message, "provider": REGISTRY.active_id})

    # ------------------------------------------------------------------ loop
    async def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._wake = asyncio.Event()
        HUB.on_subscribe(PREFIX, self._on_subscribe)
        self._task = asyncio.create_task(self.run(), name="quote-hub")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None
        HUB.listeners.pop(PREFIX, None)

    async def run(self) -> None:
        while True:
            try:
                await self._cycle()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # never let the feed die
                log.warning("quote hub cycle failed: %s", e)
                await asyncio.sleep(1.0)

    async def _sleep(self, seconds: float) -> None:
        assert self._wake is not None
        self._wake.clear()
        try:
            await asyncio.wait_for(self._wake.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass

    async def _cycle(self) -> None:
        syms = sorted(self.symbols())[:SYMBOL_CAP]
        if not syms:
            self.mode = "idle"
            await self._sleep(1.0)
            return
        try:
            prov = REGISTRY.get()
        except ProviderError as e:
            self.mode = "idle"
            self._error(str(e))
            await self._sleep(5.0)
            return
        gen = REGISTRY.generation
        is_open = market_hours.is_open()
        if prov.supports_ticks and is_open and time.time() >= self._stream_off_until.get(prov.name, 0):
            try:
                self.publish(await prov.quotes(syms))  # seed prices and previous closes
            except ProviderError as e:
                self._error(str(e))
            try:
                self.mode = "stream"
                await self._stream(prov, set(syms), gen)
                return
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning("%s streaming unavailable (%s); polling for %ds", prov.name, e, STREAM_RETRY)
                self._error(f"{prov.name} stream: {e}")
                self._stream_off_until[prov.name] = time.time() + STREAM_RETRY
        self.mode = "poll"
        try:
            tick = getattr(prov, "tick", None)
            if tick is not None:
                tick(syms)  # demo random walk
            self.publish(await prov.quotes(syms))
            self.last_error = None
        except ProviderError as e:
            self._error(str(e))
        interval = prov.poll_interval if (is_open or prov.mode == "demo") else max(prov.poll_interval, CLOSED_POLL)
        await self._sleep(interval)

    async def _stream(self, prov, syms: set[str], gen: int) -> None:
        """Publish ticks until the provider changes, new symbols appear or the market closes."""
        agen = prov.ticks(sorted(syms))
        it = agen.__aiter__()
        nxt = asyncio.ensure_future(it.__anext__())
        try:
            while True:
                done, _ = await asyncio.wait({nxt}, timeout=5.0)
                if nxt in done:
                    try:
                        batch = nxt.result()
                    except StopAsyncIteration:
                        return
                    self.publish(batch)
                    nxt = asyncio.ensure_future(it.__anext__())
                if REGISTRY.generation != gen or not self.symbols() <= syms or not market_hours.is_open():
                    return
        finally:
            if not nxt.done():
                nxt.cancel()
                try:
                    await nxt
                except (asyncio.CancelledError, StopAsyncIteration, Exception):
                    pass
            try:
                await agen.aclose()
            except Exception:
                pass


QUOTES = QuoteHub()
