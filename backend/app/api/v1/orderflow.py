"""Order-flow desk API (tredye-noti ``/api/state``, ``/api/ob/live/snapshot``, ``/api/stock/:symbol``,
``/api/poll``, ``/api/settings``, ``/api/edge-report``). Alerts also stream on the ``orderflow:alert``
WebSocket topic. Upstox sign-in lives in Data Sources (Phase 2)."""
from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.core.errors import AppError, NotFound
from app.core.security import DB, CurrentUser, TraderUser
from app.core.audit import audit
from app.flow.lab_blocks import MODES
from app.flow.service import SERVICE

router = APIRouter(tags=["orderflow"])
SORTS = {"MAX_GAINS", "SETUP_SCORE", "FLOW_SCORE"}


class BadInput(AppError):
    status, code = 400, "validation_error"


class PollIn(BaseModel):
    demo: bool = False


class ConfigIn(BaseModel):
    topN: float | None = None
    pollIntervalSec: float | None = None
    pollAlways: bool | None = None
    minAgree: float | None = None
    confirmPolls: float | None = None
    obProximityPct: float | None = None
    cooldownMinutes: float | None = None
    minPrice: float | None = None
    sectors: list[str] | None = None
    watchlist: list[str] | None = None
    ignoreSymbols: list[str] | None = None
    soundOnInZone: bool | None = None
    soundOnApproach: bool | None = None


@router.get("/orderflow/state")
def state(_: CurrentUser):
    return SERVICE.public_state()


@router.get("/orderflow/funnel")
def funnel(_: CurrentUser, sector: str = Query("ALL", max_length=80), side: str = Query("ALL", max_length=8),
           sort: str = "MAX_GAINS", blocks: str = "tredye", agree: bool = False):
    """``blocks``: whose order block the charts draw (tredye, lab = market-lab, both); ``agree``: only the
    stocks where Tredye's and market-lab's blocks overlap. Setup score, ranking and alerts stay Tredye's."""
    if sort not in SORTS:
        raise BadInput("sort must be one of " + ", ".join(sorted(SORTS)))
    if blocks not in MODES:
        raise BadInput("blocks must be one of " + ", ".join(MODES))
    return SERVICE.funnel(sector, side, sort, blocks, agree)


@router.get("/orderflow/stock/{symbol}")
def stock(symbol: str, _: CurrentUser):
    if not re.match(r"^[A-Za-z0-9&\-]{1,20}$", symbol):
        raise BadInput("Enter an NSE symbol.")
    d = SERVICE.stock_detail(symbol)
    if d is None:
        raise NotFound(f"Stock {symbol.upper()} not found in current snapshot")
    return d


@router.post("/orderflow/poll")
def poll(body: PollIn, user: TraderUser, db: DB):
    audit(db, user, "orderflow.poll", "demo" if body.demo else "live")
    r = SERVICE.poll(force_demo=body.demo)
    return {"ok": True, **r, "state": SERVICE.public_state()}


@router.put("/orderflow/config")
def put_config(body: ConfigIn, user: TraderUser, db: DB):
    partial: dict[str, Any] = body.model_dump(exclude_none=True)
    cfg = SERVICE.update_config(partial)
    audit(db, user, "orderflow.config", "orderflow", **partial)
    return {"ok": True, "config": cfg}


@router.get("/orderflow/edge-report")
def edge_report(_: CurrentUser, days: int = Query(30, ge=1, le=365), demo: bool = False):
    return SERVICE.edge_report(days, include_demo=demo)
