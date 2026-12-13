"""Screeners (Phase 12): RSI, implied volatility and futures basis for every F&O stock.

- **RSI:** daily RSI(14) at the last close (``scan.daily``), and "now", with today's live NSE price as today's close.
  70 and above is overbought, 30 and below oversold (the usual bands; options-strategy-radar's ``rsi`` uses the same).
- **IV:** options-strategy-radar's own lite analysis (``options.radar.analyze``, unchanged) for every F&O stock: ATM IV
  of the nearest expiry, put-call ratio, expected move and the radar's market view. That is about two NSE requests per
  stock, so it runs as a job a trader starts, at most once every 30 minutes. IV is compared with the stock's 20-day
  realised volatility. Each scan's ATM IV is kept by day, and **IV percentile** (share of recorded days with lower IV)
  appears once 20 days are recorded.
- **Futures basis:** NSE's official F&O bhavcopy (end of day, every stock and index future, all three expiries):
  futures close vs the underlying's close, basis %, basis annualised to expiry, and futures-only open interest and its
  change. During market hours NSE's live futures list (the 20 most active stock futures and the index futures)
  replaces the end-of-day figures for those contracts.
"""
from __future__ import annotations

import csv
import io
import json
import threading
import time
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np

from app.analytics.indicators import rsi
from app.core import market_hours as mh
from app.core.http import FetchError, source
from app.core.logging import get_logger
from app.market_data import fobhav
from app.market_data.nse import BASE, PAGE_INDICES, nse
from app.markets.today import safe
from app.scan import daily

log = get_logger("app.scan.screens")

OB, OS = 70.0, 30.0
BHAV_URL = fobhav.URL
BHAV_PAGE = BASE + "/all-reports-derivatives"
LIVE_FUT_PAGE = BASE + "/market-data/equity-derivatives-watch"
IV_MIN_DAYS = 20
IV_EVERY_S = 1800
_bhav_lock = threading.Lock()
_BHAV: dict[str, Any] = {}


# ---------------------------------------------------------------------- RSI
def rsi_now(closes: list[float], ltp: float | None) -> float | None:
    if not closes or ltp is None:
        return None
    r = rsi(np.array(closes + [float(ltp)], dtype=float), 14)
    return round(float(r[-1]), 2) if np.isfinite(r[-1]) else None


def zone(v: float | None) -> str | None:
    if v is None:
        return None
    return "overbought" if v >= OB else "oversold" if v <= OS else "neutral"


def rsi_rows(stats: dict[str, dict], watch: dict[str, dict]) -> list[dict]:
    """Pure: tested."""
    rows = []
    for sym, st in stats.items():
        w = watch.get(sym) or {}
        now = rsi_now(st.get("closes") or [], w.get("ltp"))
        prev = st.get("rsi")
        cross = None
        if prev is not None and now is not None:
            if prev < OB <= now:
                cross = "into overbought"
            elif prev > OS >= now:
                cross = "into oversold"
            elif prev >= OB > now:
                cross = "out of overbought"
            elif prev <= OS < now:
                cross = "out of oversold"
        rows.append({"sym": sym, "name": w.get("name") or sym, "ltp": w.get("ltp"), "pct": w.get("pct"),
                     "rsi": now, "rsi_prev": prev, "zone": zone(now), "cross": cross, "hv20": st.get("hv20")})
    rows.sort(key=lambda r: -(r["rsi"] if r["rsi"] is not None else -1))
    return rows


def rsi_screen() -> dict:
    job = daily.ensure()
    w, err = safe(nse().index_watch, "SECURITIES IN F&O")
    rows = rsi_rows(daily.S["stats"], w or {})
    return {"rows": rows, "bands": {"overbought": OB, "oversold": OS},
            "counts": {z: sum(1 for r in rows if r["zone"] == z) for z in ("overbought", "neutral", "oversold")},
            "daily": {**daily.status(), "job": job}, "errors": [err] if err else [],
            "sources": [source("Daily candles (platform candle service)", "/markets/chart", "RSI(14) on daily closes"),
                        source("NSE market watch: securities in F&O", PAGE_INDICES, "today's price")] if w else [],
            "clock": mh.clock()}


# ---------------------------------------------------------------------- futures basis
def parse_bhav(text: str) -> dict:
    """NSE UDiFF F&O bhavcopy → futures by underlying and expiry. Pure: tested."""
    out: dict[str, dict] = {}
    trade = None
    for r in csv.DictReader(io.StringIO(text)):
        tp = r.get("FinInstrmTp")
        if tp not in ("STF", "IDF"):
            continue
        trade = r.get("TradDt") or trade
        f = lambda k: float(r[k]) if r.get(k) not in (None, "") else None  # noqa: E731
        out.setdefault(r["TckrSymb"], {"kind": "index" if tp == "IDF" else "stock", "futures": []})["futures"].append({
            "expiry": r["XpryDt"], "close": f("SttlmPric") or f("ClsPric"), "last": f("LastPric"),
            "underlying": f("UndrlygPric"), "oi": f("OpnIntrst"), "oi_chg": f("ChngInOpnIntrst"),
            "volume": f("TtlTradgVol"), "lot": f("NewBrdLotQty")})
    for v in out.values():
        v["futures"].sort(key=lambda x: x["expiry"])
    return {"date": trade, "rows": out}


def basis_of(fut: float | None, und: float | None, trade: str, expiry: str) -> dict:
    if not fut or not und:
        return {"basis": None, "basis_pct": None, "ann_pct": None, "dte": None}
    dte = (date.fromisoformat(expiry) - date.fromisoformat(trade)).days
    pct = (fut / und - 1) * 100
    return {"basis": round(fut - und, 2), "basis_pct": round(pct, 3), "dte": dte,
            "ann_pct": round(pct * 365 / dte, 2) if dte > 0 else None}


def _bhav_for(d: date) -> dict | None:
    key = d.strftime("%Y%m%d")
    path = daily._dir() / f"bhav_fo_{key}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    text = fobhav.csv_text(d)  # Phase 13: one shared download of the day's file (options tools read it too)
    if text is None:
        return None
    got = parse_bhav(text)
    path.write_text(json.dumps(got), encoding="utf-8")
    return got


def latest_bhav() -> dict:
    """The newest F&O bhavcopy NSE has published (today after the close, else the previous trading days)."""
    with _bhav_lock:
        hit = _BHAV.get("v")
        if hit and time.time() - hit[0] < 1800:
            return hit[1]
        d = mh.now_ist().date()
        for _ in range(8):
            if d.weekday() < 5:
                got = _bhav_for(d)
                if got:
                    _BHAV["v"] = (time.time(), got)
                    return got
            d -= timedelta(days=1)
    raise FetchError("No NSE F&O bhavcopy found for the last 8 days")


def parse_live_futures(d: dict) -> dict[tuple[str, str], dict]:
    """NSE live futures list → (underlying, ISO expiry) → live price and underlying."""
    out = {}
    for r in (d or {}).get("data") or []:
        try:
            exp = datetime.strptime(r["expiryDate"], "%d-%b-%Y").date().isoformat()
        except (KeyError, ValueError):
            continue
        out[(r.get("underlying"), exp)] = {"last": r.get("lastPrice"), "underlying": r.get("underlyingValue"),
                                           "oi": r.get("openInterest")}
    return out


def basis_rows(bhav: dict, live: dict[tuple[str, str], dict]) -> list[dict]:
    """One row per underlying: near-month basis (live where NSE lists the contract live), next and far months. Pure."""
    trade = bhav.get("date")
    rows = []
    for sym, v in (bhav.get("rows") or {}).items():
        fs = v["futures"]
        if not fs or not trade:
            continue
        near = fs[0]
        lv = live.get((sym, near["expiry"]))
        today = mh.now_ist().date().isoformat()
        if lv and lv.get("last") and lv.get("underlying"):
            b = basis_of(lv["last"], lv["underlying"], today, near["expiry"])
            when, fut, und = "live", lv["last"], lv["underlying"]
        else:
            b = basis_of(near["close"], near["underlying"], trade, near["expiry"])
            when, fut, und = "close", near["close"], near["underlying"]
        tot_oi = sum(x["oi"] or 0 for x in fs)
        tot_chg = sum(x["oi_chg"] or 0 for x in fs)
        rows.append({"sym": sym, "kind": v["kind"], "when": when, "expiry": near["expiry"], "fut": fut, "underlying": und, **b,
                     "next": [{"expiry": x["expiry"], "close": x["close"], **basis_of(x["close"], x["underlying"], trade, x["expiry"])}
                              for x in fs[1:]],
                     "fut_oi": tot_oi, "fut_oi_chg": tot_chg,
                     "fut_oi_pct": round(tot_chg / (tot_oi - tot_chg) * 100, 2) if tot_oi - tot_chg > 0 else None})
    rows.sort(key=lambda r: -(r["ann_pct"] if r["ann_pct"] is not None else -1e9))
    return rows


def basis_screen() -> dict:
    errs = []
    try:
        bhav = latest_bhav()
    except FetchError as e:
        return {"rows": [], "date": None, "errors": [str(e)], "sources": [], "clock": mh.clock()}
    live: dict = {}
    if mh.is_open():
        for idx in ("stock_fut", "nse50_fut", "nifty_bank_fut"):
            d, e = safe(nse().get, "/api/liveEquity-derivatives?index=" + idx, 30)
            if e:
                errs.append(f"live {idx}: {e}")
            live.update(parse_live_futures(d or {}))
    rows = basis_rows(bhav, live)
    sources = [source("NSE F&O bhavcopy (end of day)", BHAV_PAGE, f"trading day {bhav.get('date')}")]
    if live:
        sources.append(source("NSE live futures (most active)", LIVE_FUT_PAGE, "replaces the close for the contracts it lists"))
    return {"rows": rows, "date": bhav.get("date"), "live": sum(1 for r in rows if r["when"] == "live"),
            "errors": errs, "sources": sources, "clock": mh.clock()}


# ---------------------------------------------------------------------- implied volatility
def iv_percentile(hist: dict[str, dict], sym: str, iv: float | None, today: str) -> tuple[float | None, int]:
    """Share of recorded past days with a lower ATM IV, and how many days are recorded. Pure: tested."""
    past = [d[sym] for day, d in hist.items() if day != today and d.get(sym) is not None]
    if iv is None or len(past) < IV_MIN_DAYS:
        return None, len(past)
    return round(sum(1 for x in past if x < iv) / len(past) * 100, 1), len(past)


def _iv_file():
    return daily._dir() / "iv.json"


def _hist_file():
    return daily._dir() / "iv_history.json"


def iv_job(job: Any = None) -> dict:
    """Background job: options-strategy-radar's lite analysis for every F&O stock, one at a time."""
    from app.options import radar
    daily.load()
    syms = sorted(daily.S["stats"]) or daily.fno_symbols()
    rows, errs = [], []
    for i, s in enumerate(syms):
        if job is not None:
            job.progress(i, len(syms), s)
        try:
            d = radar.analyze(s, lite=True)
            rows.append({"sym": s, "spot": d.get("spot"), "atm_iv": d.get("atm_iv"), "pcr": d.get("pcr"),
                         "em_pct": d.get("em_pct"), "dte": d.get("dte"), "expiry": d.get("expiry"),
                         "view": d.get("view_label"), "conf": d.get("confidence")})
        except Exception as e:  # noqa: BLE001 - one stock failing is reported; the scan goes on
            errs.append(f"{s}: {e}"[:160])
        time.sleep(0.3)        # polite pacing on NSE
    today = mh.now_ist().date().isoformat()
    hist = json.loads(_hist_file().read_text(encoding="utf-8")) if _hist_file().exists() else {}
    hist[today] = {r["sym"]: r["atm_iv"] for r in rows if r["atm_iv"] is not None}
    hist = dict(sorted(hist.items())[-260:])
    _hist_file().write_text(json.dumps(hist), encoding="utf-8")
    out = {"rows": rows, "errors": errs[:30], "scanned_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "day": today, "of": len(syms)}
    _iv_file().write_text(json.dumps(out), encoding="utf-8")
    if job is not None:
        job.progress(len(syms), len(syms), "done")
    return {"stocks": len(rows), "of": len(syms), "errors": len(errs)}


def iv_rows(scan: dict, hist: dict, stats: dict[str, dict]) -> list[dict]:
    """Pure: tested."""
    out = []
    for r in scan.get("rows") or []:
        hv = (stats.get(r["sym"]) or {}).get("hv20")
        pctl, days = iv_percentile(hist, r["sym"], r["atm_iv"], scan.get("day") or "")
        out.append({**r, "hv20": hv, "iv_hv": round(r["atm_iv"] / hv, 2) if r.get("atm_iv") and hv else None,
                    "iv_pctl": pctl, "days": days})
    out.sort(key=lambda r: -(r["atm_iv"] or 0))
    return out


def iv_screen() -> dict:
    daily.load()
    scan = json.loads(_iv_file().read_text(encoding="utf-8")) if _iv_file().exists() else {}
    hist = json.loads(_hist_file().read_text(encoding="utf-8")) if _hist_file().exists() else {}
    age = None
    if scan.get("scanned_at"):
        age = time.time() - time.mktime(time.strptime(scan["scanned_at"], "%Y-%m-%dT%H:%M:%S"))
    return {"rows": iv_rows(scan, hist, daily.S["stats"]), "scanned_at": scan.get("scanned_at"), "of": scan.get("of"),
            "errors": scan.get("errors") or [], "days_recorded": len(hist), "min_days": IV_MIN_DAYS,
            "can_rescan_in_s": max(0, int(IV_EVERY_S - age)) if age is not None else 0,
            "sources": [source("NSE option chain (options-strategy-radar analysis)", BASE + "/option-chain",
                               f"scanned {scan.get('scanned_at')}")] if scan else [],
            "clock": mh.clock()}


def start_iv(user_id: int, role: str) -> dict:
    """Start the IV scan unless one ran in the last 30 minutes."""
    from app.core.errors import AppError
    from app.jobs.runner import runner
    s = iv_screen()
    if s["scanned_at"] and s["can_rescan_in_s"] > 0:
        raise AppError(f"The last IV scan was under 30 minutes ago; try again in {s['can_rescan_in_s'] // 60 + 1} minutes",
                       code="too_soon")
    return runner().start("scan.iv", {}, user_id=user_id, role=role).view()
