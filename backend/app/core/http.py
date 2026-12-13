"""Shared outbound HTTP client.

Consolidates dalal-street-dashboard ``net.py`` (per-host throttling, TTL cache, retry on
429/503, provenance records), market-lab's ad-hoc urllib calls and options-strategy-radar's
``requests`` session. Unlike the originals the cache is bounded (LRU) so it cannot grow forever.
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

import httpx

from .errors import UpstreamError
from .logging import get_logger
from .market_hours import IST

log = get_logger("app.http")

UA_BROWSER = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

# Minimum seconds between requests per host (values from dalal-street-dashboard net.py)
MIN_GAP: dict[str, float] = {
    "www.nseindia.com": 0.35, "nsearchives.nseindia.com": 0.35, "www.screener.in": 1.2,
    "query2.finance.yahoo.com": 0.25, "query1.finance.yahoo.com": 0.5, "news.google.com": 0.5,
    "api.mfapi.in": 0.2, "www.niftyindices.com": 0.5, "niftyindices.com": 0.5,
}
DEFAULT_GAP = 0.1
# NSE's edge sometimes ignores a new connection, and Windows only retries the handshake after ~20 s.
# A short connect timeout lets the normal retry open a fresh connection instead (Phase 8).
CONNECT_TIMEOUT = 5.0


def timeouts(total: float) -> httpx.Timeout:
    """``total`` seconds to read, at most CONNECT_TIMEOUT to connect."""
    return httpx.Timeout(total, connect=min(total, CONNECT_TIMEOUT))


class FetchError(UpstreamError):
    pass


class _TTLCache:
    def __init__(self, max_items: int = 2000) -> None:
        self._d: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self._max = max_items
        self._lock = threading.Lock()

    def get(self, key: str) -> Any | None:
        with self._lock:
            hit = self._d.get(key)
            if not hit:
                return None
            exp, val = hit
            if exp < time.monotonic():
                self._d.pop(key, None)
                return None
            self._d.move_to_end(key)
            return val

    def set(self, key: str, val: Any, ttl: float) -> None:
        with self._lock:
            self._d[key] = (time.monotonic() + ttl, val)
            self._d.move_to_end(key)
            while len(self._d) > self._max:
                self._d.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._d.clear()


class HttpClient:
    def __init__(self, timeout: float = 20.0) -> None:
        self._client = httpx.Client(timeout=timeouts(timeout), follow_redirects=True,
                                    headers={"User-Agent": UA_BROWSER, "Accept-Encoding": "gzip, deflate"})
        self._cache = _TTLCache()
        self._host_locks: dict[str, threading.Lock] = {}
        self._last: dict[str, float] = {}
        self._guard = threading.Lock()

    def _wait_turn(self, host: str) -> None:
        with self._guard:
            lock = self._host_locks.setdefault(host, threading.Lock())
        with lock:
            gap = MIN_GAP.get(host, DEFAULT_GAP)
            wait = self._last.get(host, 0) + gap - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last[host] = time.monotonic()

    def request(self, method: str, url: str, *, headers: dict | None = None, params: dict | None = None,
                data: Any = None, json: Any = None, ttl: float = 0, retries: int = 1,
                client: httpx.Client | None = None, timeout: float | None = None) -> httpx.Response:
        key = f"{method} {url} {sorted((params or {}).items())}"
        if ttl and method == "GET":
            cached = self._cache.get(key)
            if cached is not None:
                return cached
        host = urlparse(url).hostname or ""
        last_exc: Exception | None = None
        for attempt in range(retries + 1):
            self._wait_turn(host)
            try:
                extra = {"timeout": timeouts(timeout)} if timeout else {}
                r = (client or self._client).request(method, url, headers=headers, params=params,
                                                     data=data, json=json, **extra)
            except httpx.HTTPError as e:
                last_exc = e
                time.sleep(1.5 * (attempt + 1))
                continue
            if r.status_code in (429, 503) and attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            if r.status_code >= 400:
                raise FetchError(f"{host} returned HTTP {r.status_code}", details={"url": url})
            if ttl and method == "GET":
                self._cache.set(key, r, ttl)
            return r
        raise FetchError(f"{host} unreachable: {last_exc}", details={"url": url})

    def get_json(self, url: str, **kw) -> Any:
        r = self.request("GET", url, **kw)
        try:
            return r.json()
        except ValueError as e:
            raise FetchError(f"Invalid JSON from {urlparse(url).hostname}", details={"url": url}) from e

    def get_text(self, url: str, **kw) -> str:
        return self.request("GET", url, **kw).text

    def clear_cache(self) -> None:
        self._cache.clear()


def source(name: str, url: str, note: str | None = None) -> dict:
    """Provenance record attached to every value shown to users (dalal ``src()``)."""
    rec = {"name": name, "url": url, "fetched_at": datetime.now(IST).isoformat(timespec="seconds")}
    if note:
        rec["note"] = note
    return rec


_client: HttpClient | None = None
_client_lock = threading.Lock()


def http() -> HttpClient:
    global _client
    with _client_lock:
        if _client is None:
            _client = HttpClient()
        return _client
