"""Portfolio and paper trading API (Phase 7).

- dalal ``/api/portfolio`` (+ ``deep``), ``/api/portfolio/save``, ``/api/kite/peek``, ``/api/kite/import`` and
  the "Allow portfolio edits" switch → ``/portfolio``, ``/portfolio/lock``, ``/portfolio/kite/*``; the deep
  check (signals) is the job ``portfolio.signals``.
- options-strategy-radar paper positions (browser localStorage) → ``/portfolio/paper``.

Each user has their own portfolio and paper positions. Kite goes through the machine's one Kite MCP login,
so only an admin may read or import it: other users would otherwise see that account's holdings.
"""
from __future__ import annotations

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.core.security import DB, AdminUser, CurrentUser, TraderUser
from app.portfolio import holdings, paper

router = APIRouter(tags=["portfolio"])


class PositionIn(BaseModel):
    symbol: str = Field("", max_length=40)
    qty: float | str | None = None
    avg: float | str | None = None


class PortfolioIn(BaseModel):
    positions: list[PositionIn] = Field(default_factory=list, max_length=300)
    cash: float | str | None = 0


class LockIn(BaseModel):
    allowed: bool


@router.get("/portfolio")
def portfolio(user: CurrentUser, db: DB, quotes: bool = Query(True)):
    """The user's holdings; with ``quotes`` (default) valued at current prices (dalal ``api_portfolio``)."""
    if not quotes:
        return {"portfolio": holdings.get(db, user.id), "rows": [], "errors": [], "total": None}
    return holdings.analyse(user.id, deep=False)


@router.put("/portfolio")
def save(body: PortfolioIn, user: CurrentUser, db: DB):
    return {"portfolio": holdings.save(db, user, [p.model_dump() for p in body.positions], body.cash)}


@router.put("/portfolio/lock")
def lock(body: LockIn, user: CurrentUser, db: DB):
    return {"portfolio": holdings.set_lock(db, user, body.allowed)}


@router.get("/portfolio/kite/peek")
def kite_peek(_: AdminUser):
    return holdings.kite_peek()


@router.post("/portfolio/kite/import")
def kite_import(user: AdminUser, db: DB):
    return holdings.kite_import(db, user)


# ---------------------------------------------------------------------- options paper positions
class TrackIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    expiry: str | None = Field(None, max_length=11)
    key: str = Field(min_length=1, max_length=40)
    lot: int | None = None


@router.get("/portfolio/paper")
def paper_list(user: CurrentUser, db: DB, priced: bool = Query(True)):
    return paper.listing(db, user.id, priced=priced)


@router.post("/portfolio/paper", status_code=201)
def paper_track(body: TrackIn, user: TraderUser, db: DB):
    return paper.track(db, user, body.symbol, body.expiry, body.key, body.lot)


@router.post("/portfolio/paper/{pid}/close")
def paper_close(pid: int, user: TraderUser, db: DB):
    return paper.close(db, user, pid)


@router.delete("/portfolio/paper/{pid}")
def paper_delete(pid: int, user: TraderUser, db: DB):
    return paper.remove(db, user, pid)
