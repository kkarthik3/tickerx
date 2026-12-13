"""Smart Money API (market-lab ``/api/sm/live``, ``/api/sm/chart``, ``/api/sm/quote``,
``/api/sm/replay/dates``, ``/api/sm/replay``) plus the bar-history job that makes replay possible."""
from __future__ import annotations

import re

from fastapi import APIRouter, Query

from app.core.errors import AppError
from app.core.security import CurrentUser, TraderUser
from app.jobs.runner import runner
from app.smartmoney import feed, replay

router = APIRouter(tags=["smartmoney"])
SYM_RE = re.compile(r"^[A-Z0-9&\-]{1,20}$")
TFS = {"1m", "5m", "15m", "1h", "1d"}


class BadInput(AppError):
    status, code = 400, "validation_error"


def _sym(s: str) -> str:
    s = s.upper().strip()
    if not SYM_RE.match(s):
        raise BadInput("Enter an NSE symbol or NIFTY / BANKNIFTY / SENSEX.")
    return s


@router.get("/smartmoney/live")
def live(_: CurrentUser, paths: bool = True):
    feed.touch()
    return feed.snapshot(paths)


@router.get("/smartmoney/chart")
def chart(_: CurrentUser, sym: str = Query(..., max_length=20), tf: str = "5m"):
    if tf not in TFS:
        raise BadInput("Timeframe must be one of " + ", ".join(sorted(TFS)))
    return feed.chart(_sym(sym), tf)


@router.get("/smartmoney/quote")
def quote(_: CurrentUser, sym: str = Query(..., max_length=20)):
    return feed.quote(_sym(sym))


@router.get("/smartmoney/replay/dates")
def replay_dates(_: CurrentUser):
    return {"dates": replay.dates()}


@router.get("/smartmoney/replay")
def replay_frame(_: CurrentUser, date: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"), m: int = Query(375, ge=0, le=375)):
    if date not in replay.dates():
        raise BadInput("No saved 5-minute bars for %s. Run 'Save bar history' first." % date)
    return replay.frame(date, m)


@router.post("/smartmoney/bars", status_code=202)
def extend_bars(user: TraderUser):
    return runner().start("smartmoney.bars", {}, user_id=user.id, role=user.role).view()
