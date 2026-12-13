"""NSE India public website client (www.nseindia.com, nsearchives, niftyindices).

Ported from dalal-street-dashboard ``core/nse.py`` (parsers unchanged), with two fixes the
assessment called out: NSE's API answers 401/403 without the session cookies its home page sets,
so this client warms a cookie jar first and re-warms on rejection; and every request goes through
the shared throttled/cached HTTP client. Phase 3/4 add the remaining endpoints (FII/DII, deals,
IPOs, filings) on top of ``NseClient.get``. Phase 3 added FII/DII, bulk/block deals, the event
calendar, announcements, IPOs (dalal ``core/nse.py``) and the all-indices / index market-watch /
classification endpoints market-lab's Sector Map uses (``sx/live.py``, ``sx/universe.py``).
"""
from __future__ import annotations

import csv
import io
import re
import threading
from urllib.parse import quote as urlquote
import time
from datetime import datetime, timedelta
from typing import Any

import httpx

from app.core.http import UA_BROWSER, FetchError, http, source, timeouts
from app.core.logging import get_logger

log = get_logger("app.market_data.nse")

BASE = "https://www.nseindia.com"
H = {"Accept": "application/json, text/plain, */*", "Referer": BASE + "/", "Accept-Language": "en-US,en;q=0.9"}
PAGE_QUOTE = BASE + "/get-quotes/equity?symbol=%s"
PAGE_INDICES = BASE + "/market-data/live-market-indices"
PAGE_MOVERS = BASE + "/market-data/top-gainers-losers"
PAGE_HOLIDAYS = BASE + "/resources/exchange-communication-holidays"
PAGE_FIIDII = BASE + "/reports/fii-dii"
PAGE_DEALS = BASE + "/report-detail/display-bulk-and-block-deals"
PAGE_IPO = BASE + "/market-data/all-upcoming-issues-ipo"
PAGE_EVENTS = BASE + "/companies-listing/corporate-filings-event-calendar"
PAGE_ANN = BASE + "/companies-listing/corporate-filings-announcements"
PAGE_SHP = BASE + "/companies-listing/corporate-filings-shareholding-pattern"
PAGE_ACTIONS = BASE + "/companies-listing/corporate-filings-actions"
PAGE_OI_SPURTS = BASE + "/market-data/oi-spurts"
SYMBOL_CHANGES = "https://nsearchives.nseindia.com/content/equities/symbolchange.csv"
SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9&\-]{0,19}$")
COOKIE_MAX_AGE = 240.0  # NSE's bm_sv/ak_bmsc cookies are short-lived; refresh every few minutes

WANTED_INDICES = ["NIFTY 50", "NIFTY NEXT 50", "NIFTY 100", "NIFTY MIDCAP 150", "NIFTY SMALLCAP 250",
                  "NIFTY 500", "NIFTY BANK", "NIFTY IT", "NIFTY PHARMA", "NIFTY AUTO", "NIFTY FMCG",
                  "NIFTY METAL", "NIFTY REALTY", "NIFTY PSU BANK", "NIFTY ENERGY", "INDIA VIX"]

INDEX_CSV = {
    "large": ("NIFTY 100", "https://niftyindices.com/IndexConstituent/ind_nifty100list.csv"),
    "mid": ("NIFTY MIDCAP 150", "https://niftyindices.com/IndexConstituent/ind_niftymidcap150list.csv"),
    "small": ("NIFTY SMALLCAP 250", "https://niftyindices.com/IndexConstituent/ind_niftysmallcap250list.csv"),
    "nifty50": ("NIFTY 50", "https://niftyindices.com/IndexConstituent/ind_nifty50list.csv"),
    "next50": ("NIFTY NEXT 50", "https://niftyindices.com/IndexConstituent/ind_niftynext50list.csv"),
    "nifty500": ("NIFTY 500", "https://niftyindices.com/IndexConstituent/ind_nifty500list.csv"),
}


def _num(v: Any) -> float | None:
    if v in (None, "", "-"):
        return None
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


WARM_TIMEOUT = 6.0  # seconds for the cookie warm-up page


class NseClient:
    """Cookie-warmed NSE session. Thread-safe; one instance per process (``nse()``)."""

    def __init__(self, client: httpx.Client | None = None) -> None:
        self._client = client or httpx.Client(timeout=timeouts(20), follow_redirects=True,
                                              headers={"User-Agent": UA_BROWSER, "Accept-Encoding": "gzip, deflate"})
        self._warmed_at = 0.0
        self._lock = threading.Lock()

    def warm(self, force: bool = False) -> None:
        with self._lock:
            if not force and time.monotonic() - self._warmed_at < COOKIE_MAX_AGE:
                return
            try:
                # NSE often stalls this page for ~20 s before refusing it: give up quickly
                http().request("GET", BASE + "/", headers={"Accept": "text/html,application/xhtml+xml"},
                               client=self._client, timeout=WARM_TIMEOUT, retries=0)
                self._warmed_at = time.monotonic()
            except FetchError as e:  # keep going: most API endpoints answer without cookies
                self._warmed_at = time.monotonic()  # don't retry the home page on every call
                log.info("NSE home page refused cookie warm-up (%s); continuing without cookies", e)

    def get(self, path_or_url: str, ttl: float = 60, referer: str | None = None) -> Any:
        url = path_or_url if path_or_url.startswith("http") else BASE + path_or_url
        headers = dict(H, Referer=referer or H["Referer"])
        self.warm()
        try:
            return http().get_json(url, headers=headers, ttl=ttl, client=self._client)
        except FetchError as e:
            if "HTTP 401" in str(e) or "HTTP 403" in str(e):
                self.warm(force=True)
                return http().get_json(url, headers=headers, ttl=ttl, client=self._client)
            raise

    def text(self, url: str, ttl: float = 86400) -> str:
        return http().get_text(url, ttl=ttl, client=self._client if "nseindia.com" in url else None)

    # ------------------------------------------------------------------ endpoints
    def quote(self, symbol: str) -> dict:
        s = symbol.upper()
        d = self.get("/api/NextApi/apiClient/GetQuoteApi?functionName=getSymbolData&marketType=N&series=EQ&symbol="
                     + urlquote(s, safe=""), ttl=20, referer=PAGE_QUOTE % urlquote(s, safe=""))  # M&M, J&KBANK
        return parse_quote(d, s)

    def market_status(self) -> dict:
        return parse_market_status(self.get("/api/marketStatus", ttl=30))

    def indices(self) -> dict:
        return parse_indices(self.get("/api/allIndices", ttl=60))

    def movers(self, kind: str = "gainers", group: str = "NIFTY") -> dict:
        if kind not in ("gainers", "loosers"):  # NSE spells it "loosers"
            raise ValueError(kind)
        return parse_movers(self.get("/api/live-analysis-variations?index=" + kind, ttl=60), kind, group)

    def holidays(self) -> list[dict]:
        return parse_holidays(self.get("/api/holiday-master?type=trading", ttl=86400))

    def renamed(self, symbol: str) -> tuple[str, str, str] | None:
        """Follow NSE's symbol-change list (e.g. TATAMOTORS → TMPV)."""
        m = parse_symbol_changes(self.text(SYMBOL_CHANGES))
        cur, seen, hit = symbol.upper(), set(), None
        while cur in m and cur not in seen:
            seen.add(cur)
            hit = m[cur]
            cur = hit[0]
        return hit

    def constituents(self, bucket: str) -> dict:
        name, url = INDEX_CSV[bucket]
        return parse_constituents(http().get_text(url, ttl=86400), name, url)


    # ------------------------------------------------------------------ Phase 3 (dalal: flows, IPOs, corporate info)
    def fii_dii(self) -> dict:
        return parse_fii_dii(self.get("/api/fiidiiTradeReact", ttl=600, referer=PAGE_FIIDII))

    def deals_today(self) -> dict:
        return parse_deals_today(self.get("/api/snapshot-capital-market-largedeal", ttl=600, referer=PAGE_DEALS))

    def deals_history(self, days: int = 30, symbol: str | None = None, kind: str = "bulk_deals") -> dict:
        if kind not in ("bulk_deals", "block_deals"):
            raise ValueError(kind)
        to = _now_ist()
        q = "/api/historicalOR/bulk-block-short-deals?optionType=%s&from=%s&to=%s" % (kind, _dmy(to - timedelta(days=days)), _dmy(to))
        if symbol:
            q += "&symbol=" + symbol.upper()
        return parse_deals_history(self.get(q, ttl=1800, referer=PAGE_DEALS), "bulk" if kind == "bulk_deals" else "block")

    def events(self, days: int = 14) -> dict:
        now = _now_ist()
        q = "/api/event-calendar?index=equities&from_date=%s&to_date=%s" % (_dmy(now), _dmy(now + timedelta(days=days)))
        return parse_events(self.get(q, ttl=3600, referer=PAGE_EVENTS))

    def announcements(self, symbol: str, days: int = 30) -> list[dict]:
        to = _now_ist()
        q = "/api/corporate-announcements?index=equities&symbol=%s&from_date=%s&to_date=%s" % (
            symbol.upper(), _dmy(to - timedelta(days=days)), _dmy(to))
        return parse_announcements(self.get(q, ttl=900, referer=PAGE_ANN))

    def corporate_actions(self, symbol: str) -> dict:
        """Dividends, splits, bonuses and buybacks NSE has recorded for this stock (dalal ``corporate_actions``)."""
        d = self.get("/api/corporates-corporateActions?index=equities&symbol=" + urlquote(symbol.upper(), safe=""),
                     ttl=86400, referer=PAGE_ACTIONS)
        rows = [{"ex_date": r.get("exDate"), "subject": r.get("subject"), "record_date": r.get("recDate")}
                for r in d or []]
        return {"rows": rows[:40], "source": source("NSE corporate actions", PAGE_ACTIONS)}

    def ipos(self) -> dict:
        cur = self.get("/api/ipo-current-issue", ttl=900, referer=PAGE_IPO)
        up = self.get("/api/all-upcoming-issues?category=ipo", ttl=900, referer=PAGE_IPO)
        past = self.get("/api/public-past-issues", ttl=3600, referer=PAGE_IPO)
        return parse_ipos(cur, up, past)

    def ipo_subscription(self, symbol: str) -> dict:
        return parse_ipo_subscription(self.get("/api/ipo-active-category?symbol=" + symbol.upper(), ttl=600, referer=PAGE_IPO))

    # ------------------------------------------------------------------ Phase 3 (market-lab sector map)
    def all_indices(self) -> dict[str, dict]:
        """Every NSE index with today / week / month / year moves, PE and breadth (lab ``all_indices``)."""
        return parse_all_indices(self.get("/api/allIndices", ttl=15, referer=PAGE_INDICES))

    def index_watch(self, index: str) -> dict[str, dict]:
        """An NSE index's member stocks with live prices (lab ``watch``)."""
        d = self.get("/api/NextApi/apiClient/marketWatchApi?functionName=getIndicesData&symbol=" + urlquote(index),
                     ttl=15, referer=PAGE_INDICES)
        return parse_index_watch(d)

    # ------------------------------------------------------------------ Phase 11 (OI Flow, Pulse)
    def oi_spurts(self) -> dict:
        """Every F&O underlying's open interest today and the previous day (NSE "OI Spurts", one request)."""
        return parse_oi_spurts(self.get("/api/live-analysis-oi-spurts-underlyings", ttl=60, referer=PAGE_OI_SPURTS))

    def classification(self, symbol: str) -> dict:
        """NSE's four-level classification + valuation for one stock (lab ``universe.quote``)."""
        s = symbol.upper()
        d = self.get("/api/NextApi/apiClient/GetQuoteApi?functionName=getSymbolData&marketType=N&series=EQ&symbol="
                     + urlquote(s, safe=""), ttl=3600, referer=PAGE_QUOTE % urlquote(s, safe=""))
        return parse_classification(d)

# ---------------------------------------------------------------------- parsers (dalal nse.py)

def parse_quote(d: dict, s: str) -> dict:
    rows = (d or {}).get("equityResponse") or []
    if not rows or not (rows[0].get("metaData") or {}).get("symbol"):
        raise FetchError(f"NSE has no equity quote for {s}")
    r = rows[0]
    m, t, p, si = r.get("metaData") or {}, r.get("tradeInfo") or {}, r.get("priceInfo") or {}, r.get("secInfo") or {}
    price = _num(t.get("lastPrice")) or _num(m.get("closePrice"))
    band = str(p.get("priceBand") or "")
    lo_c = hi_c = None
    mm = re.match(r"^\s*([\d.]+)\s*-\s*([\d.]+)\s*$", band)
    if mm:
        lo_c, hi_c = float(mm.group(1)), float(mm.group(2))
    return {
        "symbol": s, "name": m.get("companyName"), "isin": m.get("isinCode"),
        "price": price, "prev_close": _num(m.get("previousClose")), "open": _num(m.get("open")),
        "high": _num(m.get("dayHigh")), "low": _num(m.get("dayLow")),
        "change_pct": _num(m.get("pChange")), "vwap": _num(m.get("averagePrice")),
        "volume": _num(t.get("totalTradedVolume")), "value": _num(t.get("totalTradedValue")),
        "market_cap": _num(t.get("totalMarketCap")), "free_float_mcap": _num(t.get("ffmc")),
        "delivery_pct": _num(t.get("deliveryToTradedQuantity")), "face_value": _num(t.get("faceValue")),
        "year_high": _num(p.get("yearHigh")), "year_low": _num(p.get("yearLow")),
        "tick_size": _num(p.get("tickSize")) or 0.05, "circuit_low": lo_c, "circuit_high": hi_c,
        "volatility_annual": _num(p.get("cmAnnualVolatility")),
        "pe": _num(si.get("pdSymbolPe")), "sector_pe": _num(si.get("pdSectorPe")),
        "sector": (si.get("sector") or "").strip() or None, "industry": (si.get("basicIndustry") or "").strip() or None,
        "index": (si.get("index") or "").strip() or None, "indices": si.get("indexList") or [],
        "listing_date": (si.get("listingDate") or "")[:11] or None,
        "as_of": r.get("lastUpdateTime") or d.get("lastUpdateTime"),
        "source": source("NSE quote", PAGE_QUOTE % s),
    }


def parse_market_status(d: dict) -> dict:
    cm = next((x for x in d.get("marketState", []) if x.get("market") == "Capital Market"), {})
    return {"status": cm.get("marketStatus"), "message": cm.get("marketStatusMessage"),
            "trade_date": cm.get("tradeDate"), "nifty": cm.get("last"), "nifty_pct": cm.get("percentChange"),
            "source": source("NSE market status", BASE)}


def parse_indices(d: dict) -> dict:
    by = {x.get("index"): x for x in d.get("data", [])}
    out = []
    for name in WANTED_INDICES:
        x = by.get(name)
        if not x:
            continue
        out.append({"index": name, "last": _num(x.get("last")), "change_pct": _num(x.get("percentChange")),
                    "prev_close": _num(x.get("previousClose")), "year_high": _num(x.get("yearHigh")),
                    "year_low": _num(x.get("yearLow")), "pe": _num(x.get("pe")), "pb": _num(x.get("pb")),
                    "dy": _num(x.get("dy")), "advances": _num(x.get("advances")),
                    "declines": _num(x.get("declines")), "change_30d": _num(x.get("perChange30d")),
                    "change_365d": _num(x.get("perChange365d"))})
    return {"indices": out, "source": source("NSE live indices", PAGE_INDICES)}


def parse_movers(d: dict, kind: str, group: str) -> dict:
    rows = ((d.get(group) or {}).get("data")) or []
    return {"rows": [{"symbol": r.get("symbol"), "price": _num(r.get("ltp")), "change_pct": _num(r.get("perChange")),
                      "prev_close": _num(r.get("prev_price")), "turnover": r.get("turnover")} for r in rows[:15]],
            "source": source("NSE top %s" % ("gainers" if kind == "gainers" else "losers"), PAGE_MOVERS)}


def parse_holidays(d: dict) -> list[dict]:
    out = []
    for h in d.get("CM", []):
        try:
            out.append({"date": datetime.strptime(h["tradingDate"], "%d-%b-%Y").strftime("%Y-%m-%d"),
                        "name": h.get("description")})
        except (KeyError, ValueError):
            continue
    return out


def parse_symbol_changes(text: str) -> dict[str, tuple[str, str, str]]:
    out = {}
    for row in csv.reader(io.StringIO(text)):
        if len(row) >= 4 and row[1].strip() and row[2].strip():
            out[row[1].strip().upper()] = (row[2].strip().upper(), row[0].strip(), row[3].strip())
    return out


def parse_constituents(text: str, name: str, url: str) -> dict:
    rows = []
    for r in csv.DictReader(io.StringIO(text.lstrip("﻿"))):
        sym = (r.get("Symbol") or "").strip().upper()
        if SYMBOL_RE.match(sym):
            rows.append({"symbol": sym, "name": (r.get("Company Name") or "").strip(),
                         "industry": (r.get("Industry") or "").strip(), "isin": (r.get("ISIN Code") or "").strip()})
    return {"index": name, "rows": rows, "source": source(f"{name} constituents (NSE Indices)", url)}


# ---------------------------------------------------------------------- Phase 3 parsers (dalal nse.py)

def _now_ist() -> datetime:
    from app.core.market_hours import now_ist
    return now_ist()


def _dmy(d: datetime) -> str:
    return d.strftime("%d-%m-%Y")


def parse_fii_dii(d: Any) -> dict:
    rows = []
    for r in d or []:
        rows.append({"category": "FII/FPI" if "FII" in str(r.get("category")) else r.get("category"),
                     "date": r.get("date"), "buy_cr": _num(r.get("buyValue")),
                     "sell_cr": _num(r.get("sellValue")), "net_cr": _num(r.get("netValue"))})
    return {"rows": rows, "unit": "Rs crore, cash market (NSE + BSE + MSEI, provisional)",
            "source": source("NSE FII/DII trading activity", PAGE_FIIDII)}


def parse_deals_today(d: dict) -> dict:
    def rows(key: str, kind: str) -> list[dict]:
        return [{"kind": kind, "date": r.get("date"), "symbol": r.get("symbol"), "name": r.get("name"),
                 "client": r.get("clientName"), "side": (r.get("buySell") or "").upper(),
                 "qty": _num(r.get("qty")), "price": _num(r.get("watp"))} for r in d.get(key) or []]
    return {"as_of": d.get("as_on_date"), "rows": rows("BULK_DEALS_DATA", "bulk") + rows("BLOCK_DEALS_DATA", "block"),
            "source": source("NSE bulk & block deals", PAGE_DEALS)}


def parse_deals_history(d: dict, kind: str = "bulk") -> dict:
    out = []
    for r in d.get("data") or []:
        out.append({"kind": kind, "date": r.get("BD_DT_DATE"), "symbol": r.get("BD_SYMBOL"),
                    "name": r.get("BD_SCRIP_NAME"), "client": r.get("BD_CLIENT_NAME"),
                    "side": (r.get("BD_BUY_SELL") or "").upper(), "qty": _num(r.get("BD_QTY_TRD")),
                    "price": _num(r.get("BD_TP_WATP"))})
    return {"rows": out, "source": source("NSE bulk & block deals (history)", PAGE_DEALS)}


def parse_events(d: Any) -> dict:
    return {"rows": [{"symbol": e.get("symbol"), "company": e.get("company"), "purpose": e.get("purpose"),
                      "detail": e.get("bm_desc"), "date": e.get("date")} for e in d or []],
            "source": source("NSE event calendar (board meetings)", PAGE_EVENTS)}


def parse_announcements(d: Any) -> list[dict]:
    from app.core.market_hours import IST
    out = []
    for a in d or []:
        t = None
        try:
            t = datetime.strptime(a.get("an_dt") or a.get("sort_date") or "", "%d-%b-%Y %H:%M:%S").replace(
                tzinfo=IST).isoformat()
        except ValueError:
            pass
        out.append({"time": t, "symbol": a.get("symbol"), "title": a.get("desc"),
                    "summary": a.get("attchmntText"), "link": a.get("attchmntFile") or PAGE_ANN,
                    "source": "NSE filing"})
    return out


def _ipo_row(r: dict, status: str) -> dict:
    return {"status": status, "symbol": r.get("symbol"), "company": r.get("companyName") or r.get("company"),
            "type": r.get("securityType") or r.get("series"), "open": r.get("issueStartDate") or r.get("ipoStartDate"),
            "close": r.get("issueEndDate") or r.get("ipoEndDate"),
            "price_range": r.get("issuePrice") if status != "listed" else r.get("priceRange"),
            "issue_price": _num(r.get("issuePrice")) if status == "listed" else None,
            "listing_date": r.get("listingDate"), "subscribed_x": _num(r.get("noOfTime")),
            "issue_size": r.get("issueSize")}


def parse_ipos(cur: Any, up: Any, past: Any) -> dict:
    rows = [_ipo_row(r, "open") for r in cur or []] + [_ipo_row(r, "upcoming") for r in up or []]
    listed = []
    for r in past or []:
        row = _ipo_row(r, "listed")
        try:
            row["_ld"] = datetime.strptime(row["listing_date"] or "", "%d-%b-%Y")
        except ValueError:
            continue
        try:   # NSE's past-issues list also carries rights issues / re-listings: an IPO lists within days of closing
            if (row["_ld"] - datetime.strptime(row["close"] or "", "%d-%b-%Y")).days > 30:
                continue
        except ValueError:
            pass
        listed.append(row)
    listed.sort(key=lambda x: x["_ld"], reverse=True)
    for r in listed:
        r.pop("_ld", None)
    return {"open_upcoming": rows, "listed": listed[:60],
            "source": source("NSE IPOs (current, upcoming, past)", PAGE_IPO)}


def parse_ipo_subscription(d: dict) -> dict:
    rows = []
    for r in (d.get("dataList") or [])[1:]:
        rows.append({"category": r.get("category"), "times": _num(r.get("noOfTotalMeant")),
                     "offered": _num(r.get("noOfShareOffered")), "bid": _num(r.get("noOfSharesBid"))})
    return {"rows": rows, "source": source("NSE IPO bid details", PAGE_IPO)}


# ---------------------------------------------------------------------- Phase 3 parsers (market-lab sx/)

def parse_all_indices(d: dict) -> dict[str, dict]:
    out = {}
    for r in d.get("data") or []:
        f = lambda k: _num(r.get(k))  # noqa: E731
        last, wk = f("last"), f("oneWeekAgoVal")
        out[r["index"]] = {"name": r["index"], "last": last, "pct": f("percentChange"), "chg": f("variation"),
                           "prev": f("previousClose"),
                           "w1": round((last / wk - 1) * 100, 2) if last and wk else None, "m1": f("perChange30d"),
                           "y1": f("perChange365d"), "pe": f("pe"), "adv": f("advances"), "dec": f("declines"),
                           "high52": f("yearHigh"), "low52": f("yearLow"), "open": f("open")}
    return out


def parse_index_watch(d: dict) -> dict[str, dict]:
    rows = ((d or {}).get("data") or {}).get("data") or []
    return {r["symbol"]: {"sym": r["symbol"], "ltp": r.get("lastPrice"), "pct": r.get("pChange"), "prev": r.get("previousClose"),
                          "open": r.get("open"), "high": r.get("dayHigh"), "low": r.get("dayLow"),
                          "volume": r.get("totalTradedVolume") or 0,
                          "value_cr": round((r.get("totalTradedValue") or 0) / 1e7, 2), "ffmc": r.get("ffmc") or 0,
                          "high52": r.get("yearHigh"), "low52": r.get("yearLow"),
                          "name": (r.get("companyName") or r["symbol"]).title()}
            for r in rows if r.get("series") == "EQ"}


def parse_oi_spurts(d: dict) -> dict:
    """NSE OI Spurts, underlyings: open interest (contracts, across the underlying's futures and options) now and
    at the previous close, plus futures / options notional value and the underlying's price."""
    rows = {}
    for r in (d or {}).get("data") or []:
        sym = r.get("symbol")
        oi, prev = _num(r.get("latestOI")), _num(r.get("prevOI"))
        if not sym or oi is None or prev is None:
            continue
        rows[sym] = {"sym": sym, "oi": oi, "prev_oi": prev, "oi_chg": oi - prev,
                     "oi_pct": round((oi / prev - 1) * 100, 2) if prev else None, "volume": _num(r.get("volume")),
                     "fut_value_cr": round((_num(r.get("futValue")) or 0) / 1e7, 2),
                     "opt_value_cr": round((_num(r.get("optValue")) or 0) / 1e7, 2),
                     "premium_cr": round((_num(r.get("premValue")) or 0) / 1e7, 2), "underlying": _num(r.get("underlyingValue"))}
    return {"rows": rows, "as_of": (d or {}).get("timestamp"), "date": (d or {}).get("currTradingDate"),
            "prev_date": (d or {}).get("prevTradingDate"),
            "source": source("NSE OI Spurts (underlyings)", PAGE_OI_SPURTS,
                             "open interest across each underlying's futures and options, vs the previous trading day")}


def parse_classification(d: dict) -> dict:
    e = d["equityResponse"][0]
    si, ti, pi, md = e.get("secInfo") or {}, e.get("tradeInfo") or {}, e.get("priceInfo") or {}, e.get("metaData") or {}
    return {"macro": si.get("macro"), "sector": si.get("sector"), "industry": si.get("industryInfo") or si.get("industry"),
            "basic": si.get("basicIndustry"), "index": si.get("index"), "pe": _num(si.get("pdSymbolPe")),
            "sector_pe": _num(si.get("pdSectorPe")), "mcap": ti.get("totalMarketCap"), "ffmc": ti.get("ffmc"),
            "delivery": _num(ti.get("deliveryToTradedQuantity")), "volume": ti.get("totalTradedVolume"),
            "high52": pi.get("yearHigh"), "low52": pi.get("yearLow"), "name": md.get("companyName"),
            "ltp": md.get("lastPrice") or ti.get("lastPrice"), "pct": md.get("pChange"), "fetched": time.time()}


_nse: NseClient | None = None
_nse_lock = threading.Lock()


def nse() -> NseClient:
    global _nse
    with _nse_lock:
        if _nse is None:
            _nse = NseClient()
        return _nse
