"""Provider registry: which providers exist, which credentials each needs, which one is active.

Consolidates market-intelligence-terminal ``providers/registry.py`` (Angel, Kite, Yahoo, Demo),
dalal-street-dashboard's Kite MCP bridge and tredye-noti's Upstox client. The active provider is a
global setting (``settings`` scope ``market_data``, key ``provider``); credentials live only in the
OS credential store (or the encrypted file store in containers).
"""
from __future__ import annotations

import asyncio
import threading

from app.core import settings_store
from app.core.logging import get_logger
from app.core.secrets import get_secret
from app.db.base import session_scope

from .models import ProviderError
from .providers.base import MarketDataProvider

log = get_logger("app.market_data.registry")
SCOPE = "market_data"


def default_provider() -> str:
    from app.core.config import get_settings
    pid = get_settings().market_default_provider
    return pid if pid in PROVIDERS else "yahoo"


def _angel_fields() -> list[dict]:
    from .providers.angel import FIELDS
    return FIELDS


def _kite_fields() -> list[dict]:
    from .providers.kite import FIELDS
    return FIELDS


def _fyers_fields() -> list[dict]:
    from .providers.fyers import FIELDS
    return FIELDS


def _upstox_fields() -> list[dict]:
    from .providers.upstox import FIELDS
    return FIELDS


PROVIDERS: dict[str, dict] = {
    "upstox": {"label": "Upstox", "kind": "broker", "streaming": True, "source": "tredye-noti",
               "note": "Live quotes, candles and a tick-by-tick feed from your own Upstox account. "
                       "Paste a 1-year Analytics token or log in daily with OAuth.",
               "fields": _upstox_fields, "required": ["upstox_access_token"]},
    "angel": {"label": "Angel One SmartAPI", "kind": "broker", "streaming": True,
              "source": "market-intelligence-terminal, market-lab",
              "note": "Live data from your own Angel One account (personal use). Needs a SmartAPI app key "
                      "and TOTP enabled.", "fields": _angel_fields, "required": None},
    "kite": {"label": "Zerodha Kite Connect", "kind": "broker", "streaming": False,
             "source": "market-intelligence-terminal",
             "note": "Live data from your own Kite Connect subscription. Save the API key and secret, then "
                     "use Log in with Zerodha each day (the token expires at 6 AM).",
             "fields": _kite_fields, "required": ["kite_api_key", "kite_access_token"]},
    "fyers": {"label": "Fyers API v3", "kind": "broker", "streaming": False, "source": "platform (new)",
              "note": "Live quotes and candles from your own Fyers account (personal use). Save the App ID and "
                      "secret key, then use Log in with Fyers each day.",
              "fields": _fyers_fields, "required": ["fyers_app_id", "fyers_access_token"]},
    "kite_mcp": {"label": "Zerodha Kite (MCP, read-only)", "kind": "broker", "streaming": False,
                 "source": "dalal-street-dashboard",
                 "note": "Quotes through Zerodha's hosted MCP server via `npx mcp-remote` (needs Node.js and a "
                         "Kite login through mcp-remote). Candles fall back to Yahoo.",
                 "fields": lambda: [], "required": []},
    "yahoo": {"label": "Yahoo Finance (unofficial)", "kind": "public", "streaming": False,
              "source": "market-intelligence-terminal, dalal-street-dashboard, market-lab",
              "note": "No key needed. Unofficial endpoint: may lag or rate-limit; personal use only. "
                      "Each price shows its last-trade time.", "fields": lambda: [], "required": []},
    "demo": {"label": "Demo (synthetic)", "kind": "demo", "streaming": False, "source": "market-intelligence-terminal",
             "note": "Seeded random prices for trying the app offline. Not real.", "fields": lambda: [],
             "required": []},
}


def provider_fields(pid: str) -> list[dict]:
    return PROVIDERS[pid]["fields"]()


def allowed_secret_keys() -> set[str]:
    keys = {f["key"] for pid in PROVIDERS for f in provider_fields(pid)}
    return keys | {"upstox_extended_token"}


def is_configured(pid: str) -> bool:
    req = PROVIDERS[pid]["required"]
    keys = req if req is not None else [f["key"] for f in provider_fields(pid)]
    return all(get_secret(k) for k in keys)


def build(pid: str) -> MarketDataProvider:
    if pid == "demo":
        from .providers.demo import DemoProvider
        return DemoProvider()
    if pid == "yahoo":
        from .providers.yahoo import YahooProvider
        return YahooProvider()
    if pid == "angel":
        from .providers.angel import AngelProvider
        return AngelProvider.from_secrets()
    if pid == "kite":
        from .providers.kite import KiteProvider
        return KiteProvider.from_secrets()
    if pid == "fyers":
        from .providers.fyers import FyersProvider
        return FyersProvider.from_secrets()
    if pid == "kite_mcp":
        from .providers.kite_mcp import KiteMcpProvider
        return KiteMcpProvider()
    if pid == "upstox":
        from .providers.upstox import UpstoxProvider
        return UpstoxProvider.from_secrets()
    raise ProviderError(f"unknown provider {pid}")


class Registry:
    """Holds the active provider instance and a Yahoo fallback for candles."""

    def __init__(self) -> None:
        self._active_id: str | None = None
        self._instance: MarketDataProvider | None = None
        self._fallback: MarketDataProvider | None = None
        self._error: str | None = None
        self._lock = threading.Lock()
        self.generation = 0  # bumps whenever the active provider changes (QuoteHub resubscribes)

    @property
    def active_id(self) -> str:
        if self._active_id is None:
            try:
                with session_scope() as db:
                    self._active_id = settings_store.get_value(db, SCOPE, "provider", default_provider())
            except Exception:
                self._active_id = default_provider()
            if self._active_id not in PROVIDERS:
                self._active_id = default_provider()
        return self._active_id

    def get(self) -> MarketDataProvider:
        with self._lock:
            if self._instance is None:
                try:
                    self._instance = build(self.active_id)
                    self._error = None
                except ProviderError as e:
                    self._error = str(e)
                    raise
            return self._instance

    def fallback(self) -> MarketDataProvider | None:
        """Yahoo for candles when the active broker can't serve them (never demo)."""
        if self.active_id in ("yahoo", "demo"):
            return None
        with self._lock:
            if self._fallback is None:
                self._fallback = build("yahoo")
            return self._fallback

    def set_active(self, pid: str) -> MarketDataProvider:
        if pid not in PROVIDERS:
            raise ProviderError(f"unknown provider {pid}")
        inst = build(pid)  # raises when credentials are missing: the old provider stays active
        with session_scope() as db:
            settings_store.set_value(db, SCOPE, "provider", pid)
        with self._lock:
            old = self._instance
            self._active_id, self._instance, self._error = pid, inst, None
            self.generation += 1
        _close_later(old)
        return inst

    def reset(self, pid: str | None = None) -> None:
        """Drop the cached instance (after credentials change) so the next call rebuilds it."""
        with self._lock:
            if pid is None or pid == self._active_id:
                old, self._instance = self._instance, None
                self.generation += 1
                _close_later(old)

    def clear(self) -> None:
        """Forget everything (tests / app restart)."""
        with self._lock:
            self._active_id = None
            self._instance = None
            self._fallback = None
            self._error = None
            self.generation += 1

    def describe(self) -> list[dict]:
        out = []
        active = self.active_id
        for pid, p in PROVIDERS.items():
            fields = provider_fields(pid)
            out.append({"id": pid, "label": p["label"], "kind": p["kind"], "streaming": p["streaming"],
                        "note": p["note"], "source": p["source"], "active": pid == active,
                        "configured": is_configured(pid),
                        "fields": [{**f, "is_set": bool(get_secret(f["key"]))} for f in fields],
                        "error": self._error if pid == active else None})
        return out


def _close_later(p: MarketDataProvider | None) -> None:
    if p is None:
        return
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(p.aclose())
    except RuntimeError:
        pass


REGISTRY = Registry()


def secret_changed(name: str) -> None:
    """Credential store listener: rebuild the provider when one of its credentials changes."""
    if name in allowed_secret_keys():
        REGISTRY.reset()
