"""Angel One SmartAPI provider.

Ported from market-intelligence-terminal ``providers/angel.py`` (REST login with TOTP, scrip
master, historical candles paced at ~2 req/s, batched FULL quotes, SmartStream 2.0 binary ticks).
market-lab's ``sm/angel.py`` used the same endpoints; its cached token map is superseded by the
scrip master loaded here. Credentials live only in the OS credential store:

  angel_api_key      SmartAPI app key
  angel_client_code  Angel One client ID
  angel_pin          trading PIN / MPIN
  angel_totp_secret  base32 secret shown when enabling TOTP

Data is licensed for the account holder's personal use. READ-ONLY: no order endpoints are called.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import re
import struct
import time
from datetime import datetime, timedelta
from typing import AsyncIterator

import httpx

from app.core.market_hours import IST
from app.core.secrets import get_secret

from ..models import Candles, ProviderError, Quote
from ..resample import resample_calendar, resample_intraday
from .base import MarketDataProvider

BASE = "https://apiconnect.angelone.in"
WS_URL = "wss://smartapisocket.angelone.in/smart-stream"
SCRIP_MASTER = "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"
INTERVAL = {"1m": ("ONE_MINUTE", 30), "3m": ("THREE_MINUTE", 60), "5m": ("FIVE_MINUTE", 90),
            "15m": ("FIFTEEN_MINUTE", 180), "1h": ("ONE_HOUR", 365), "1d": ("ONE_DAY", 1900)}
CANDLE_TTL = {"1m": 30, "3m": 45, "5m": 60, "15m": 90, "1h": 180, "1d": 600}
INDEX_NAMES = {
    "NIFTY 50": "Nifty 50", "NIFTY BANK": "Nifty Bank", "SENSEX": "SENSEX", "NIFTY FIN SERVICE": "Nifty Fin Service",
    "NIFTY IT": "Nifty IT", "NIFTY AUTO": "Nifty Auto", "NIFTY PHARMA": "Nifty Pharma", "NIFTY FMCG": "Nifty FMCG",
    "NIFTY METAL": "Nifty Metal", "NIFTY REALTY": "Nifty Realty", "NIFTY ENERGY": "Nifty Energy",
    "NIFTY MIDCAP 100": "NIFTY MIDCAP 100", "NIFTY SMLCAP 100": "NIFTY SMLCAP 100", "INDIA VIX": "India VIX",
}
FIELDS = [
    {"key": "angel_api_key", "label": "SmartAPI key", "secret": True},
    {"key": "angel_client_code", "label": "Client code", "secret": False},
    {"key": "angel_pin", "label": "PIN / MPIN", "secret": True},
    {"key": "angel_totp_secret", "label": "TOTP secret (base32)", "secret": True},
]


def totp(secret_b32: str, at: float | None = None, step: int = 30, digits: int = 6) -> str:
    """RFC 6238 TOTP (HMAC-SHA1)."""
    clean = secret_b32.replace(" ", "").upper()
    key = base64.b32decode(clean + "=" * (-len(clean) % 8))
    counter = int((at if at is not None else time.time()) // step)
    h = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    code = (struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code).zfill(digits)


def parse_tick(msg: bytes) -> dict | None:
    """Decode one SmartStream binary packet (little-endian). LTP mode = 51 bytes, Quote = 123 bytes.
    Prices are in paise."""
    if not isinstance(msg, (bytes, bytearray)) or len(msg) < 51:
        return None
    token = bytes(msg[2:27]).split(b"\x00", 1)[0].decode("ascii", "ignore")
    exch_ts_ms, ltp = struct.unpack_from("<qq", msg, 35)
    out = {"mode": msg[0], "exchange_type": msg[1], "token": token, "ts": exch_ts_ms / 1000.0, "ltp": ltp / 100.0}
    if len(msg) >= 123:
        volume = struct.unpack_from("<q", msg, 67)[0]
        close = struct.unpack_from("<q", msg, 115)[0]
        out.update(volume=volume, close=close / 100.0 if close > 0 else None)
    return out


class AngelProvider(MarketDataProvider):
    name = "angel"
    label = "Angel One SmartAPI"
    mode = "live"
    poll_interval = 2.0  # stays under Angel's ~5000 quote calls/hour
    supports_ticks = True

    def __init__(self, api_key: str, client_code: str, pin: str, totp_secret: str,
                 client: httpx.AsyncClient | None = None, master_client: httpx.AsyncClient | None = None):
        self.api_key, self.client_code, self.pin, self.totp_secret = api_key, client_code, pin, totp_secret
        self.client = client or httpx.AsyncClient(base_url=BASE, timeout=20)
        self.master_client = master_client or httpx.AsyncClient(timeout=60)
        self.jwt: str | None = None
        self.feed_token: str | None = None
        self.jwt_at = 0.0
        self.ws_url = WS_URL
        self._prev: dict[str, float] = {}
        self.tokens: dict[str, tuple[str, str]] = {}  # symbol → (exchange, token)
        self.lock = asyncio.Lock()
        self.hist_lock = asyncio.Lock()
        self.hist_gap, self._last_hist = 0.45, 0.0
        self._candles: dict[tuple[str, str], tuple[float, Candles]] = {}

    @classmethod
    def from_secrets(cls) -> "AngelProvider":
        vals = {f["key"]: get_secret(f["key"]) for f in FIELDS}
        missing = [f["label"] for f in FIELDS if not vals[f["key"]]]
        if missing:
            raise ProviderError(f"Angel One credentials missing: {', '.join(missing)}")
        return cls(vals["angel_api_key"], vals["angel_client_code"], vals["angel_pin"], vals["angel_totp_secret"])

    def _headers(self, auth: bool = True) -> dict:
        h = {"Content-Type": "application/json", "Accept": "application/json", "X-UserType": "USER",
             "X-SourceID": "WEB", "X-ClientLocalIP": "127.0.0.1", "X-ClientPublicIP": "127.0.0.1",
             "X-MACAddress": "00:00:00:00:00:00", "X-PrivateKey": self.api_key}
        if auth and self.jwt:
            h["Authorization"] = f"Bearer {self.jwt}"
        return h

    async def login(self) -> None:
        async with self.lock:
            if self.jwt and time.time() - self.jwt_at < 6 * 3600:
                return
            try:
                code = totp(self.totp_secret)
            except Exception as e:
                raise ProviderError(f"invalid TOTP secret: {type(e).__name__}") from e
            try:
                r = await self.client.post("/rest/auth/angelbroking/user/v1/loginByPassword",
                                           headers=self._headers(False),
                                           json={"clientcode": self.client_code, "password": self.pin, "totp": code})
            except httpx.TransportError as e:
                raise ProviderError(f"Angel One unreachable (login): {type(e).__name__}") from e
            body = r.json() if r.content else {}
            if r.status_code >= 400 or not body.get("status"):
                raise ProviderError(f"Angel One login failed: {body.get('message') or r.status_code}")
            self.jwt, self.jwt_at = body["data"]["jwtToken"], time.time()
            self.feed_token = body["data"].get("feedToken")

    async def _post(self, path: str, payload: dict, attempts: int = 5) -> dict:
        await self.login()
        relogged = False
        last = ""
        for attempt in range(attempts):
            try:
                r = await self.client.post(path, headers=self._headers(), json=payload)
            except httpx.TransportError as e:
                if attempt >= 1:
                    raise ProviderError(f"Angel One unreachable: {type(e).__name__}") from e
                await asyncio.sleep(1.0)
                continue
            text = r.text[:160] if r.content else ""
            last = f"HTTP {r.status_code} {text}".strip()
            low = text.lower()
            if r.status_code == 429 or re.search(r"\brate\b|rate.?limit|too many|exceed", low):
                await asyncio.sleep(min(8.0, 0.8 * 2 ** attempt))
                continue
            if r.status_code in (401, 403) and not relogged:
                self.jwt = None
                relogged = True
                await self.login()
                continue
            try:
                body = r.json() if r.content else {}
            except ValueError:
                raise ProviderError(f"Angel One returned non-JSON ({last})")
            if r.status_code >= 400 or body.get("status") is False:
                raise ProviderError(f"Angel One error: {body.get('message') or body.get('errorcode') or last}")
            return body
        raise ProviderError(f"Angel One: still refusing after {attempts} tries (last response: {last})")

    async def _load_master(self) -> None:
        if self.tokens:
            return
        try:
            r = await self.master_client.get(SCRIP_MASTER)
        except httpx.TransportError as e:
            raise ProviderError(f"could not download Angel scrip master: {type(e).__name__}") from e
        if r.status_code >= 400:
            raise ProviderError(f"could not download Angel scrip master ({r.status_code})")
        self.load_master_rows(r.json())

    def load_master_rows(self, rows: list[dict]) -> None:
        idx_wanted = {v.lower(): k for k, v in INDEX_NAMES.items()}
        for row in rows:
            ex, sym, name, typ = row.get("exch_seg"), row.get("symbol", ""), row.get("name", ""), row.get("instrumenttype", "")
            if ex == "NSE" and sym.endswith("-EQ"):
                self.tokens.setdefault(sym[:-3], ("NSE", row["token"]))
            elif ex == "BSE" and typ == "" and sym and row.get("token", "").startswith("5"):
                self.tokens.setdefault("BSE:" + sym, ("BSE", row["token"]))
            elif typ == "AMXIDX" and ex in ("NSE", "BSE"):
                ours = idx_wanted.get(sym.lower()) or idx_wanted.get(name.lower())
                if ours:
                    self.tokens.setdefault(ours, (ex, row["token"]))

    async def search(self, q: str, limit: int = 15) -> list[str]:
        await self._load_master()
        ql = q.upper().strip()
        hits = [s for s in self.tokens if ql in s]
        hits.sort(key=lambda s: (not s.startswith(ql), len(s), s))
        return hits[:limit]

    async def candles(self, symbol: str, tf: str, bars: int = 500) -> Candles:
        await self._load_master()
        base_tf = {"4h": "1h", "1w": "1d", "1M": "1d"}.get(tf, tf)
        if base_tf not in INTERVAL:
            raise ProviderError(f"unsupported timeframe {tf}")
        if symbol not in self.tokens:
            raise ProviderError(f"{symbol} not found in Angel scrip master")
        ex, tok = self.tokens[symbol]
        hit = self._candles.get((symbol, base_tf))
        if hit and time.time() - hit[0] < CANDLE_TTL[base_tf]:
            return self._finish(hit[1], tf, bars)
        interval, days = INTERVAL[base_tf]
        async with self.hist_lock:  # serialise + pace: concurrent requests must not burst the rate limit
            hit = self._candles.get((symbol, base_tf))
            if hit and time.time() - hit[0] < CANDLE_TTL[base_tf]:
                return self._finish(hit[1], tf, bars)
            wait = self._last_hist + self.hist_gap - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            now = datetime.now(IST)
            try:
                body = await self._post("/rest/secure/angelbroking/historical/v1/getCandleData", {
                    "exchange": ex, "symboltoken": tok, "interval": interval,
                    "fromdate": (now - timedelta(days=days)).strftime("%Y-%m-%d %H:%M"),
                    "todate": now.strftime("%Y-%m-%d %H:%M")})
            finally:
                self._last_hist = time.monotonic()
        rows = body.get("data") or []
        if not rows:
            raise ProviderError(f"no Angel candles for {symbol} {tf}")
        c = Candles.from_rows(symbol, base_tf, [[datetime.fromisoformat(x[0]).timestamp(), *x[1:6]] for x in rows],
                              source="angel one", mode=self.mode)
        self._candles[(symbol, base_tf)] = (time.time(), c)
        return self._finish(c, tf, bars)

    @staticmethod
    def _finish(c: Candles, tf: str, bars: int) -> Candles:
        if tf == "4h":
            c = resample_intraday(c, 240, "4h")
        elif tf in ("1w", "1M"):
            c = resample_calendar(c, tf)
        return c.tail(bars)

    async def quotes(self, symbols: list[str]) -> dict[str, Quote]:
        await self._load_master()
        known = [s for s in symbols if s in self.tokens]
        back = {(self.tokens[s][0], self.tokens[s][1]): s for s in known}
        out: dict[str, Quote] = {}
        for i in range(0, len(known), 50):  # 50 instruments per request
            ex_tokens: dict[str, list[str]] = {}
            for s in known[i:i + 50]:
                ex, tok = self.tokens[s]
                ex_tokens.setdefault(ex, []).append(tok)
            body = await self._post("/rest/secure/angelbroking/market/v1/quote/", {"mode": "FULL", "exchangeTokens": ex_tokens})
            for f in (body.get("data") or {}).get("fetched", []):
                s = back.get((f.get("exchange"), str(f.get("symbolToken"))))
                if not s:
                    continue
                ts = f.get("exchFeedTime")
                try:
                    ex_ts = datetime.strptime(ts, "%d-%b-%Y %H:%M:%S").replace(tzinfo=IST).timestamp() if ts else None
                except ValueError:
                    ex_ts = None
                out[s] = Quote(s, float(f["ltp"]), float(f["close"]), int(f.get("tradeVolume") or 0), exchange_ts=ex_ts,
                               mode=self.mode, source="angel one",
                               extra={"open": f.get("open"), "high": f.get("high"), "low": f.get("low"),
                                      "vwap": f.get("avgPrice"), "tbq": f.get("totBuyQuan"), "tsq": f.get("totSellQuan")})
                self._prev[s] = float(f["close"])
        return out

    async def ticks(self, symbols: list[str]) -> AsyncIterator[dict[str, Quote]]:
        """Live quotes via SmartStream 2.0 (Quote mode). Raises ProviderError if the feed can't start."""
        import websockets
        await self.login()
        await self._load_master()
        if not self.feed_token:
            raise ProviderError("Angel One login returned no feed token; live streaming unavailable")
        by_ex: dict[int, list[str]] = {}
        tok_map: dict[str, str] = {}
        for s in symbols:
            if s not in self.tokens:
                continue
            ex, tok = self.tokens[s]
            by_ex.setdefault(1 if ex == "NSE" else 3, []).append(str(tok))  # 1 = NSE cash, 3 = BSE cash
            tok_map[str(tok)] = s
        if not tok_map:
            raise ProviderError("no Angel tokens for the requested symbols")
        headers = {"Authorization": self.jwt, "x-api-key": self.api_key, "x-client-code": self.client_code,
                   "x-feed-token": self.feed_token}
        sub = {"correlationID": "utpticker", "action": 1,
               "params": {"mode": 2, "tokenList": [{"exchangeType": et, "tokens": toks} for et, toks in by_ex.items()]}}
        try:
            async with websockets.connect(self.ws_url, additional_headers=headers, ping_interval=None,
                                          open_timeout=10, close_timeout=2, max_size=2 ** 20) as ws:
                await ws.send(json.dumps(sub))
                last_ping = time.monotonic()
                while True:
                    if time.monotonic() - last_ping > 10:  # SmartAPI expects a text "ping" heartbeat
                        await ws.send("ping")
                        last_ping = time.monotonic()
                    try:
                        msg = await asyncio.wait_for(ws.recv(), timeout=5)
                    except asyncio.TimeoutError:
                        continue
                    if isinstance(msg, str):
                        if msg.strip().lower() != "pong" and "error" in msg.lower():
                            raise ProviderError(f"Angel One stream error: {msg[:160]}")
                        continue
                    t = parse_tick(msg)
                    if not t or t["token"] not in tok_map:
                        continue
                    sym = tok_map[t["token"]]
                    prev = t.get("close") or self._prev.get(sym)
                    if prev is None:
                        continue
                    yield {sym: Quote(sym, t["ltp"], prev, int(t.get("volume") or 0), exchange_ts=t["ts"] or None,
                                      mode=self.mode, source="angel one (live stream)")}
        except (OSError, websockets.exceptions.WebSocketException) as e:
            raise ProviderError(f"Angel One live stream disconnected: {type(e).__name__}") from e
