"""Options Strategy Radar API (options-strategy-radar ``/api/analyze`` and ``/api/screener``)."""
from __future__ import annotations

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.core.security import CurrentUser
from app.jobs.runner import runner
from app.options import service

router = APIRouter(tags=["options"])


@router.get("/options/symbols")
def symbols(_: CurrentUser):
    return {"symbols": service.SYMBOLS, "screener": service.SCREENER_LIST}


@router.get("/options/analyze")
def analyze(_: CurrentUser, symbol: str = Query("NIFTY", max_length=24), expiry: str | None = Query(None, max_length=12),
            force: bool = False):
    return service.analyze(symbol, expiry, force)


class ScreenerIn(BaseModel):
    force: bool = True


@router.post("/options/screener", status_code=202)
def screener(body: ScreenerIn, user: CurrentUser):
    return runner().start("options.screener", {"force": body.force}, user_id=user.id, role=user.role).view()
