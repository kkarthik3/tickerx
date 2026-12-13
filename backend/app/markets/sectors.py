"""Sector Map, ported from market-lab (``sx/universe.py``, ``sx/live.py`` and the sector functions of
``app.py``: horizon, sector view, stock view, rank history, themes, headline pins).

The ranking, member rules, statistics and charts are market-lab's, unchanged. What changed:
- Data plumbing uses the platform: NSE through the shared cookie-warmed client, daily bars through
  the candle service and bar store (Yahoo by default), live prices from NSE market-watch (15 s).
  When a real-time broker feed is active, its ticks (``QUOTES.latest``, mode "live" only) override
  NSE for the symbols it carries, as Angel ticks did in market-lab; delayed quotes never do. The
  original's 5-second Yahoo "spark" poll for the open sector is not ported: NSE market-watch every
  15 s covers the same stocks without a second unofficial source.
- Building the list, NSE classification (weekly) and a year of history (daily) are background
  jobs with progress, instead of threads started at import.
- Runs on a scheduler task (``markets.sector_live``): every 15 s while the market is open, every
  5 minutes when it is closed, and only while someone has used the map in the last 10 minutes.
"""
from __future__ import annotations

import json
import threading
import time
from typing import Any

import numpy as np
import pandas as pd

from app.core import aio, market_hours
from app.core.config import get_settings
from app.core.http import FetchError
from app.core.logging import get_logger
from app.core.market_hours import IST
from app.market_data import bars
from app.market_data.models import ProviderError
from app.market_data.nse import nse
from app.news import sources as news_src

log = get_logger("app.markets.sectors")

# the 20 sectors on the map: NSE index, group column, and which stocks belong (NSE classification)
SECTORS = [
    # NSE's market-watch does not list thematic index members, so Railways is the railway PSUs and wagon makers by name
    {"name": "Railways", "index": "NIFTY INDIA RAILWAYS PSU", "group": "Industrials & PSU",
     "symbols": ["IRCTC", "IRFC", "RVNL", "RAILTEL", "IRCON", "RITES", "CONCOR", "BEML", "TITAGARH", "JWL", "TEXRAIL", "RKFORGE", "HBLENGINE"]},
    {"name": "Energy", "index": "NIFTY ENERGY", "group": "Commodities & energy", "sector": ["Oil Gas & Consumable Fuels", "Power"]},
    {"name": "Infra", "index": "NIFTY INFRASTRUCTURE", "group": "Industrials & PSU", "sector": ["Construction"]},
    {"name": "Cons Durables", "index": "NIFTY CONSUMER DURABLES", "group": "Consumption", "sector": ["Consumer Durables"]},
    {"name": "Metal", "index": "NIFTY METAL", "group": "Commodities & energy", "sector": ["Metals & Mining"]},
    {"name": "Tourism", "index": "NIFTY INDIA TOURISM", "group": "Consumption", "basic": ["Hotels & Resorts", "Airline", "Tour, Travel Related Services", "Restaurants", "Airport & Airport services"]},
    {"name": "Defence", "index": "NIFTY INDIA DEFENCE", "group": "Industrials & PSU", "basic": ["Aerospace & Defense", "Ship Building & Allied Services", "Explosives"]},
    {"name": "Auto", "index": "NIFTY AUTO", "group": "Consumption", "sector": ["Automobile and Auto Components"]},
    {"name": "Chemicals", "index": "NIFTY CHEMICALS", "group": "Commodities & energy", "sector": ["Chemicals"]},
    {"name": "PSU Bank", "index": "NIFTY PSU BANK", "group": "Financials", "basic": ["Public Sector Bank"]},
    {"name": "Cap Markets", "index": "NIFTY CAPITAL MARKETS", "group": "Financials", "industry": ["Capital Markets"]},
    {"name": "Realty", "index": "NIFTY REALTY", "group": "Consumption", "sector": ["Realty"]},
    {"name": "FMCG", "index": "NIFTY FMCG", "group": "Consumption", "sector": ["Fast Moving Consumer Goods"]},
    {"name": "Fin Services", "index": "NIFTY FINANCIAL SERVICES", "group": "Financials", "sector": ["Financial Services"], "not_basic": ["Private Sector Bank", "Public Sector Bank"]},
    {"name": "Healthcare", "index": "NIFTY HEALTHCARE INDEX", "group": "Healthcare", "sector": ["Healthcare"], "not_basic": ["Pharmaceuticals"]},
    {"name": "IT", "index": "NIFTY IT", "group": "Tech & media", "sector": ["Information Technology"]},
    {"name": "Bank", "index": "NIFTY BANK", "group": "Financials", "industry": ["Banks"]},
    {"name": "Pharma", "index": "NIFTY PHARMA", "group": "Healthcare", "basic": ["Pharmaceuticals"]},
    {"name": "Media", "index": "NIFTY MEDIA", "group": "Tech & media", "sector": ["Media Entertainment & Publication"]},
    {"name": "Cement", "index": "NIFTY CEMENT", "group": "Commodities & energy", "sector": ["Construction Materials"]},
]
GROUPS = ["Tech & media", "Financials", "Healthcare", "Consumption", "Commodities & energy", "Industrials & PSU"]
# indices whose daily history comes from the candle service (Yahoo carries these; see yahoo.INDEX_MAP)
HIST_INDICES = ["NIFTY 50", "NIFTY BANK", "NIFTY IT", "NIFTY AUTO", "NIFTY PHARMA", "NIFTY FMCG", "NIFTY METAL", "NIFTY REALTY",
                "NIFTY ENERGY", "NIFTY PSU BANK", "NIFTY MEDIA", "NIFTY INFRASTRUCTURE", "NIFTY FINANCIAL SERVICES",
                "NIFTY HEALTHCARE INDEX", "NIFTY CONSUMER DURABLES"]

U: dict[str, Any] = {"list": {}, "cls": {}, "hist": {}, "progress": "", "hist_source": None}
S: dict[str, Any] = {"indices": {}, "stocks": {}, "members": {}, "day": {"snaps": []}, "time": None, "errors": 0,
                     "last_idx": 0.0, "last_members": 0.0, "day_key": None, "used": 0.0}
NEWS: dict[str, tuple[float, list[dict]]] = {}
_C: dict[Any, tuple[float, Any]] = {}
_lock = threading.Lock()


def _data_dir():
    d = get_settings().data_dir / "sectors"
    (d / "days").mkdir(parents=True, exist_ok=True)
    return d


def reset() -> None:
    """Forget all state (tests)."""
    U.update({"list": {}, "cls": {}, "hist": {}, "progress": "", "hist_source": None})
    S.update({"indices": {}, "stocks": {}, "members": {}, "day": {"snaps": []}, "time": None, "errors": 0,
              "last_idx": 0.0, "last_members": 0.0, "day_key": None, "used": 0.0})
    NEWS.clear()
    _C.clear()


def cached(key: Any, secs: float, fn) -> Any:
    if key in _C and time.time() - _C[key][0] < secs:
        return _C[key][1]
    v = fn()
    _C[key] = (time.time(), v)
    return v


def r2(x: Any) -> float | None:
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), 2)


def _f(x: Any) -> float | None:
    try:
        return float(str(x).strip())
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------- building the universe (background job)
def _load_disk() -> None:
    d = _data_dir()
    for name, key in (("list.json", "list"), ("classification.json", "cls")):
        p = d / name
        if not U[key] and p.exists():
            try:
                U[key] = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass


def build_list() -> None:
    rows = nse().constituents("nifty500")["rows"]
    U["list"] = {r["symbol"]: {"name": r["name"], "industry": r["industry"]} for r in rows}
    (_data_dir() / "list.json").write_text(json.dumps(U["list"]), encoding="utf-8")


def build_classification(job: Any = None) -> None:
    """NSE classification for every Nifty 500 stock; resumes where it stopped, weekly refresh."""
    p = _data_dir() / "classification.json"
    cls = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    todo = [s for s in U["list"] if s not in cls or time.time() - cls[s].get("fetched", 0) > 7 * 86400]
    for i, s in enumerate(todo):
        if job is not None:
            job.progress(i, len(todo), f"classification {s}")
        U["progress"] = f"classifying stocks {len(cls)}/{len(U['list'])}"
        try:
            cls[s] = nse().classification(s)
        except (FetchError, KeyError, IndexError, TypeError):
            time.sleep(2)  # REITs/InvITs have no EQ quote; NSE also refuses bursts
            continue
        if i % 25 == 0:
            p.write_text(json.dumps(cls), encoding="utf-8")
            U["cls"] = dict(cls)
        time.sleep(0.25)
    p.write_text(json.dumps(cls), encoding="utf-8")
    U["cls"] = cls


def _frame(c) -> pd.DataFrame:
    idx = pd.to_datetime(c.t, unit="s", utc=True).tz_convert(IST).normalize().tz_localize(None)
    df = pd.DataFrame({"close": c.c.astype(float), "high": c.h.astype(float), "volume": c.v.astype(float)}, index=idx)
    return df[~df.index.duplicated(keep="last")].dropna(subset=["close"])


async def _history(symbols: list[str], job: Any = None) -> dict[str, pd.DataFrame]:
    import asyncio
    out: dict[str, pd.DataFrame] = {}
    sem = asyncio.Semaphore(4)
    done = 0

    async def one(key: str, sym: str) -> None:
        nonlocal done
        async with sem:
            try:
                c = await bars.get_candles(sym, "1d", 260)
                if len(c):
                    out[key] = _frame(c)
                    U["hist_source"] = c.source
            except ProviderError:
                pass
            done += 1
            if job is not None and done % 10 == 0:
                job.progress(done, len(symbols) + len(HIST_INDICES), "price history")
            U["progress"] = f"loading price history {done}/{len(symbols) + len(HIST_INDICES)}"
            await asyncio.sleep(0.05)
    await asyncio.gather(*([one(s, s) for s in symbols] + [one("IDX:" + n, n) for n in HIST_INDICES]))
    return out


def build_history(job: Any = None) -> None:
    """A year of daily bars per stock (and the sector indices), kept in the bar store."""
    hist = aio.run(_history(list(U["list"]), job), timeout=3600)
    if hist:
        U["hist"] = hist
    _C.clear()


def build_job(job: Any = None, refresh_history: bool = True) -> dict:
    """Background job: Nifty 500 list → NSE classification (weekly) → price history (daily)."""
    _load_disk()
    U["progress"] = "loading the Nifty 500 list"
    build_list()
    build_classification(job)
    if refresh_history or not U["hist"]:
        build_history(job)
    U["progress"] = ""
    return {"stocks": len(U["list"]), "classified": len(U["cls"]), "history": len(U["hist"])}


def scheduled_build() -> None:
    """Daily refresh, only once someone has used the map (its stock list is on disk)."""
    if not (_data_dir() / "list.json").exists():
        return
    build_job()


# ---------------------------------------------------------------------- live state (scheduler task)
def watch_members() -> None:
    mem = {}
    for sec in SECTORS:
        try:
            mem[sec["index"]] = nse().index_watch(sec["index"])
        except (FetchError, KeyError, TypeError):
            pass
        time.sleep(0.3)
    S["members"] = mem or S["members"]
    S["last_members"] = time.time()


def minute_now() -> int:
    t = market_hours.now_ist()
    return t.hour * 60 + t.minute - 555


def record() -> None:
    """Every 5 minutes: each sector's move, for the replay and the 30-minute tails."""
    m = minute_now()
    if not (0 <= m <= 375) or not market_hours.is_trading_day(market_hours.now_ist().date()):
        return
    d = S["day"]
    if d["snaps"] and d["snaps"][-1]["m"] > m - 5:
        return
    snap = {"m": m, "nifty": index_value("NIFTY 50").get("pct"), "sec": {}}
    for sec in SECTORS:
        v = index_value(sec["index"]).get("pct")
        if v is not None:
            snap["sec"][sec["name"]] = v
    d["snaps"].append(snap)
    (_data_dir() / "days" / f"{market_hours.now_ist().date()}.json").write_text(json.dumps(d), encoding="utf-8")


def refresh_live(force: bool = False, with_members: bool = True) -> None:
    today = market_hours.now_ist().date()
    if S["day_key"] != today:
        p = _data_dir() / "days" / f"{today}.json"
        S["day"] = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"snaps": []}
        S["day_key"] = today
    live = market_hours.is_open()
    if force or time.time() - S["last_idx"] >= (15 if live else 300):
        S["indices"] = nse().all_indices() or S["indices"]
        S["stocks"] = nse().index_watch("NIFTY 500") or S["stocks"]
        S["last_idx"] = time.time()
    if with_members and time.time() - S["last_members"] >= 3600:
        watch_members()  # ~20 requests: runs on the scheduler, never inside an API request
    record()
    S["time"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def live_task() -> None:
    """Scheduler entry point: idle unless the map was used in the last 10 minutes (snapshots keep
    being recorded while the market is open, as market-lab did)."""
    if not (market_hours.is_open() or time.time() - S["used"] < 600):
        return
    try:
        refresh_live()
    except (FetchError, KeyError, TypeError) as e:
        S["errors"] += 1
        log.warning("sector live refresh failed: %s", e)


def news_task() -> None:
    """Keep every sector's and the market's headlines fresh while the map is in use (lab ``warm``)."""
    if time.time() - S["used"] > 3600:
        return
    for sec in SECTORS:
        sector_news(sec["name"])
        time.sleep(0.5)
    market_news()


def touch() -> dict:
    """Called by every API request: loads what is on disk, refreshes live data, reports readiness."""
    S["used"] = time.time()
    with _lock:
        _load_disk()
        if not U["hist"] and U["list"]:
            load_history_from_store()
        if not S["indices"]:
            try:
                refresh_live(force=True, with_members=False)
            except (FetchError, KeyError, TypeError) as e:
                S["errors"] += 1
                log.warning("sector live refresh failed: %s", e)
    return {"ready": bool(U["list"] and U["cls"] and U["hist"] and S["indices"]), "progress": U["progress"],
            "stocks": len(U["list"]), "classified": len(U["cls"]), "history": len(U["hist"]),
            "live_time": S["time"], "market": market_hours.phase(), "history_source": U["hist_source"]}


def load_history_from_store() -> None:
    """After a restart: read the stored daily bars (local Parquet) instead of fetching again."""
    from app.market_data.registry import REGISTRY
    st = bars.store()
    names = list(dict.fromkeys([REGISTRY.active_id, "yahoo"]))
    hist = {}
    for key, sym in [(s, s) for s in U["list"]] + [("IDX:" + n, n) for n in HIST_INDICES]:
        for prov in names:
            try:
                c = st.read(prov, "1d", sym)
            except OSError:
                c = None
            if c is not None and len(c):
                hist[key] = _frame(c.tail(260))
                U["hist_source"] = f"{prov} (stored)"
                break
    if hist:
        U["hist"] = hist


# ---------------------------------------------------------------------- prices
def price(sym: str) -> dict:
    """Best live price for a stock: the platform feed if someone has it on screen, else NSE market-watch."""
    from app.market_data.quote_hub import QUOTES
    st = S["stocks"].get(sym) or {}
    q = QUOTES.latest.get(sym)
    if q is not None and q.mode == "live" and time.time() - q.received_ts < 120 and q.ltp:
        prev = st.get("prev") or q.prev_close
        return {**st, "ltp": q.ltp, "pct": round((q.ltp / prev - 1) * 100, 2) if prev else st.get("pct"), "live": True}
    return st


def index_value(name: str) -> dict:
    """An index's level and move, feed-fresh when the platform's live feed carries it."""
    from app.market_data.quote_hub import QUOTES
    ix = dict(S["indices"].get(name) or {})
    q = QUOTES.latest.get(name)
    if q is not None and q.mode == "live" and time.time() - q.received_ts < 120 and q.ltp and q.prev_close:
        ix.update(last=round(q.ltp, 2), pct=round((q.ltp / q.prev_close - 1) * 100, 2), live=True)
    return ix


# ---------------------------------------------------------------------- news (market-lab sx/news.py)
def sector_news(name: str, wait: bool = True) -> list[dict]:
    hit = NEWS.get(name)
    if hit and (not wait or time.time() - hit[0] < 900):
        return hit[1]
    if not wait:
        return []
    try:
        items = news_src.sector_news(name)
    except FetchError:
        return hit[1] if hit else []
    NEWS[name] = (time.time(), items)
    return items


def market_news() -> list[dict]:
    hit = NEWS.get("__market__")
    if hit and time.time() - hit[0] < 900:
        return hit[1]
    try:
        items = news_src.market_headlines()
    except FetchError:
        return hit[1] if hit else []
    NEWS["__market__"] = (time.time(), items)
    return items


# ---------------------------------------------------------------------- market-lab sx/universe.py
def members(sec: dict, index_members: Any = ()) -> list[str]:
    """Nifty 500 stocks NSE classifies into this sector, plus the sector index's own members."""
    out = [s for s in index_members if s in U["list"]]
    if "symbols" in sec:
        return [s for s in sec["symbols"] if s in U["list"] or s in U["cls"]]
    for s, c in U["cls"].items():
        if s not in U["list"]:
            continue
        ok = False
        if "sector" in sec and c.get("sector") in sec["sector"]:
            ok = True
        if "industry" in sec and c.get("industry") in sec["industry"]:
            ok = True
        if "basic" in sec and c.get("basic") in sec["basic"]:
            ok = True
        if c.get("basic") in sec.get("not_basic", []):
            ok = False
        if ok and s not in out:
            out.append(s)
    return out


def stats(sym: str) -> dict:
    """Week / month / 3-month moves, 50-day average and normal volume from the daily bars."""
    h = U["hist"].get(sym)
    if h is None or len(h) < 30:
        return {}
    c = h["close"]
    r = lambda n: float(c.iloc[-1] / c.iloc[-1 - n] - 1) * 100 if len(c) > n else None  # noqa: E731
    return {"w1": r(5), "m1": r(21), "m3": r(63), "dma50": float(c.iloc[-50:].mean()), "vol60": float(h["volume"].iloc[-60:].mean() or 0),
            "high52": float(h["high"].iloc[-250:].max()), "last_close": float(c.iloc[-1])}


def sector_series(syms: list[str], days: int = 70) -> pd.Series | None:
    """An equal-weight index of the sector's stocks (each rebased to 100), median of their paths."""
    cols = [U["hist"][s]["close"].iloc[-days:] for s in syms if s in U["hist"] and len(U["hist"][s]) > days]
    if not cols:
        return None
    df = pd.concat(cols, axis=1).ffill().dropna()
    return (df / df.iloc[0] * 100).median(axis=1)


# ---------------------------------------------------------------------- market-lab app.py (sectors)
def sec_members(sec: dict) -> list[str]:
    return members(sec, list((S["members"].get(sec["index"]) or {}).keys()))


def series_for(sec: dict) -> pd.Series | None:
    """3-4 months of the sector: its NSE index when the history has it, else the median of its stocks."""
    h = U["hist"].get("IDX:" + sec["index"])
    if h is not None and len(h) > 70:
        return h["close"].iloc[-70:] / h["close"].iloc[-70] * 100
    return sector_series(sec_members(sec))


def all_series() -> dict[str, pd.Series | None]:
    return cached(("series", market_hours.now_ist().date().isoformat(), len(U["hist"]), len(S["members"])), 3600,
                  lambda: {s["name"]: series_for(s) for s in SECTORS})


def nifty_hist() -> pd.Series | None:
    h = U["hist"].get("IDX:NIFTY 50")
    return h["close"] if h is not None else None


def ret(series: pd.Series | None, n: int) -> float | None:
    if series is None or len(series) <= n:
        return None
    return float(series.iloc[-1] / series.iloc[-1 - n] - 1) * 100


def sector_move(sec: dict, rng: str) -> float | None:
    ix = index_value(sec["index"])
    if rng == "today":
        return ix.get("pct")
    if rng in ("w1", "m1") and ix.get(rng) is not None:
        return ix.get(rng)
    s = all_series().get(sec["name"])
    return ret(s, {"w1": 5, "m1": 21, "m3": 63}[rng])


def nifty_move(rng: str) -> float | None:
    ix = index_value("NIFTY 50")
    if rng == "today":
        return ix.get("pct")
    if rng in ("w1", "m1") and ix.get(rng) is not None:
        return ix[rng]
    return ret(nifty_hist(), {"w1": 5, "m1": 21, "m3": 63}[rng])


def ranks_now(rng: str) -> tuple[dict[str, int], dict[str, float | None]]:
    v = {s["name"]: sector_move(s, rng) for s in SECTORS}
    order = sorted([k for k in v if v[k] is not None], key=lambda k: -v[k])
    return {k: i + 1 for i, k in enumerate(order)}, v


def rank_history(name: str, weeks: int = 10) -> list[dict]:
    """Where the sector ranked among the 20 by its trailing month, at the end of each of the last weeks."""
    ser = all_series()
    out = []
    for w in range(weeks, -1, -1):
        end = -1 - w * 5
        vals = {}
        for k, s in ser.items():
            if s is not None and len(s) > 22 - end:
                vals[k] = float(s.iloc[end] / s.iloc[end - 21] - 1)
        order = sorted(vals, key=lambda k: -vals[k])
        if name in order:
            out.append({"date": str(ser[name].index[end].date()), "rank": order.index(name) + 1})
    return out


def themes() -> list[dict]:
    """Basic industries across the Nifty 500 with at least 5 stocks: their middle stock today and how many beat Nifty."""
    nifty = (index_value("NIFTY 50") or {}).get("pct") or 0
    by: dict[str, list] = {}
    for s, c in U["cls"].items():
        p = price(s)
        if c.get("basic") and p.get("pct") is not None:
            by.setdefault(c["basic"], []).append((s, p["pct"], c.get("sector")))
    out = []
    for b, rows in by.items():
        if len(rows) < 5:
            continue
        mid = float(np.median([r[1] for r in rows]))
        out.append({"name": b, "parent": rows[0][2], "n": len(rows), "beat": sum(r[1] > nifty for r in rows), "pct": round(mid, 2)})
    return sorted([t for t in out if t["pct"] > nifty], key=lambda t: -t["pct"])[:8]


def since(sec_name: str, iso: str) -> float | None:
    """How far the sector moved from the day of a headline to now."""
    s = all_series().get(sec_name)
    if s is None:
        return None
    d = pd.Timestamp(iso).tz_convert(IST).tz_localize(None).normalize()
    before = s[s.index < d]
    if not len(before):
        return None
    today = index_value(next(x["index"] for x in SECTORS if x["name"] == sec_name)).get("pct") or 0 \
        if _today_missing(s) else 0
    return round((float(s.iloc[-1] / before.iloc[-1]) * (1 + today / 100) - 1) * 100, 2)


def _today_missing(s: pd.Series) -> bool:
    """True while today's session is trading and the daily history has no bar for it yet.

    market-lab always applied NSE's day move on top of the last daily close, which counts the move
    twice after the close and at weekends, when the history already ends with that session."""
    now = market_hours.now_ist()
    return (market_hours.is_trading_day(now.date()) and now.hour * 60 + now.minute >= 555
            and s.index[-1].date() < now.date())


def pins(items: list[dict], dates: list[str]) -> dict:
    """Headlines bucketed onto the chart's days: per day a stack of N / R / P."""
    out: dict[str, list] = {}
    ds = [pd.Timestamp(d) for d in dates]
    for h in items:
        t = pd.Timestamp(h["time"]).tz_convert(IST).tz_localize(None).normalize()
        cand = [d for d in ds if d <= t]
        if not cand:
            continue
        k = str(cand[-1].date())
        out.setdefault(k, []).append({"tag": h["tag"][0], "title": h["title"], "source": h["source"], "link": h["link"]})
    return out


def rel_chart(a: pd.Series | None, b: pd.Series | None, items: list[dict]) -> dict | None:
    """Two series rebased to 100 over the same days, with headline pins."""
    if a is None or b is None:
        return None
    df = pd.concat([a, b], axis=1).ffill().dropna().iloc[-55:]
    if len(df) < 5:
        return None
    df = df / df.iloc[0] * 100
    dates = [str(d.date()) for d in df.index]
    return {"dates": dates, "a": [r2(x) for x in df.iloc[:, 0]], "b": [r2(x) for x in df.iloc[:, 1]], "pins": pins(items, dates)}


def horizon(rng: str) -> dict:
    rk, vals = ranks_now(rng)
    first = S["day"]["snaps"][0]["sec"] if S["day"]["snaps"] else {}
    rk_open = {k: i + 1 for i, k in enumerate(sorted(first, key=lambda k: -first[k]))} if first else {}
    snaps = S["day"]["snaps"]
    secs = []
    for sec in SECTORS:
        mem = sec_members(sec)
        size = sum((S["stocks"].get(s) or {}).get("ffmc", 0) for s in mem)
        ix = index_value(sec["index"])
        v = vals.get(sec["name"])
        trail = None
        if rng == "today" and len(snaps) > 6:
            trail = snaps[-7]["sec"].get(sec["name"])
        secs.append({"name": sec["name"], "index": sec["index"], "group": sec["group"], "v": r2(v), "size": size, "n": len(mem),
                     "rank": rk.get(sec["name"]), "rank_open": rk_open.get(sec["name"]), "trail": r2(trail), "live": bool(ix.get("live")),
                     "path": [[s["m"], s["sec"].get(sec["name"])] for s in snaps] if rng == "today" else []})
    climb = [{"name": s["name"], "from": s["rank_open"], "to": s["rank"]} for s in secs if s["rank_open"] and s["rank"]]
    if rng != "today":
        prev = {}
        for sec in SECTORS:
            sr = all_series().get(sec["name"])
            n = {"w1": 5, "m1": 21, "m3": 63}[rng]
            if sr is not None and len(sr) > n + 6:
                prev[sec["name"]] = float(sr.iloc[-6] / sr.iloc[-6 - n] - 1)
        order = sorted(prev, key=lambda k: -prev[k])
        climb = [{"name": k, "from": order.index(k) + 1, "to": rk[k]} for k in order if k in rk]
    news = []
    for sec in SECTORS:
        for h in sector_news(sec["name"], wait=False)[:4]:
            news.append({**h, "sector": sec["name"]})
    news.sort(key=lambda h: h["time"], reverse=True)
    for h in news[:14]:
        h["since"] = since(h["sector"], h["time"])
    mk = NEWS.get("__market__", (0, []))[1]
    n = nifty_hist()
    chart = None
    if n is not None:
        c = n.iloc[-60:]
        dates = [str(d.date()) for d in c.index]
        chart = {"dates": dates, "a": [r2(x) for x in c], "pins": pins(mk + news, dates)}
    return {"range": rng, "nifty": {"v": r2(nifty_move(rng)), "last": index_value("NIFTY 50").get("last")}, "sectors": secs, "groups": GROUPS,
            "climb": climb, "themes": themes() if rng == "today" else [], "news": news[:14], "chart": chart,
            "snaps": [{"m": s["m"], "nifty": s["nifty"]} for s in snaps]}


def stock_row(s: str, c: dict | None = None) -> dict:
    c = c or U["cls"].get(s, {})
    p = price(s)
    st = stats(s)
    ltp = p.get("ltp")
    vr = (p.get("volume") or 0) / st["vol60"] if st.get("vol60") else None
    return {"sym": s, "name": (c.get("name") or p.get("name") or s), "group": c.get("industry") or "Other", "basic": c.get("basic"),
            "ltp": r2(ltp), "pct": r2(p.get("pct")), "mcap": c.get("mcap") or p.get("ffmc") or 0, "live": bool(p.get("live")),
            "w1": r2(st.get("w1")), "m1": r2(st.get("m1")), "m3": r2(st.get("m3")),
            "above50": (ltp > st["dma50"]) if ltp and st.get("dma50") else None, "near_high": bool(ltp and st.get("high52") and ltp >= st["high52"] * .95),
            "vol_ratio": r2(vr), "high52": r2(c.get("high52") or st.get("high52")), "dma50": r2(st.get("dma50"))}


def find_sector(name: str) -> dict | None:
    return next((x for x in SECTORS if x["name"].lower() == name.lower()), None)


def sector_view(name: str, rng: str = "today") -> dict | None:
    sec = find_sector(name)
    if not sec:
        return None
    mem = sec_members(sec)
    rows = [stock_row(s) for s in mem]
    rows = [r for r in rows if r["ltp"]]
    groups: dict[str, list] = {}
    for r in rows:
        groups.setdefault(r["group"], []).append(r)
    glist = [{"name": g, "n": len(v), "mid": r2(np.median([r["pct"] for r in v if r["pct"] is not None])) if any(r["pct"] is not None for r in v) else None,
              "above50": sum(bool(r["above50"]) for r in v), "stocks": sorted(v, key=lambda r: -(r["mcap"] or 0))} for g, v in groups.items()]
    glist.sort(key=lambda g: -sum(r["mcap"] or 0 for r in g["stocks"]))
    if len(glist) > 6:     # small groups fold into one
        rest = [r for g in glist[5:] for r in g["stocks"]]
        glist = glist[:5] + [{"name": "Other index members", "n": len(rest), "mid": r2(np.median([r["pct"] for r in rest if r["pct"] is not None])),
                              "above50": sum(bool(r["above50"]) for r in rest), "stocks": rest}]
    ix = index_value(sec["index"])
    rk, vals = ranks_now("today")
    snaps = S["day"]["snaps"]
    first = snaps[0]["sec"] if snaps else {}
    rk_open = sorted(first, key=lambda k: -first[k]).index(sec["name"]) + 1 if sec["name"] in first else None
    # stocks the sector index holds that NSE's classification files under another sector
    ix_mem = set((S["members"].get(sec["index"]) or {}).keys())
    own = set(members(sec))
    others = []
    for s in sorted(ix_mem - own):
        o = next((x for x in SECTORS if x is not sec and s in members(x)), None)
        if o:
            p = price(s)
            others.append({"sym": s, "sector": o["name"], "ltp": r2(p.get("ltp")), "pct": r2(p.get("pct"))})
    ser = all_series().get(sec["name"])
    wk_above = 0
    for r in rows:
        h = U["hist"].get(r["sym"])
        if h is not None and len(h) > 56:
            wk_above += int(h["close"].iloc[-6] > h["close"].iloc[-56:-6].mean())
    news = [dict(h) for h in sector_news(sec["name"])]
    for h in news:
        h["since"] = since(sec["name"], h["time"])
    mid = r2(np.median([r["pct"] for r in rows if r["pct"] is not None])) if rows else None
    nifty_pe = (S["indices"].get("NIFTY 50") or {}).get("pe")
    return {"name": sec["name"], "index": sec["index"], "group": sec["group"],
            "ix": {"last": ix.get("last"), "pct": ix.get("pct"), "w1": r2(sector_move(sec, "w1")), "m1": r2(sector_move(sec, "m1")),
                   "m3": r2(sector_move(sec, "m3")), "pe": ix.get("pe"), "live": bool(ix.get("live"))},
            "nifty": {"pct": r2(nifty_move("today")), "w1": r2(nifty_move("w1")), "m1": r2(nifty_move("m1")), "m3": r2(nifty_move("m3")), "pe": nifty_pe},
            "rank": rk.get(sec["name"]), "rank_open": rk_open, "n": len(rows), "middle": mid, "groups": glist, "others": others[:14],
            "rank_hist": rank_history(sec["name"]),
            "inside": {"above50": sum(bool(r["above50"]) for r in rows), "above50_wk": wk_above, "rose_week": sum((r["w1"] or 0) > 0 for r in rows),
                       "near_high": sum(r["near_high"] for r in rows), "busy": sum((r["vol_ratio"] or 0) > 1.5 for r in rows), "n": len(rows)},
            "movers": sorted([r for r in rows if r["w1"] is not None], key=lambda r: -r["w1"])[:6],
            "laggards": sorted([r for r in rows if r["w1"] is not None], key=lambda r: r["w1"])[:4],
            "news": news[:10], "chart": rel_chart(ser, nifty_hist(), news)}


def stock_view(sym: str) -> dict:
    sym = sym.upper()
    c = U["cls"].get(sym) or {}
    try:
        q = cached(("q", sym), 30, lambda: nse().classification(sym))
    except (FetchError, KeyError, IndexError, TypeError):
        q = {}
    c = {**c, **{k: v for k, v in q.items() if v is not None and k in ("delivery", "volume", "pe", "high52", "low52", "mcap", "name", "basic", "industry", "sector")}}
    row = stock_row(sym, c)
    sec = next((x for x in SECTORS if sym in sec_members(x)), None)
    peers = []
    if sec:
        peers = [stock_row(s) for s in sec_members(sec)]
        peers = [p for p in peers if p["group"] == row["group"] and p["ltp"]]
    st = stats(sym)
    h = U["hist"].get(sym)
    sser = all_series().get(sec["name"]) if sec else None
    against = []
    if sec:
        sx = index_value(sec["index"])
        for k, lab in (("today", "Today"), ("w1", "Week"), ("m1", "1 month"), ("m3", "3 months")):
            a = row["pct"] if k == "today" else row[k]
            b = sx.get("pct") if k == "today" else sector_move(sec, k)
            against.append({"label": lab, "stock": r2(a), "sector": r2(b), "gap": r2(a - b) if a is not None and b is not None else None})
    rank = None
    if sec and row["w1"] is not None:
        ws = sorted([p for p in (stock_row(s) for s in sec_members(sec)) if p["w1"] is not None], key=lambda p: -p["w1"])
        rank = {"pos": next((i + 1 for i, p in enumerate(ws) if p["sym"] == sym), None), "of": len(ws)}
    lines = None
    if h is not None and len(h) > 63:
        a = h["close"].iloc[-63:]
        lines = {"stock": [r2(x / a.iloc[0] * 100) for x in a]}
        n = nifty_hist()
        if n is not None:
            nn = n.reindex(a.index).ffill()
            lines["nifty"] = [r2(x / nn.iloc[0] * 100) for x in nn]
        if sser is not None:
            ss = sser.reindex(a.index).ffill().bfill()
            lines["sector"] = [r2(x / ss.iloc[0] * 100) for x in ss]
        lines["m3"] = {"stock": r2(ret(h["close"], 63)), "sector": r2(sector_move(sec, "m3")) if sec else None, "nifty": r2(nifty_move("m3"))}
        lines["dates"] = [str(d.date()) for d in a.index]
    try:
        news = news_src.sector_stock_news(sym, c.get("name"))
    except FetchError:
        news = []
    vol60 = st.get("vol60")
    return {"sym": sym, "row": row, "cls": {k: c.get(k) for k in ("sector", "industry", "basic", "pe", "mcap", "delivery", "high52", "low52", "name")},
            "sector": sec and {"name": sec["name"], "index": sec["index"]}, "peers": sorted(peers, key=lambda p: -(p["pct"] or -99)),
            "against": against, "rank": rank, "lines": lines, "news": news,
            "volume": {"today": q.get("volume"), "normal": r2(vol60), "ratio": r2((q.get("volume") or 0) / vol60) if vol60 else None},
            "delivery": c.get("delivery"), "dma50": r2(st.get("dma50")),
            "chart": rel_chart(h["close"] if h is not None else None, nifty_hist(), news)}


def search(q: str) -> list[dict]:
    q = q.strip().upper()
    out: list[dict] = [{"type": "sector", "name": s["name"]} for s in SECTORS if q in s["name"].upper()]
    for s, c in U["cls"].items():
        if q in s or q in (c.get("name") or "").upper():
            out.append({"type": "stock", "sym": s, "name": c.get("name"), "pct": price(s).get("pct")})
        if len(out) > 14:
            break
    return out


def tick(syms: list[str]) -> dict:
    """Live prices for the symbols on screen (the page polls this)."""
    out = {s: {"ltp": r2(price(s).get("ltp")), "pct": r2(price(s).get("pct"))} for s in syms}
    ix = {s["name"]: {"v": r2(index_value(s["index"]).get("pct")), "last": index_value(s["index"]).get("last")} for s in SECTORS}
    n = index_value("NIFTY 50")
    return {"stocks": out, "sectors": ix, "nifty": {"v": r2(n.get("pct")), "last": n.get("last")}, "time": S["time"],
            "market": market_hours.phase()}
