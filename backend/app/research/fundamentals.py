"""Fundamentals service: market-intelligence-terminal ``routes_analytics.py`` (fundamentals section),
on the platform's database, universe, jobs and scheduler.

What it does (all from MIT, unchanged rules):
- ``report``: imported (licensed) data always wins; otherwise Yahoo fundamentals are fetched
  automatically (unofficial, cached 24 h). Official XBRL filings are merged over both. Then the
  /100 score with weights, strategy fits, red flags, score history and the Business Analysis
  report card (EN/Hinglish).
- Importers: JSON payload, Screener.in Excel export (upload, or saved to the Downloads folder),
  NSE/BSE XBRL filing (upload, or automatically from NSE's Integrated Filing feed), business
  description.
- ``summary``: MIT's 10-question stock summary (EN/Hinglish).

Changes from the original, each for a platform reason:
- Storage: MIT's SQLite ``fundamentals`` / ``score_history`` tables and ``official:{symbol}`` /
  ``score_weights`` / ``nse_feed_*`` / ``screener_watch`` settings live in the platform DB
  (tables ``fundamentals``, ``official_filings``, ``score_history``; scope ``research`` settings).
- Stocks: MIT knew ~50 seeded instruments with a hand-set sector. The platform covers every NSE and
  BSE stock, so the sector and peers come from NSE's classification (the Sector Map's Nifty 500
  list when built), and banks / NBFCs / insurers outside MIT's hard-coded lists are recognised
  from NSE's basic industry (otherwise they would be scored with the industrial rules).
- The environment switches ``MIT_AUTO_FUNDAMENTALS``, ``MIT_NSE_FEED``, ``MIT_SCREENER_WATCH`` and
  ``MIT_IMPORT_DIR`` are platform settings (``UTP_AUTO_FUNDAMENTALS`` ...).
- The background loops are scheduler tasks; "results filed" alerts join the unified alerts (Phase 7).
- MIT's fictional DEMOCO fixture is used by the tests only (the platform universe has no DEMOCO).
"""
from __future__ import annotations

import asyncio
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.core import settings_store
from app.core.config import get_settings
from app.core.errors import AppError, Conflict, NotFound
from app.core.logging import get_logger
from app.db.base import session_scope
from app.db.domain_models import FundamentalsRecord, OfficialFilings, ScoreHistory
from app.fundamentals import official as official_mod
from app.fundamentals import screener_export
from app.fundamentals import service as fservice
from app.fundamentals import xbrl as xbrl_mod
from app.fundamentals.nse_feed import NseFeedWatcher, match_company
from app.fundamentals.yahoo_fund import sector_type as mit_sector_type
from app.market_data import universe
from app.market_data.models import Candles, ProviderError

from . import summary as summary_mod

log = get_logger("app.research")
SCOPE = "research"
AUTO_TTL = 24 * 3600
MAX_FILE_BYTES = 25 * 1024 * 1024
NSE_POLL_SECONDS = 15 * 60
DEFAULT_WEIGHTS = {"business_quality": 20, "financial_strength": 20, "growth_consistency": 15,
                   "cash_flow_quality": 15, "valuation": 15, "risk_governance": 15}

# NSE basic industry -> MIT sector type (banks, NBFCs and insurers are scored with their own rules)
BASIC_TYPE = {"private sector bank": "bank", "public sector bank": "bank", "other bank": "bank",
              "non banking financial company (nbfc)": "nbfc", "housing finance company": "nbfc",
              "microfinance institutions": "nbfc", "financial institution": "nbfc",
              "life insurance": "insurance", "general insurance": "insurance"}

_fund_locks: dict[str, asyncio.Lock] = {}
_yahoo: Any = None
_watcher: NseFeedWatcher | None = None


# ---------------------------------------------------------------------- instruments
def _classification(symbol: str) -> dict:
    """NSE classification: the Sector Map's stored copy (Nifty 500) or NSE (cached 1 h)."""
    from app.markets import sectors
    c = sectors.U["cls"].get(symbol)
    if c:
        return c
    from app.market_data.nse import nse
    try:
        return nse().classification(symbol)
    except Exception as e:  # noqa: BLE001 - classification is optional context
        log.info("NSE classification for %s unavailable: %s", symbol, e)
        return {}


def instrument(symbol: str, with_sector: bool = True) -> dict:
    """MIT ``instrument()``: the stock or index, or 404."""
    s = str(symbol or "").strip().upper()
    if s in universe.INDEX_SYMBOLS:
        name = next(n for k, n, _ in universe.INDICES if k == s)
        return {"symbol": s, "name": name, "kind": "index", "exchange": "NSE", "sector": "", "basic": ""}
    r = universe.lookup(s)
    if not r:
        raise NotFound(f"Unknown symbol {symbol}")
    key = r["key"]
    out = {"symbol": key, "name": r["name"] or key, "kind": "equity",
           "exchange": "NSE" if r.get("nse") and not key.startswith("BSE:") else "BSE", "sector": "", "basic": ""}
    if with_sector and out["exchange"] == "NSE":
        c = _classification(key)
        out.update(sector=c.get("sector") or c.get("macro") or "", basic=c.get("basic") or "")
    return out


def sector_type(symbol: str, basic: str = "") -> str:
    t = BASIC_TYPE.get((basic or "").strip().lower())
    return t or mit_sector_type(symbol)


def peers_for(inst: dict, n: int = 8) -> list[str]:
    from app.markets import sectors
    cls = sectors.U["cls"]
    if not inst.get("sector") or not cls:
        return []
    same = [(k, v) for k, v in cls.items() if v.get("sector") == inst["sector"] and k != inst["symbol"]]
    same.sort(key=lambda kv: -(kv[1].get("mcap") or 0))
    return [k for k, _ in same[:n]]


# ---------------------------------------------------------------------- storage (MIT db.py)
def load_record(symbol: str) -> tuple[dict, str] | None:
    with session_scope() as db:
        r = db.get(FundamentalsRecord, symbol)
        return (r.payload, r.imported_at) if r else None


def save_record(symbol: str, payload: dict, note: str = "") -> None:
    with session_scope() as db:
        r = db.get(FundamentalsRecord, symbol)
        now = datetime.now(timezone.utc).isoformat()
        if r is None:
            db.add(FundamentalsRecord(symbol=symbol, payload=payload, imported_at=now, note=note[:255]))
        else:
            r.payload, r.imported_at, r.note = payload, now, note[:255]


def get_official(symbol: str) -> dict | None:
    with session_scope() as db:
        r = db.get(OfficialFilings, symbol)
        return r.store if r else None


def set_official(symbol: str, store: dict | None) -> None:
    with session_scope() as db:
        r = db.get(OfficialFilings, symbol)
        if store is None:
            if r is not None:
                db.delete(r)
        elif r is None:
            db.add(OfficialFilings(symbol=symbol, store=store))
        else:
            r.store = store


def save_score(symbol: str, as_of: str, score: float | None, conf: float, breakdown: dict) -> None:
    with session_scope() as db:
        r = db.get(ScoreHistory, (symbol, as_of))
        if r is None:
            db.add(ScoreHistory(symbol=symbol, as_of=as_of, score=score, confidence=conf, breakdown=breakdown))
        else:
            r.score, r.confidence, r.breakdown = score, conf, breakdown


def score_history(symbol: str) -> list[dict]:
    with session_scope() as db:
        rows = db.scalars(select(ScoreHistory).where(ScoreHistory.symbol == symbol).order_by(ScoreHistory.as_of))
        return [{"as_of": r.as_of, "score": r.score, "confidence": r.confidence} for r in rows]


def _setting(key: str, default: Any = None) -> Any:
    with session_scope() as db:
        return settings_store.get_value(db, SCOPE, key, default)


def _set_setting(key: str, value: Any) -> None:
    with session_scope() as db:
        settings_store.set_value(db, SCOPE, key, value)


def get_weights() -> dict:
    return _setting("score_weights") or dict(DEFAULT_WEIGHTS)


def set_weights(w: dict) -> dict:
    vals = {k: float(w.get(k, 0)) for k in DEFAULT_WEIGHTS}
    if any(v < 0 for v in vals.values()) or sum(vals.values()) <= 0:
        raise AppError("weights must be non-negative and not all zero", code="validation_error", status=400)
    _set_setting("score_weights", vals)
    return vals


# ---------------------------------------------------------------------- load or fetch (MIT)
def _age_seconds(iso: str) -> float:
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(iso)).total_seconds()
    except ValueError:
        return float("inf")


def _fresh(rec: tuple[dict, str] | None) -> bool:
    return bool(rec) and (not rec[0].get("auto_source") or _age_seconds(rec[1]) < AUTO_TTL)


def yahoo_client() -> Any:
    global _yahoo
    if _yahoo is None:
        from .yahoo_compat import PlatformYahooFundamentals
        _yahoo = PlatformYahooFundamentals()
    return _yahoo


async def load_or_fetch(symbol: str, inst: dict | None = None) -> tuple[dict, str] | None:
    """Imported (licensed) data always wins. Otherwise auto-fetch from Yahoo (unofficial), cached 24 h."""
    inst = inst or await asyncio.to_thread(instrument, symbol)
    rec = load_record(symbol)
    if inst["kind"] != "equity" or inst["exchange"] != "NSE" or not get_settings().auto_fundamentals:
        return rec
    if _fresh(rec):
        return rec
    async with _fund_locks.setdefault(symbol, asyncio.Lock()):
        rec = load_record(symbol)  # another request may have just fetched it
        if _fresh(rec):
            return rec
        try:
            payload = await asyncio.to_thread(yahoo_client().build, symbol, inst["name"], inst["sector"], peers_for(inst))
        except Exception as e:  # noqa: BLE001 - network/format problems: keep any older copy
            log.warning("auto fundamentals for %s failed: %s", symbol, e)
            return rec
        if payload:
            from .yahoo_compat import fill_valuation_from_nse
            payload["sector_type"] = sector_type(symbol, inst.get("basic", ""))
            payload = fill_valuation_from_nse(payload, await asyncio.to_thread(_classification, symbol))
        if payload and not fservice.validate(payload):
            save_record(symbol, payload, "auto: yahoo (unofficial)")
            return load_record(symbol)
        return rec


def roll_valuation_forward(payload: dict, daily: Candles | None) -> dict:
    """Auto-fetched P/E and P/B are dated (Yahoo updates them ~weekly). Earnings and book value don't change
    between reports, so scale both by the price move since that date. Only with real prices, never DEMO."""
    v = payload.get("valuation") or {}
    if not (payload.get("auto_source") or payload.get("roll_valuation")) or daily is None or daily.mode == "demo" \
            or not v.get("as_of") or len(daily) < 2:
        return payload
    try:
        ts0 = datetime.fromisoformat(v["as_of"]).timestamp()
    except ValueError:
        return payload
    idx = [i for i, t in enumerate(daily.t) if t <= ts0 + 86400]
    if not idx:
        return payload
    then, now = float(daily.c[idx[-1]]), float(daily.c[-1])
    if then <= 0:
        return payload
    k = now / then
    v2 = dict(v, as_of=date.today().isoformat(), rolled_from=v["as_of"], price_change_factor=round(k, 4))
    for key in ("pe", "pb"):
        if v.get(key):
            v2[key] = v[key] * k
    if v.get("dividend_yield_pct"):
        v2["dividend_yield_pct"] = v["dividend_yield_pct"] / k
    return {**payload, "valuation": v2}


async def _daily(symbol: str, n: int = 300) -> Candles | None:
    from app.market_data.bars import get_candles
    try:
        c = await get_candles(symbol, "1d", n)
        return c if len(c) else None
    except ProviderError:
        return None


async def report(symbol: str, weights: dict | None = None) -> dict:
    inst = await asyncio.to_thread(instrument, symbol)
    symbol = inst["symbol"]
    weights = weights if weights is not None else _setting("score_weights")
    rec = await load_or_fetch(symbol, inst)
    official = get_official(symbol)
    if rec is None and not official:
        return {"available": False, "symbol": symbol,
                "reason": f"No fundamentals found for {symbol} (none imported, and the free source returned nothing).",
                "score": {"score": None, "reason": "no data", "components": []}, "red_flags": [], "strategies": []}
    payload, imported_at = rec if rec else (None, "")
    if official:
        payload = official_mod.apply(payload, official, symbol, inst["name"], inst["sector"],
                                     sector_type(symbol, inst.get("basic", "")))
        imported_at = max([imported_at] + [f["imported_at"] for f in official.get("filings", [])])
    daily = await _daily(symbol)
    payload = roll_valuation_forward(payload, daily)
    bench = await _daily("NIFTY 50")
    rep = await asyncio.to_thread(fservice.build, payload, imported_at, daily, bench, weights)
    if rep["score"]["score"] is not None:
        save_score(symbol, imported_at[:10], rep["score"]["score"], rep["score"]["confidence"],
                   {c["name"]: c["points"] for c in rep["score"]["components"]})
    rep["stored_score_history"] = score_history(symbol)
    rep["symbol"] = symbol
    return rep


# ---------------------------------------------------------------------- importers
def import_json(payload: dict) -> dict:
    errs = fservice.validate(payload)
    if errs:
        raise AppError("The fundamentals file is not valid: " + "; ".join(errs[:5]), code="validation_error", status=400,
                       details={"errors": errs})
    inst = instrument(payload["symbol"], with_sector=False)
    save_record(inst["symbol"], payload, "user import")
    return {"ok": True, "symbol": inst["symbol"], "periods": len(payload["annual"])}


def import_xbrl(symbol: str, body: bytes, filename: str, force: bool = False) -> dict:
    """Import one official XBRL file (financial results or shareholding pattern) downloaded from NSE/BSE."""
    inst = instrument(symbol, with_sector=False)
    if not body or len(body) > MAX_FILE_BYTES:
        raise AppError("empty file or larger than 25 MB", code="validation_error", status=400)
    try:
        parsed = xbrl_mod.parse(body)
    except Exception as e:  # noqa: BLE001 - any parser error is the file's problem
        raise AppError(f"Could not read {filename} as an XBRL filing: {e}", code="validation_error", status=422) from e
    if not parsed["periods"] and not parsed["shareholding"]:
        raise AppError(f"{filename}: no recognisable financial-results or shareholding figures found "
                       f"({parsed['unmatched_numeric_elements']} numeric elements not recognised).", code="validation_error", status=422)
    file_sym = (parsed["company"].get("symbol") or "").upper()
    sym = inst["symbol"]
    if file_sym and file_sym != sym.split(":")[-1] and not force:
        raise Conflict(f"This filing is for {file_sym}, not {sym}. Open {file_sym} to import it.")
    store, summary = official_mod.add_filing(get_official(sym), parsed, filename)
    set_official(sym, store)
    return {"ok": True, "symbol": sym, "filename": filename, "company_in_file": parsed["company"], **summary,
            "extracted": parsed["periods"], "shareholding": parsed["shareholding"],
            "matched_elements": parsed["matched_elements"], "unmatched_numeric_elements": parsed["unmatched_numeric_elements"]}


def set_description(symbol: str, text: str, src: str = "Annual report") -> dict:
    sym = instrument(symbol, with_sector=False)["symbol"]
    if not text.strip():
        raise AppError("description is empty", code="validation_error", status=400)
    store = get_official(sym) or official_mod.empty()
    store["description"] = {"text": text.strip()[:5000], "source": src.strip()[:200] or "Annual report",
                            "date": date.today().isoformat()}
    set_official(sym, store)
    return {"ok": True}


def official_view(symbol: str) -> dict:
    sym = instrument(symbol, with_sector=False)["symbol"]
    store = get_official(sym) or official_mod.empty()
    return {"filings": store["filings"], "periods": sorted(store["rows"]), "shareholding": sorted(store["shareholding"]),
            "description": store.get("description")}


def delete_official(symbol: str) -> dict:
    set_official(instrument(symbol, with_sector=False)["symbol"], None)
    return {"ok": True}


def _nse_names() -> dict[str, str]:
    u = universe.load()
    return {k: r["name"] for k, r in u["recs"].items() if r.get("nse") and not k.startswith("BSE:") and r.get("name")}


# ---------------------------------------------------------------------- NSE filings feed (MIT nse_watch_loop)
RESULT_LISTENERS: list = []   # fn(symbol, summary, url) after the feed imports new official results


def run_nse_poll(job: Any = None) -> dict:
    """One pass over NSE's Integrated Filing - Financials feed."""
    global _watcher
    _watcher = _watcher or NseFeedWatcher()
    status = _setting("nse_feed_status") or {"events": []}
    seen = set(_setting("nse_feed_seen") or [])
    names = _nse_names()
    new_items = matched = 0
    try:
        items = _watcher.fetch_items()
        for it in items:
            if not it["link"] or it["link"] in seen:
                continue
            seen.add(it["link"])
            new_items += 1
            sym = match_company(it["company"], names)
            if not sym:
                continue
            ev = {"time": time.time(), "symbol": sym, "company": it["company"], "published": it["published"],
                  "url": it["link"], "kind": it["description"][:120]}
            try:
                parsed = xbrl_mod.parse(_watcher.download(it["link"]))
                fsym = (parsed["company"].get("symbol") or "").upper()
                if fsym and fsym != sym:
                    ev.update(result="skipped", detail=f"filing is for {fsym}, not {sym}")
                elif not parsed["periods"] and not parsed["shareholding"]:
                    ev.update(result="skipped", detail="no recognisable figures in filing")
                else:
                    store, summary = official_mod.add_filing(get_official(sym), parsed, it["link"].rsplit("/", 1)[-1],
                                                             url=it["link"], origin="NSE feed (automatic)")
                    set_official(sym, store)
                    matched += 1
                    ev.update(result="imported", periods=summary["periods_added"],
                              consolidated=parsed["company"].get("consolidated"))
                    for fn in RESULT_LISTENERS:   # Phase 7: "new results" alerts (MIT check_results)
                        fn(sym, f"Official results filed on NSE ({it['published']}).", it["link"])
            except Exception as e:  # noqa: BLE001 - one bad filing must not stop the pass
                ev.update(result="error", detail=str(e)[:200])
            status["events"] = ([ev] + status.get("events", []))[:30]
        status.update(last_poll=time.time(), last_error=None, feed_items=len(items))
    except Exception as e:  # noqa: BLE001
        status.update(last_poll=time.time(), last_error=str(e)[:200])
        log.warning("NSE feed poll failed: %s", e)
    status.update(new_items_last_poll=new_items, imported_last_poll=matched)
    _set_setting("nse_feed_seen", list(seen)[-3000:])
    _set_setting("nse_feed_status", status)
    return status


def scheduled_nse_poll() -> None:
    if get_settings().nse_filings_feed and not get_settings().is_test:
        run_nse_poll()


def nse_feed_status() -> dict:
    st = _setting("nse_feed_status") or {"events": []}
    return {"enabled": get_settings().nse_filings_feed, "interval_minutes": NSE_POLL_SECONDS // 60, **st}


# ---------------------------------------------------------------------- Screener.in Excel exports (MIT)
def import_screener_bytes(data: bytes, symbol: str | None, filename: str, exported_on: str | None = None) -> dict:
    sheet = screener_export.read_data_sheet(data)
    file_sym = match_company(sheet.get("company") or "", _nse_names())
    if symbol and file_sym and file_sym != symbol:
        raise Conflict(f"This export is for {sheet.get('company')} ({file_sym}), not {symbol}.")
    sym = symbol or file_sym
    if not sym:
        raise AppError(f"Could not match company '{sheet.get('company')}' to a stock in the app.", code="validation_error", status=422)
    inst = instrument(sym)
    payload = screener_export.build_payload(sheet, inst["symbol"], inst["name"], inst["sector"],
                                            sector_type(inst["symbol"], inst.get("basic", "")), exported_on)
    prev = load_record(inst["symbol"])
    if prev and prev[0].get("valuation"):  # keep currency-free extras Screener's sheet lacks (EV/EBITDA, sector P/E, peers)
        pv = prev[0]["valuation"]
        for k in ("ev_ebitda", "sector_pe_median"):
            if payload["valuation"].get(k) is None and pv.get(k) is not None:
                payload["valuation"][k] = pv[k]
        payload["peers"] = prev[0].get("peers", [])
    save_record(inst["symbol"], payload, f"screener export: {filename}"[:255])
    years = [a["period_end"] for a in payload["annual"]]
    return {"ok": True, "symbol": inst["symbol"], "company_in_file": sheet.get("company"), "filename": filename,
            "years": years, "quarters": len(payload["quarterly"]),
            "latest": {k: payload["annual"][-1].get(k) for k in ("revenue", "net_profit", "eps", "equity", "total_debt", "cfo")},
            "valuation": {k: payload["valuation"].get(k) for k in ("pe", "pb", "pe_5y_median", "dividend_yield_pct")}}


def import_screener(symbol: str, data: bytes, filename: str) -> dict:
    sym = instrument(symbol, with_sector=False)["symbol"]
    if not data or len(data) > MAX_FILE_BYTES:
        raise AppError("empty file or larger than 25 MB", code="validation_error", status=400)
    try:
        return import_screener_bytes(data, sym, filename)
    except AppError:
        raise
    except Exception as e:  # noqa: BLE001
        raise AppError(f"Could not read this as a Screener export: {e}", code="validation_error", status=422) from e


def scan_downloads(folder: Path | None = None) -> dict:
    """Import new Screener exports (.xlsx with a 'Data Sheet' tab) saved to the import folder."""
    folder = folder or get_settings().screener_import_dir
    status = _setting("screener_watch") or {"events": [], "done": {}}
    done = status.get("done", {})
    if not folder.is_dir():
        status["last_error"] = f"{folder} not found"
        _set_setting("screener_watch", status)
        return status
    cutoff = time.time() - 14 * 86400
    for f in sorted(folder.glob("*.xlsx"), key=lambda p: p.stat().st_mtime):
        try:
            st = f.stat()
        except OSError:
            continue
        key = f"{f.name}|{int(st.st_mtime)}"
        if st.st_mtime < cutoff or key in done or st.st_size > MAX_FILE_BYTES or f.name.startswith("~$"):
            continue
        done[key] = time.time()
        try:
            data = f.read_bytes()
            if b"Data Sheet" not in data and b"xl/worksheets" not in data:
                continue
            r = import_screener_bytes(data, None, f.name, date.fromtimestamp(st.st_mtime).isoformat())
            ev = {"time": time.time(), "file": f.name, "result": "imported", "symbol": r["symbol"], "years": len(r["years"])}
        except AppError as e:
            ev = {"time": time.time(), "file": f.name, "result": "skipped", "detail": e.message[:200]}
        except ValueError as e:  # not a Screener export: ignore quietly
            if "Data Sheet" in str(e):
                continue
            ev = {"time": time.time(), "file": f.name, "result": "error", "detail": str(e)[:200]}
        except Exception as e:  # noqa: BLE001
            ev = {"time": time.time(), "file": f.name, "result": "error", "detail": str(e)[:200]}
        status["events"] = ([ev] + status.get("events", []))[:30]
    status.update(done=dict(list(done.items())[-500:]), last_scan=time.time(), folder=str(folder), last_error=None)
    _set_setting("screener_watch", status)
    return status


def scheduled_scan() -> None:
    s = get_settings()
    if s.screener_watch and not s.is_test:
        scan_downloads()


def screener_watch_status() -> dict:
    st = dict(_setting("screener_watch") or {"events": []})
    st.pop("done", None)
    return {"enabled": get_settings().screener_watch, "folder": str(get_settings().screener_import_dir), **st}


# ---------------------------------------------------------------------- 10-question summary (MIT /api/summary)
async def summary(symbol: str, lang: str = "hinglish") -> dict:
    from app.analytics import service as an
    from app.market_data.registry import REGISTRY
    from app.news import service as news
    inst = await asyncio.to_thread(instrument, symbol)
    fund = await report(inst["symbol"]) if inst["kind"] == "equity" else None
    try:
        m = await an.mtf(inst["symbol"])
    except ProviderError:
        m = None
    try:
        n = (await news.news_for(inst["symbol"]))["items"]
    except Exception as e:  # noqa: BLE001 - news is one of ten answers
        log.info("news for summary %s failed: %s", symbol, e)
        n = []
    mode = getattr(REGISTRY.get(), "mode", "delayed")
    return summary_mod.build(inst["symbol"], inst["name"], inst["kind"], fund, m, n, lang, mode)
