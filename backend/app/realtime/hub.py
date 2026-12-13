"""Real-time hub: one WebSocket per browser, multiplexing topics.

Replaces market-lab's SSE ``/api/rt/stream``, tredye-noti's SSE ``/api/events`` and
market-intelligence-terminal's ``/ws/quotes``. Topics are strings such as ``jobs``, ``alerts``,
``quotes:RELIANCE``, ``orderflow``. ``publish`` is safe to call from worker threads.
"""
from __future__ import annotations

import asyncio
import json
import threading
from dataclasses import dataclass, field
from typing import Any

from app.core.logging import get_logger

log = get_logger("app.realtime")


@dataclass(eq=False)
class Client:
    user_id: int
    role: str
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=500))
    topics: set[str] = field(default_factory=set)

    def wants(self, topic: str) -> bool:
        if topic in self.topics:
            return True
        prefix = topic.split(":", 1)[0]
        return f"{prefix}:*" in self.topics


class Hub:
    def __init__(self) -> None:
        self._clients: set[Client] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.Lock()
        self.listeners: dict[str, list] = {}  # topic prefix -> callbacks(client, topics) after a subscribe

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def add(self, client: Client) -> None:
        with self._lock:
            self._clients.add(client)

    def remove(self, client: Client) -> None:
        with self._lock:
            self._clients.discard(client)

    def subscribers(self, prefix: str) -> set[str]:
        """All concrete topics with this prefix that some client subscribed to."""
        with self._lock:
            out: set[str] = set()
            for c in self._clients:
                out |= {t for t in c.topics if t.startswith(prefix + ":") and not t.endswith(":*")}
            return out

    def on_subscribe(self, prefix: str, fn) -> None:
        """Call ``fn(client, topics)`` (on the event loop) when a client subscribes to ``prefix:*`` topics."""
        self.listeners.setdefault(prefix, []).append(fn)

    def notify_subscribed(self, client: Client, topics: list[str]) -> None:
        by_prefix: dict[str, list[str]] = {}
        for t in topics:
            by_prefix.setdefault(t.split(":", 1)[0], []).append(t)
        for prefix, ts in by_prefix.items():
            for fn in self.listeners.get(prefix, []):
                try:
                    fn(client, ts)
                except Exception as e:  # a listener must never break the socket
                    log.warning("subscribe listener failed: %s", e)

    def send_to(self, client: Client, topic: str, data: Any) -> None:
        """Deliver one message to one client (e.g. a snapshot right after it subscribes)."""
        message = json.dumps({"topic": topic, "data": data}, default=str)
        if client.queue.full():
            try:
                client.queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        client.queue.put_nowait(message)

    @property
    def client_count(self) -> int:
        return len(self._clients)

    def _deliver(self, topic: str, message: str, user_id: int | None = None) -> None:
        with self._lock:
            clients = [c for c in self._clients if c.wants(topic) and (user_id is None or c.user_id == user_id)]
        for c in clients:
            if c.queue.full():  # drop oldest, keep newest (MIT QuoteHub behaviour)
                try:
                    c.queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            c.queue.put_nowait(message)

    def publish(self, topic: str, data: Any, user_id: int | None = None) -> None:
        """Send to every client that wants ``topic``; with ``user_id``, only to that user's windows."""
        message = json.dumps({"topic": topic, "data": data}, default=str)
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            self._deliver(topic, message, user_id)
        else:
            loop.call_soon_threadsafe(self._deliver, topic, message, user_id)


HUB = Hub()
