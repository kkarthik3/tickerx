"""The live list of every stock on NSE and BSE, plus the index list.

Ported from dalal-street-dashboard ``core/universe.py`` (parsers and NSE↔BSE matching unchanged):
  - Zerodha Kite's public daily instrument dumps https://api.kite.trade/instruments/NSE and /BSE
  - NSE's own equity lists (EQUITY_L.csv mainboard, SME_EQUITY_L.csv Emerge) for ISIN, series,
    listing date.
A company listed on both exchanges is one record with both listings. Matching is by trading
symbol, then by normalised company name (Kite's BSE dump has no ISIN), so the both/NSE-only/
BSE-only counts are close but not exact. The merged list is cached on disk once per IST day.

The index list and sector map come from market-intelligence-terminal ``universe.py``.
"""
from __future__ import annotations

import csv
import io
import json
import re
import threading
from pathlib import Path

from app.core.config import get_settings
from app.core.http import FetchError, http, source
from app.core.market_hours import now_ist

KITE_DUMP = "https://api.kite.trade/instruments/%s"
NSE_EQ = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
NSE_SME = "https://nsearchives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv"
PAGE_KITE = "https://kite.trade/docs/connect/v3/market-quotes/#instruments"
PAGE_NSE_LIST = "https://www.nseindia.com/market-data/securities-available-for-trading"

NSE_EQ_SUFFIX = {"BE", "BZ", "SM", "ST"}
ETF_RX = re.compile(r"\b(ETF|BEES|EXCHANGE TRADED|INDEX FUND|MUTUAL FUND|LIQUID|GILT|REIT|INVIT|FMP)\b|ETF$")
KEY_RX = re.compile(r"^(?:(NSE|BSE):)?([A-Z0-9][A-Z0-9&\-]{0,19})$")

INDICES: list[tuple[str, str, str]] = [
    ("NIFTY 50", "Nifty 50", "Broad"), ("NIFTY BANK", "Nifty Bank", "Sectoral"),
    ("SENSEX", "S&P BSE Sensex", "Broad"), ("NIFTY FIN SERVICE", "Nifty Financial Services", "Sectoral"),
    ("NIFTY IT", "Nifty IT", "Sectoral"), ("NIFTY AUTO", "Nifty Auto", "Sectoral"),
    ("NIFTY PHARMA", "Nifty Pharma", "Sectoral"), ("NIFTY FMCG", "Nifty FMCG", "Sectoral"),
    ("NIFTY METAL", "Nifty Metal", "Sectoral"), ("NIFTY REALTY", "Nifty Realty", "Sectoral"),
    ("NIFTY ENERGY", "Nifty Energy", "Sectoral"), ("NIFTY MIDCAP 100", "Nifty Midcap 100", "Broad"),
    ("NIFTY SMLCAP 100", "Nifty Smallcap 100", "Broad"), ("INDIA VIX", "India VIX", "Volatility"),
]
INDEX_SYMBOLS = {s for s, _, _ in INDICES}
SECTOR_INDEX_MAP = {
    "NIFTY BANK": ["Financial Services"], "NIFTY FIN SERVICE": ["Financial Services"],
    "NIFTY IT": ["Information Technology"], "NIFTY AUTO": ["Automobile"], "NIFTY PHARMA": ["Healthcare"],
    "NIFTY FMCG": ["FMCG"], "NIFTY METAL": ["Metals & Mining"], "NIFTY ENERGY": ["Oil Gas & Fuels", "Power"],
}

_lock = threading.Lock()
_U: dict = {}


def _norm_name(n: str | None) -> str:
    n = re.sub(r"[^A-Z0-9 ]", " ", (n or "").upper())
    n = re.sub(r"\b(LIMITED|LTD|L|THE|CO|COMPANY|CORPORATION|CORP|INDIA|IND)\b", " ", n)
    return re.sub(r"\s+", "", n)[:16]


def parse_kite_dump(text: str, exchange: str) -> list[dict]:
    """Kite instruments CSV → equity listings on that exchange."""
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        if r.get("instrument_type") != "EQ" or r.get("segment") != exchange:
            continue
        ts = (r.get("tradingsymbol") or "").strip().upper()
        name = (r.get("name") or "").strip()
        if exchange == "NSE":
            base, _, suf = ts.rpartition("-")
            if base and suf in NSE_EQ_SUFFIX:
                sym, series = base, suf
            elif "-" in ts:
                continue  # bonds, G-secs, T-bills (-N1, -SG, -GB…)
            else:
                sym, series = ts, "EQ"
        else:
            code = r.get("exchange_token") or ""
            if not code.startswith("5") or not name:  # 5xxxxx = BSE equity scrip codes
                continue
            sym, series = ts, None
        if not KEY_RX.match(sym):
            continue
        out.append({"symbol": sym, "kite_ts": ts, "name": name, "series": series,
                    "token": int(r.get("instrument_token") or 0), "code": r.get("exchange_token"),
                    "tick": float(r.get("tick_size") or 0.05) or 0.05, "etf": bool(ETF_RX.search(name.upper()))})
    return out


def parse_nse_list(text: str) -> dict[str, dict]:
    """NSE EQUITY_L / SME_EQUITY_L csv → {symbol: {name, isin, series, listed}}."""
    out = {}
    rd = csv.reader(io.StringIO(text.lstrip("﻿")))
    head = [h.strip().upper().replace(" ", "_") for h in next(rd, [])]
    ix = {h: i for i, h in enumerate(head)}
    for row in rd:
        if not row or len(row) < 3:
            continue

        def g(k: str) -> str:
            return row[ix[k]].strip() if k in ix and ix[k] < len(row) else ""
        s = g("SYMBOL").upper()
        if KEY_RX.match(s):
            out[s] = {"name": g("NAME_OF_COMPANY"), "isin": g("ISIN_NUMBER"), "series": g("SERIES"),
                      "listed": g("DATE_OF_LISTING")}
    return out


def build(nse_rows: list[dict], bse_rows: list[dict], nse_lists: dict | None = None) -> dict:
    """Merge NSE and BSE listings into one record per company keyed by the app symbol: the NSE
    symbol, else the BSE symbol, else ``BSE:<symbol>`` when that BSE symbol belongs to a
    different company than the NSE symbol of the same spelling."""
    nse_lists = nse_lists or {}
    recs: dict[str, dict] = {}
    by_name: dict[str, dict] = {}
    for r in nse_rows:
        info = nse_lists.get(r["symbol"]) or {}
        rec = {"key": r["symbol"], "symbol": r["symbol"], "name": info.get("name") or r["name"],
               "nse": r["kite_ts"], "nse_token": r["token"], "series": info.get("series") or r["series"],
               "isin": info.get("isin") or None, "listed": info.get("listed") or None,
               "bse": None, "bse_code": None, "bse_token": None, "etf": r["etf"], "tick": r["tick"]}
        recs[r["symbol"]] = rec
        by_name.setdefault(_norm_name(rec["name"]), rec)
        by_name.setdefault(_norm_name(r["name"]), rec)
    for r in bse_rows:
        nk = _norm_name(r["name"])
        same_sym = recs.get(r["symbol"])
        target = None
        if same_sym and same_sym["bse"] is None:
            a, b = _norm_name(same_sym["name"]), nk
            if a[:6] == b[:6] or a.startswith(b[:8]) or b.startswith(a[:8]) or by_name.get(nk) is same_sym:
                target = same_sym
        if target is None and nk and len(nk) >= 6:
            cand = by_name.get(nk)
            if cand is not None and cand["bse"] is None:
                target = cand
        if target is not None:
            target.update({"bse": r["kite_ts"], "bse_code": r["code"], "bse_token": r["token"]})
            continue
        key = r["symbol"] if r["symbol"] not in recs else "BSE:" + r["symbol"]
        if key in recs:
            continue
        recs[key] = {"key": key, "symbol": r["symbol"], "name": r["name"], "nse": None, "nse_token": None,
                     "series": None, "isin": None, "listed": None, "bse": r["kite_ts"], "bse_code": r["code"],
                     "bse_token": r["token"], "etf": r["etf"], "tick": r["tick"]}
    return {"recs": recs, "by_code": {r["bse_code"]: r for r in recs.values() if r["bse_code"]}}


def _cache_file() -> Path:
    return get_settings().data_dir / "cache" / "universe.json"


def _set(d: dict) -> None:
    _U.clear()
    _U.update(d)
    _U["by_code"] = {r["bse_code"]: r for r in d["recs"].values() if r.get("bse_code")}
    _U["by_isin"] = {r["isin"]: r for r in d["recs"].values() if r.get("isin")}


def set_universe(recs: dict, day: str | None = None, errors: list | None = None) -> None:
    """Install a universe directly (tests, offline import)."""
    with _lock:
        _set({"day": day or now_ist().strftime("%Y-%m-%d"), "recs": recs, "errors": errors or [],
              "fetched_at": now_ist().strftime("%Y-%m-%d %H:%M IST")})


def load(force: bool = False) -> dict:
    """The merged NSE + BSE list, refreshed once per IST day (disk-cached for fast starts)."""
    with _lock:
        today = now_ist().strftime("%Y-%m-%d")
        if _U.get("day") == today and not force:
            return _U
        cf = _cache_file()
        if cf.exists() and not force:
            try:
                d = json.loads(cf.read_text(encoding="utf-8"))
                if d.get("day") == today and d.get("recs"):
                    _set(d)
                    return _U
            except (OSError, ValueError):
                pass
        errs: list[str] = []
        nse_rows: list[dict] = []
        bse_rows: list[dict] = []
        try:
            nse_rows = parse_kite_dump(http().get_text(KITE_DUMP % "NSE", ttl=86400), "NSE")
        except FetchError as e:
            errs.append(f"Kite NSE list: {e}")
        try:
            bse_rows = parse_kite_dump(http().get_text(KITE_DUMP % "BSE", ttl=86400), "BSE")
        except FetchError as e:
            errs.append(f"Kite BSE list: {e}")
        lists: dict = {}
        from .nse import nse
        for url in (NSE_EQ, NSE_SME):
            try:
                lists.update(parse_nse_list(nse().text(url)))
            except FetchError as e:
                errs.append(f"NSE list: {e}")
        if not nse_rows and not bse_rows:
            if _U.get("recs"):
                return _U  # keep the previous list rather than nothing
            if cf.exists():  # a stale disk copy beats an empty universe
                try:
                    d = json.loads(cf.read_text(encoding="utf-8"))
                    if d.get("recs"):
                        d["errors"] = errs + [f"using cached list from {d.get('day')}"]
                        _set(d)
                        return _U
                except (OSError, ValueError):
                    pass
            raise FetchError("Could not load the NSE/BSE stock lists (%s)" % "; ".join(errs))
        b = build(nse_rows, bse_rows, lists)
        d = {"day": today, "recs": b["recs"], "errors": errs, "fetched_at": now_ist().strftime("%Y-%m-%d %H:%M IST")}
        _set(d)
        try:
            cf.parent.mkdir(parents=True, exist_ok=True)
            cf.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
        return _U


def loaded() -> bool:
    return bool(_U.get("recs"))


def lookup(text: str) -> dict | None:
    """'RELIANCE', 'NSE:RELIANCE', 'BSE:AMBALALSA', '500325' or an ISIN → record or None."""
    t = str(text or "").strip().upper()
    u = load()
    recs = u["recs"]
    if re.match(r"^IN[A-Z0-9]{10}$", t):
        return u["by_isin"].get(t)
    m = KEY_RX.match(t)
    if not m:
        return None
    ex, s = m.group(1), m.group(2)
    if ex == "BSE":
        r = recs.get("BSE:" + s) or recs.get(s)
        if r and r.get("bse") == s:
            return r
        return next((x for x in recs.values() if x.get("bse") == s), None)
    if ex is None and re.match(r"^\d{6}$", s):
        return u["by_code"].get(s)
    r = recs.get(s)
    if ex == "NSE" and r and not r.get("nse"):
        return None
    return r


def card(r: dict) -> dict:
    ex = [x for x, k in (("NSE", "nse"), ("BSE", "bse")) if r.get(k)]
    return {"key": r["key"], "symbol": r["symbol"], "name": r["name"], "exchanges": ex,
            "bse_code": r.get("bse_code"), "isin": r.get("isin"), "series": r.get("series"),
            "etf": r.get("etf"), "listed": r.get("listed"), "kind": "equity"}


def _index_cards(q: str) -> list[dict]:
    return [{"key": s, "symbol": s, "name": n, "exchanges": ["BSE" if s == "SENSEX" else "NSE"], "kind": "index",
             "group": g} for s, n, g in INDICES if q in s or q in n.upper()]


def search(q: str, limit: int = 20) -> list[dict]:
    """Symbol / company-name search over indices and both exchanges, best matches first."""
    q = str(q or "").strip().upper()
    if not q:
        return []
    out = _index_cards(q)[:5]
    u = load()
    words = [w for w in re.split(r"[^A-Z0-9&]+", q) if w]
    hits = []
    for r in u["recs"].values():
        s, n = r["symbol"], (r["name"] or "").upper()
        if s == q or r.get("bse_code") == q or r.get("isin") == q:
            score = 0.0
        elif s.startswith(q):
            score = 1 + len(s) / 100
        elif n.startswith(q):
            score = 2 + len(n) / 1000
        elif words and all(w in n or w in s for w in words):
            score = 3 + len(n) / 1000
        else:
            continue
        score += 0.5 if r.get("etf") else 0
        score += 0 if r.get("nse") and r.get("bse") else 0.2
        hits.append((score, r))
    hits.sort(key=lambda x: x[0])
    return (out + [card(r) for _, r in hits])[:limit]


def stats() -> dict:
    u = load()
    rs = list(u["recs"].values())
    stocks = [r for r in rs if not r.get("etf")]
    return {"nse": sum(1 for r in stocks if r["nse"]), "bse": sum(1 for r in stocks if r["bse"]),
            "both": sum(1 for r in stocks if r["nse"] and r["bse"]),
            "nse_only": sum(1 for r in stocks if r["nse"] and not r["bse"]),
            "bse_only": sum(1 for r in stocks if r["bse"] and not r["nse"]),
            "etfs": len(rs) - len(stocks), "indices": len(INDICES), "day": u.get("day"),
            "fetched_at": u.get("fetched_at"), "errors": u.get("errors") or [],
            "sources": [source("Zerodha Kite instrument list (NSE + BSE)", PAGE_KITE),
                        source("NSE securities available for trading", PAGE_NSE_LIST)]}


def listing(where: str = "all", q: str = "", offset: int = 0, limit: int = 50, etfs: bool = False) -> dict:
    u = load()
    rs = [r for r in u["recs"].values() if etfs or not r.get("etf")]
    if where == "both":
        rs = [r for r in rs if r["nse"] and r["bse"]]
    elif where == "nse_only":
        rs = [r for r in rs if r["nse"] and not r["bse"]]
    elif where == "bse_only":
        rs = [r for r in rs if r["bse"] and not r["nse"]]
    if q:
        qq = q.strip().upper()
        rs = [r for r in rs if qq in r["symbol"] or qq in (r["name"] or "").upper() or qq == r.get("bse_code")]
    rs.sort(key=lambda r: r["symbol"])
    return {"total": len(rs), "rows": [card(r) for r in rs[offset:offset + limit]], "offset": offset}


def refresh_job(job=None) -> dict:
    """Background job / scheduled task: rebuild today's universe."""
    if job is not None:
        job.progress(0, 1, "Downloading NSE and BSE instrument lists")
    load(force=True)
    s = stats()
    return {k: s[k] for k in ("nse", "bse", "both", "nse_only", "bse_only", "etfs", "fetched_at", "errors")}
