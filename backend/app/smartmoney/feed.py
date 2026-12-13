"""Smart Money live tape (market-lab ``sm/feed.py``): every F&O stock plus Nifty, Bank Nifty and Sensex,
ranked bull / bear by how far each has moved from the open in units of its normal day's range, with
each stock's path since the open, 5-minute bars, previous-day levels and sweeps, and a structure read
(BOS / CHoCH, order block, fair value gap) from market-lab's SMC engine (``app.analytics.lab.smc``).

Kept verbatim: ``sector_of`` and its groups, ``bars5``, ``path``, ``_read``, the row / rank / sector
arithmetic of ``cycle`` and ``snapshot``, ``next_expiry`` and the polling cadence of ``run`` (indices
every 4 s, stocks every 12 s while NSE is open; 5 minutes when closed; NSE market-watch once a minute).

Platform changes:
- HTTP goes through the platform client (shared cache, retries); NSE through the cookie-warmed ``nse()``.
- The loop is a scheduled task that idles unless the page was used in the last 10 minutes (market-lab
  ran it all day from start-up).
- Daily levels come from ``bars.get_candles`` (active provider, Yahoo fallback, stored in the bar store)
  instead of one Yahoo request per stock.
- market-lab overlaid Angel One ticks (``lab.angel``); here a live quote from the platform's quote hub
  (Upstox / Angel / Kite, whichever is active and streaming) overlays price and move the same way.
  market-lab's tick-built 1-minute closes are not ported: paths come from Yahoo's 1-minute closes.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np
import pandas as pd

from app.analytics.lab import smc
from app.core import aio
from app.core import market_hours as mh
from app.core.http import FetchError, http
from app.core.logging import get_logger
from app.market_data import bars as barstore
from app.market_data.models import ProviderError
from app.market_data.nse import nse

log = get_logger("app.smartmoney")
SPARK = "https://query2.finance.yahoo.com/v7/finance/spark"
YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/"
INDICES = {"NIFTY": "^NSEI", "BANKNIFTY": "^NSEBANK", "SENSEX": "^BSESN"}
PLATFORM_INDEX = {"NIFTY": "NIFTY 50", "BANKNIFTY": "NIFTY BANK", "SENSEX": "SENSEX"}
ORIGIN = pd.Timestamp("2000-01-03 03:45", tz="UTC")
IDLE_AFTER = 600  # seconds without a page request before the tape stops polling

# trading groups for the sector chips: NSE's industry, split where one industry hides several stories
INSURANCE = {"SBILIFE", "HDFCLIFE", "ICICIPRULI", "ICICIGI", "LICI", "POLICYBZR", "NIACL", "GICRE", "STARHEALTH", "MAXHEALTH_X"}
CAP_MKTS = {"BSE", "MCX", "CDSL", "CAMS", "ANGELONE", "KFINTECH", "NUVAMA", "360ONE", "HDFCAMC", "NAM-INDIA", "MOTILALOFS", "IIFL", "UTIAMC", "ABSLAMC"}
PSU_BANK = {"SBIN", "BANKBARODA", "PNB", "CANBK", "UNIONBANK", "INDIANB", "BANKINDIA", "IOB", "UCOBANK", "CENTRALBK", "MAHABANK"}
DEFENCE = {"HAL", "BEL", "BDL", "MAZDOCK", "COCHINSHIP", "GRSE", "BEML", "DATAPATTNS", "SOLARINDS", "ASTRAMICRO", "PARAS", "MIDHANI"}
NEW_AGE = {"ETERNAL", "ZOMATO", "PAYTM", "NYKAA", "SWIGGY", "DELHIVERY_X", "IXIGO", "CARTRADE", "NAUKRI"}
LOGISTICS = {"DELHIVERY", "CONCOR", "BLUEDART", "TCI", "ADANIPORTS", "GMRAIRPORT", "JSWINFRA", "INDIGO"}
TELECOM = {"BHARTIARTL", "IDEA", "INDUSTOWER", "TATACOMM", "HFCL", "TEJASNET"}
GROUP = {"Oil Gas & Consumable Fuels": "OIL & GAS", "Consumer Durables": "CONSUMER", "Consumer Services": "CONSUMER", "Textiles": "CONSUMER",
         "Capital Goods": "CAP GOODS", "Construction": "CAP GOODS", "Metals & Mining": "METAL", "Construction Materials": "CEMENT",
         "Power": "POWER", "Automobile and Auto Components": "AUTO", "Healthcare": "HEALTHCARE", "Chemicals": "CHEM", "Realty": "REALTY",
         "Information Technology": "IT", "Fast Moving Consumer Goods": "FMCG", "Telecommunication": "TELECOM", "Services": "LOGISTICS",
         "Media Entertainment & Publication": "OTHERS", "Diversified": "OTHERS", "Forest Materials": "OTHERS"}
PHARMA_HINT = {"SUNPHARMA", "CIPLA", "DRREDDY", "DIVISLAB", "LUPIN", "AUROPHARMA", "ZYDUSLIFE", "ALKEM", "TORNTPHARM", "BIOCON",
               "GLENMARK", "LAURUSLABS", "MANKIND", "IPCALAB", "GRANULES", "PPLPHARMA", "AJANTPHARM", "NATCOPHARM", "ABBOTINDIA"}


def sector_of(sym, industry):
    for s, g in ((INSURANCE, "INSURANCE"), (CAP_MKTS, "CAP MKTS"), (PSU_BANK, "PSU BANK"), (DEFENCE, "DEFENCE"),
                 (NEW_AGE, "NEW-AGE"), (LOGISTICS, "LOGISTICS"), (TELECOM, "TELECOM")):
        if sym in s:
            return g
    if industry == "Financial Services":
        return "BANK" if sym.endswith("BANK") or sym in {"HDFCBANK", "ICICIBANK", "AXISBANK", "KOTAKBANK", "INDUSINDBK", "FEDERALBNK",
                                                         "IDFCFIRSTB", "BANDHANBNK", "AUBANK", "RBLBANK", "YESBANK", "CUB"} else "NBFC"
    if industry == "Healthcare":
        return "PHARMA" if sym in PHARMA_HINT else "HEALTHCARE"
    return GROUP.get(industry, "OTHERS")


STATE: dict[str, Any] = {"stocks": {}, "indices": {}, "meta": {}, "daily": {}, "daily_idx": {}, "industry": {},
                         "time": None, "errors": 0, "slow_until": 0, "used": 0.0, "status": "idle", "progress": ""}
LAST = {"day": None, "nse": 0.0, "stocks": 0.0, "struct": 0.0, "idx": 0.0}
GOT: dict[str, dict] = {}
LOCK = threading.Lock()
_RUN = threading.Lock()


# ---------------------------------------------------------------------- clock (market-lab sm/market.py)
def session_minutes(idx):
    """Minutes since 09:15 IST for a UTC index, and each bar's IST date."""
    lt = idx.tz_convert(mh.IST)
    return (lt.hour - 9) * 60 + lt.minute - 15, pd.Index(lt.date)


def minute_now():
    t = mh.now_ist()
    return t.hour * 60 + t.minute - 555


def market_status() -> str:
    return {"LIVE": "open", "PRE_OPEN": "pre-open"}.get(mh.phase(), "closed")


# ---------------------------------------------------------------------- sources
def fno_list():
    """NSE market-watch "SECURITIES IN F&O": names, official open / high / low, value traded, free float."""
    w = nse().index_watch("SECURITIES IN F&O")
    return {s: {"name": r["name"], "open": r["open"], "high": r["high"], "low": r["low"], "prev": r["prev"],
                "ltp": r["ltp"], "value_cr": round((r["value_cr"] or 0), 1), "ffmc": r["ffmc"] or 0}
            for s, r in w.items()}


def industries():
    rows = nse().constituents("nifty500")["rows"]
    return {r["symbol"]: r["industry"] for r in rows}


def spark(symbols):
    out = {}
    d = http().get_json(SPARK, params={"symbols": ",".join(symbols), "range": "1d", "interval": "1m"}, ttl=0, retries=0)
    for res in d["spark"]["result"]:
        r = (res.get("response") or [None])[0]
        if not r or not r.get("timestamp"):
            continue
        s = pd.Series(r["indicators"]["quote"][0]["close"], index=pd.to_datetime(r["timestamp"], unit="s", utc=True)).dropna()
        m = r["meta"]
        out[res["symbol"]] = {"closes": s, "ltp": m.get("regularMarketPrice"), "prev": m.get("chartPreviousClose"),
                              "time": m.get("regularMarketTime")}
    return out


def fetch(ysyms):
    for i in range(0, len(ysyms), 20):
        try:
            GOT.update(spark(ysyms[i:i + 20]))
            STATE["errors"] = 0
        except (FetchError, KeyError, TypeError, ValueError) as e:
            STATE["errors"] += 1
            if "429" in str(e):
                STATE["slow_until"] = time.time() + 120      # Yahoo asks us to slow down: do
                return
        time.sleep(0.08)


def daily_bars(y, rng="3mo"):
    d = http().get_json(YAHOO_CHART + y, params={"interval": "1d", "range": rng}, ttl=3600)["chart"]["result"][0]
    o = d["indicators"]["quote"][0]
    return pd.DataFrame({k: o[k] for k in ("open", "high", "low", "close", "volume")},
                        index=pd.to_datetime(d["timestamp"], unit="s", utc=True)).dropna(subset=["close"])


def index_prev_close(daily: pd.DataFrame | None, at: float | None) -> float | None:
    """Phase 11: Yahoo's spark previous close for indices is one session stale, so take the last daily close
    before the quote's own day (IST). None when the daily bars are not loaded yet."""
    if daily is None or not len(daily) or not at:
        return None
    day = pd.Timestamp(at, unit="s", tz="UTC").tz_convert(mh.IST).date()
    past = daily[[t.tz_convert(mh.IST).date() < day for t in daily.index]]
    return float(past["close"].iloc[-1]) if len(past) else None


def levels(df: pd.DataFrame, today) -> dict | None:
    """Previous day's high / low / close and a normal day's range % (market-lab ``load_daily``)."""
    past = df[[t.tz_convert(mh.IST).date() < today for t in df.index]]
    if len(past) < 15:
        return None
    rng = (past["high"] - past["low"]) / past["close"] * 100
    return {"pdh": float(past["high"].iloc[-1]), "pdl": float(past["low"].iloc[-1]),
            "pdc": float(past["close"].iloc[-1]), "range": float(rng.iloc[-20:].mean())}


def candles_frame(c) -> pd.DataFrame:
    return pd.DataFrame({"open": c.o.astype(float), "high": c.h.astype(float), "low": c.l.astype(float),
                         "close": c.c.astype(float), "volume": c.v.astype(float)},
                        index=pd.to_datetime(c.t, unit="s", utc=True))


def load_daily(symbols, job=None):
    import asyncio
    out, today = {}, mh.now_ist().date()

    async def go() -> None:
        sem = asyncio.Semaphore(4)
        done = 0

        async def one(s: str) -> None:
            nonlocal done
            async with sem:
                try:
                    c = await barstore.get_candles(s, "1d", 60)
                    lv = levels(candles_frame(c), today) if len(c) else None
                    if lv:
                        out[s] = lv
                except ProviderError:
                    pass
                done += 1
                if done % 25 == 0:
                    STATE["progress"] = f"daily levels {done}/{len(symbols)}"
                    if job is not None:
                        job.progress(done, len(symbols), "daily levels")
        await asyncio.gather(*(one(s) for s in symbols))
    aio.run(go(), timeout=900)
    STATE["progress"] = ""
    return out


# ---------------------------------------------------------------------- bars, paths, reads (verbatim)
def bars5(closes, open_px=None):
    if closes is None or len(closes) == 0:
        return None
    df = closes.resample("5min", origin=ORIGIN).agg(["first", "max", "min", "last"]).dropna()
    df.columns = ["open", "high", "low", "close"]
    if open_px and len(df):
        df.iloc[0, 0] = open_px
        df.iloc[0, 1] = max(df.iloc[0, 1], open_px)
        df.iloc[0, 2] = min(df.iloc[0, 2], open_px)
    df["volume"] = 0.0
    return df


def path(closes, base):
    if closes is None or not base:
        return []
    m, _ = session_minutes(closes.index)
    return [[int(a), round(float(b), 3)] for a, b in zip(m, (closes.values / base - 1) * 100) if 0 <= a <= 375]


def _read(df, daily=None):
    try:
        r = smc.read(df, 2, daily) if df is not None and len(df) >= 12 else None
    except Exception:  # noqa: BLE001 - market-lab: a read that fails is simply absent
        return None
    if not r:
        return None
    st = r["structure"]["last"]
    return {"struct": st and {"type": st["type"], "dir": st["dir"], "time": st["time"]},
            "ob": (r["order_blocks"] or [None])[0], "fvg": (r["fvgs"] or [None])[0], "liq": r["liquidity"],
            "ev": [[int(session_minutes(pd.DatetimeIndex([pd.Timestamp(e["time"], unit="s", tz="UTC")]))[0][0]), 1 if e["dir"] == "bull" else -1]
                   for e in r["chart"]["events"] if e["time"] >= int(df.index[0].timestamp())]}


def stock_row(s, g, nse_row, dly, industry, now_m, old=None, structure=True):
    """One stock's row from its Yahoo spark (``g``), NSE market-watch row and daily levels (market-lab ``cycle``)."""
    ltp = (g or {}).get("ltp") or nse_row.get("ltp")
    prev = nse_row.get("prev") or (g or {}).get("prev")
    cl = g["closes"] if g else None
    opn = nse_row.get("open") or (float(cl.iloc[0]) if cl is not None and len(cl) else None)
    if not (ltp and prev and opn):
        return None
    fo = (ltp / opn - 1) * 100
    row = {"src": "yahoo", "sym": s, "name": nse_row["name"], "sector": sector_of(s, industry), "ltp": round(ltp, 2),
           "pct": round((ltp / prev - 1) * 100, 2), "from_open": round(fo, 2), "disp": round(fo / ((dly or {}).get("range") or 2.0), 2),
           "path": path(cl, opn), "value_cr": nse_row.get("value_cr"), "ffmc": nse_row.get("ffmc", 0)}
    b = bars5(cl, opn)
    if b is not None:
        row["bars"] = [[round(float(x), 2) for x in r] for r in b[["open", "high", "low", "close"]].values]
    if dly:
        row["pdh"], row["pdl"] = round(dly["pdh"], 2), round(dly["pdl"], 2)
        row["liq"] = [k for k, hit in (("PDH", (nse_row.get("high") or 0) > dly["pdh"]), ("PDL", 0 < (nse_row.get("low") or 1e12) < dly["pdl"])) if hit]
    old = old or {}
    if structure or "read" not in old:
        rd = _read(b)
        row["read"] = rd and {k: rd[k] for k in ("struct", "ob", "fvg", "ev")}
    else:
        row["read"] = old.get("read")
    # where the stock stood 15 minutes ago, for the bead's trail
    p = row["path"]
    row["trail"] = next((v for m, v in reversed(p) if m <= now_m - 15), None) if p else None
    return row


def rank(rows):
    bull = sorted([r for r in rows if r["from_open"] > 0], key=lambda r: -r["disp"])
    bear = sorted([r for r in rows if r["from_open"] <= 0], key=lambda r: r["disp"])
    for side, lst in (("bull", bull), ("bear", bear)):
        for i, r in enumerate(lst):
            r["rank"], r["side"] = i + 1, side
    return bull, bear


def sector_table(rows):
    secs = {}
    for r in rows:
        secs.setdefault(r["sector"], []).append(r)
    return sorted([{"name": k, "pct": round(float(np.mean([r["pct"] for r in v])), 2), "up": sum(r["pct"] > 0 for r in v),
                    "down": sum(r["pct"] < 0 for r in v), "n": len(v)} for k, v in secs.items()], key=lambda s: -s["pct"])


def cycle(stocks_too, structure):
    meta = STATE["meta"]
    syms = list(meta)
    fetch(([s + ".NS" for s in syms] if stocks_too else []) + list(INDICES.values()))
    now_m = minute_now()
    if stocks_too:
        stocks = {}
        for s in syms:
            row = stock_row(s, GOT.get(s + ".NS"), meta[s], STATE["daily"].get(s), STATE["industry"].get(s, ""),
                            now_m, STATE["stocks"].get(s), structure)
            if row:
                stocks[s] = row
        rank(stocks.values())
    else:
        stocks = STATE["stocks"]
    idx = {}
    for k, y in INDICES.items():
        g = GOT.get(y)
        if not g or not g["ltp"]:
            continue
        cl = g["closes"]
        base = float(cl.iloc[0]) if len(cl) else g["ltp"]
        b = bars5(cl, base)
        old = STATE["indices"].get(k, {})
        rd = _read(b, STATE["daily_idx"].get(k)) if structure or not old.get("read") else old.get("read")
        prev = index_prev_close(STATE["daily_idx"].get(k), g.get("time")) or g["prev"]
        idx[k] = {"ltp": round(g["ltp"], 2), "pct": round((g["ltp"] / prev - 1) * 100, 2) if prev else None,
                  "from_open": round((g["ltp"] / base - 1) * 100, 2), "path": path(cl, base),
                  "bars": [[round(float(x), 2) for x in r] for r in b[["open", "high", "low", "close"]].values] if b is not None else [],
                  "read": rd, "expiry": next_expiry(k), "delay": int(time.time() - g["time"]) if g.get("time") else None}
    with LOCK:
        STATE.update(stocks=stocks, indices=idx, time=datetime.now(timezone.utc).isoformat(timespec="seconds"))


def next_expiry(key):
    """Nifty weekly Tuesday, Bank Nifty last Tuesday of the month, Sensex weekly Thursday."""
    d = mh.now_ist().date()
    for k in range(45):
        x = d + timedelta(days=k)
        if x.weekday() != (3 if key == "SENSEX" else 1):
            continue
        if key == "BANKNIFTY" and (x + timedelta(days=7)).month == x.month:
            continue
        e = x
        while not mh.is_trading_day(e):
            e -= timedelta(days=1)
        if e >= d:
            return e.isoformat()
    return None


# ---------------------------------------------------------------------- live overlay (market-lab _live)
def _hub_quotes() -> dict[str, dict]:
    """Streaming quotes from the platform hub, younger than 30 s and from a live broker feed."""
    from app.market_data.quote_hub import QUOTES
    now, out = time.time(), {}
    for sym, q in list(QUOTES.latest.items()):
        if q.mode != "live" or now - q.received_ts > 30 or not q.ltp:
            continue
        key = next((k for k, v in PLATFORM_INDEX.items() if v == sym), sym)
        out[key] = {"ltp": q.ltp, "prev": q.prev_close, "open": (q.extra or {}).get("open")}
    return out


def _live(rows, idx):
    """Overlay live broker ticks on the last computed rows: price, change, move since the open and
    displacement are re-derived from the tick; ranks are re-sorted."""
    hub = _hub_quotes()
    if not hub:
        return rows, idx
    out = []
    for r in rows:
        k = hub.get(r["sym"])
        if k and k.get("ltp") and k.get("prev") and k.get("open"):
            r = dict(r)
            fo = (k["ltp"] / k["open"] - 1) * 100
            scale = (r["disp"] / r["from_open"]) if r.get("from_open") else (1 / 2.0)
            r.update(ltp=round(k["ltp"], 2), pct=round((k["ltp"] / k["prev"] - 1) * 100, 2), from_open=round(fo, 2), disp=round(fo * scale, 2), live=True)
        out.append(r)
    rank(out)
    idx = dict(idx)
    for key, v in list(idx.items()):
        k = hub.get(key)
        if k and k.get("ltp") and k.get("prev"):
            base = k.get("open") or v.get("ltp")
            idx[key] = {**v, "ltp": round(k["ltp"], 2), "pct": round((k["ltp"] / k["prev"] - 1) * 100, 2),
                        "from_open": round((k["ltp"] / base - 1) * 100, 2) if base else v.get("from_open"), "live": True, "delay": 0}
    return out, idx


def snapshot(paths=True):
    STATE["used"] = time.time()
    with LOCK:
        stocks = [dict(r) for r in STATE["stocks"].values()]
        idx = dict(STATE["indices"])
    stocks, idx = _live(stocks, idx)
    if not paths:
        stocks = [{k: v for k, v in r.items() if k != "path"} for r in stocks]
    ordered = sorted(stocks, key=lambda r: r.get("rank", 999))
    return {"time": STATE["time"], "market": market_status(), "errors": STATE["errors"], "indices": idx, "stocks": stocks,
            "sectors": sector_table(stocks), "bull": [r["sym"] for r in ordered if r.get("side") == "bull"],
            "bear": [r["sym"] for r in ordered if r.get("side") == "bear"],
            "status": STATE["status"], "progress": STATE["progress"],
            "source": {"name": "Yahoo Finance spark (1-minute) + NSE market-watch", "url": "https://www.nseindia.com/market-data/live-equity-market"}}


# ---------------------------------------------------------------------- chart and quote (market-lab chart / quote)
def platform_symbol(sym: str) -> str:
    return PLATFORM_INDEX.get(sym, sym)


def chart(sym, tf="5m"):
    """Candles with the session read for the pop-up chart, from the platform's candle service."""
    c = aio.run(barstore.get_candles(platform_symbol(sym), tf, 600), timeout=60)
    df = candles_frame(c)
    daily = None
    if tf != "1d":
        try:
            daily = candles_frame(aio.run(barstore.get_candles(platform_symbol(sym), "1d", 90), timeout=60))
        except ProviderError:
            pass
    rd = smc.read(df, 2 if tf in ("1m", "5m") else 3, daily) if len(df) >= 30 else None
    q = quote(sym)
    return {"sym": sym, "tf": tf, "ltp": q.get("ltp"), "prev": q.get("prev"), "source": c.source, "mode": c.mode,
            "candles": [{"time": int(t.timestamp()), "open": r.open, "high": r.high, "low": r.low, "close": r.close, "volume": r.volume}
                        for t, r in df.iterrows()], "read": rd}


def quote(sym):
    from app.market_data.registry import REGISTRY
    ps = platform_symbol(sym)
    try:
        q = aio.run(REGISTRY.get().quotes([ps]), timeout=20).get(ps)
    except ProviderError:
        q = None
    if not q:
        return {"ltp": None, "time": None, "prev": None}
    return {"ltp": q.ltp, "time": int(q.exchange_ts or q.received_ts), "prev": q.prev_close, "live": q.mode == "live"}


# ---------------------------------------------------------------------- the loop (market-lab run)
def setup(job=None) -> None:
    """Once a day: industries, the F&O list, index daily bars, then (slow) daily levels per stock."""
    STATE["status"] = "loading"
    STATE["progress"] = "loading the F&O list"
    STATE["industry"], STATE["meta"] = industries(), fno_list()
    LAST.update(day=mh.now_ist().date(), nse=time.time())
    STATE["daily_idx"] = {}
    for k, y in INDICES.items():
        try:
            STATE["daily_idx"][k] = daily_bars(y)
        except (FetchError, KeyError, TypeError, IndexError):
            pass
    cycle(True, True)                 # show prices before the slow daily levels arrive
    LAST["stocks"] = LAST["struct"] = time.time()
    STATE["daily"] = load_daily(list(STATE["meta"]), job)
    STATE["status"] = "ready"


def tick() -> None:
    """Scheduler entry (every 4 s): one step of market-lab's ``run`` loop while the page is in use."""
    if time.time() - STATE["used"] > IDLE_AFTER:
        if STATE["status"] == "ready":
            STATE["status"] = "idle"
        return
    if not _RUN.acquire(blocking=False):
        return
    try:
        if LAST["day"] != mh.now_ist().date() or not STATE["meta"]:
            setup()
            return
        STATE["status"] = "ready"
        live = mh.is_open()
        if not live and time.time() - LAST["idx"] < 60:
            return  # market-lab slept 60 s between steps when closed
        LAST["idx"] = time.time()
        if time.time() - LAST["nse"] >= (60 if live else 1800):
            try:
                STATE["meta"] = fno_list() or STATE["meta"]
            except FetchError as e:
                log.info("NSE F&O list: %s", e)
            LAST["nse"] = time.time()
        slow = time.time() < STATE["slow_until"]
        every = 12 if live and not slow else 60 if live else 300
        if time.time() - LAST["stocks"] >= every:
            st = time.time() - LAST["struct"] >= 60
            cycle(True, st)
            LAST["stocks"] = time.time()
            if st:
                LAST["struct"] = time.time()
        elif live and not slow:
            cycle(False, False)
    except (FetchError, ProviderError, KeyError, TypeError, ValueError) as e:
        STATE["errors"] += 1
        log.warning("smart money feed: %s", e)
    finally:
        _RUN.release()


def touch() -> dict:
    """Mark the page in use; the next scheduler step starts the tape if it is idle."""
    STATE["used"] = time.time()
    if STATE["status"] == "idle" and not STATE["meta"]:
        STATE["status"] = "starting"
    return {"status": STATE["status"], "progress": STATE["progress"]}


def reset() -> None:
    with LOCK:
        STATE.update(stocks={}, indices={}, meta={}, daily={}, daily_idx={}, industry={}, time=None, errors=0,
                     slow_until=0, used=0.0, status="idle", progress="")
        LAST.update(day=None, nse=0.0, stocks=0.0, struct=0.0, idx=0.0)
        GOT.clear()

