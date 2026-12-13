"""OI Flow (Phase 11): the build-up class of every F&O stock and index, live from NSE.

- **Open interest:** NSE "OI Spurts" (underlyings), one request for every F&O underlying. It gives OI now and at the
  previous trading day's close. NSE's figure covers all of the underlying's futures and options contracts (checked:
  RELIANCE's option OI across its three expiries plus its futures make up the total). Classic build-up reads use
  futures OI alone; NSE publishes futures-only OI for every stock only in the end-of-day F&O bhavcopy.
- **Price change:** NSE market-watch "SECURITIES IN F&O" for stocks, and NSE's index feed for the indices.
- **Class:** options-strategy-radar's own build-up rule (``options.radar.build_label``, unchanged), applied to each
  underlying instead of each strike. OI up with price up is long build-up, OI up with price down short build-up,
  OI down with price up short covering, and OI down with price down long unwinding. An OI change under 2% (or
  under 100 contracts) is "—", no clear build-up.
"""
from __future__ import annotations

from typing import Any

from app.core import market_hours
from app.core.http import source
from app.market_data.nse import PAGE_INDICES, nse
from app.markets.today import _POOL, safe
from app.options.radar import build_label

CLASSES = ["Long Buildup", "Short Buildup", "Short Covering", "Long Unwinding", "—"]
BULLISH = {"Long Buildup", "Short Covering"}
BEARISH = {"Short Buildup", "Long Unwinding"}
# NSE OI Spurts index symbols → NSE index names (price change). NIFTYFPI has no matching index in NSE's feed.
INDEX_NAMES = {"NIFTY": "NIFTY 50", "BANKNIFTY": "NIFTY BANK", "FINNIFTY": "NIFTY FINANCIAL SERVICES",
               "MIDCPNIFTY": "NIFTY MIDCAP SELECT", "NIFTYNXT50": "NIFTY NEXT 50"}


def classify(spurts: dict[str, dict], watch: dict[str, dict], indices: dict[str, dict]) -> list[dict]:
    """One row per F&O underlying with OI, price change and build-up class. Pure: the API test feeds it fixtures."""
    rows = []
    for sym, o in spurts.items():
        is_index = sym in INDEX_NAMES or (sym not in watch and "NIFTY" in sym)
        w = {} if is_index else (watch.get(sym) or {})
        if is_index:
            ix = indices.get(INDEX_NAMES.get(sym, "")) or {}
            pct, ltp, name = ix.get("pct"), ix.get("last") or o.get("underlying"), INDEX_NAMES.get(sym, sym)
        else:
            pct, ltp, name = w.get("pct"), w.get("ltp") or o.get("underlying"), w.get("name") or sym
        cls = build_label(o["oi"], o["oi_chg"], pct) if pct is not None else "—"
        rows.append({"sym": sym, "name": name, "kind": "index" if is_index else "stock", "ltp": ltp, "pct": pct,
                     "oi": o["oi"], "prev_oi": o["prev_oi"], "oi_chg": o["oi_chg"], "oi_pct": o["oi_pct"],
                     "cls": cls, "volume": o.get("volume"), "fut_value_cr": o.get("fut_value_cr"),
                     "opt_value_cr": o.get("opt_value_cr"), "value_cr": w.get("value_cr")})
    rows.sort(key=lambda r: -abs(r["oi_pct"] or 0))
    return rows


def summary(rows: list[dict]) -> dict:
    stocks = [r for r in rows if r["kind"] == "stock"]
    counts = {c: sum(1 for r in stocks if r["cls"] == c) for c in CLASSES}
    bull = sum(counts[c] for c in BULLISH)
    bear = sum(counts[c] for c in BEARISH)
    return {"counts": counts, "stocks": len(stocks), "bullish": bull, "bearish": bear,
            "lean": round((bull - bear) / (bull + bear), 3) if bull + bear else None}


def oi_flow() -> dict[str, Any]:
    n = nse()
    jobs = {"spurts": _POOL.submit(safe, n.oi_spurts), "watch": _POOL.submit(safe, n.index_watch, "SECURITIES IN F&O"),
            "indices": _POOL.submit(safe, n.all_indices)}
    got, errs = {}, []
    for k, f in jobs.items():
        v, e = f.result()
        got[k] = v
        if e:
            errs.append("%s: %s" % (k, e))
    sp = got["spurts"] or {}
    rows = classify(sp.get("rows") or {}, got["watch"] or {}, got["indices"] or {}) if sp else []
    sources = [s for s in [sp.get("source")] if s]
    if got["watch"]:
        sources.append(source("NSE market watch: securities in F&O", PAGE_INDICES, "price change vs previous close"))
    return {"rows": rows, "summary": summary(rows), "as_of": sp.get("as_of"), "date": sp.get("date"),
            "prev_date": sp.get("prev_date"), "classes": CLASSES, "sources": sources, "errors": errs,
            "rule": "options-strategy-radar build-up rule: |OI change| under max(2% of OI, 100 contracts) is no build-up",
            "clock": market_hours.clock()}
