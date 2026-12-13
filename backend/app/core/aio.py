"""Run async code from worker threads (background jobs) on the application's event loop.

Market-data providers keep ``httpx.AsyncClient`` sessions bound to the main loop, so a job thread
must not start a second loop for them. ``run`` submits the coroutine to the loop the realtime hub is
bound to; outside a running app (CLI, unit tests without a server) it falls back to ``asyncio.run``.
"""
from __future__ import annotations

import asyncio
import threading
from typing import Any, Coroutine, TypeVar

T = TypeVar("T")


def _app_loop() -> asyncio.AbstractEventLoop | None:
    from app.realtime.hub import HUB
    loop = HUB._loop
    return loop if loop is not None and loop.is_running() and not loop.is_closed() else None


def run(coro: Coroutine[Any, Any, T], timeout: float | None = 600) -> T:
    loop = _app_loop()
    if loop is None:
        return asyncio.run(coro)
    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    if running is loop:
        coro.close()
        raise RuntimeError("aio.run called on the event loop thread; await the coroutine instead")
    if threading.current_thread() is threading.main_thread() and running is not None:
        coro.close()
        raise RuntimeError("aio.run called from inside another event loop")
    return asyncio.run_coroutine_threadsafe(coro, loop).result(timeout)
