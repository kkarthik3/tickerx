"""Periodic task scheduler.

Replaces the daemon-thread loops of market-lab (``boot()``), the asyncio background tasks of
market-intelligence-terminal and tredye-noti's ``setInterval`` poll loop. Each task has a DB row
(``scheduled_tasks``) holding enabled flag, interval and last status, editable by admins.
Tasks can be restricted to market hours.
"""
from __future__ import annotations

import asyncio
import traceback
from dataclasses import dataclass
from typing import Callable

from sqlalchemy.orm import Session

from app.core import market_hours
from app.core.logging import get_logger
from app.db.base import session_scope, utcnow
from app.db.models import ScheduledTask
from app.realtime.hub import HUB

log = get_logger("app.scheduler")


@dataclass
class TaskSpec:
    name: str
    fn: Callable[[], object]
    interval_seconds: int
    description: str
    market_hours_only: bool = False
    initial_delay: float = 5.0


class Scheduler:
    def __init__(self) -> None:
        self._specs: dict[str, TaskSpec] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._running: set[str] = set()

    def register(self, name: str, fn: Callable[[], object], interval_seconds: int, description: str,
                 market_hours_only: bool = False, initial_delay: float = 5.0) -> None:
        self._specs[name] = TaskSpec(name, fn, interval_seconds, description, market_hours_only, initial_delay)

    def ensure_rows(self, db: Session) -> None:
        for spec in self._specs.values():
            if db.get(ScheduledTask, spec.name) is None:
                db.add(ScheduledTask(name=spec.name, interval_seconds=spec.interval_seconds))

    def describe(self, db: Session) -> list[dict]:
        out = []
        for spec in self._specs.values():
            row = db.get(ScheduledTask, spec.name)
            out.append({"name": spec.name, "description": spec.description,
                        "market_hours_only": spec.market_hours_only,
                        "enabled": row.enabled if row else True,
                        "interval_seconds": row.interval_seconds if row else spec.interval_seconds,
                        "last_run_at": row.last_run_at if row else None,
                        "last_status": row.last_status if row else "never",
                        "last_error": row.last_error if row else None,
                        "run_count": row.run_count if row else 0,
                        "running": spec.name in self._running})
        return out

    def names(self) -> set[str]:
        return set(self._specs)

    async def run_now(self, name: str) -> str:
        spec = self._specs[name]
        return await self._execute(spec)

    async def _execute(self, spec: TaskSpec) -> str:
        if spec.name in self._running:
            return "skipped"
        self._running.add(spec.name)
        status, error = "ok", None
        try:
            await asyncio.to_thread(spec.fn)
        except Exception as e:  # noqa: BLE001
            status, error = "error", f"{type(e).__name__}: {e}"
            log.error("scheduled task %s failed\n%s", spec.name, traceback.format_exc())
        finally:
            self._running.discard(spec.name)
        with session_scope() as db:
            row = db.get(ScheduledTask, spec.name)
            if row:
                row.last_run_at, row.last_status, row.last_error = utcnow(), status, error
                row.run_count += 1
        HUB.publish("scheduler", {"name": spec.name, "status": status, "error": error})
        return status

    async def _loop(self, spec: TaskSpec) -> None:
        await asyncio.sleep(spec.initial_delay)
        while True:
            with session_scope() as db:
                row = db.get(ScheduledTask, spec.name)
                enabled = row.enabled if row else True
                interval = row.interval_seconds if row else spec.interval_seconds
            if enabled and (not spec.market_hours_only or market_hours.is_open()):
                await self._execute(spec)
            await asyncio.sleep(max(5, interval))

    def start(self) -> None:
        for spec in self._specs.values():
            self._tasks[spec.name] = asyncio.create_task(self._loop(spec), name=f"sched:{spec.name}")

    async def stop(self) -> None:
        for t in self._tasks.values():
            t.cancel()
        await asyncio.gather(*self._tasks.values(), return_exceptions=True)
        self._tasks.clear()


SCHEDULER = Scheduler()
