"""News service.

- ``news_for(symbol)``: market-intelligence-terminal ``routes_analytics.news_for``. Stored NSE
  announcements + Google News headlines + any admin-authorised RSS feeds, each rated by the impact
  rules, categorised, de-duplicated (an official filing wins over a press copy), with the measured
  price reaction after publication and a recency-weighted news mood.
- ``feed(symbols, hours)``: dalal-street-dashboard ``api_news``. Headlines and NSE filings for a
  list of stocks (the user's watchlists by default), tagged, newest first, with today's moves.
- ``poll_nse_announcements``: MIT's background poller, storing NSE's announcements RSS in the DB.
"""
from __future__ import annotations

import asyncio
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sqlalchemy import select

from app.core import settings_store
from app.core.errors import NotFound
from app.core.http import FetchError, http
from app.core.logging import get_logger
from app.db.domain_models import NewsItem
from app.db.base import session_scope
from app.market_data import universe
from app.market_data.models import ProviderError

from . import engine, impact, sources

log = get_logger("app.news")
NEWS_DAYS = 14
SCOPE = "news"


# ---------------------------------------------------------------------- NSE announcements poller (MIT)
_normed: tuple[int, dict[str, str]] = (0, {})


def _normed_names() -> dict[str, str]:
    """Universe NSE equities → normalised company name (cached per universe build)."""
    global _normed
    u = universe.load()
    key = id(u.get("recs"))
    if _normed[0] != key:
        _normed = (key, {r["symbol"]: sources.norm(r["name"] or "") for r in u["recs"].values()
                         if r.get("nse") and not r.get("etf") and r.get("name")})
    return _normed[1]


def match(company: str) -> str | None:
    n = sources.norm(company)
    if not n:
        return None
    for sym, m in _normed_names().items():
        if m and (n == m or n.startswith(m + " ") or m.startswith(n + " ")):
            return sym
    return None


def store_items(items: list[dict]) -> int:
    """Insert new items (by id); returns how many were new."""
    if not items:
        return 0
    with session_scope() as db:
        have = set(db.scalars(select(NewsItem.id).where(NewsItem.id.in_([i["id"] for i in items]))))
        new = 0
        for i in items:
            if i["id"] in have:
                continue
            have.add(i["id"])
            syms = list(i.get("symbols") or [])
            db.add(NewsItem(id=i["id"], url=i["url"][:1024], title=(i["title"] or "")[:512],
                            description=i.get("description") or "", source=(i.get("source") or "")[:128],
                            source_kind=i.get("source_kind") or "news", company=(i.get("company") or "")[:255],
                            symbols=syms, symbol=syms[0] if syms else "", published_ts=i.get("published_ts")))
            new += 1
        return new


def poll_nse_announcements() -> dict:
    items = sources.nse_announcements_feed()
    keep = []
    for it in items:
        sym = match(it["company"])
        if sym:
            keep.append({**it, "symbols": [sym]})
    n = store_items(keep)
    if n:
        log.info("saved %d new NSE announcements", n)
    return {"fetched": len(items), "matched": len(keep), "new": n}


def stored_for(symbol: str, since_ts: float) -> list[dict]:
    with session_scope() as db:
        rows = db.scalars(select(NewsItem).where(NewsItem.symbol == symbol, NewsItem.published_ts >= since_ts)
                          .order_by(NewsItem.published_ts.desc()).limit(200)).all()
        return [{"id": r.id, "url": r.url, "title": r.title, "description": r.description, "source": r.source,
                 "source_kind": r.source_kind, "company": r.company, "symbols": r.symbols,
                 "published_ts": r.published_ts} for r in rows]


# ---------------------------------------------------------------------- authorised feeds (MIT legacy config)
def authorised_feeds() -> list[dict]:
    with session_scope() as db:
        return list(settings_store.get_value(db, SCOPE, "feeds", []) or [])


# ---------------------------------------------------------------------- per stock (MIT news_for)
def _name_for(symbol: str) -> str:
    r = universe.lookup(symbol)
    if r:
        return r["name"] or symbol
    if symbol in universe.INDEX_SYMBOLS:
        return next(n for s, n, _ in universe.INDICES if s == symbol)
    raise NotFound(f"Unknown symbol {symbol}")


async def news_for(symbol: str) -> dict:
    from app.analytics.service import candles
    name = _name_for(symbol)
    is_equity = symbol not in universe.INDEX_SYMBOLS
    now = time.time()
    items: list[dict] = []
    errors: list[str] = []
    items += await asyncio.to_thread(stored_for, symbol, now - 30 * 86400)
    try:
        items += await asyncio.to_thread(sources.company_news, name, symbol.split(":")[-1], NEWS_DAYS)
    except FetchError as e:
        errors.append(f"Google News: {str(e)[:120]}")
    for f in await asyncio.to_thread(authorised_feeds):
        try:
            xml = await asyncio.to_thread(http().get_text, f["url"], ttl=600)
            for it in sources.parse_rss(xml, f.get("name") or "feed", 50):
                if symbol in (f.get("symbols") or []) or name.lower() in it["title"].lower():
                    items.append({"id": sources.item_id(it["link"]), "url": it["link"], "title": it["title"],
                                  "description": "", "source": f.get("name") or it["source"],
                                  "source_kind": f.get("kind", "news"), "published_ts": sources._ts(it["time"])})
        except (FetchError, KeyError) as e:
            errors.append(f"{f.get('name', 'feed')}: {str(e)[:120]}")

    # rate, classify, dedupe (official filing wins over a press copy of the same story)
    out, seen = [], []
    items.sort(key=lambda i: (i.get("source_kind") != "exchange_filing", -(i.get("published_ts") or 0)))
    for it in items:
        toks = engine.normalise(it["title"])
        dup = next((s for s in seen if engine.similar(toks, s) >= 0.6), None)
        r = impact.rate(it["title"], it.get("description") or "", it.get("source_kind", "news"), name)
        text = (it["title"] + " " + (it.get("description") or "")).lower()
        cat = next((c for c, pat in engine.CATEGORIES if re.search(pat, text)), "general")
        out.append({**it, **r,
                    "category": "exchange filing" if it.get("source_kind") == "exchange_filing" and cat == "general" else cat.replace("_", " "),
                    "tags": sources.tag(it["title"]), "repeated": dup is not None,
                    "published_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(it["published_ts"])) if it.get("published_ts") else None})
        if dup is None:
            seen.append(toks)
    out.sort(key=lambda i: -(i.get("published_ts") or 0))
    out = [i for i in out if not i["repeated"]][:60]

    # market reaction after publication (measured, separate from the interpretation)
    if is_equity and out:
        try:
            c5 = await candles(symbol, "5m", 2000)
            for i in out:
                obj = engine.NewsItem(i["id"], i["title"], i["url"], i.get("source") or "", i.get("source_kind") or "news",
                                      i.get("published_at"), i.get("published_ts"), [symbol])
                i["reaction"] = engine.reaction(obj, c5)
        except ProviderError as e:
            errors.append(f"price reaction: {str(e)[:120]}")
    return {"symbol": symbol, "name": name, "items": out, "mood": impact.mood(out, now), "errors": errors,
            "sources": ["NSE announcements (official)", "Google News headlines (links to publishers)"]
            + [f.get("name", "feed") for f in await asyncio.to_thread(authorised_feeds)],
            "method": "Impact and mood are keyword-rule interpretations of headlines, not price predictions. "
                      "Reaction is the measured move after publication.",
            "message": "" if out else f"No news found for {symbol} in the last {NEWS_DAYS} days."}


# ---------------------------------------------------------------------- feed for many stocks (dalal api_news)
def feed(symbols: list[str], hours: float = 48) -> dict:
    from app.core import aio
    from app.market_data.registry import REGISTRY
    syms = list(dict.fromkeys(symbols))[:25]
    try:
        qs = aio.run(REGISTRY.get().quotes(syms), timeout=60) if syms else {}
    except ProviderError:
        qs = {}

    def one(s: str) -> dict:
        r = universe.lookup(s) or {}
        plain = r.get("symbol") if r.get("nse") else None
        if not r and s in universe.INDEX_SYMBOLS:
            return sources.stock_news(None, s, label=s)
        return sources.stock_news(plain, sources.short_name(r.get("name")) or s.split(":")[-1], label=s)

    items, errs = [], []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for r in pool.map(one, syms):
            items += r["items"]
            errs += r["errors"]
    items = sources.since(items, hours)
    seen, uniq = set(), []
    for i in sorted(items, key=lambda x: x.get("time") or "", reverse=True):
        k = (i.get("title") or "").lower()[:90]
        if k not in seen:
            seen.add(k)
            uniq.append(i)
    moves = [{"symbol": s, "price": round(q.ltp, 2), "change_pct": round(q.change_pct, 2), "mode": q.mode}
             for s, q in qs.items()]
    return {"symbols": syms, "hours": hours, "items": uniq[:200], "moves": moves, "errors": errs}


def market(limit: int = 20) -> dict[str, Any]:
    try:
        return {"items": sources.market_news(limit), "error": None}
    except FetchError as e:
        return {"items": [], "error": str(e)}
