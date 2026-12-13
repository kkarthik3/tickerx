"""Research API: Stock Analysis, Ideas, Time Machine, Mutual Funds, Bull vs Bear (dalal), fundamentals
score / importers / 10-question summary (MIT) and the research note (market-lab).

Slow work (stock analysis, ideas, Time Machine, fund portfolio, debate) runs as jobs, as in dalal:
the page starts the job and polls ``/jobs/{id}``.
"""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from app.core.audit import audit
from app.core.security import DB, AdminUser, CurrentUser, TraderUser
from app.jobs.runner import runner
from app.research import fundamentals as fund
from app.research import note, stock

router = APIRouter(tags=["research"])
SYM = Query(..., min_length=1, max_length=40)


# ---------------------------------------------------------------------- dalal: stock analysis, ideas, Time Machine
class StockIn(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=40)


@router.post("/research/stock", status_code=202)
def stock_analysis(body: StockIn, user: CurrentUser):
    s = stock.sym(body.symbol)
    return runner().start("research.stock", {"symbol": s}, user_id=user.id, role=user.role).view()


class IdeasIn(BaseModel):
    bucket: str = Field("large", pattern="^(large|mid|small)$")
    limit: int = Field(25, ge=5, le=120)
    offset: int = Field(0, ge=0, le=1000)


@router.post("/research/ideas", status_code=202)
def ideas(body: IdeasIn, user: CurrentUser):
    return runner().start("research.ideas", body.model_dump(), user_id=user.id, role=user.role).view()


class TimeMachineIn(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=40)
    mode: str = Field("hold", pattern="^(hold|replay)$")
    amount: float = 100000
    sip: float = 0
    period: str = "1y"
    since: str = "5y"
    start: str = ""
    entry: float | None = None
    stop_pct: float = 1
    target_r: float = 2
    entry_time: str = "09:45"


@router.post("/research/time-machine", status_code=202)
def time_machine(body: TimeMachineIn, user: CurrentUser):
    p = body.model_dump()
    p["symbol"] = stock.sym(p["symbol"])
    if p["mode"] == "hold":
        for k in ("entry", "stop_pct", "target_r", "entry_time"):
            p.pop(k)
    else:
        for k in ("amount", "sip", "period", "since", "start"):
            p.pop(k)
    return runner().start("research.time_machine", p, user_id=user.id, role=user.role).view()


# ---------------------------------------------------------------------- dalal: mutual funds
@router.get("/research/mf/search")
def mf_search(_: CurrentUser, q: str = Query(..., max_length=80)):
    return stock.mf_search(q)


@router.get("/research/mf/fund/{code}")
def mf_fund(code: int, _: CurrentUser):
    return stock.mf_analyse(code)


@router.get("/research/mf/holdings")
def mf_holdings(user: CurrentUser):
    return {"funds": stock.mf_list(user.id)}


class FundIn(BaseModel):
    code: int
    name: str = Field("", max_length=150)
    units: float = 0
    invested: float = 0


class FundsIn(BaseModel):
    funds: list[FundIn] = Field(default_factory=list, max_length=100)


@router.put("/research/mf/holdings")
def mf_save(body: FundsIn, user: CurrentUser, db: DB):
    funds = stock.mf_save(user.id, [f.model_dump() for f in body.funds])
    audit(db, user, "research.mf_holdings_saved", funds=len(funds))
    return {"funds": funds}


@router.post("/research/mf/portfolio", status_code=202)
def mf_portfolio(user: CurrentUser):
    return runner().start("research.mf_portfolio", {}, user_id=user.id, role=user.role).view()


# ---------------------------------------------------------------------- dalal: Bull vs Bear (AI tool, off by default)
@router.get("/research/debate/status")
def debate_status(_: CurrentUser):
    return stock.debate_status()


@router.post("/research/debate", status_code=202)
def debate(body: StockIn, user: TraderUser, db: DB):
    st = stock.debate_status()
    if not st["enabled"]:
        from app.core.errors import Forbidden
        raise Forbidden(st["message"], code="feature_disabled")
    s = stock.sym(body.symbol)
    audit(db, user, "research.debate_started", s)
    return runner().start("research.debate", {"symbol": s}, user_id=user.id, role=user.role).view()


# ---------------------------------------------------------------------- market-lab: research note
@router.get("/research/note")
def research_note(_: CurrentUser, symbol: str = SYM, fresh: bool = False):
    inst = fund.instrument(symbol, with_sector=False)
    if inst["kind"] != "equity" or inst["exchange"] != "NSE":
        from app.core.errors import AppError
        raise AppError("Research notes cover NSE stocks (indices and BSE-only stocks have no NSE filings).",
                       code="validation_error")
    return note.report(inst["symbol"], fresh=fresh)


# ---------------------------------------------------------------------- MIT: fundamentals
@router.get("/fundamentals/{symbol}")
async def fundamentals(symbol: str, _: CurrentUser):
    return await fund.report(symbol)


@router.get("/research/summary/{symbol}")
async def summary(symbol: str, _: CurrentUser, lang: str = Query("hinglish", pattern="^(en|hinglish)$")):
    return await fund.summary(symbol, lang)


@router.post("/fundamentals/import")
def import_fundamentals(payload: dict, user: TraderUser, db: DB):
    r = fund.import_json(payload)
    audit(db, user, "fundamentals.import_json", r["symbol"], periods=r["periods"])
    return r


async def _body(request: Request) -> tuple[bytes, str]:
    body = await request.body()
    return body, (request.headers.get("x-filename") or "upload")[:200]


@router.post("/fundamentals/{symbol}/xbrl")
async def import_xbrl(symbol: str, request: Request, user: TraderUser, db: DB, force: bool = False):
    body, name = await _body(request)
    r = await asyncio.to_thread(fund.import_xbrl, symbol, body, name, force)
    audit(db, user, "fundamentals.import_xbrl", r["symbol"], file=name)
    return r


@router.post("/fundamentals/{symbol}/screener")
async def import_screener(symbol: str, request: Request, user: TraderUser, db: DB):
    body, name = await _body(request)
    r = await asyncio.to_thread(fund.import_screener, symbol, body, name)
    audit(db, user, "fundamentals.import_screener", r["symbol"], file=name)
    return r


class DescriptionIn(BaseModel):
    text: str = Field(..., max_length=20000)
    source: str = Field("Annual report", max_length=200)


@router.put("/fundamentals/{symbol}/description")
def set_description(symbol: str, body: DescriptionIn, user: TraderUser, db: DB):
    r = fund.set_description(symbol, body.text, body.source)
    audit(db, user, "fundamentals.description", symbol.upper())
    return r


@router.get("/fundamentals/{symbol}/official")
def get_official(symbol: str, _: CurrentUser):
    return fund.official_view(symbol)


@router.delete("/fundamentals/{symbol}/official")
def delete_official(symbol: str, user: AdminUser, db: DB):
    r = fund.delete_official(symbol)
    audit(db, user, "fundamentals.official_deleted", symbol.upper())
    return r


class WeightsIn(BaseModel):
    business_quality: float = 20
    financial_strength: float = 20
    growth_consistency: float = 15
    cash_flow_quality: float = 15
    valuation: float = 15
    risk_governance: float = 15


@router.get("/research/score-weights")
def get_weights(_: CurrentUser):
    return fund.get_weights()


@router.put("/research/score-weights")
def put_weights(body: WeightsIn, user: AdminUser, db: DB):
    w = fund.set_weights(body.model_dump())
    audit(db, user, "fundamentals.score_weights", **w)
    return w


@router.get("/research/feeds/nse-filings")
def nse_feed(_: CurrentUser):
    return fund.nse_feed_status()


@router.post("/research/feeds/nse-filings/check", status_code=202)
def nse_feed_check(user: AdminUser):
    return runner().start("research.nse_filings", {}, user_id=user.id, role=user.role).view()


@router.get("/research/feeds/screener-watch")
def screener_watch(_: CurrentUser):
    return fund.screener_watch_status()


@router.post("/research/feeds/screener-watch/scan")
def screener_scan(user: AdminUser):
    st = dict(fund.scan_downloads())
    st.pop("done", None)
    return st
