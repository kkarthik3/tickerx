"""Markets and news API: Market Today, Big Players, IPOs, Sector Map, news."""
from __future__ import annotations

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.core import settings_store
from app.core.audit import audit
from app.core.errors import AppError, NotFound
from app.core.security import DB, AdminUser, CurrentUser
from app.jobs.runner import runner
from app.market_data import watchlists as wl
from app.markets import oiflow, pulse, sectors, today
from app.news import service as news

router = APIRouter(tags=["markets"])
RANGES = "^(today|w1|m1|m3)$"


def _mine(db, user_id: int) -> set[str]:
    """Stocks the user follows (watchlists; holdings join in Phase 7)."""
    return {s.split(":")[-1] for w in wl.list_for(db, user_id) for s in w["symbols"]}


# ---------------------------------------------------------------------- dalal: Market Today, Big Players, IPOs
@router.get("/markets/today")
def market_today(user: CurrentUser, db: DB):
    return today.market_today(_mine(db, user.id))


# ---------------------------------------------------------------------- Phase 11: Pulse and OI Flow
@router.get("/markets/pulse")
def market_pulse(_: CurrentUser):
    return pulse.pulse()


@router.get("/markets/oi-flow")
def market_oi_flow(_: CurrentUser):
    return oiflow.oi_flow()


@router.get("/markets/big-players")
def big_players(user: CurrentUser, db: DB, symbol: str | None = Query(None, max_length=32),
                days: int = Query(30, ge=1, le=365)):
    sym = None
    if symbol:
        sym = wl.normalize_symbol(symbol)
        if not sym:
            raise AppError(f"Not a valid symbol: {symbol}", code="validation_error")
    return today.big_players(sym, days, _mine(db, user.id))


@router.get("/markets/ipos")
def ipos(_: CurrentUser):
    return today.ipos()


# ---------------------------------------------------------------------- market-lab: Sector Map
def _ensure_built(st: dict) -> dict:
    if not (st["stocks"] and st["classified"] and st["history"]):
        job = runner().start("markets.sector_build", {}, user_id=None, role="admin")
        st["build_job"] = job.id
    return st


@router.get("/markets/sectors/status")
def sectors_status(_: CurrentUser):
    return _ensure_built(sectors.touch())


@router.get("/markets/sectors")
def sectors_horizon(_: CurrentUser, range: str = Query("today", pattern=RANGES)):  # noqa: A002
    st = _ensure_built(sectors.touch())
    return {"status": st, **sectors.horizon(range)}


@router.get("/markets/sectors/view/{name}")
def sector_view(name: str, _: CurrentUser, range: str = Query("today", pattern=RANGES)):  # noqa: A002
    st = _ensure_built(sectors.touch())
    v = sectors.sector_view(name, range)
    if v is None:
        raise NotFound(f"Unknown sector {name}")
    return {"status": st, **v}


@router.get("/markets/sectors/stock/{symbol}")
def sector_stock(symbol: str, _: CurrentUser):
    sym = wl.normalize_symbol(symbol)
    if not sym or ":" in sym:
        raise AppError("The Sector Map covers NSE (Nifty 500) stocks", code="validation_error")
    st = _ensure_built(sectors.touch())
    return {"status": st, **sectors.stock_view(sym)}


@router.get("/markets/sectors/search")
def sector_search(_: CurrentUser, q: str = Query(min_length=1, max_length=40)):
    sectors.touch()
    return {"results": sectors.search(q)}


@router.get("/markets/sectors/tick")
def sector_tick(_: CurrentUser, symbols: str = Query("", max_length=4000)):
    sectors.touch()
    syms = [s.strip().upper() for s in symbols.split(",") if s.strip()][:200]
    return sectors.tick(syms)


@router.post("/markets/sectors/rebuild", status_code=202)
def sector_rebuild(admin: AdminUser):
    return runner().start("markets.sector_build", {}, user_id=admin.id, role=admin.role).view()


# ---------------------------------------------------------------------- news
@router.get("/news/stock/{symbol}")
async def stock_news(symbol: str, _: CurrentUser):
    sym = wl.normalize_symbol(symbol)
    if not sym:
        raise AppError(f"Not a valid symbol: {symbol}", code="validation_error")
    return await news.news_for(sym)


@router.get("/news/feed")
def news_feed(user: CurrentUser, db: DB, symbols: str = Query("", max_length=2000),
              hours: float = Query(48, ge=1, le=24 * 14)):
    if symbols.strip():
        syms, _ = wl.clean_symbols(symbols.split(","))
    else:
        syms = list(dict.fromkeys(s for w in wl.list_for(db, user.id) for s in w["symbols"]))
    if not syms:
        return {"symbols": [], "hours": hours, "items": [], "moves": [], "errors": [],
                "message": "Add stocks to a watchlist (or pass symbols) to see their news."}
    return news.feed(syms, hours)


@router.get("/news/market")
def news_market(_: CurrentUser, limit: int = Query(20, ge=1, le=50)):
    return news.market(limit)


@router.post("/news/nse-announcements/poll")
def news_poll(_: AdminUser):
    return news.poll_nse_announcements()


class Feed(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    url: str = Field(min_length=8, max_length=500, pattern=r"^https://")
    kind: str = Field("news", pattern="^(news|exchange_filing)$")
    symbols: list[str] = Field(default_factory=list, max_length=50)


class FeedsIn(BaseModel):
    feeds: list[Feed] = Field(default_factory=list, max_length=20)


@router.get("/news/feeds")
def get_feeds(_: AdminUser):
    return {"feeds": news.authorised_feeds()}


@router.put("/news/feeds")
def put_feeds(body: FeedsIn, admin: AdminUser, db: DB):
    """RSS feeds an admin has authorised for per-stock news (MIT's news_feeds config)."""
    feeds = [f.model_dump() for f in body.feeds]
    settings_store.set_value(db, news.SCOPE, "feeds", feeds)
    audit(db, admin, "news.feeds", f"{len(feeds)} feeds")
    return {"feeds": feeds}
