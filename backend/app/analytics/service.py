"""Analytics service: runs the ported engines on platform candles.

Mirrors market-intelligence-terminal ``routes_analytics.py`` (SMC + 52-week range, MTF cached 60 s,
scanner, breadth, index contribution) and market-lab ``app.chart`` (the session "read"), using the
platform's provider chain (``market_data.bars.get_candles``) instead of each app's own fetchers.
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Awaitable, Callable

import pandas as pd

from app.core import aio
from app.core.errors import AppError, NotFound
from app.core.logging import get_logger
from app.market_data import bars
from app.market_data.models import Candles, Quote, ProviderError
from app.market_data.nse import INDEX_CSV, nse
from app.market_data.registry import REGISTRY

from . import breadth as breadth_mod
from . import mtf as mtf_mod
from . import scanner as scanner_mod
from . import smc as smc_mod
from .lab import smc as lab_smc

log = get_logger("app.analytics")

_cache: dict[str, tuple[float, Any]] = {}
_locks: dict[str, asyncio.Lock] = {}
CANDLE_TTL = {"1m": 30, "3m": 30, "5m": 60, "15m": 90, "1h": 180, "4h": 180, "1d": 300, "1w": 1800, "1M": 3600}
MTF_TFS = ("15m", "1h", "1d", "1w")
SCAN_UNIVERSES = {"nifty50": "NIFTY 50", "next50": "NIFTY NEXT 50", "large": "NIFTY 100",
                  "mid": "NIFTY MIDCAP 150", "small": "NIFTY SMALLCAP 250"}


def clear_cache() -> None:
    _cache.clear()
    _locks.clear()


async def cached(key: str, ttl: float, fn: Callable[[], Awaitable[Any]]) -> Any:
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        val = await fn()
        _cache[key] = (time.time(), val)
        if len(_cache) > 4000:  # bounded: drop the oldest quarter
            for k, _ in sorted(_cache.items(), key=lambda kv: kv[1][0])[:1000]:
                _cache.pop(k, None)
        return val


async def candles(symbol: str, tf: str, n: int) -> Candles:
    """Candles shared across engines for a short TTL (the originals each cached their own)."""
    gen = REGISTRY.generation
    return await cached(f"c:{gen}:{symbol}:{tf}:{n}", CANDLE_TTL.get(tf, 60), lambda: bars.get_candles(symbol, tf, n))


# ---------------------------------------------------------------------- SMC
async def smc(symbol: str, tf: str = "1d", n: int = 600) -> dict:
    """MIT no-repaint engine + the 52-week range (MIT ``/api/smc``)."""
    c = await candles(symbol, tf, n)
    out = await asyncio.to_thread(smc_mod.analyze, c)
    try:
        daily = c if tf == "1d" and len(c) >= 250 else await candles(symbol, "1d", 260)
        w = daily.tail(250)
        out["range52"] = {"high": float(w.h.max()), "low": float(w.l.min()), "sessions": len(w)} if len(w) else None
    except ProviderError:
        out["range52"] = None
    out["source"], out["engine"] = c.source, "mit"
    return out


def to_frame(c: Candles) -> pd.DataFrame:
    """Platform candles → the UTC-indexed OHLCV frame market-lab's engines expect."""
    return pd.DataFrame({"open": c.o.astype(float), "high": c.h.astype(float), "low": c.l.astype(float),
                         "close": c.c.astype(float), "volume": c.v.astype(float)},
                        index=pd.to_datetime(c.t, unit="s", utc=True))


async def lab_read(symbol: str, tf: str = "5m", n: int = 600) -> dict:
    """market-lab's session read (BOS/CHoCH, OB, FVG, PDH/PDL, opening range, VWAP, day's events).

    Same swing setting as market-lab ``app.chart``: 2 bars for 1m/5m, 3 otherwise."""
    c = await candles(symbol, tf, n)
    df = to_frame(c)
    rd = await asyncio.to_thread(lab_smc.read, df, 2 if tf in ("1m", "5m") else 3) if len(df) >= 30 else None
    return {"symbol": symbol, "tf": tf, "engine": "lab", "source": c.source, "mode": c.mode, "bars": len(c),
            "read": rd, "error": None if rd else "not enough bars"}


# ---------------------------------------------------------------------- multi-timeframe
async def mtf(symbol: str) -> dict:
    async def run() -> dict:
        views = []
        for tf in MTF_TFS:
            try:
                c = await candles(symbol, tf, 400)
            except ProviderError as e:
                views.append({"tf": tf, "name": mtf_mod.NAMES.get(tf, tf), "available": False, "reason": str(e)[:200]})
                continue
            views.append(await asyncio.to_thread(mtf_mod.timeframe_view, c))
        return {"symbol": symbol, "timeframes": views, "combined": mtf_mod.combine(views)}
    return await cached(f"mtf:{REGISTRY.generation}:{symbol}", 60, run)


# ---------------------------------------------------------------------- members of an index
def index_members(index: str) -> list[str]:
    """NSE constituents: the official CSV for the broad buckets, NSE market-watch for any other index."""
    for bucket, (name, _) in INDEX_CSV.items():
        if name == index:
            return [r["symbol"] for r in nse().constituents(bucket)["rows"]]
    return list(nse().index_watch(index).keys())


# ---------------------------------------------------------------------- scanner (background job)
async def _scan(symbols: list[str], tf: str, with_mtf: bool, job: Any = None) -> dict:
    try:
        bench = await candles("NIFTY 50", tf, 300)
    except ProviderError:
        bench = None
    out, errors = [], []
    sem = asyncio.Semaphore(6)
    done = 0

    async def one(sym: str) -> None:
        nonlocal done
        async with sem:
            try:
                c = await candles(sym, tf, 300)
                m = await mtf(sym) if with_mtf else None
                r = await asyncio.to_thread(scanner_mod.scan_symbol, c, bench, m, None)
                r["source"] = c.source
                out.append(r)
            except (ProviderError, AppError) as e:
                errors.append(f"{sym}: {str(e)[:120]}")
            done += 1
            if job is not None:
                job.progress(done, len(symbols), sym)

    await asyncio.gather(*(one(s) for s in symbols))
    rows = [r for r in out if r.get("score") is not None]
    rows.sort(key=lambda r: (-r["score"], r["symbol"]))
    return {"tf": tf, "with_mtf": with_mtf, "weights": scanner_mod.CONDITIONS, "results": rows,
            "skipped": [r["symbol"] for r in out if r.get("score") is None], "errors": errors,
            "notes": ["news_reaction is evaluated on the stock's News page; the scan does not fetch news for every stock."],
            "disclaimer": "Scores measure how many transparent conditions matched. They are not forecasts or recommendations."}


def scan_job(symbols: list[str], tf: str = "1d", with_mtf: bool = True, label: str = "", job: Any = None) -> dict:
    if not symbols:
        raise AppError("Nothing to scan", code="validation_error")
    res = aio.run(_scan(symbols, tf, with_mtf, job), timeout=1800)
    res["universe"] = label
    return res


# ---------------------------------------------------------------------- breadth & contribution
async def _quotes(symbols: list[str]) -> dict[str, Quote]:
    prov = REGISTRY.get()
    got: dict[str, Quote] = {}
    for i in range(0, len(symbols), 100):
        got.update(await prov.quotes(symbols[i:i + 100]))
    return got


async def breadth(index: str = "NIFTY 50") -> dict:
    if index == "SENSEX":
        raise NotFound("No verified constituent list is available for SENSEX (BSE does not publish one in a public file).")
    try:
        syms = await asyncio.to_thread(index_members, index)
    except Exception as e:  # noqa: BLE001 - upstream failure becomes a clear message
        raise ProviderError(f"Could not load {index} constituents from NSE: {e}") from e
    if not syms:
        raise NotFound(f"No constituent list available for {index}")
    qs = await _quotes(syms)

    async def daily() -> dict[str, Candles]:
        sem = asyncio.Semaphore(8)

        async def one(s: str) -> tuple[str, Candles | None]:
            async with sem:
                try:
                    return s, await candles(s, "1d", 260)
                except ProviderError:
                    return s, None
        pairs = await asyncio.gather(*(one(s) for s in syms))
        return {s: c for s, c in pairs if c is not None}
    d = await cached(f"daily:{REGISTRY.generation}:{index}", 300, daily)
    prov = REGISTRY.get()
    return {"universe": index, "members": len(syms), "quoted": len(qs), "provider": prov.name, "mode": prov.mode,
            **breadth_mod.breadth(qs, d)}


async def index_view(index: str) -> dict:
    """MIT ``/api/index`` contribution, with free-float weights from NSE market-watch when available."""
    if index == "SENSEX":
        return {"index": index, "available": False,
                "reason": "No verified constituent list for SENSEX. NSE indices only."}
    try:
        watch = await asyncio.to_thread(nse().index_watch, index)
    except Exception as e:  # noqa: BLE001
        raise ProviderError(f"Could not load {index} members from NSE: {e}") from e
    syms = list(watch)
    if not syms:
        return {"index": index, "available": False, "reason": f"NSE returned no members for {index}."}
    qs = await _quotes(syms + [index])
    iq = qs.pop(index, None)
    if iq is None:
        raise ProviderError(f"No quote for {index} from the active provider")
    ff = {s: float(watch[s].get("ffmc") or 0) for s in syms if s in qs}
    total = sum(ff.values())
    weights = {s: v / total for s, v in ff.items()} if total > 0 else None
    contrib = breadth_mod.contribution(iq, {s: q for s, q in qs.items() if s in syms}, weights)
    if weights:
        contrib["method"] = ("FREE-FLOAT MARKET-CAP APPROXIMATION (NSE market-watch ffmc; the index's capping "
                             "factors are not applied, so the sum will not exactly match the index change)")
    return {"index": index, "available": True, "constituent_count": len(syms), "contribution": contrib,
            "constituents": [{"symbol": s, "ltp": round(q.ltp, 2), "change_pct": round(q.change_pct, 2)}
                             for s, q in qs.items() if s in syms],
            "source": "NSE market-watch (members, free-float caps); quotes: " + REGISTRY.get().name}
