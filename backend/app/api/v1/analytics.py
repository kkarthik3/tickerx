"""Analytics API: SMC (MIT engine / market-lab read), multi-timeframe trend, scanner, breadth, index contribution."""
from __future__ import annotations

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.analytics import service as svc
from app.analytics.scanner import CONDITIONS
from app.core.errors import AppError
from app.core.security import DB, CurrentUser, TraderUser
from app.jobs.runner import runner
from app.market_data import watchlists as wl
from app.market_data.models import TIMEFRAMES

router = APIRouter(tags=["analytics"])


def _sym(symbol: str) -> str:
    s = wl.normalize_symbol(symbol)
    if not s:
        raise AppError(f"Not a valid symbol: {symbol}", code="validation_error")
    return s


def _tf(tf: str) -> str:
    if tf not in TIMEFRAMES:
        raise AppError(f"tf must be one of {', '.join(TIMEFRAMES)}", code="validation_error")
    return tf


@router.get("/analytics/smc/{symbol}")
async def smc(symbol: str, _: CurrentUser, tf: str = "1d", bars: int = Query(600, ge=50, le=3000),
              engine: str = Query("mit", pattern="^(mit|lab)$")):
    """``engine=mit``: market-intelligence-terminal's no-repaint engine (zones, events, levels, chart overlays).
    ``engine=lab``: market-lab's session read (PDH/PDL, opening range, VWAP, the day's events)."""
    s, t = _sym(symbol), _tf(tf)
    return await (svc.smc(s, t, bars) if engine == "mit" else svc.lab_read(s, t, bars))


@router.get("/analytics/mtf/{symbol}")
async def mtf(symbol: str, _: CurrentUser):
    return await svc.mtf(_sym(symbol))


class ScanIn(BaseModel):
    universe: str = Field("nifty50", pattern="^(nifty50|next50|large|mid|small|watchlist)$")
    watchlist_id: int | None = None
    tf: str = "1d"
    with_mtf: bool = True


@router.get("/analytics/scan/options")
def scan_options(_: CurrentUser):
    return {"universes": [{"id": k, "label": v} for k, v in svc.SCAN_UNIVERSES.items()] +
            [{"id": "watchlist", "label": "One of my watchlists"}],
            "timeframes": ["15m", "1h", "1d", "1w"], "weights": CONDITIONS}


@router.post("/analytics/scan", status_code=202)
def scan(body: ScanIn, user: TraderUser, db: DB):
    _tf(body.tf)
    if body.universe == "watchlist":
        if body.watchlist_id is None:
            raise AppError("watchlist_id is required", code="validation_error")
        w = wl.get_owned(db, user.id, body.watchlist_id)
        symbols, label = [i.symbol for i in w.items], f"watchlist {w.name}"
    else:
        label = svc.SCAN_UNIVERSES[body.universe]
        try:
            symbols = svc.index_members(label)
        except Exception as e:  # noqa: BLE001
            raise AppError(f"Could not load {label} constituents from NSE: {e}", code="upstream_error", status=502) from e
    job = runner().start("analytics.scan", {"symbols": symbols, "tf": body.tf, "with_mtf": body.with_mtf, "label": label},
                         user_id=user.id, role=user.role)
    return job.view()


@router.get("/analytics/breadth")
async def breadth(_: CurrentUser, index: str = Query("NIFTY 50", min_length=3, max_length=40)):
    return await svc.breadth(index.upper())


@router.get("/analytics/index/{index}")
async def index_view(index: str, _: CurrentUser):
    return await svc.index_view(index.upper())
