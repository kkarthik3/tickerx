"""Fyers API v3 REST provider (new in the platform; no original source).

Written against the public Fyers API v3 docs and covered by mocked tests; not yet verified with a
live account. Data is for the account holder's personal use. Secrets: ``fyers_app_id`` (looks like
``ABCD1234-100``), ``fyers_secret_key`` and ``fyers_access_token`` (valid for the trading day).
Daily login: ``auth_url`` → Fyers login page → our callback gets an ``auth_code`` →
``exchange_auth_code`` stores the token. Quotes are polled (≤50 symbols a request).
READ-ONLY: no order endpoints are called.
"""
from __future__ import annotations

import asyncio
import hashlib
import time
from urllib.parse import urlencode

import httpx

from app.core.secrets import get_secret, set_secret

from ..models import Candles, ProviderError, Quote
from ..resample import resample_calendar, resample_intraday
from .base import MarketDataProvider, RateLimiter

BASE = "https://api-t1.fyers.in"
# tf → (Fyers resolution, days of history to ask for, max days per request)
INTERVAL = {"1m": ("1", 30, 100), "3m": ("3", 90, 100), "5m": ("5", 90, 100), "15m": ("15", 180, 100),
            "1h": ("60", 365, 100), "1d": ("D", 2000, 366)}
FIELDS = [{"key": "fyers_app_id", "label": "App ID (e.g. ABCD1234-100)", "secret": True},
          {"key": "fyers_secret_key", "label": "Secret key", "secret": True},
          {"key": "fyers_access_token", "label": "Access token (today, optional: use Log in with Fyers)",
           "secret": True}]
# Names checked against Fyers' public symbol master (public.fyers.in/sym_details/NSE_CM.csv, BSE_CM.csv).
FYERS_INDEX = {"NIFTY 50": "NSE:NIFTY50-INDEX", "NIFTY BANK": "NSE:NIFTYBANK-INDEX", "SENSEX": "BSE:SENSEX-INDEX",
               "INDIA VIX": "NSE:INDIAVIX-INDEX", "NIFTY FIN SERVICE": "NSE:FINNIFTY-INDEX",
               "NIFTY IT": "NSE:NIFTYIT-INDEX", "NIFTY AUTO": "NSE:NIFTYAUTO-INDEX",
               "NIFTY PHARMA": "NSE:NIFTYPHARMA-INDEX", "NIFTY FMCG": "NSE:NIFTYFMCG-INDEX",
               "NIFTY METAL": "NSE:NIFTYMETAL-INDEX", "NIFTY REALTY": "NSE:NIFTYREALTY-INDEX",
               "NIFTY ENERGY": "NSE:NIFTYENERGY-INDEX", "NIFTY MIDCAP 100": "NSE:NIFTYMIDCAP100-INDEX",
               "NIFTY SMLCAP 100": "NSE:NIFTYSMLCAP100-INDEX"}


SERIES = ("-EQ", "-BE", "-BZ", "-SM", "-ST", "-INDEX")


def fyers_symbol(symbol: str) -> str:
    """App symbol → Fyers ``EXCHANGE:SYMBOL-SERIES`` (NSE cash = ``-EQ``)."""
    if symbol in FYERS_INDEX:
        return FYERS_INDEX[symbol]
    if ":" in symbol:
        ex, sym = symbol.split(":", 1)
        if ex != "NSE" or sym.endswith(SERIES):
            return symbol
        symbol = sym
    return f"NSE:{symbol}-EQ"


def app_id_hash(app_id: str, secret: str) -> str:
    return hashlib.sha256(f"{app_id}:{secret}".encode()).hexdigest()


def auth_url(app_id: str, redirect_uri: str, state: str) -> str:
    return f"{BASE}/api/v3/generate-authcode?" + urlencode(
        {"client_id": app_id, "redirect_uri": redirect_uri, "response_type": "code", "state": state})


async def exchange_auth_code(code: str, client: httpx.AsyncClient | None = None) -> dict:
    """``auth_code`` → access token (POST /api/v3/validate-authcode); stores ``fyers_access_token``."""
    app_id, secret = get_secret("fyers_app_id"), get_secret("fyers_secret_key")
    if not app_id or not secret:
        raise ProviderError("Fyers App ID / secret key not configured")
    own = client is None
    client = client or httpx.AsyncClient(base_url=BASE, timeout=20)
    try:
        r = await client.post("/api/v3/validate-authcode", json={
            "grant_type": "authorization_code", "appIdHash": app_id_hash(app_id, secret), "code": code.strip()})
        body = r.json() if r.content else {}
    except (httpx.TransportError, ValueError) as e:
        raise ProviderError(f"Fyers token exchange failed: {type(e).__name__}") from e
    finally:
        if own:
            await client.aclose()
    if r.status_code >= 400 or body.get("s") != "ok" or not body.get("access_token"):
        raise ProviderError(f"Fyers login failed: {body.get('message') or f'HTTP {r.status_code}'}")
    set_secret("fyers_access_token", body["access_token"])
    return {"ok": True}


class FyersProvider(MarketDataProvider):
    name = "fyers"
    label = "Fyers API v3"
    mode = "live"

    def __init__(self, app_id: str, access_token: str, client: httpx.AsyncClient | None = None,
                 poll_interval: float = 2.0):
        self.client = client or httpx.AsyncClient(base_url=BASE, timeout=15)
        self.headers = {"Authorization": f"{app_id}:{access_token}"}
        self.hist_limiter = RateLimiter(5)
        self.quote_limiter = RateLimiter(5)
        self.poll_interval = poll_interval

    @classmethod
    def from_secrets(cls) -> "FyersProvider":
        app_id, tok = get_secret("fyers_app_id"), get_secret("fyers_access_token")
        if not app_id or not tok:
            raise ProviderError("Fyers not connected: save the App ID and secret key, then Log in with Fyers")
        return cls(app_id, tok)

    async def _get(self, path: str, params=None, limiter: RateLimiter | None = None, retries: int = 3) -> dict:
        for attempt in range(retries):
            if limiter:
                await limiter.wait()
            try:
                r = await self.client.get(path, params=params, headers=self.headers)
            except httpx.TransportError as e:
                if attempt == retries - 1:
                    raise ProviderError(f"Fyers unreachable: {type(e).__name__}") from e
                await asyncio.sleep(0.5 * 2 ** attempt)
                continue
            if r.status_code == 429:
                await asyncio.sleep(1.0 * 2 ** attempt)
                continue
            try:
                body = r.json()
            except ValueError:
                body = {}
            if r.status_code in (401, 403) or body.get("code") in (-8, -15, -16, -17):
                raise ProviderError("Fyers rejected the session: access token expired or invalid; log in again")
            if r.status_code >= 400 or body.get("s") == "error":
                raise ProviderError(f"Fyers error {r.status_code}: {body.get('message') or r.text[:200]}")
            return body
        raise ProviderError("Fyers rate limit: retries exhausted")

    async def candles(self, symbol: str, tf: str, bars: int = 500) -> Candles:
        base_tf = {"4h": "1h", "1w": "1d", "1M": "1d"}.get(tf, tf)
        if base_tf not in INTERVAL:
            raise ProviderError(f"unsupported timeframe {tf}")
        res, days, chunk = INTERVAL[base_tf]
        end = int(time.time())
        start = end - days * 86400
        rows: list = []
        a = start
        while a < end:  # Fyers caps the span of one request; walk forward in chunks
            b = min(end, a + chunk * 86400)
            body = await self._get("/data/history", {"symbol": fyers_symbol(symbol), "resolution": res,
                                                     "date_format": "0", "range_from": str(a), "range_to": str(b),
                                                     "cont_flag": "1"}, self.hist_limiter)
            rows.extend(body.get("candles") or [])
            a = b + 1
        seen, clean = set(), []
        for x in sorted(rows, key=lambda x: x[0]):
            if x[0] not in seen:
                seen.add(x[0])
                clean.append([float(x[0]), *x[1:6]])
        if not clean:
            raise ProviderError(f"no candles for {symbol} {tf}")
        c = Candles.from_rows(symbol, base_tf, clean, source="fyers", mode=self.mode)
        if tf == "4h":
            c = resample_intraday(c, 240, "4h")
        elif tf in ("1w", "1M"):
            c = resample_calendar(c, tf)
        return c.tail(bars)

    async def quotes(self, symbols: list[str]) -> dict[str, Quote]:
        out: dict[str, Quote] = {}
        for i in range(0, len(symbols), 50):  # /data/quotes accepts up to 50 symbols
            chunk = symbols[i:i + 50]
            back = {fyers_symbol(s): s for s in chunk}
            body = await self._get("/data/quotes", {"symbols": ",".join(back)}, self.quote_limiter)
            for item in body.get("d") or []:
                s = back.get(item.get("n"))
                v = item.get("v") or {}
                if not s or item.get("s") != "ok" or v.get("lp") is None:
                    continue
                out[s] = parse_fyers_quote(s, v, self.mode)
        return out

    async def check(self) -> dict:
        t0 = time.monotonic()
        body = await self._get("/api/v3/profile")
        d = body.get("data") or {}
        return {"ok": True, "latency_ms": round((time.monotonic() - t0) * 1000),
                "user": d.get("name") or d.get("fy_id")}


def parse_fyers_quote(symbol: str, v: dict, mode: str) -> Quote:
    tt = v.get("tt")
    try:
        ex_ts = float(tt) if tt else None
    except (TypeError, ValueError):
        ex_ts = None
    lp = float(v["lp"])
    prev = v.get("prev_close_price")
    return Quote(symbol, lp, float(prev) if prev else lp, int(v.get("volume") or 0), exchange_ts=ex_ts,
                 mode=mode, source="fyers",
                 extra={"open": v.get("open_price"), "high": v.get("high_price"), "low": v.get("low_price"),
                        "vwap": v.get("atp"), "bid": v.get("bid"), "ask": v.get("ask")})


__all__ = ["FyersProvider", "auth_url", "exchange_auth_code", "fyers_symbol"]
