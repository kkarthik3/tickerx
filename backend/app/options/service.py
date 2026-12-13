"""Options Strategy Radar service: options-strategy-radar ``api_analyze`` (60-second cache per symbol
and expiry) and ``api_screener`` (20 F&O names, 5-minute cache), the screener as a platform job with
progress instead of one long request."""
from __future__ import annotations

import re
import threading
import time
from typing import Any

from app.core.errors import AppError, UpstreamError
from app.core.http import FetchError
from app.core.logging import get_logger

from app.market_data import fobhav

from . import radar

log = get_logger("app.options")
SCREENER_LIST = ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY",
                 "RELIANCE", "HDFCBANK", "ICICIBANK", "INFY", "TCS", "SBIN",
                 "ITC", "LT", "AXISBANK", "KOTAKBANK", "BHARTIARTL", "MARUTI",
                 "TATAMOTORS", "ADANIENT", "SUNPHARMA", "BAJFINANCE"]
SYMBOLS = ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50"] + SCREENER_LIST[4:]
SYM_RE = re.compile(r"^[A-Z0-9&\-]{1,20}$")
EXP_RE = re.compile(r"^\d{2}-[A-Za-z]{3}-\d{4}$")
ANALYZE_TTL, SCREENER_TTL = 60, 300
_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()


class RadarInputError(AppError):
    status, code = 400, "validation_error"


def clean_symbol(symbol: str) -> str:
    s = str(symbol or "").upper().strip()
    if s.startswith("NSE:"):
        s = s[4:]
    if not SYM_RE.match(s):
        raise RadarInputError("Enter an F&O symbol such as NIFTY, BANKNIFTY or RELIANCE.")
    return s


def analyze(symbol: str, expiry: str | None = None, force: bool = False) -> dict:
    s = clean_symbol(symbol)
    exp = (expiry or "").strip() or None
    if exp and not EXP_RE.match(exp):
        raise RadarInputError("Expiry must look like 29-Dec-2026.")
    key = f"{s}|{exp}"
    with _lock:
        hit = _cache.get(key)
    if hit and not force and time.time() - hit[0] < ANALYZE_TTL:
        return {**hit[1], "cached": True}
    try:
        out = radar.analyze(s, exp)
    except radar.RadarError as e:
        raise RadarInputError(str(e)) from None
    except FetchError as e:
        raise UpstreamError("NSE option chain: %s" % e) from None
    except (RuntimeError, KeyError, ValueError, TypeError, ZeroDivisionError) as e:
        raise UpstreamError("Could not analyse %s: %s" % (s, e)) from None
    lot = fobhav.lot_size(s, fetch=False)  # Phase 13: the exchange's lot size when NSE's F&O file is on disk
    if lot:
        out["lot"], out["lot_source"] = lot, "NSE F&O bhavcopy (exchange lot size)"
    out["ok"] = True
    out["source"] = {"name": "NSE option chain", "url": "https://www.nseindia.com/option-chain",
                     "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    with _lock:
        _cache[key] = (time.time(), out)
    return out


def screener(force: bool = False, job: Any = None) -> dict:
    """options-strategy-radar ``api_screener``: each name analysed in lite mode (one chain request, no
    trend or term structure), ranked by view confidence."""
    with _lock:
        hit = _cache.get("SCREENER")
    if hit and not force and time.time() - hit[0] < SCREENER_TTL:
        return {**hit[1], "cached": True}
    rows, errors = [], []
    for i, sym in enumerate(SCREENER_LIST):
        if job is not None:
            job.progress(i, len(SCREENER_LIST), sym)
        try:
            d = radar.analyze(sym, lite=True)
            rec = next((s for s in d["strategies"] if s["fit"] == "recommended"), None)
            rows.append({"symbol": sym, "spot": d["spot"], "view": d["view"],
                         "view_label": d["view_label"], "conf": d["confidence"],
                         "pcr": d["pcr"], "atm_iv": d["atm_iv"], "em_pct": d["em_pct"],
                         "dte": d["dte"], "support": d["support"], "resistance": d["resistance"],
                         "top_strategy": rec["name"] if rec else d["strategies"][0]["name"],
                         "event": d["event"], "expiry": d["expiry"]})
        except Exception as e:  # noqa: BLE001 - one failed name is reported, the rest still rank
            errors.append(f"{sym}: {e}")
    if job is not None:
        job.progress(len(SCREENER_LIST), len(SCREENER_LIST), "ranked")
    rows.sort(key=lambda r: -r["conf"])
    out = {"ok": True, "rows": rows, "errors": errors, "generated": time.strftime("%d-%b-%Y %H:%M")}
    with _lock:
        _cache["SCREENER"] = (time.time(), out)
    return out


def screener_job(force: bool = True, job: Any = None) -> dict:
    return screener(force=force, job=job)
