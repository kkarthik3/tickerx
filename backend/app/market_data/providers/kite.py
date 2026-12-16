"""Zerodha Kite Connect REST provider (market-intelligence-terminal ``providers/kite.py``).

Implemented against the public Kite Connect v3 docs and covered by mocked tests; the original
was never verified against a live account either. Kite Connect data is for the account
holder's personal use. Secrets: ``kite_api_key``, ``kite_api_secret`` and ``kite_access_token``
(expires daily at 6 AM). The daily login is the Kite Connect redirect flow: ``login_url`` → Zerodha's
login page → our callback gets a ``request_token`` → ``exchange_request_token`` stores the token.
Quotes are polled (≈1 req/s limit), each labelled with the exchange's last-trade time.
READ-ONLY: no order endpoints are called.
"""
from __future__ import annotations

import asyncio
import csv
import hashlib
import io
from datetime import datetime, timedelta
from urllib.parse import quote as urlquote

import httpx

from app.core.market_hours import IST
from app.core.secrets import get_secret, set_secret

from ..models import Candles, ProviderError, Quote
from ..resample import resample_calendar, resample_intraday
from .base import MarketDataProvider, RateLimiter

BASE = "https://api.kite.trade"
LOGIN = "https://kite.zerodha.com/connect/login"
INTERVAL = {"1m": ("minute", 30), "3m": ("3minute", 90), "5m": ("5minute", 90), "15m": ("15minute", 180),
            "1h": ("60minute", 365), "1d": ("day", 2000)}
FIELDS = [{"key": "kite_api_key", "label": "API key", "secret": True},
          {"key": "kite_api_secret", "label": "API secret (for the daily login)", "secret": True},
          {"key": "kite_access_token", "label": "Access token (today, optional: use Log in with Zerodha)",
           "secret": True}]
KITE_INDEX = {"NIFTY 50": "NSE:NIFTY 50", "NIFTY BANK": "NSE:NIFTY BANK", "SENSEX": "BSE:SENSEX",
              "INDIA VIX": "NSE:INDIA VIX", "NIFTY FIN SERVICE": "NSE:NIFTY FIN SERVICE", "NIFTY IT": "NSE:NIFTY IT",
              "NIFTY AUTO": "NSE:NIFTY AUTO", "NIFTY PHARMA": "NSE:NIFTY PHARMA", "NIFTY FMCG": "NSE:NIFTY FMCG",
              "NIFTY METAL": "NSE:NIFTY METAL", "NIFTY REALTY": "NSE:NIFTY REALTY", "NIFTY ENERGY": "NSE:NIFTY ENERGY",
              "NIFTY MIDCAP 100": "NSE:NIFTY MIDCAP 100", "NIFTY SMLCAP 100": "NSE:NIFTY SMLCAP 100"}


def instrument(symbol: str) -> str:
    """App symbol → Kite ``EXCHANGE:TRADINGSYMBOL``."""
    if symbol in KITE_INDEX:
        return KITE_INDEX[symbol]
    if ":" in symbol:
        return symbol
    return f"NSE:{symbol}"


class KiteProvider(MarketDataProvider):
    name = "kite"
    label = "Zerodha Kite Connect"
    mode = "live"

    def __init__(self, api_key: str, access_token: str, client: httpx.AsyncClient | None = None,
                 poll_interval: float = 2.0):
        self.client = client or httpx.AsyncClient(base_url=BASE, timeout=15)
        self.headers = {"X-Kite-Version": "3", "Authorization": f"token {api_key}:{access_token}"}
        self.tokens: dict[str, int] = {}
        self.hist_limiter = RateLimiter(3)
        self.quote_limiter = RateLimiter(1)
        self.poll_interval = poll_interval

    @classmethod
    def from_secrets(cls) -> "KiteProvider":
        key, tok = get_secret("kite_api_key"), get_secret("kite_access_token")
        if not key or not tok:
            raise ProviderError("Kite credentials not set (kite_api_key, kite_access_token)")
        return cls(key, tok)

    async def _get(self, path: str, params=None, limiter: RateLimiter | None = None, retries: int = 3) -> httpx.Response:
        for attempt in range(retries):
            if limiter:
                await limiter.wait()
            try:
                r = await self.client.get(path, params=params, headers=self.headers)
            except httpx.TransportError as e:
                if attempt == retries - 1:
                    raise ProviderError(f"Kite unreachable: {type(e).__name__}") from e
                await asyncio.sleep(0.5 * 2 ** attempt)
                continue
            if r.status_code == 429:
                await asyncio.sleep(1.0 * 2 ** attempt)
                continue
            if r.status_code == 403:
                try:
                    etype = (r.json() or {}).get("error_type")
                except ValueError:
                    etype = None
                if etype == "PermissionException":
                    raise ProviderError("Kite login is fine, but this Kite Connect app has no market-data access "
                                        "(Insufficient permission). Quotes and candles need the paid Kite Connect "
                                        "plan; or use Kite MCP, Fyers or Upstox for prices.")
                raise ProviderError("Kite rejected the session (403): access token expired or invalid; log in again")
            if r.status_code >= 400:
                raise ProviderError(f"Kite error {r.status_code}: {r.text[:200]}")
            return r
        raise ProviderError("Kite rate limit: retries exhausted")

    async def _load_instruments(self) -> None:
        if self.tokens:
            return
        for ex in ("NSE", "BSE"):
            r = await self._get(f"/instruments/{ex}")
            for row in csv.DictReader(io.StringIO(r.text)):
                self.tokens[f"{ex}:{row['tradingsymbol']}"] = int(row["instrument_token"])

    async def candles(self, symbol: str, tf: str, bars: int = 500) -> Candles:
        await self._load_instruments()
        base_tf = {"4h": "1h", "1w": "1d", "1M": "1d"}.get(tf, tf)
        if base_tf not in INTERVAL:
            raise ProviderError(f"unsupported timeframe {tf}")
        tok = self.tokens.get(instrument(symbol))
        if tok is None:
            raise ProviderError(f"{symbol} not found in Kite instrument master")
        interval, days = INTERVAL[base_tf]
        now = datetime.now(IST)
        params = {"from": (now - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S"),
                  "to": now.strftime("%Y-%m-%d %H:%M:%S")}
        r = await self._get(f"/instruments/historical/{tok}/{interval}", params, self.hist_limiter)
        rows = r.json()["data"]["candles"]
        if not rows:
            raise ProviderError(f"no candles for {symbol} {tf}")
        c = Candles.from_rows(symbol, base_tf, [[datetime.fromisoformat(x[0]).timestamp(), *x[1:6]] for x in rows],
                              source="kite", mode=self.mode)
        if tf == "4h":
            c = resample_intraday(c, 240, "4h")
        elif tf in ("1w", "1M"):
            c = resample_calendar(c, tf)
        return c.tail(bars)

    async def quotes(self, symbols: list[str]) -> dict[str, Quote]:
        out: dict[str, Quote] = {}
        for i in range(0, len(symbols), 500):  # /quote accepts up to 500 instruments
            chunk = symbols[i:i + 500]
            r = await self._get("/quote", [("i", instrument(s)) for s in chunk], self.quote_limiter)
            data = r.json()["data"]
            for s in chunk:
                d = data.get(instrument(s))
                if not d:
                    continue
                out[s] = parse_kite_quote(s, d, self.mode, "kite")
        return out

    async def check(self) -> dict:
        import time
        t0 = time.monotonic()
        r = await self._get("/user/profile")
        d = r.json().get("data") or {}
        await self._get("/quote/ltp", [("i", "NSE:RELIANCE")])  # login alone is not enough: prices need data access
        return {"ok": True, "latency_ms": round((time.monotonic() - t0) * 1000),
                "user": d.get("user_name") or d.get("user_id")}


def login_url(api_key: str, state: str) -> str:
    """Zerodha's login page. ``redirect_params`` comes back on the redirect, carrying our state."""
    return f"{LOGIN}?v=3&api_key={urlquote(api_key)}&redirect_params={urlquote('state=' + state)}"


async def exchange_request_token(request_token: str, client: httpx.AsyncClient | None = None) -> dict:
    """``request_token`` → access token (POST /session/token, checksum = SHA-256(key + token + secret));
    stores ``kite_access_token`` and returns the profile basics."""
    key, secret = get_secret("kite_api_key"), get_secret("kite_api_secret")
    if not key or not secret:
        raise ProviderError("Kite API key / secret not configured")
    rt = request_token.strip()
    checksum = hashlib.sha256((key + rt + secret).encode()).hexdigest()
    own = client is None
    client = client or httpx.AsyncClient(base_url=BASE, timeout=20)
    try:
        r = await client.post("/session/token", data={"api_key": key, "request_token": rt, "checksum": checksum},
                              headers={"X-Kite-Version": "3"})
        body = r.json() if r.content else {}
    except (httpx.TransportError, ValueError) as e:
        raise ProviderError(f"Kite token exchange failed: {type(e).__name__}") from e
    finally:
        if own:
            await client.aclose()
    data = body.get("data") or {}
    if r.status_code >= 400 or not data.get("access_token"):
        raise ProviderError(f"Kite login failed: {body.get('message') or f'HTTP {r.status_code}'}")
    set_secret("kite_access_token", data["access_token"])
    return {"user_id": data.get("user_id", ""), "user_name": data.get("user_name", "")}


def parse_kite_quote(symbol: str, d: dict, mode: str, src: str) -> Quote:
    """Kite /quote record → Quote (shared by Kite Connect and the Kite MCP bridge)."""
    ts = d.get("last_trade_time") or d.get("timestamp")
    try:
        ex_ts = datetime.fromisoformat(str(ts)).replace(tzinfo=IST).timestamp() if ts else None
    except ValueError:
        ex_ts = None
    o = d.get("ohlc") or {}
    return Quote(symbol, float(d["last_price"]), float(o.get("close") or d["last_price"]), int(d.get("volume") or 0),
                 exchange_ts=ex_ts, mode=mode, source=src,
                 extra={"open": o.get("open"), "high": o.get("high"), "low": o.get("low"),
                        "vwap": d.get("average_price"), "circuit_low": d.get("lower_circuit_limit"),
                        "circuit_high": d.get("upper_circuit_limit"), "oi": d.get("oi"),
                        "tbq": d.get("buy_quantity"), "tsq": d.get("sell_quantity")})
