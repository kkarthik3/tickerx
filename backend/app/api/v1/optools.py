"""Options tools API (Phase 13): chain, straddle, IV, multi-strike OI and the strategy builder."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.core.security import CurrentUser
from app.options import tools

router = APIRouter(tags=["options"])
SYM = Query("NIFTY", max_length=24)
EXP = Query(None, max_length=12)


def _strikes(raw: str | None) -> list[float]:
    out = []
    for part in (raw or "").split(","):
        try:
            out.append(float(part))
        except ValueError:
            continue
    return out[:12]


@router.get("/options/tools/chain")
def chain(_: CurrentUser, symbol: str = SYM, expiry: str | None = EXP):
    return tools.chain_view(symbol, expiry)


@router.get("/options/tools/straddle")
def straddle(_: CurrentUser, symbol: str = SYM, expiry: str | None = EXP, strike: float | None = Query(None, gt=0),
             days: int = Query(10, ge=2, le=30)):
    return tools.straddle(symbol, expiry, strike, days)


@router.get("/options/tools/iv")
def iv(_: CurrentUser, symbol: str = SYM, expiry: str | None = EXP, days: int = Query(10, ge=2, le=30)):
    return tools.iv_view(symbol, expiry, days)


@router.get("/options/tools/oi")
def oi(_: CurrentUser, symbol: str = SYM, expiry: str | None = EXP, strikes: str | None = Query(None, max_length=200),
       days: int = Query(10, ge=2, le=30)):
    return tools.oi_view(symbol, expiry, _strikes(strikes), days)


class LegIn(BaseModel):
    action: Literal["BUY", "SELL"]
    type: Literal["CE", "PE", "UND"]
    strike: float | None = Field(None, gt=0)
    lots: int = Field(1, ge=1, le=100)
    price: float | None = Field(None, gt=0)


class BuilderIn(BaseModel):
    symbol: str = Field("NIFTY", max_length=24)
    expiry: str | None = Field(None, max_length=12)
    lot: int | None = Field(None, ge=1, le=100000)
    legs: list[LegIn] = Field(..., min_length=1, max_length=tools.MAX_LEGS)


@router.post("/options/tools/builder")
def builder(body: BuilderIn, _: CurrentUser):
    """Evaluate a strategy (read-only: nothing is placed or stored)."""
    return tools.evaluate(body.symbol, body.expiry, [lg.model_dump() for lg in body.legs], body.lot)
