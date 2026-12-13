"""Alerts API (Phase 7): market-intelligence-terminal ``/api/alerts`` (list, add, delete), per user, plus
editing a rule, the radar's view-change rule kind and read/clear for the alert inbox.

Events reach open windows on the WebSocket topic ``alerts`` (only the owner's windows)."""
from __future__ import annotations

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.alerts import engine
from app.core.audit import audit
from app.core.security import DB, CurrentUser

router = APIRouter(tags=["alerts"])


class RuleIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=40)
    kind: str = Field(min_length=1, max_length=20)
    value: float | None = None
    repeat: bool = False


class RulePatch(BaseModel):
    active: bool | None = None
    value: float | None = None
    repeat: bool | None = None


class ReadIn(BaseModel):
    ids: list[int] | None = Field(None, max_length=500)


@router.get("/alerts")
def overview(user: CurrentUser, db: DB, symbol: str | None = Query(None, max_length=40)):
    out = engine.overview(db, user.id)
    if symbol:
        out["rules"] = [r for r in out["rules"] if r["symbol"] == symbol.upper()]
    return out


@router.get("/alerts/events")
def events(user: CurrentUser, db: DB, limit: int = Query(50, ge=1, le=500), unread: bool = False):
    return {"events": engine.events(db, user.id, limit, unread), "unread": engine.unread_count(db, user.id)}


@router.post("/alerts/rules", status_code=201)
def add_rule(body: RuleIn, user: CurrentUser, db: DB):
    r = engine.add(db, user.id, body.symbol, body.kind, body.value, body.repeat)
    audit(db, user, "alerts.rule_add", target=r["symbol"], kind=r["kind"], value=r["value"])
    return r


@router.patch("/alerts/rules/{rule_id}")
def change_rule(rule_id: int, body: RulePatch, user: CurrentUser, db: DB):
    return engine.change(db, user.id, rule_id, body.active, body.value, body.repeat)


@router.delete("/alerts/rules/{rule_id}")
def delete_rule(rule_id: int, user: CurrentUser, db: DB):
    engine.remove(db, user.id, rule_id)
    audit(db, user, "alerts.rule_delete", target=str(rule_id))
    return {"ok": True}


@router.post("/alerts/events/read")
def read(body: ReadIn, user: CurrentUser, db: DB):
    return {"marked": engine.mark_read(db, user.id, body.ids), "unread": engine.unread_count(db, user.id)}


@router.delete("/alerts/events")
def clear(user: CurrentUser, db: DB):
    return {"deleted": engine.clear(db, user.id)}
