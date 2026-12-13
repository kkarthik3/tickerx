"""dalal-street-dashboard's ``core/net.py`` API (``fetch``, ``fetch_json``, ``src``, ``now_ist``,
``FetchError``) on top of the platform's shared HTTP client, so the ported dalal modules
(``screener``, ``mf``, ``prices``) run unchanged while sharing the platform's per-host rate limits,
cache and timeouts.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from app.core.http import FetchError as _PlatformFetchError
from app.core.http import IST, http, source

UA_BROWSER = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/124.0 Safari/537.36")

FetchError = _PlatformFetchError


def now_ist() -> datetime:
    return datetime.now(IST)


def src(name: str, url: str, note: str | None = None) -> dict:
    return source(name, url, note)


def fetch(url: str, headers: dict | None = None, ttl: float = 0, timeout: float = 20, ua: str = UA_BROWSER,
          retries: int = 1) -> str:
    h = {"User-Agent": ua, "Accept-Language": "en-IN,en;q=0.9"}
    h.update(headers or {})
    return http().get_text(url, headers=h, ttl=ttl, retries=retries, timeout=timeout)


def fetch_json(url: str, headers: dict | None = None, ttl: float = 0, timeout: float = 20, ua: str = UA_BROWSER,
               retries: int = 1) -> Any:
    text = fetch(url, headers, ttl, timeout, ua, retries)
    import json
    try:
        return json.loads(text)
    except ValueError as e:
        raise FetchError("%s did not return JSON" % (urlparse(url).hostname or url)) from e
