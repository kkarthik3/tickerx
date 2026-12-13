"""Strategies & backtesting API (Phase 6).

- market-lab ``/api/lab/summary``, ``/api/lab/swing`` and ``/api/lab/trades`` → ``/strategies/lab/*``.
- Backtest runs (PyneCore, order-block retests, lab research) → ``/strategies/runs``.
- The PyneCore catalogue → ``/strategies/pyne/*``.

Runs themselves are jobs (``POST /jobs``): ``lab.data``, ``lab.swing``, ``lab.intraday``,
``orderflow.ob_backtest``, ``pyne.run`` (trader or admin) and ``pyne.catalog`` (admin).
"""
from __future__ import annotations

import re

from fastapi import APIRouter, Query
from sqlalchemy import or_

from app.core.audit import audit
from app.core.errors import AppError, NotFound
from app.core.security import DB, CurrentUser, TraderUser
from app.strategies import lab_service as lab
from app.strategies import pyne, runs

router = APIRouter(tags=["strategies"])
SYM = re.compile(r"^[A-Za-z0-9&\-_ .]{1,32}$")


class BadInput(AppError):
    status, code = 400, "validation_error"


# ---------------------------------------------------------------------- strategy lab (market-lab)
@router.get("/strategies/lab/status")
def lab_status(_: CurrentUser):
    return lab.status()


@router.get("/strategies/lab/lists")
def lab_lists(_: CurrentUser):
    return lab.strategy_lists()


@router.get("/strategies/lab/journal")
def lab_journal(_: CurrentUser):
    """market-lab ``/api/lab/journal``: the index ORB paper journal (Phase 7)."""
    return lab.journal()


@router.get("/strategies/lab/summary")
def lab_summary(_: CurrentUser):
    return lab.lab_summary()


@router.get("/strategies/lab/swing")
def swing_summary(_: CurrentUser):
    return lab.swing_summary()


@router.get("/strategies/lab/trades")
def lab_trades(_: CurrentUser, symbol: str = Query(..., max_length=32), tf: str = Query("5m", max_length=4),
               strat: str | None = Query(None, max_length=40), trend: str | None = Query(None, max_length=4),
               exit: str | None = Query(None, max_length=20), system: str = Query("auto", max_length=10)):
    if not SYM.match(symbol):
        raise BadInput("bad symbol")
    if system not in ("auto", "swing", "intraday"):
        raise BadInput("system must be auto, swing or intraday")
    if trend and trend not in lab.TRENDS:
        raise BadInput("trend must be one of " + ", ".join(lab.TRENDS))
    return lab.trades(symbol, tf, strat, trend, exit, system)


# ---------------------------------------------------------------------- backtest runs
@router.get("/strategies/runs")
def list_runs(_: CurrentUser, db: DB, kind: str | None = Query(None, max_length=20), limit: int = Query(50, ge=1, le=200)):
    if kind and kind not in runs.KINDS:
        raise BadInput("kind must be one of " + ", ".join(runs.KINDS))
    return {"runs": runs.list_runs(db, kind, limit)}


@router.get("/strategies/runs/{run_id}")
def get_run(run_id: int, _: CurrentUser, db: DB):
    return runs.get_run(db, run_id)


@router.delete("/strategies/runs/{run_id}", status_code=204)
def delete_run(run_id: int, user: TraderUser, db: DB):
    runs.delete_run(db, run_id, user)
    audit(db, user, "strategies.run_delete", str(run_id))


# ---------------------------------------------------------------------- PyneCore catalogue
@router.get("/strategies/pyne/status")
def pyne_status(_: CurrentUser, db: DB):
    from app.db.domain_models import StrategyCatalog
    st = pyne.runtime_status()
    st["catalog"] = {k: db.query(StrategyCatalog).filter(StrategyCatalog.kind == k).count()
                     for k in ("strategy", "indicator")}
    return st


@router.get("/strategies/pyne/catalog")
def pyne_catalog(_: CurrentUser, db: DB, kind: str | None = Query(None, max_length=12),
                 q: str | None = Query(None, max_length=80), category: str | None = Query(None, max_length=12),
                 licence: str | None = Query(None, max_length=40), overlay: bool | None = None,
                 limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0)):
    from app.db.domain_models import StrategyCatalog as C
    qry = db.query(C)
    if kind:
        qry = qry.filter(C.kind == kind)
    if category:
        qry = qry.filter(C.category == category)
    if licence:
        qry = qry.filter(C.licence.is_(None) if licence == "none" else C.licence == licence)
    if overlay is not None:
        qry = qry.filter(C.overlay == overlay)
    if q:
        like = f"%{q.strip()}%"
        qry = qry.filter(or_(C.title.ilike(like), C.author.ilike(like), C.id.ilike(like)))
    total = qry.count()
    rows = qry.order_by(C.title).offset(offset).limit(limit).all()
    return {"total": total, "items": [pyne.catalog_row(o) for o in rows]}


@router.get("/strategies/pyne/catalog/{script_id}")
def pyne_script(script_id: str, _: CurrentUser, db: DB):
    from app.db.domain_models import StrategyCatalog
    o = db.get(StrategyCatalog, script_id)
    if o is None:
        raise NotFound("unknown script")
    return pyne.catalog_row(o)
