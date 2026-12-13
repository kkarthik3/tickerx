"""Market Today, Big Players and IPOs, ported from dalal-street-dashboard ``server.py``
(``api_market``, ``bse_indices``, ``breadth``, ``api_players``, ``api_ipo``) and ``core/prices.py``
(``global_cues``).

Changes from the original, each for a platform reason:
- "mine" (events and deals for stocks you follow) uses the user's watchlists. Portfolio holdings
  join in Phase 7.
- Big Players' FII/DII/retail shareholding split comes from Screener.in as in dalal (the Screener
  client was ported in Phase 4). When Screener has no page for the stock, NSE's own shareholding
  pattern (promoter vs public) is shown instead, and the page says so.
- Quotes come from the platform's active provider instead of dalal's Kite-MCP-then-Yahoo chain.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any, Callable

from app.core import aio, market_hours
from app.core.http import FetchError, http, source
from app.core.logging import get_logger
from app.market_data.models import ProviderError
from app.market_data.nse import BASE, PAGE_DEALS, PAGE_SHP, nse
from app.market_data.registry import REGISTRY
from app.news import service as news

log = get_logger("app.markets")

Y_HOSTS = ("https://query2.finance.yahoo.com", "https://query1.finance.yahoo.com")
GLOBAL = [("S&P 500", "^GSPC", "US"), ("Nasdaq", "^IXIC", "US"), ("Nikkei 225", "^N225", "Japan"),
          ("Hang Seng", "^HSI", "Hong Kong"), ("USD / INR", "INR=X", "Rupee: higher = weaker rupee"),
          ("Brent crude", "BZ=F", "US$ a barrel"), ("Gold", "GC=F", "US$ an ounce"),
          ("US 10-year yield", "^TNX", "%")]
BSE_INDICES = [("SENSEX", "BSE SENSEX"), ("BANKEX", "BSE BANKEX"), ("MIDCAP INDEX", "BSE MIDCAP"),
               ("SMLCAP", "BSE SMALLCAP"), ("BSE500", "BSE 500"), ("BSE IT", "BSE IT")]
_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="markets")


def safe(fn: Callable[..., Any], *a: Any) -> tuple[Any, str | None]:
    """dalal ``safe``: (value, None) or (None, short error) so one failing source never sinks the page."""
    try:
        return fn(*a), None
    except (FetchError, ProviderError, ValueError, KeyError, TypeError) as e:
        return None, str(e)[:200]


# ---------------------------------------------------------------------- Yahoo chart (dalal prices.py)
def yahoo_chart(ys: str, rng: str = "5d", interval: str = "1d") -> dict:
    last_err: Exception | None = None
    for host in Y_HOSTS:
        url = f"{host}/v8/finance/chart/{ys}"
        try:
            d = http().get_json(url, params={"range": rng, "interval": interval}, ttl=300)
            r = d["chart"]["result"][0]
            q = r["indicators"]["quote"][0]
            bars = [{"t": t, "c": c} for t, c in zip(r.get("timestamp") or [], q.get("close") or []) if c is not None]
            m = r.get("meta") or {}
            return {"price": m.get("regularMarketPrice"), "prev_close": m.get("chartPreviousClose"),
                    "bars": bars, "source": source(f"Yahoo Finance chart {ys} (unofficial)", url)}
        except (FetchError, KeyError, IndexError, TypeError) as e:
            last_err = e
    raise FetchError(f"Yahoo {ys}: {last_err}")


def global_cues() -> dict:
    """World markets, rupee, crude and gold: one small Yahoo request each (cached 5 minutes)."""
    rows, errs = [], []
    for name, ys, note in GLOBAL:
        try:
            d = yahoo_chart(ys, "5d", "1d")
            p, pc = d.get("price"), d.get("prev_close")
            if len(d["bars"]) >= 2:
                pc = d["bars"][-2]["c"]
            rows.append({"name": name, "symbol": ys, "note": note, "price": p, "prev_close": pc,
                         "change_pct": round((p / pc - 1) * 100, 2) if p and pc else None, "source": d["source"]})
        except FetchError as e:
            errs.append("%s: %s" % (name, e))
    return {"rows": rows, "errors": errs}


def bse_indices() -> dict:
    """SENSEX and other BSE indices: Kite MCP (live, one call) when it is the active source, else Yahoo for SENSEX."""
    rows, src = [], None
    if REGISTRY.active_id == "kite_mcp":
        from app.market_data.providers.kite_mcp import client
        v, _ = safe(client().raw_quotes, ["BSE:" + k for k, _ in BSE_INDICES])
        for k, label in BSE_INDICES:
            q = (v or {}).get("BSE:" + k)
            if q and q.get("last_price"):
                prev = (q.get("ohlc") or {}).get("close")
                flat = prev == q["last_price"]  # Kite gives no previous close for some indices after hours
                rows.append({"index": label, "last": q["last_price"], "prev_close": None if flat else prev,
                             "change_pct": None if flat or not prev else round((q["last_price"] / prev - 1) * 100, 2),
                             "high": (q.get("ohlc") or {}).get("high"), "low": (q.get("ohlc") or {}).get("low")})
        if rows:
            src = source("BSE indices via Zerodha Kite (MCP)", "https://www.bseindia.com/sensex/code/16/")
    if not rows:
        d = yahoo_chart("^BSESN", "1y", "1d")
        b = d["bars"]
        pc = b[-2]["c"] if len(b) > 1 else d.get("prev_close")
        rows.append({"index": "BSE SENSEX", "last": d["price"], "prev_close": pc,
                     "change_pct": round((d["price"] / pc - 1) * 100, 2) if d["price"] and pc else None,
                     "change_365d": round((b[-1]["c"] / b[0]["c"] - 1) * 100, 1) if len(b) > 200 else None})
        src = d["source"]
    return {"rows": rows, "source": src}


def breadth(ix: dict | None) -> list[dict]:
    """Advance/decline ratio and valuation of the NIFTY 50 and NIFTY 500 from NSE's index feed."""
    by = {x["index"]: x for x in (ix or {}).get("indices") or []}
    out = []
    for name in ("NIFTY 50", "NIFTY 500"):
        x = by.get(name)
        if x and x.get("advances") is not None:
            a, d = x["advances"] or 0, x["declines"] or 0
            out.append({"index": name, "advances": a, "declines": d, "ratio": round(a / d, 2) if d else None,
                        "pe": x.get("pe"), "pb": x.get("pb"), "dy": x.get("dy")})
    return out


def market_today(mine: set[str]) -> dict:
    n = nse()
    jobs = {"indices": _POOL.submit(safe, n.indices), "bse": _POOL.submit(safe, bse_indices),
            "fiidii": _POOL.submit(safe, n.fii_dii), "global": _POOL.submit(safe, global_cues),
            "gainers": _POOL.submit(safe, n.movers, "gainers"), "losers": _POOL.submit(safe, n.movers, "loosers"),
            "news": _POOL.submit(safe, lambda: news.market(15)["items"]), "status": _POOL.submit(safe, n.market_status),
            "events": _POOL.submit(safe, n.events, 14)}
    out: dict[str, Any] = {}
    errs = []
    for k, f in jobs.items():
        v, e = f.result()
        out[k] = v
        if e:
            errs.append("%s: %s" % (k, e))
    out["breadth"] = breadth(out.get("indices"))
    if out.get("events"):
        ev = out["events"]["rows"]
        out["events"]["mine"] = [x for x in ev if x.get("symbol") in mine]
        out["events"]["rows"] = ev[:40]
    out["errors"] = errs
    out["clock"] = market_hours.clock()
    return out


# ---------------------------------------------------------------------- Big Players (dalal api_players)
def _diff(a: float | None, b: float | None) -> float | None:
    return round(a - b, 2) if a is not None and b is not None else None


def shareholding(symbol: str) -> dict:
    """NSE shareholding pattern (dalal ``nse.shareholding``)."""
    from app.market_data.nse import _num
    d = nse().get("/api/corporate-share-holdings-master?index=equities&symbol=" + symbol.upper(), ttl=86400, referer=PAGE_SHP)
    out = []
    for r in (d or [])[:8]:
        out.append({"quarter": r.get("date"), "promoter_pct": _num(r.get("pr_and_prgrp")),
                    "public_pct": _num(r.get("public_val")), "employee_trust_pct": _num(r.get("employeeTrusts")),
                    "filed": r.get("submissionDate")})
    return {"rows": out, "source": source("NSE shareholding pattern", PAGE_SHP)}


def big_players(symbol: str | None, days: int, mine: set[str]) -> dict:
    n = nse()
    out: dict[str, Any] = {"notes": []}
    fx, fe = safe(n.fii_dii)
    out["fiidii"], out["fiidii_error"] = fx, fe
    if not symbol:
        v, e = safe(n.deals_today)
        out["today"], out["today_error"] = v, e
        v, e = safe(n.deals_history, days, None, "bulk_deals")
        out["history"], out["history_error"] = v, e
        for blk in (out.get("today") or {}, out.get("history") or {}):
            for r in blk.get("rows") or []:
                r["mine"] = r.get("symbol") in mine
        return out
    s = symbol.split(":")[-1]
    out["symbol"] = s
    if symbol.startswith("BSE:"):
        out["notes"].append("Bulk/block deals below are NSE's records; for a BSE-only stock see BSE's deals page.")
    jobs = {"bulk": _POOL.submit(safe, n.deals_history, days, s, "bulk_deals"),
            "block": _POOL.submit(safe, n.deals_history, days, s, "block_deals"),
            "today": _POOL.submit(safe, n.deals_today),
            "holding": _POOL.submit(safe, shareholding, s),
            "fund": _POOL.submit(safe, _screener_company, s)}
    rows, errs, src = [], [], None
    for k in ("bulk", "block"):
        v, e = jobs[k].result()
        if v:
            rows += v["rows"]
            src = src or v["source"]
        elif e:
            errs.append("NSE %s deals: %s" % (k, e))
    tv, _ = jobs["today"].result()
    # NSE's history endpoint writes "11-DEC-2026", today's "11-Dec-2026": compare dates case-insensitively
    # (dalal-street-dashboard compared them as text, so today's deals were counted twice in the totals)
    def key(r: dict) -> tuple:
        return ((r.get("date") or "").upper(), r["client"], r["side"], r["qty"])
    seen = {key(r) for r in rows}
    for r in (tv or {}).get("rows") or []:
        if r.get("symbol") == s and key(r) not in seen:
            rows.append(r)

    def dkey(r: dict) -> datetime:
        try:
            return datetime.strptime(r.get("date") or "", "%d-%b-%Y")
        except ValueError:
            return datetime.min
    rows.sort(key=dkey, reverse=True)
    out["deals"] = {"rows": rows, "days": days, "source": src or (tv or {}).get("source")}
    buy = sum(r["qty"] * r["price"] for r in rows if r["side"] == "BUY" and r["qty"] and r["price"])
    sell = sum(r["qty"] * r["price"] for r in rows if r["side"] == "SELL" and r["qty"] and r["price"])
    out["deals_summary"] = {"buy_value": buy, "sell_value": sell, "count": len(rows)}
    f, fe = jobs["fund"].result()
    h, e = jobs["holding"].result()
    fsh = (f or {}).get("shareholding") or []
    if f:
        out["name"] = f.get("name")
    if len(fsh) >= 2 and any(r.get("fii") is not None for r in fsh):
        # dalal: Screener's quarterly pattern, oldest first, with the FII / DII / retail split
        out["shareholding"], out["shareholding_source"] = fsh, f.get("source")
        a, b = fsh[-1], fsh[-2]
        yr = fsh[-5] if len(fsh) >= 5 else fsh[0]
        out["changes"] = [{"who": label, "now": a.get(k), "qoq": _diff(a.get(k), b.get(k)), "yoy": _diff(a.get(k), yr.get(k)),
                           "since": yr.get("quarter"), "last": b.get("quarter"), "quarter": a.get("quarter")}
                          for k, label in (("promoters", "Promoters"), ("fii", "FIIs (foreign funds)"),
                                           ("dii", "DIIs (Indian funds, LIC, MFs)"), ("public", "Retail & others"))]
        out["shareholding_split"] = "screener"
        if h and h["rows"]:
            out["nse_shareholding"] = h["rows"]
    elif h and h["rows"]:
        sh = h["rows"]
        out["shareholding"], out["shareholding_source"] = sh, h["source"]
        if len(sh) >= 2:  # NSE lists newest first
            a, b = sh[0], sh[1]
            yr = sh[4] if len(sh) >= 5 else sh[-1]
            out["changes"] = [{"who": label, "now": a.get(k), "qoq": _diff(a.get(k), b.get(k)), "yoy": _diff(a.get(k), yr.get(k)),
                               "since": yr.get("quarter"), "last": b.get("quarter"), "quarter": a.get("quarter")}
                              for k, label in (("promoter_pct", "Promoters"), ("public_pct", "Public (FIIs, DIIs, retail)"))]
        out["shareholding_split"] = "nse"
        out["notes"].append("Screener.in has no shareholding split for this stock%s, so NSE's pattern (promoter vs "
                            "public) is shown." % (" (%s)" % fe if fe else ""))
    elif e:
        errs.append("NSE shareholding: %s" % e)
    out["errors"] = errs
    out["links"] = {"NSE shareholding": PAGE_SHP, "NSE bulk/block deals": PAGE_DEALS,
                    "NSE quote": BASE + "/get-quotes/equity?symbol=" + s,
                    "Screener": ((f or {}).get("source") or {}).get("url") or _screener_url(s)}
    return out


def _screener_company(s: str) -> dict:
    from app.research import screener
    return screener.fetch_company(s)


def _screener_url(s: str) -> str:
    from app.research import screener
    return screener.page_url(s)


# ---------------------------------------------------------------------- IPOs (dalal api_ipo)
def ipos() -> dict:
    n = nse()
    v = n.ipos()
    for r in v["open_upcoming"]:
        if r["status"] == "open" and r.get("symbol"):
            sub, _ = safe(n.ipo_subscription, r["symbol"])
            r["subscription"] = (sub or {}).get("rows")
    # listing performance for recent mainboard listings (needs a quote)
    recent = [r for r in v["listed"] if (r.get("type") or "").upper() == "EQUITY" and r.get("issue_price")][:15]
    syms = [r["symbol"] for r in recent if r.get("symbol")]
    qs: dict = {}
    if syms:
        try:
            qs = aio.run(REGISTRY.get().quotes(syms), timeout=60)
        except ProviderError as e:
            v.setdefault("errors", []).append(f"listing prices: {e}")
    for r in recent:
        q = qs.get(r.get("symbol"))
        if q and q.ltp and r.get("issue_price"):
            r["price"] = round(q.ltp, 2)
            r["vs_issue_pct"] = round((q.ltp / r["issue_price"] - 1) * 100, 1)
            r["price_mode"] = q.mode
    v["recent_mainboard"] = recent
    return v
