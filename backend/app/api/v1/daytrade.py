"""Day-trade desk API (dalal-street-dashboard ``/api/orb``, ``/api/daytrade/plan``, ``/api/daytrade/log``
and the risk part of ``/api/config``). Nothing here places an order."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.core.audit import audit
from app.core.errors import NotFound
from app.core.security import DB, CurrentUser, TraderUser
from app.daytrade import service as dt

router = APIRouter(tags=["daytrade"])


@router.get("/daytrade/state")
def state(user: CurrentUser, db: DB):
    return {"config": dt.config(db, user.id), "defaults": dt.DEFAULTS, "clock": dt.clock(),
            "today": dt.today_log(db, user.id), "watchlist": dt.default_symbols(db, user.id)}


class RiskIn(BaseModel):
    fields: dict[str, Any]


@router.put("/daytrade/config")
def save_config(body: RiskIn, user: TraderUser, db: DB):
    cfg = dt.save_config(db, user.id, body.fields)
    audit(db, user, "daytrade.config", "risk", fields=sorted(body.fields))
    return {"config": cfg}


class OrbIn(BaseModel):
    symbols: list[str] = Field(default_factory=list, max_length=200)
    minutes: float = 15


@router.post("/daytrade/orb")
def orb(body: OrbIn, user: CurrentUser, db: DB):
    syms = body.symbols or dt.default_symbols(db, user.id)
    return dt.orb(syms, body.minutes)


class PlanIn(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=40)
    entry: float
    stop_rule: str = Field("pct", pattern="^(pct|price|or_low|or_mid)$")
    stop_value: float | None = None
    or_low: float | None = None
    or_mid: float | None = None
    target_r: float = 2
    product: str = Field("MIS", pattern="^(MIS|CNC)$")


@router.post("/daytrade/plan")
def plan(body: PlanIn, user: CurrentUser, db: DB):
    b = body.model_dump()
    if b["stop_value"] is None and body.stop_rule == "pct":
        b["stop_value"] = 1
    return dt.plan(db, user.id, b)


class LogIn(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=40)
    qty: float
    entry: float
    max_loss: float


@router.get("/daytrade/log")
def log_list(user: CurrentUser, db: DB):
    return {"today": dt.today_log(db, user.id)}


@router.post("/daytrade/log", status_code=201)
def log_add(body: LogIn, user: TraderUser, db: DB):
    r = dt.log_add(db, user.id, body.model_dump())
    audit(db, user, "daytrade.log", r["symbol"], qty=body.qty, entry=body.entry)
    return {"today": dt.today_log(db, user.id)}


@router.delete("/daytrade/log/{trade_id}")
def log_delete(trade_id: int, user: TraderUser, db: DB):
    if not dt.log_delete(db, user.id, trade_id):
        raise NotFound("No such trade in your log.")
    audit(db, user, "daytrade.log_delete", str(trade_id))
    return {"today": dt.today_log(db, user.id)}
