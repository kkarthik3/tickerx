"""Daily statistics for every F&O stock (Phase 12), built once a day as a background job and kept on disk.

Per stock, from its daily candles in the platform's bar store (the candle service; Yahoo by default), counting only
sessions before the one today's prices belong to (``market_hours.session_day``: today once the market has opened, else
the last session). So on a weekend, Friday is "today" and is compared with the 20 sessions before it. The statistics
are rebuilt when that session changes.
- RSI(14), Wilder's smoothing (the platform's ``analytics.indicators.rsi``, a port of market-intelligence-terminal);
  the last 120 closes are kept so the screener can work out RSI with today's live price;
- average daily volume over 20 sessions (dalal-street-dashboard's ``vol20``);
- the 20-session high and low (breakouts);
- 20-session realised volatility, annualised (standard deviation of daily log returns × √252).

**Intraday volume profile:** how much of a normal day's volume has traded by each 5-minute mark. It is the average
cumulative share over the last 10 sessions of 20 heavily traded F&O stocks (5-minute candles). The spike radar divides
today's volume by (20-day average × share traded by now), as market-lab's relative volume compares today with past
days at the same time. If 5-minute candles cannot be had, a straight-line share is used and the page says so.
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import numpy as np
import pandas as pd

from app.analytics.indicators import rsi
from app.core import aio
from app.core import market_hours as mh
from app.core.config import get_settings
from app.core.logging import get_logger
from app.market_data import bars as barstore
from app.market_data.models import ProviderError
from app.market_data.nse import nse

log = get_logger("app.scan.daily")

BELLWETHERS = ["RELIANCE", "HDFCBANK", "ICICIBANK", "INFY", "TCS", "SBIN", "ITC", "LT", "AXISBANK", "KOTAKBANK",
               "BHARTIARTL", "MARUTI", "SUNPHARMA", "BAJFINANCE", "TATASTEEL", "HINDUNILVR", "M&M", "NTPC", "POWERGRID", "ONGC"]
SLOTS = 75                 # 5-minute marks from 09:15 to 15:30
KEEP_CLOSES = 120
S: dict[str, Any] = {"stats": {}, "profile": None, "profile_kind": None, "built_on": None, "built_for": None, "built_at": None,
                     "progress": "", "errors": []}


def _dir():
    d = get_settings().data_dir / "scan"
    d.mkdir(parents=True, exist_ok=True)
    return d


def stats(df: pd.DataFrame) -> dict | None:
    """One stock's statistics from its daily candles (sessions before today only). Pure: tested."""
    if len(df) < 21:
        return None
    c, v = df["close"].to_numpy(float), df["volume"].to_numpy(float)
    lr = np.diff(np.log(c[-21:]))
    r = rsi(c, 14)
    return {"rsi": round(float(r[-1]), 2) if np.isfinite(r[-1]) else None,
            "closes": [round(float(x), 2) for x in c[-KEEP_CLOSES:]],
            "avg_vol20": float(v[-20:].mean()), "hi20": float(df["high"].iloc[-20:].max()),
            "lo20": float(df["low"].iloc[-20:].min()), "hv20": round(float(lr.std(ddof=1) * np.sqrt(252) * 100), 2),
            "last_close": float(c[-1]), "last_date": df.index[-1].tz_convert(mh.IST).date().isoformat()}


def _past(df: pd.DataFrame, today) -> pd.DataFrame:
    return df[[t.tz_convert(mh.IST).date() < today for t in df.index]]


def profile_from(frames: list[pd.DataFrame], today) -> list[float] | None:
    """Average cumulative share of the day's volume at each 5-minute mark (index 0 = 09:15–09:20 done), over every
    complete past session in the given 5-minute frames. Pure: tested."""
    curves = []
    for df in frames:
        if df is None or not len(df):
            continue
        ist = df.index.tz_convert(mh.IST)
        for day, g in df.groupby(ist.date):
            if day >= today:
                continue
            mins = (g.index.tz_convert(mh.IST).hour * 60 + g.index.tz_convert(mh.IST).minute) - (9 * 60 + 15)
            vol = np.zeros(SLOTS)
            for m, x in zip(mins, g["volume"].to_numpy(float)):
                if 0 <= m < SLOTS * 5:
                    vol[m // 5] += x
            if vol.sum() <= 0 or (vol > 0).sum() < SLOTS * 0.8:      # skip thin or partial sessions
                continue
            curves.append(np.cumsum(vol) / vol.sum())
    if len(curves) < 5:
        return None
    return [round(float(x), 4) for x in np.mean(curves, axis=0)]


def share_at(profile: list[float] | None, minutes: float) -> float:
    """Share of a normal day's volume traded `minutes` after 09:15 (straight line without a profile)."""
    if minutes <= 0:
        return 0.0
    if minutes >= SLOTS * 5:
        return 1.0
    if not profile:
        return minutes / (SLOTS * 5)
    k = minutes / 5.0
    i = int(k)
    lo = profile[i - 1] if i >= 1 else 0.0
    hi = profile[i] if i < SLOTS else 1.0
    return lo + (hi - lo) * (k - i)


def fno_symbols() -> list[str]:
    return sorted(nse().index_watch("SECURITIES IN F&O"))


def _frame(c) -> pd.DataFrame:
    return pd.DataFrame({"high": c.h.astype(float), "low": c.l.astype(float), "close": c.c.astype(float),
                         "volume": c.v.astype(float)}, index=pd.to_datetime(c.t, unit="s", utc=True))


def build_job(job: Any = None) -> dict:
    """Background job: daily statistics for every F&O stock, then the intraday volume profile."""
    today = mh.session_day()           # the session today's prices belong to; statistics use the sessions before it
    S["progress"] = "loading the F&O list"
    syms = fno_symbols()
    out: dict[str, dict] = {}
    errs: list[str] = []

    async def go() -> list[pd.DataFrame]:
        sem = asyncio.Semaphore(4)
        done = 0

        async def one(s: str) -> None:
            nonlocal done
            async with sem:
                try:
                    st = stats(_past(_frame(await barstore.get_candles(s, "1d", 160)), today))
                    if st:
                        out[s] = st
                except ProviderError as e:
                    errs.append(f"{s}: {e}"[:160])
                done += 1
                if done % 20 == 0 or done == len(syms):
                    S["progress"] = f"daily statistics {done}/{len(syms)}"
                    if job is not None:
                        job.progress(done, len(syms) + len(BELLWETHERS), "daily statistics")

        async def five(s: str) -> pd.DataFrame | None:
            async with sem:
                try:
                    return _frame(await barstore.get_candles(s, "5m", 75 * 12))
                except ProviderError:
                    return None
        await asyncio.gather(*(one(s) for s in syms))
        S["progress"] = "intraday volume profile"
        return list(await asyncio.gather(*(five(s) for s in BELLWETHERS)))

    frames = aio.run(go(), timeout=1200)
    prof = profile_from(frames, today)
    S.update(stats=out, profile=prof, profile_kind="5-minute candles of 20 heavily traded F&O stocks, last 10 sessions" if prof
             else "straight line (5-minute candles unavailable)", built_on=mh.now_ist().date().isoformat(),
             built_for=today.isoformat(),
             built_at=time.strftime("%Y-%m-%dT%H:%M:%S"), progress="", errors=errs[:20])
    (_dir() / "daily.json").write_text(json.dumps({k: S[k] for k in ("stats", "profile", "profile_kind", "built_on", "built_for", "built_at", "errors")}),
                                       encoding="utf-8")
    return {"stocks": len(out), "of": len(syms), "profile": bool(prof), "errors": len(errs)}


def load() -> None:
    """Load what is on disk (once per process)."""
    if S["built_at"]:
        return
    p = _dir() / "daily.json"
    if p.exists():
        try:
            S.update(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError) as e:
            log.warning("scan daily stats unreadable: %s", e)


def fresh() -> bool:
    return S.get("built_for") == mh.session_day().isoformat()


def ensure(start: bool = True) -> str | None:
    """Load from disk; start today's build when missing or stale. Returns the job id when one is running."""
    load()
    if fresh() or not start:
        return None
    from app.jobs.runner import runner
    return runner().start("scan.daily", {}, user_id=None, role="admin").id


def scheduled_build() -> None:
    """Daily refresh, only once someone has used the radar or screeners (statistics are on disk)."""
    if (_dir() / "daily.json").exists() and not fresh():
        build_job()


def status() -> dict:
    return {"built_on": S["built_on"], "built_for": S.get("built_for"), "built_at": S["built_at"], "stocks": len(S["stats"]), "progress": S["progress"],
            "profile": S["profile_kind"], "fresh": fresh(), "errors": S["errors"]}
