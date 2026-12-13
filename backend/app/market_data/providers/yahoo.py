"""Yahoo Finance public chart API (UNOFFICIAL, no credentials).

Ported from market-intelligence-terminal ``providers/yahoo.py``; dalal-street-dashboard and
market-lab used the same endpoint for history. Yahoo publishes no official API or SLA for it:
it can lag, change or rate-limit without notice, and its terms restrict automated/commercial use.
Treat it as a personal-use fallback. Every quote carries Yahoo's last-trade time.
"""
from __future__ import annotations

import asyncio
import time
from urllib.parse import quote as urlquote

import httpx
import numpy as np

from ..models import Candles, ProviderError, Quote
from ..resample import resample_intraday
from .base import MarketDataProvider

BASE = "https://query1.finance.yahoo.com"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) UnifiedTradingPlatform/0.2",
      "Accept": "application/json"}

INDEX_MAP = {
    "NIFTY 50": "^NSEI", "NIFTY BANK": "^NSEBANK", "SENSEX": "^BSESN", "NIFTY FIN SERVICE": "NIFTY_FIN_SERVICE.NS",
    "NIFTY IT": "^CNXIT", "NIFTY AUTO": "^CNXAUTO", "NIFTY PHARMA": "^CNXPHARMA", "NIFTY FMCG": "^CNXFMCG",
    "NIFTY METAL": "^CNXMETAL", "NIFTY REALTY": "^CNXREALTY", "NIFTY ENERGY": "^CNXENERGY",
    "NIFTY MIDCAP 100": "NIFTY_MIDCAP_100.NS", "NIFTY SMLCAP 100": "^CNXSC", "INDIA VIX": "^INDIAVIX",
    "NIFTY NEXT 50": "^NSMIDCP", "NIFTY 500": "^CRSLDX", "NIFTY PSU BANK": "^CNXPSUBANK",
    # sector indices market-lab's Sector Map reads from Yahoo (sx/universe.py YAHOO)
    "NIFTY MEDIA": "^CNXMEDIA", "NIFTY INFRASTRUCTURE": "^CNXINFRA",
    "NIFTY FINANCIAL SERVICES": "NIFTY_FIN_SERVICE.NS", "NIFTY HEALTHCARE INDEX": "NIFTY_HEALTHCARE.NS",
    "NIFTY CONSUMER DURABLES": "NIFTY_CONSR_DURBL.NS",
    # market-lab strategy lab (lab/bars.py INDICES)
    "NIFTY MID SELECT": "NIFTY_MID_SELECT.NS",
}
# tf → (yahoo interval, range); 3m and 4h are resampled locally
INTERVALS = {"1m": ("1m", "7d"), "3m": ("1m", "7d"), "5m": ("5m", "60d"), "15m": ("15m", "60d"),
             "1h": ("60m", "730d"), "4h": ("60m", "730d"), "1d": ("1d", "5y"), "1w": ("1wk", "10y"),
             "1M": ("1mo", "max")}
TTL = {"1m": 30, "3m": 30, "5m": 60, "15m": 90, "1h": 180, "4h": 180, "1d": 600, "1w": 1800, "1M": 3600}


def ysym(symbol: str) -> str:
    """App symbol → Yahoo ticker: indices by map, ``BSE:XYZ`` → ``XYZ.BO``, else ``SYMBOL.NS``."""
    if symbol in INDEX_MAP:
        return INDEX_MAP[symbol]
    if symbol.startswith("BSE:"):
        return f"{symbol[4:]}.BO"
    if symbol.startswith("NSE:"):
        symbol = symbol[4:]
    return f"{symbol}.NS"



def prev_close_from_daily(resp: dict) -> tuple[float | None, int | None]:
    """From a spark response of daily bars: the close of the last session before the quote's own day (IST)
    and the quote day's volume. (None, None) when the bars cannot tell."""
    m = resp.get("meta") or {}
    ts = resp.get("timestamp") or []
    q = (resp.get("indicators", {}).get("quote") or [{}])[0]
    closes, vols = q.get("close") or [], q.get("volume") or []
    at = m.get("regularMarketTime")
    if not ts or not at or len(closes) != len(ts):
        return None, None
    day = _ist_day(at)
    prev = next((c for t, c in zip(reversed(ts), reversed(closes)) if c is not None and _ist_day(t) < day), None)
    vol = next((int(v or 0) for t, v in zip(ts, vols or [None] * len(ts)) if _ist_day(t) == day), None)
    return (float(prev) if prev is not None else None), vol


def _ist_day(epoch: float) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(epoch + 19800))  # IST = UTC+5:30, no DST

class YahooProvider(MarketDataProvider):
    name = "yahoo"
    label = "Yahoo Finance (unofficial, no key)"
    mode = "delayed"
    poll_interval = 10.0

    def __init__(self, client: httpx.AsyncClient | None = None):
        self.client = client or httpx.AsyncClient(base_url=BASE, timeout=15, headers=UA, follow_redirects=True)
        self.sem = asyncio.Semaphore(4)
        self._candles: dict[tuple[str, str], tuple[float, Candles]] = {}
        self._quotes: dict[str, tuple[float, Quote]] = {}

    async def _get(self, path: str, params: dict, retries: int = 3) -> dict:
        async with self.sem:
            for attempt in range(retries):
                try:
                    r = await self.client.get(path, params=params)
                except httpx.TransportError as e:
                    if attempt == retries - 1:
                        raise ProviderError(f"Yahoo unreachable: {type(e).__name__}") from e
                    await asyncio.sleep(0.5 * 2 ** attempt)
                    continue
                if r.status_code == 429:
                    await asyncio.sleep(1.5 * 2 ** attempt)
                    continue
                if r.status_code >= 400:
                    raise ProviderError(f"Yahoo error {r.status_code}")
                return r.json()
        raise ProviderError("Yahoo rate limit (429): retries exhausted")

    async def candles(self, symbol: str, tf: str, bars: int = 500) -> Candles:
        if tf not in INTERVALS:
            raise ProviderError(f"unsupported timeframe {tf}")
        hit = self._candles.get((symbol, tf))
        if hit and time.time() - hit[0] < TTL[tf]:
            return hit[1].tail(bars)
        interval, rng = INTERVALS[tf]
        d = await self._get(f"/v8/finance/chart/{urlquote(ysym(symbol), safe='')}", {"interval": interval, "range": rng})
        res = (d.get("chart") or {}).get("result")
        if not res:
            raise ProviderError(f"no Yahoo data for {symbol}: {(d.get('chart') or {}).get('error')}")
        r = res[0]
        ts = r.get("timestamp") or []
        q = r["indicators"]["quote"][0]
        rows = [(t, o, h, lo, c, v or 0) for t, o, h, lo, c, v in
                zip(ts, q["open"], q["high"], q["low"], q["close"], q["volume"]) if None not in (o, h, lo, c)]
        if not rows:
            raise ProviderError(f"empty Yahoo series for {symbol} {tf}")
        base_tf = {"3m": "1m", "4h": "1h"}.get(tf, tf)
        c = Candles.from_rows(symbol, base_tf, rows, source="yahoo (unofficial)", mode=self.mode)
        if tf == "4h":
            c = resample_intraday(c, 240, "4h")
        elif tf == "3m":
            c = resample_intraday(c, 3, "3m")
        self._candles[(symbol, tf)] = (time.time(), c)
        return c.tail(bars)

    async def quotes(self, symbols: list[str]) -> dict[str, Quote]:
        now = time.time()
        need = [s for s in symbols if not (s in self._quotes and now - self._quotes[s][0] < 10)]
        for i in range(0, len(need), 20):  # spark accepts ~20 symbols per call
            chunk = need[i:i + 20]
            back = {ysym(s): s for s in chunk}
            # Phase 11: daily bars over 5 days instead of today's 5-minute bars. Yahoo's previous close for
            # indices (^NSEI, ^NSEBANK, ^INDIAVIX, ^BSESN) is one session stale (NIFTY showed 9 Dec's close on
            # 11 Dec), so the change is worked out from the last daily close before the quote's own day.
            d = await self._get("/v7/finance/spark", {"symbols": ",".join(back), "range": "5d", "interval": "1d"})
            for item in (d.get("spark") or {}).get("result") or []:
                s = back.get(item.get("symbol"))
                resp = (item.get("response") or [None])[0]
                if not s or not resp:
                    continue
                m = resp.get("meta", {})
                ltp = m.get("regularMarketPrice")
                prev, day_vol = prev_close_from_daily(resp)
                if prev is None:
                    prev = m.get("chartPreviousClose") or m.get("previousClose")
                if ltp is None or prev is None:
                    continue
                vol = m.get("regularMarketVolume")
                if vol is None:
                    vol = day_vol
                self._quotes[s] = (now, Quote(s, float(ltp), float(prev), int(vol or 0),
                                              exchange_ts=m.get("regularMarketTime"), received_ts=now,
                                              mode=self.mode, source="yahoo (unofficial)"))
        return {s: self._quotes[s][1] for s in symbols if s in self._quotes}
