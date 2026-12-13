"""market-lab's strategy lab as platform jobs (``lab/setup.py``, ``lab/swing.py``, ``lab/engine.py``,
``lab/report.py``, ``lab/swing_live.py``, ``lab/live.py`` and the ``/api/lab/*`` routes of ``app.py``).

- ``data_job``: market-lab's ``lab.setup`` step 1, daily and 5-minute (and with ``intraday``, 1-hour) history for
  every Nifty 500 / F&O stock and the lab's indices, through the platform candle service into the bar store.
- ``swing_job``: ``swing.run_all`` → ``swing_trades.pkl``, ``swing_live.build_summary`` (leaderboard, stock
  profile, model portfolio vs Nifty and the equal-weight universe) and ``swing_live.scan`` (today's radar).
- ``intraday_job``: ``engine.run_all`` on 5-minute and 1-hour bars → ``trades_5m.pkl`` / ``trades_60m.pkl``,
  then ``report.build`` → ``lab_summary.json``.
- ``trades``: strategy trades for a chart, routed as market-lab's ``/api/lab/trades``.

market-lab ran ``engine.run_all`` in a process pool. With Windows' ``spawn`` start method its workers lost the
NIFTY context (``engine._G``) set in the parent, so every stock ran without index filters (ASSESSMENT §1.2).
``_pool_init`` here builds that context in each worker.
"""
from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path
from typing import Any

import pandas as pd

from app.core import market_hours as mh
from app.core.errors import AppError, NotFound
from app.core.logging import get_logger

from .lab import bars as B

log = get_logger("app.strategies.lab")
_RUN = threading.Lock()
TRENDS = ("D", "I", "DI")


def _busy() -> None:
    B.lab_dir()  # trade logs and summaries are written there
    if not _RUN.acquire(blocking=False):
        raise AppError("Another strategy-lab run is in progress; try again when it finishes.", status=409, code="lab_busy")


def status() -> dict:
    d = B.lab_dir()
    files = {name: (d / name).stat().st_mtime for name in ("swing_trades.pkl", "swing_summary.json", "trades_5m.pkl",
                                                           "trades_60m.pkl", "lab_summary.json") if (d / name).exists()}
    return {"files": {k: int(v) for k, v in files.items()},
            "coverage": {tf: B.coverage(tf) for tf in ("1d", "5m", "60m")}, "running": _RUN.locked()}


# ---------------------------------------------------------------------- jobs
def data_job(intraday: bool = False, symbols: list[str] | None = None, job: Any = None) -> dict:
    """market-lab ``lab.setup`` step 1: download the history the lab needs (polite, one series at a time)."""
    _busy()
    try:
        syms = symbols or (list(B.INDICES) + B.universe())
        tfs = ("1d", "5m") + (("60m",) if intraday else ())
        return B.fetch_all(syms, tfs=tfs, fresh_hours=12, log=lambda m: log.info("lab data: %s", m), job=job)
    finally:
        _RUN.release()


def swing_job(job: Any = None) -> dict:
    """``swing.run_all`` + ``swing_live.build_summary`` + ``swing_live.scan`` (market-lab ``lab.setup`` steps 3–4)."""
    from .lab import swing as S
    from .lab import swing_live as SW
    _busy()
    try:
        t0 = time.time()
        if B.load("NIFTY", "1d") is None:        # swing.run_all starts from the Nifty table
            raise AppError("No daily history to test: run 'Download lab history' first.", status=409, code="lab_no_data")
        if job is not None:
            job.progress(0, 3, "swing backtest")
        t = S.run_all()
        if not len(t):
            raise AppError("No daily history to test: run 'Download lab history' first.", status=409, code="lab_no_data")
        if job is not None:
            job.progress(1, 3, "summary and model portfolio")
        SW.build_summary()
        if job is not None:
            job.progress(2, 3, "today's radar")
        live = SW.scan(log=lambda m: log.info("%s", m))
        return {"trades": int(len(t)), "stocks": int(t.sym.nunique()), "seconds": round(time.time() - t0),
                "signals": len(live["signals"]), "forming": len(live["forming"]), "open": len(live["open"])}
    finally:
        _RUN.release()


def _recorded(kind: str, title: str, fn, job: Any) -> dict:
    """Run a research job and store its headline numbers in ``backtest_runs`` (the full output stays in the lab
    folder, as in market-lab)."""
    from . import runs
    with runs.recorded(kind, title, {}, job) as rec:
        res = fn(job=job)
        if kind == "lab_swing":
            s = swing_summary()
            rec["result"] = {"candidate": s.get("candidate"), "robust": s.get("robust")} if not s.get("error") else {}
        else:
            s = lab_summary()
            rec["result"] = {"candidate": s.get("candidate"), "costs": s.get("costs")} if not s.get("error") else {}
        rec["summary"] = res
    return {"id": rec["id"], **res}


def swing_run(job: Any = None) -> dict:
    return _recorded("lab_swing", "Swing lab: 23 strategies on daily bars", swing_job, job)


def intraday_run(job: Any = None) -> dict:
    return _recorded("lab_intraday", "Strategy lab: 39 intraday strategies on 5m and 1h bars", intraday_job, job)


def _pool_init(store_root: str, tf: str) -> None:
    from .lab import bars as WB
    from .lab import engine as WE
    WB.STORE_ROOT = Path(store_root)
    WE.set_index(tf)


def _compact(rows: list[dict]) -> pd.DataFrame:
    t = pd.DataFrame(rows)
    for c in t.columns:
        if t[c].dtype == "float64":
            t[c] = t[c].astype("float32")
    return t


def _work(args):
    """engine._work, returned as a float32 table: a million trades as Python dicts exhausted memory here."""
    from .lab import engine as WE
    return _compact(WE._work(args))


def run_trades(tf: str, symbols: list[str], procs: int | None = None, job: Any = None, offset: int = 0,
               total: int | None = None) -> pd.DataFrame:
    """``engine.run_all`` with the index context built in every worker (see module docstring)."""
    from app.market_data import bars as barstore
    syms = [s for s in symbols if s != "INDIAVIX"]
    procs = procs or max(1, min(4, (os.cpu_count() or 2) - 1))
    # one BLAS thread per worker: with a thread pool per process, OpenBLAS ran out of memory on this PC
    for k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ.setdefault(k, "1")
    out: list[pd.DataFrame] = []
    n = 0
    with ProcessPoolExecutor(procs, mp_context=get_context("spawn"), initializer=_pool_init,
                             initargs=(str(barstore.store().root), tf)) as pool:
        for i, part in enumerate(pool.map(_work, [(s, tf, TRENDS) for s in syms], chunksize=2)):
            if len(part):
                out.append(part)
                n += len(part)
            if job is not None and i % 5 == 0:
                job.progress(offset + i, total or len(syms), f"{tf}: {n:,} trades")
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


def intraday_job(job: Any = None) -> dict:
    """market-lab's intraday research: every strategy × trend filter × exit on 5-minute and 1-hour bars, then the
    Strategy Lab summary (``report.build``)."""
    from .lab import report
    _busy()
    try:
        t0 = time.time()
        res = {}
        lists = {tf: [s for s in B.symbols(tf)] for tf in ("5m", "60m")}
        if not lists["5m"] or not lists["60m"]:
            raise AppError("The intraday research needs 5-minute and 1-hour history: run 'Download lab history' "
                           "with intraday data first.", status=409, code="lab_no_data")
        total = sum(len(v) for v in lists.values())
        done = 0
        for tf in ("5m", "60m"):
            t = run_trades(tf, lists[tf], job=job, offset=done, total=total)
            done += len(lists[tf])
            t.to_pickle(B.lab_dir() / f"trades_{tf}.pkl")
            res[tf] = {"trades": int(len(t)), "symbols": int(t.sym.nunique()) if len(t) else 0}
        report.build()
        return {**res, "seconds": round(time.time() - t0)}
    finally:
        _RUN.release()


_SCAN = {"last": None}


def scheduled_scan() -> None:
    """market-lab ``swing_live.run`` (every 5 minutes): today's swing radar is held in memory, so scan when it is
    empty (after a start) and once more after each close (16:00 IST). Only once the swing lab has been run."""
    from .lab import swing_live as SW
    if not (B.lab_dir() / "swing_trades.pkl").exists():
        return
    now = mh.now_ist()
    key = (now.date(), now.hour >= 16)
    if SW.STATE["live"] is not None and (key == _SCAN["last"] or now.hour < 16):
        return
    if not _RUN.acquire(blocking=False):
        return
    try:
        _SCAN["last"] = key
        SW.scan(log=lambda m: log.info("%s", m))
    finally:
        _RUN.release()


# ---------------------------------------------------------------------- reads
def swing_summary() -> dict:
    from .lab import swing_live as SW
    s = SW.summary()
    if s.get("error"):
        s["error"] = "No swing research yet: an admin or trader runs 'Download lab history' and then 'Swing backtest'."
    return s


def lab_summary() -> dict:
    import json

    from .lab.strategies import STRATEGIES
    p = B.lab_dir() / "lab_summary.json"
    if not p.exists():
        return {"error": "No intraday research yet: run 'Download lab history' (with intraday data) and then "
                         "'Intraday research'.", "list": list(STRATEGIES)}
    return {**json.loads(p.read_text(encoding="utf-8")), "list": list(STRATEGIES)}


def trades(sym: str, tf: str = "5m", strat: str | None = None, trend: str | None = None,
           exit_mode: str | None = None, system: str = "auto") -> dict:
    """market-lab ``/api/lab/trades``: stocks get the swing system (daily), indices the intraday system; ``system``
    may ask for either explicitly (the platform adds intraday strategies on stock charts)."""
    from .lab import live as LV
    from .lab import swing_live as SW
    from .lab.strategies import STRATEGIES
    sym = B.LAB_NAME.get(sym.upper(), sym.upper())       # platform names ("NIFTY 50") → market-lab's ("NIFTY")
    tf = {"1h": "60m"}.get(tf, tf)                         # platform timeframe names → market-lab's
    is_index = sym in B.INDICES
    if system == "auto":
        system = "intraday" if is_index else "swing"
    if system == "swing":
        if is_index:
            return {"trades": [], "note": "Indices run the intraday system on the 1m–1H charts."}
        if strat and strat not in SW.S.STRATS and strat != "candidate":
            raise NotFound(f"unknown swing strategy {strat}")
        return SW.trades_for(sym, None if strat == "candidate" else strat, exit_mode)
    if tf == "1d":
        return {"trades": [], "note": "Index: the intraday system runs on the 5m chart."}
    if strat and strat not in STRATEGIES and strat != "candidate":
        raise NotFound(f"unknown intraday strategy {strat}")
    return LV.chart_trades(sym, tf, strat, trend, exit_mode)


def strategy_lists() -> dict:
    from .lab.engine import MODES
    from .lab.live import EXITS as CHART_EXITS
    from .lab.strategies import STRATEGIES
    from .lab.swing import EXITS, STRATS
    from .lab.swing_live import EXIT_NAMES
    return {"intraday": list(STRATEGIES), "intraday_trends": list(TRENDS), "intraday_exits": list(CHART_EXITS),
            "research_exits": MODES, "swing": list(STRATS), "swing_exits": EXITS, "swing_exit_names": EXIT_NAMES,
            "indices": list(B.INDICES)}


# ---------------------------------------------------------------------- market-lab live.run (Phase 7)
_EXTEND = {"last": None}


def journal() -> dict:
    """market-lab ``/api/lab/journal``: the index ORB paper journal, with the symbols it follows."""
    from .lab import live as LV
    j = LV.journal()
    closed = [t["R"] for t in j.get("trades", []) if t.get("status") == "CLOSED" and t.get("R") is not None]
    j["symbols"] = list(LV.PAPER_SYMS)
    j["summary"] = {"n": len(closed), "win": round(100 * sum(r > 0 for r in closed) / len(closed), 1) if closed else None,
                    "avgR": round(sum(closed) / len(closed), 3) if closed else None, "totR": round(sum(closed), 1)}
    return j


def scheduled_paper() -> None:
    """market-lab ``live.run``: every minute from 09:15 to 15:35 IST on trading days, the index ORB system's trades
    on the five indices go into the paper journal (``live.paper_tick``). market-lab ran it on every weekday; the
    platform skips NSE holidays."""
    from .lab import live as LV
    now = mh.now_ist()
    mins = now.hour * 60 + now.minute
    if now.weekday() < 5 and mh.is_trading_day(now.date()) and 555 <= mins <= 935:
        LV.paper_tick()


def scheduled_extend() -> None:
    """market-lab ``live.run``: once each trading-day evening after 16:00 IST, extend the 5-minute, 1-hour and daily
    history of every symbol the lab holds (series fetched in the last 10 hours are skipped). Only once the lab has
    history (its universe file exists) and while ``UTP_LAB_EXTEND_DAILY`` is on."""
    from app.core.config import get_settings
    now = mh.now_ist()
    if not get_settings().lab_extend_daily or B.lab_universe() is None:
        return
    if now.weekday() >= 5 or not mh.is_trading_day(now.date()) or now.hour < 16 or _EXTEND["last"] == now.date():
        return
    if not _RUN.acquire(blocking=False):
        return
    try:
        _EXTEND["last"] = now.date()
        syms = B.symbols("5m")
        log.info("extending 5-minute history for %d symbols", len(syms))
        B.fetch_all(syms, tfs=("5m", "60m", "1d"), fresh_hours=10, log=lambda m: None)
        log.info("history extended")
    finally:
        _RUN.release()


def import_marketlab(job: Any = None) -> dict:
    """Import market-lab's saved bars (``<market-lab>/data/bars/<tf>/<SYMBOL>.pkl``) into the platform bar store.

    market-lab's bars came from Yahoo, so they go into the store's ``yahoo`` series. Only bars the store does not
    already hold are added (the store's own bars win where both have one), so older history extends the series
    and nothing newer is lost. The original files are only read."""
    import numpy as np

    from app.core.config import get_settings
    from app.market_data import bars as barstore
    from app.market_data.models import Candles
    root = Path(get_settings().marketlab_dir) / "data" / "bars"
    if not root.is_dir():
        raise AppError(f"market-lab has no saved bars at {root}.", status=409, code="no_marketlab_data")
    files = [(tf, p) for tf in ("1d", "60m", "5m") if (root / tf).is_dir() for p in sorted((root / tf).glob("*.pkl"))]
    st = barstore.store()
    added = series = 0
    errors: list[str] = []
    for i, (tf, p) in enumerate(files):
        sym = B.platform_symbol(p.stem)
        ptf = B.TF[tf]
        try:
            df = pd.read_pickle(p)
            df = df.dropna(subset=["open", "high", "low", "close"])
            t = (df.index.tz_convert("UTC").as_unit("s").asi8 if df.index.tz is not None
                 else df.index.as_unit("s").asi8).astype(np.int64)
            old = st.read("yahoo", ptf, sym)
            new = ~np.isin(t, old.t) if old is not None else np.ones(len(t), dtype=bool)
            if new.any():
                sel = df[new]
                cols = {k: sel[k].to_numpy(float) for k in ("open", "high", "low", "close")}
                vol = sel["volume"].fillna(0).to_numpy(float).astype(np.int64)
                tt = t[new]
                if old is not None and len(old):
                    tt = np.concatenate([old.t, tt])
                    cols = {k: np.concatenate([getattr(old, a), cols[k]])
                            for k, a in (("open", "o"), ("high", "h"), ("low", "l"), ("close", "c"))}
                    vol = np.concatenate([old.v, vol])
                order = np.argsort(tt, kind="stable")
                c = Candles(sym, ptf, tt[order], cols["open"][order], cols["high"][order], cols["low"][order],
                            cols["close"][order], vol[order],
                            source=(old.source if old is not None else "yahoo (via market-lab)"), mode="cache")
                st.merge("yahoo", c)
                added += int(new.sum())
                series += 1
        except Exception as e:  # noqa: BLE001 - one unreadable file must not stop the import
            errors.append(f"{p.parent.name}/{p.name}: {str(e)[:100]}")
        if job is not None and (i % 10 == 0 or i == len(files) - 1):
            job.progress(i + 1, len(files), f"{tf} {p.stem}")
    return {"files": len(files), "series_extended": series, "bars_added": added, "errors": errors[:30],
            "error_count": len(errors), "source": str(root)}
