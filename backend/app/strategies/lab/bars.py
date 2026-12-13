"""market-lab ``lab/bars.py`` over the platform bar store.

market-lab downloaded Yahoo 5-minute (60 days), 1-hour (2 years) and daily (5 years) bars for every
Nifty 500 / F&O stock and the main indices into ``data/bars/<tf>/<SYM>.pkl``. Here the same series come
from the platform candle service (active provider, Yahoo fallback; Yahoo's ranges are the same) and live
in the platform bar store (``<data_dir>/bars/<provider>/<tf>/<SYMBOL>.parquet``), so one copy of the history
serves the charts, Smart Money replay and the strategy lab. The copied lab modules call this module with
market-lab's names: ``load``, ``INDICES``, ``ROOT`` (whose parent is the lab's own data folder for trade logs
and summaries), ``path``, ``download``, ``save``, ``universe``, ``fetch_all``; ``symbols`` replaces their
``glob("*.pkl")`` over the bar folders.
"""
from __future__ import annotations

import time
from pathlib import Path
from urllib.parse import unquote

import pandas as pd

from app.core import aio
from app.core.config import get_settings
from app.market_data import bars as barstore
from app.market_data.models import ProviderError

IST = "Asia/Kolkata"
# market-lab's names (left) and the platform symbols the providers know (right)
INDICES = {"NIFTY": "NIFTY 50", "BANKNIFTY": "NIFTY BANK", "SENSEX": "SENSEX", "FINNIFTY": "NIFTY FIN SERVICE",
           "MIDCPNIFTY": "NIFTY MID SELECT", "NIFTYIT": "NIFTY IT", "NIFTYAUTO": "NIFTY AUTO", "NIFTYPHARMA": "NIFTY PHARMA",
           "NIFTYMETAL": "NIFTY METAL", "NIFTYFMCG": "NIFTY FMCG", "NIFTYREALTY": "NIFTY REALTY", "NIFTYENERGY": "NIFTY ENERGY",
           "NIFTYPSUBANK": "NIFTY PSU BANK", "NIFTYINFRA": "NIFTY INFRASTRUCTURE", "NIFTYMIDCAP": "NIFTY MIDCAP 100",
           "INDIAVIX": "INDIA VIX"}
LAB_NAME = {v: k for k, v in INDICES.items()}
RANGE = {"5m": "60d", "60m": "730d", "1d": "5y"}
TF = {"5m": "5m", "60m": "1h", "1d": "1d", "1m": "1m", "15m": "15m"}   # market-lab timeframe -> platform timeframe
BARS = {"5m": 5000, "60m": 5000, "1d": 1500, "1m": 5000, "15m": 5000}
SKIP_PROVIDERS = {"demo"}   # synthetic bars are never backtested as if they were history
STORE_ROOT: Path | None = None   # set in worker processes, which have no settings of their own


def _store() -> barstore.BarStore:
    return barstore.BarStore(STORE_ROOT) if STORE_ROOT is not None else barstore.store()


def _lab_dir() -> Path:
    return get_settings().data_dir / "lab"


ROOT = _lab_dir() / "bars"     # market-lab: data/bars; ROOT.parent is where trade logs and summaries go


def lab_dir() -> Path:
    d = _lab_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d


def platform_symbol(sym: str) -> str:
    return INDICES.get(sym, sym)


def yahoo(sym):
    from app.market_data.providers.yahoo import ysym
    return ysym(platform_symbol(sym))


def _best(sym: str, tf: str):
    """The stored series of one symbol from the provider whose history reaches furthest back and forward."""
    st = _store()
    best = None
    if not st.root.exists():
        return None
    for d in st.root.iterdir():
        if not d.is_dir() or d.name in SKIP_PROVIDERS:
            continue
        c = st.read(d.name, TF.get(tf, tf), platform_symbol(sym))
        if c is not None and len(c) and (best is None or (len(c), c.t[-1]) > (len(best), best.t[-1])):
            best = c
    return best


def _frame(c, tf: str) -> pd.DataFrame:
    df = pd.DataFrame({"open": c.o.astype(float), "high": c.h.astype(float), "low": c.l.astype(float),
                       "close": c.c.astype(float), "volume": c.v.astype(float)},
                      index=pd.to_datetime(c.t, unit="s", utc=True).tz_convert(IST))
    df = df.dropna(subset=["open", "high", "low", "close"])
    if tf != "1d":       # regular session only (market-lab bars.download)
        t = df.index.hour * 60 + df.index.minute
        df = df[(t >= 555) & (t < 930)]
    return df[~df.index.duplicated(keep="last")].sort_index()


def load(sym, tf):
    c = _best(sym, tf)
    return _frame(c, tf) if c is not None else None


def path(sym, tf):
    """The stored file of ``sym`` (its modification time says how fresh the series is)."""
    st = _store()
    for d in (st.root.iterdir() if st.root.exists() else []):
        if d.is_dir() and d.name not in SKIP_PROVIDERS:
            p = st.path(d.name, TF.get(tf, tf), platform_symbol(sym))
            if p.exists():
                return p
    return st.path("yahoo", TF.get(tf, tf), platform_symbol(sym))


def download(sym, tf):
    """Fresh bars through the platform candle service, which also merges them into the bar store."""
    c = aio.run(barstore.get_candles(platform_symbol(sym), TF.get(tf, tf), BARS.get(tf, 5000)), timeout=120)
    if c.mode == "demo":
        raise ProviderError("the demo provider has no real history")
    return _frame(c, tf)


def save(sym, tf, df):
    """market-lab merged a download into its pickle; the candle service has already merged it into the store."""
    return None


def _universe_file() -> Path:
    return _lab_dir() / "universe.json"


def lab_universe() -> set[str] | None:
    """Every symbol a lab download has fetched (``fetch_all`` keeps the list), or ``None`` before the first."""
    import json
    f = _universe_file()
    if not f.exists():
        return None
    try:
        return set(json.loads(f.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None


def symbols(tf) -> list[str]:
    """Every lab symbol with stored bars at ``tf``, by market-lab name (replaces ``glob('*.pkl')`` over market-lab's
    bar folder). The platform's bar store also holds series other pages saved (sector indices, watchlist stocks),
    so only the lab's universe and indices count once the lab has downloaded its history."""
    st = _store()
    out: set[str] = set()
    if st.root.exists():
        for d in st.root.glob(f"*/{TF.get(tf, tf)}"):
            if d.parent.name in SKIP_PROVIDERS:
                continue
            for p in d.glob("*.parquet"):
                s = unquote(p.stem)
                out.add(LAB_NAME.get(s, s))
    uni = lab_universe()
    if uni is not None:
        out = {s for s in out if s in uni or s in INDICES}
    return sorted(out)


def universe():
    """Nifty 500 plus every F&O stock (NSE's own lists), as in market-lab."""
    from app.market_data.nse import nse
    syms = {r["symbol"] for r in nse().constituents("nifty500")["rows"]}
    try:
        from app.smartmoney.feed import fno_list
        syms |= set(fno_list())
    except Exception:  # noqa: BLE001 - market-lab also carried on with Nifty 500 alone
        pass
    return sorted(syms)


def _deep(sym: str, tf: str) -> bool:
    """A recent file is enough only if it already holds the lab's range (other pages store shorter daily
    history, e.g. the Sector Map's): 1d needs ~5 years (a stock listed later is simply fetched again)."""
    if tf != "1d":
        return True
    c = _best(sym, tf)
    return c is not None and len(c) > 0 and time.time() - c.t[0] > 4.5 * 365 * 86400


def fetch_all(syms, tfs=("5m", "60m", "1d"), fresh_hours=6, log=print, job=None):
    """Download every series that is older than ``fresh_hours``; a failure skips that series (market-lab)."""
    done, errors = 0, []
    total = len(syms) * len(tfs)
    for i, s in enumerate(syms):
        for tf in tfs:
            p = path(s, tf)
            if p.exists() and time.time() - p.stat().st_mtime < fresh_hours * 3600 and _deep(s, tf):
                continue
            try:
                download(s, tf)
                done += 1
            except (ProviderError, TimeoutError) as e:
                errors.append(f"{s} {tf}: {str(e)[:80]}")
            time.sleep(0.4)
        if job is not None:
            job.progress((i + 1) * len(tfs), total, s)
        if i % 25 == 0:
            log(f"{i}/{len(syms)} symbols, {done} files")
    log(f"done: {done} files")
    import json
    lab_dir()
    _universe_file().write_text(json.dumps(sorted((lab_universe() or set()) | set(syms))), encoding="utf-8")
    return {"symbols": len(syms), "series": done, "errors": errors[:30], "error_count": len(errors)}


def coverage(tf) -> dict:
    """How much history the lab has at ``tf``: symbols, first and last bar of NIFTY."""
    n = load("NIFTY", tf)
    return {"symbols": len(symbols(tf)), "from": str(n.index[0].date()) if n is not None and len(n) else None,
            "to": str(n.index[-1].date()) if n is not None and len(n) else None}

