"""Upstox provider (ported from tredye-noti ``src/upstox/client.js`` + ``jwt.js``).

- Auth: a pasted token (1-year Analytics token or a daily token) or the daily OAuth flow
  (authorization dialog → code exchange). An ``extended_token`` from OAuth is used as a fallback
  when the daily token expires, unless Upstox rejects it (tredye behaviour).
- Instruments: NSE.json.gz master, cached on disk for 18 h.
- Quotes: ``/v2/market-quote/quotes`` in batches of 400; previous close from ``net_change``
  (Upstox's ``ohlc.close`` is today's bar). Order-book totals give book buy % / imbalance.
- Candles: v3 historical + intraday endpoints, oldest-first.
- Live: Market Data Feed V3 WebSocket (protobuf, full mode, 5-level depth), decoded by
  ``upstox_proto``.

Secrets: ``upstox_api_key``, ``upstox_api_secret``, ``upstox_access_token``, ``upstox_extended_token``.
The OAuth redirect URI is a setting (``market_data.upstox_redirect_uri``). READ-ONLY: no order
endpoints are called.
"""
from __future__ import annotations

import asyncio
import base64
import gzip
import json
import time
import uuid
from datetime import datetime, timedelta
from typing import AsyncIterator
from urllib.parse import quote as urlquote
from urllib.parse import urlencode

import httpx

from app.core.config import get_settings
from app.core.market_hours import IST, now_ist
from app.core.secrets import get_secret, set_secret

from ..models import Candles, ProviderError, Quote
from ..resample import resample_intraday
from . import upstox_proto
from .base import MarketDataProvider

BASE = "https://api.upstox.com"
INSTRUMENTS_NSE_URL = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
TOKEN_VERIFY_KEY = "NSE_EQ|INE002A01018"  # Reliance; read-only quote used to validate a pasted token
ANALYTICS_MIN_SPAN = 30 * 86400  # a token valid for ≥30 days is the 1-year Analytics token
INSTRUMENT_TTL = 18 * 3600
INDEX_KEYS = {"NIFTY 50": "NSE_INDEX|Nifty 50", "NIFTY BANK": "NSE_INDEX|Nifty Bank",
              "INDIA VIX": "NSE_INDEX|India VIX", "NIFTY FIN SERVICE": "NSE_INDEX|Nifty Fin Service",
              "NIFTY IT": "NSE_INDEX|Nifty IT", "NIFTY AUTO": "NSE_INDEX|Nifty Auto",
              "NIFTY PHARMA": "NSE_INDEX|Nifty Pharma", "NIFTY FMCG": "NSE_INDEX|Nifty FMCG",
              "NIFTY METAL": "NSE_INDEX|Nifty Metal", "NIFTY REALTY": "NSE_INDEX|Nifty Realty",
              "NIFTY ENERGY": "NSE_INDEX|Nifty Energy", "NIFTY MIDCAP 100": "NSE_INDEX|NIFTY MID100 FREE",
              "SENSEX": "BSE_INDEX|SENSEX"}
# tf → (unit, interval, lookback days for the historical endpoint)
UNITS = {"1m": ("minutes", 1, 30), "3m": ("minutes", 3, 30), "5m": ("minutes", 5, 30), "15m": ("minutes", 15, 30),
         "1h": ("hours", 1, 90), "4h": ("hours", 1, 90), "1d": ("days", 1, 3650), "1w": ("weeks", 1, 3650),
         "1M": ("months", 1, 3650)}
FIELDS = [{"key": "upstox_api_key", "label": "API key", "secret": True},
          {"key": "upstox_api_secret", "label": "API secret", "secret": True},
          {"key": "upstox_access_token", "label": "Access token (Analytics or daily)", "secret": True}]
REQUIRED = ["upstox_access_token"]


def normalize_bearer(raw: str | None) -> str:
    s = str(raw or "").strip()
    return s[7:].strip() if s.lower().startswith("bearer ") else s


def jwt_claims(token: str | None) -> dict | None:
    """Unverified JWT payload (exp/iat) for local lifetime detection (tredye ``jwt.js``)."""
    parts = normalize_bearer(token).split(".")
    if len(parts) != 3 or not parts[1]:
        return None
    try:
        b64 = parts[1].replace("-", "+").replace("_", "/")
        payload = json.loads(base64.b64decode(b64 + "=" * (-len(b64) % 4)))
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    exp, iat = payload.get("exp"), payload.get("iat")
    return {"exp": float(exp) if isinstance(exp, (int, float)) and exp > 0 else None,
            "iat": float(iat) if isinstance(iat, (int, float)) and iat > 0 else None,
            "sub": str(payload.get("sub") or "")}


def token_info(token: str | None, now: float | None = None) -> dict:
    token = normalize_bearer(token)
    if not token:
        return {"has_token": False, "expired": False, "token_type": "none", "expires_at": None,
                "expires_in_hours": None}
    now = now or time.time()
    c = jwt_claims(token) or {}
    exp, iat = c.get("exp"), c.get("iat")
    span = exp - iat if exp and iat else None
    ttype = "analytics" if span and span >= ANALYTICS_MIN_SPAN else ("daily_oauth" if exp else "manual")
    return {"has_token": True, "expired": bool(exp and now >= exp), "token_type": ttype,
            "expires_at": datetime.fromtimestamp(exp, IST).isoformat() if exp else None,
            "expires_in_hours": round(max(0.0, exp - now) / 3600, 1) if exp else None}


def book_stats(tbq: float, tsq: float) -> tuple[float | None, float | None]:
    """(book buy %, imbalance %) from total buy/sell quantities. Display only: both carry the same
    information, so neither may be counted twice in a confluence score (tredye note)."""
    total = tbq + tsq
    if total <= 0:
        return None, None
    buy_pct = round(tbq / total * 100, 2) if tbq > 0 and tsq > 0 else None
    return buy_pct, round((tbq - tsq) / total * 100, 2)


def ist_day(ts: float) -> str:
    return datetime.fromtimestamp(ts, IST).strftime("%Y-%m-%d")


def parse_candles(symbol: str, tf: str, raw: list | None, mode: str) -> Candles:
    rows = []
    for c in raw or []:
        try:
            t = datetime.fromisoformat(str(c[0])).timestamp()
            o, h, lo, cl = float(c[1]), float(c[2]), float(c[3]), float(c[4])
        except (ValueError, TypeError, IndexError):
            continue
        if o > 0 and cl > 0:
            rows.append((t, o, h, lo, cl, float(c[5] or 0)))
    return Candles.from_rows(symbol, tf, rows, source="upstox", mode=mode)


def parse_feed(frame: bytes, sym_by_key: dict[str, str]) -> tuple[dict[str, Quote], str | None]:
    """Decode one V3 feed frame → ({symbol: Quote}, NSE_EQ market status or None)."""
    obj = upstox_proto.decode(frame)
    status = None
    seg = (obj.get("marketInfo") or {}).get("segmentStatus") or {}
    if "NSE_EQ" in seg:
        status = upstox_proto.MARKET_STATUS.get(seg["NSE_EQ"], str(seg["NSE_EQ"]))
    out: dict[str, Quote] = {}
    for key, feed in (obj.get("feeds") or {}).items():
        sym = sym_by_key.get(key)
        if not sym or not feed:
            continue
        full = feed.get("fullFeed") or {}
        mff = full.get("marketFF") or {}
        iff = full.get("indexFF") or {}
        ltpc = mff.get("ltpc") or iff.get("ltpc") or feed.get("ltpc") or (feed.get("firstLevelWithGreeks") or {}).get("ltpc")
        if not ltpc or not ltpc.get("ltp"):
            continue
        ltp, prev = float(ltpc["ltp"]), float(ltpc.get("cp") or 0)
        tbq, tsq = float(mff.get("tbq") or 0), float(mff.get("tsq") or 0)
        buy_pct, imb = book_stats(tbq, tsq)
        levels = (mff.get("marketLevel") or {}).get("bidAskQuote") or []
        day = next((o for o in ((mff or iff).get("marketOHLC") or {}).get("ohlc", []) if o.get("interval") == "1d"), {})
        depth = ({"buy": [{"price": q.get("bidP"), "quantity": q.get("bidQ")} for q in levels],
                  "sell": [{"price": q.get("askP"), "quantity": q.get("askQ")} for q in levels]} if levels else None)
        ltt = ltpc.get("ltt")
        out[sym] = Quote(sym, ltp, prev or ltp, int(mff.get("vtt") or 0),
                         exchange_ts=(ltt / 1000.0) if ltt else None, mode="live", source="upstox (live stream)",
                         extra={"open": day.get("open"), "high": day.get("high"), "low": day.get("low"),
                                "vwap": mff.get("atp"), "oi": mff.get("oi"), "tbq": tbq, "tsq": tsq,
                                "book_buy_pct": buy_pct, "imb": imb, "depth": depth,
                                "bid": levels[0].get("bidP") if levels else None,
                                "ask": levels[0].get("askP") if levels else None})
    return out, status


class UpstoxProvider(MarketDataProvider):
    name = "upstox"
    label = "Upstox"
    mode = "live"
    poll_interval = 2.0
    supports_ticks = True

    def __init__(self, access_token: str, extended_token: str | None = None,
                 client: httpx.AsyncClient | None = None, asset_client: httpx.AsyncClient | None = None):
        self.access_token = normalize_bearer(access_token)
        self.extended_token = normalize_bearer(extended_token)
        self.extended_blocked = False
        self.client = client or httpx.AsyncClient(base_url=BASE, timeout=20)
        self.master_client = asset_client or httpx.AsyncClient(timeout=60, follow_redirects=True)
        self.by_symbol: dict[str, dict] = {}
        self.sym_by_key: dict[str, str] = {}
        self.loaded_at = 0.0
        self.rate_limited_until = 0.0
        self.market_status: str | None = None
        self._lock = asyncio.Lock()
        for sym, key in INDEX_KEYS.items():
            self.sym_by_key[key] = sym

    @classmethod
    def from_secrets(cls) -> "UpstoxProvider":
        tok = get_secret("upstox_access_token")
        if not tok:
            raise ProviderError("Upstox access token not set: paste an Analytics token or log in with Upstox")
        return cls(tok, get_secret("upstox_extended_token"))

    # ------------------------------------------------------------------ HTTP
    def _headers(self, token: str) -> dict:
        return {"Accept": "application/json", "Authorization": f"Bearer {token}"}

    async def _fetch(self, path: str, token: str) -> tuple[int, dict]:
        try:
            r = await self.client.get(path, headers=self._headers(token))
        except httpx.TransportError as e:
            raise ProviderError(f"Upstox unreachable: {type(e).__name__}") from e
        try:
            body = r.json() if r.content else {}
        except ValueError:
            body = {}
        return r.status_code, body

    @staticmethod
    def _error(body: dict, fallback: str) -> str:
        errs = body.get("errors") or []
        return (errs[0].get("message") if errs and isinstance(errs[0], dict) else None) or body.get("message") or fallback

    async def _extended_fallback(self, path: str) -> dict | None:
        ext = self.extended_token
        if not ext or self.extended_blocked or ext == self.access_token or token_info(ext)["expired"]:
            return None
        status, body = await self._fetch(path, ext)
        if status < 400:
            self.access_token = ext
            return body
        code = str(((body.get("errors") or [{}])[0] or {}).get("errorCode") or "")
        if status in (401, 403) or code == "UDAPI100067":
            self.extended_blocked = True
        return None

    async def api(self, path: str) -> dict:
        if time.time() < self.rate_limited_until:
            raise ProviderError("Upstox rate limit: backing off")
        if not self.access_token:
            raise ProviderError("Upstox access token is missing")
        if token_info(self.access_token)["expired"]:
            got = await self._extended_fallback(path)
            if got is not None:
                return got
            raise ProviderError("Upstox token expired: paste an Analytics token or log in again today")
        status, body = await self._fetch(path, self.access_token)
        if status == 401:
            got = await self._extended_fallback(path)
            if got is not None:
                return got
            raise ProviderError(self._error(body, "Upstox rejected the token (401)"))
        if status == 429:
            self.rate_limited_until = time.time() + 30
            raise ProviderError("Upstox rate limit (429): backing off for 30 s")
        if status >= 400:
            raise ProviderError(self._error(body, f"Upstox error {status}"))
        return body

    # ------------------------------------------------------------------ instruments
    def load_instrument_rows(self, records: list[dict]) -> None:
        self.by_symbol.clear()
        for r in records:
            if not r or not r.get("instrument_key"):
                continue
            if r.get("segment") == "NSE_EQ" and r.get("instrument_type") == "EQ" and r.get("trading_symbol"):
                sym = str(r["trading_symbol"]).upper().strip()
                if sym not in self.by_symbol:
                    self.by_symbol[sym] = {"key": r["instrument_key"], "name": r.get("name") or sym,
                                           "isin": r.get("isin") or "", "lot": int(r.get("lot_size") or 1)}
                    self.sym_by_key[r["instrument_key"]] = sym
        self.loaded_at = time.time()

    async def ensure_instruments(self) -> None:
        if self.by_symbol and time.time() - self.loaded_at < INSTRUMENT_TTL:
            return
        async with self._lock:
            if self.by_symbol and time.time() - self.loaded_at < INSTRUMENT_TTL:
                return
            cache = get_settings().data_dir / "cache" / "upstox-nse.json"
            if cache.exists() and time.time() - cache.stat().st_mtime < INSTRUMENT_TTL:
                try:
                    self.load_instrument_rows(json.loads(cache.read_text(encoding="utf-8")))
                    if self.by_symbol:
                        return
                except (OSError, ValueError):
                    pass
            try:
                r = await self.master_client.get(INSTRUMENTS_NSE_URL)
            except httpx.TransportError as e:
                if self.by_symbol:
                    return
                raise ProviderError(f"Upstox instruments unreachable: {type(e).__name__}") from e
            if r.status_code >= 400:
                if self.by_symbol:
                    return
                raise ProviderError(f"Failed to fetch Upstox NSE instruments (HTTP {r.status_code})")
            raw = r.content
            text = gzip.decompress(raw).decode("utf-8") if raw[:2] == b"\x1f\x8b" else raw.decode("utf-8")
            records = json.loads(text)
            slim = [x for x in records if x.get("segment") == "NSE_EQ" and x.get("instrument_type") == "EQ"]
            self.load_instrument_rows(slim)
            try:
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_text(json.dumps(slim), encoding="utf-8")
            except OSError:
                pass

    def key_for(self, symbol: str) -> str | None:
        if symbol in INDEX_KEYS:
            return INDEX_KEYS[symbol]
        e = self.by_symbol.get(symbol.upper().removeprefix("NSE:"))
        return e["key"] if e else None

    async def search(self, q: str, limit: int = 15) -> list[str]:
        await self.ensure_instruments()
        ql = q.upper().strip()
        hits = [s for s in self.by_symbol if ql in s]
        hits.sort(key=lambda s: (not s.startswith(ql), len(s), s))
        return hits[:limit]

    # ------------------------------------------------------------------ data
    async def quotes(self, symbols: list[str]) -> dict[str, Quote]:
        await self.ensure_instruments()
        keys = {}
        for s in symbols:
            k = self.key_for(s)
            if k:
                keys[k] = s
        out: dict[str, Quote] = {}
        klist = list(keys)
        for i in range(0, len(klist), 400):
            batch = klist[i:i + 400]
            body = await self.api("/v2/market-quote/quotes?instrument_key=" + urlquote(",".join(batch), safe=""))
            for resp_key, val in (body.get("data") or {}).items():
                if not val:
                    continue
                sym = keys.get(val.get("instrument_token") or "") or self.sym_by_key.get(val.get("instrument_token") or "")
                if not sym and ":" in resp_key:
                    sym = resp_key.split(":", 1)[1].upper()
                if not sym:
                    continue
                q = parse_rest_quote(sym, val)
                if q:
                    out[sym] = q
        return out

    async def candles(self, symbol: str, tf: str, bars: int = 500) -> Candles:
        if tf not in UNITS:
            raise ProviderError(f"unsupported timeframe {tf}")
        await self.ensure_instruments()
        key = self.key_for(symbol)
        if not key:
            raise ProviderError(f"{symbol} not found in Upstox instruments")
        unit, interval, days = UNITS[tf]
        ek = urlquote(key, safe="")
        today = now_ist()
        to_d = today.strftime("%Y-%m-%d")
        from_d = (today - timedelta(days=days)).strftime("%Y-%m-%d")
        hist = await self.api(f"/v3/historical-candle/{ek}/{unit}/{interval}/{to_d}/{from_d}")
        raw = list((hist.get("data") or {}).get("candles") or [])
        if unit in ("minutes", "hours"):
            try:
                intra = await self.api(f"/v3/historical-candle/intraday/{ek}/{unit}/{interval}")
                raw += (intra.get("data") or {}).get("candles") or []
            except ProviderError:
                pass  # outside market hours the intraday endpoint may be empty or refuse
        base_tf = "1h" if tf == "4h" else tf
        c = parse_candles(symbol, base_tf, raw, self.mode)
        if not len(c):
            raise ProviderError(f"no Upstox candles for {symbol} {tf}")
        if tf == "4h":
            c = resample_intraday(c, 240, "4h")
        return c.tail(bars)

    async def verify(self) -> dict:
        info = token_info(self.access_token)
        if info["expired"]:
            raise ProviderError(f"This Upstox token expired at {info['expires_at']}")
        status, body = await self._fetch("/v2/market-quote/quotes?instrument_key=" + urlquote(TOKEN_VERIFY_KEY, safe=""),
                                         self.access_token)
        if status >= 400:
            raise ProviderError(self._error(body, "Invalid or expired Upstox token" if status in (401, 403)
                                            else f"Upstox verification failed (HTTP {status})"))
        return info

    async def check(self) -> dict:
        t0 = time.monotonic()
        info = await self.verify()
        return {"ok": True, "latency_ms": round((time.monotonic() - t0) * 1000), "token": info}

    async def ticks(self, symbols: list[str]) -> AsyncIterator[dict[str, Quote]]:
        import websockets
        await self.ensure_instruments()
        keys = [k for k in (self.key_for(s) for s in symbols) if k][:500]
        if not keys:
            raise ProviderError("no Upstox instrument keys for the requested symbols")
        auth = await self.api("/v3/feed/market-data-feed/authorize")
        ws_url = (auth.get("data") or {}).get("authorized_redirect_uri")
        if not ws_url:
            raise ProviderError("Upstox WebSocket authorize returned no URL")
        try:
            async with websockets.connect(ws_url, additional_headers=self._headers(self.access_token),
                                          open_timeout=10, close_timeout=2, max_size=2 ** 22) as ws:
                for i in range(0, len(keys), 100):
                    payload = {"guid": f"utp-{uuid.uuid4().hex[:12]}", "method": "sub",
                               "data": {"mode": "full", "instrumentKeys": keys[i:i + 100]}}
                    await ws.send(json.dumps(payload).encode())
                async for frame in ws:
                    if isinstance(frame, str):
                        continue
                    try:
                        quotes, status = parse_feed(frame, self.sym_by_key)
                    except upstox_proto.DecodeError:
                        continue
                    if status:
                        self.market_status = status
                    if quotes:
                        yield quotes
        except (OSError, websockets.exceptions.WebSocketException) as e:
            raise ProviderError(f"Upstox live stream disconnected: {type(e).__name__}") from e


def parse_rest_quote(sym: str, val: dict) -> Quote | None:
    ltp = float(val.get("last_price") or 0)
    if ltp <= 0:
        return None
    ohlc = val.get("ohlc") or {}
    nc = val.get("net_change")
    prev = round(ltp - float(nc), 4) if nc is not None else float(ohlc.get("close") or ltp)
    tbq, tsq = float(val.get("total_buy_quantity") or 0), float(val.get("total_sell_quantity") or 0)
    buy_pct, imb = book_stats(tbq, tsq)
    ts = val.get("last_trade_time") or val.get("timestamp")
    ex_ts = None
    if ts:
        try:
            ex_ts = float(ts) / 1000.0 if str(ts).isdigit() else datetime.fromisoformat(str(ts)).timestamp()
        except ValueError:
            ex_ts = None
    return Quote(sym, ltp, prev, int(val.get("volume") or 0), exchange_ts=ex_ts, mode="live", source="upstox",
                 extra={"open": ohlc.get("open"), "high": ohlc.get("high"), "low": ohlc.get("low"),
                        "vwap": val.get("average_price"), "oi": val.get("oi"), "tbq": tbq, "tsq": tsq,
                        "book_buy_pct": buy_pct, "imb": imb, "depth": val.get("depth")})


# ---------------------------------------------------------------------- OAuth (tredye routes)

def auth_url(api_key: str, redirect_uri: str, state: str) -> str:
    return f"{BASE}/v2/login/authorization/dialog?" + urlencode(
        {"response_type": "code", "client_id": api_key, "redirect_uri": redirect_uri, "state": state})


async def exchange_code(code: str, redirect_uri: str, client: httpx.AsyncClient | None = None) -> dict:
    """Exchange an OAuth code for tokens and store them in the credential store."""
    api_key, secret = get_secret("upstox_api_key"), get_secret("upstox_api_secret")
    if not api_key or not secret:
        raise ProviderError("Upstox API key / secret not configured")
    own = client is None
    client = client or httpx.AsyncClient(base_url=BASE, timeout=20)
    try:
        r = await client.post("/v2/login/authorization/token", data={
            "code": code.strip(), "client_id": api_key, "client_secret": secret,
            "redirect_uri": redirect_uri, "grant_type": "authorization_code"},
            headers={"Accept": "application/json"})
        body = r.json() if r.content else {}
    except (httpx.TransportError, ValueError) as e:
        raise ProviderError(f"Upstox token exchange failed: {type(e).__name__}") from e
    finally:
        if own:
            await client.aclose()
    if r.status_code >= 400 or not body.get("access_token"):
        raise ProviderError(UpstoxProvider._error(body, f"Upstox token exchange failed (HTTP {r.status_code})"))
    set_secret("upstox_access_token", normalize_bearer(body["access_token"]))
    if body.get("extended_token"):
        set_secret("upstox_extended_token", normalize_bearer(body["extended_token"]))
    return {"user_id": body.get("user_id", ""), "user_name": body.get("user_name", ""),
            "exchanges": body.get("exchanges", [])}
