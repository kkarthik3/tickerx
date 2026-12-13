"""Backtest run history (``backtest_runs``): every PyneCore run, order-block backtest and strategy-lab research run.

The originals kept none (tredye-noti printed its order-block report to the console; market-lab overwrote its
summary files; PyneCore writes CSVs per run). Large outputs stay where they were: market-lab's trade logs in
the lab folder, PyneCore's CSVs in its work folder. A run's ``result`` holds what its page shows.
"""
from __future__ import annotations

import time
from contextlib import contextmanager
from typing import Any, Iterator

from app.core.errors import AppError, NotFound

KINDS = ("pyne", "orderblock", "lab_swing", "lab_intraday")


def record(kind: str, title: str, params: dict, status: str, summary: dict, result: dict, error: str | None,
           seconds: float, user_id: int | None) -> int:
    from app.db.base import session_scope
    from app.db.domain_models import BacktestRun
    with session_scope() as db:
        row = BacktestRun(kind=kind, title=title[:240], params=params, status=status, summary=summary, result=result,
                          error=error, seconds=round(seconds, 2), user_id=user_id)
        db.add(row)
        db.flush()
        return row.id


@contextmanager
def recorded(kind: str, title: str, params: dict, job: Any = None) -> Iterator[dict]:
    """Record the run the block performs: the block fills ``out["summary"]`` / ``out["result"]``; a failure is
    recorded with its message and raised again."""
    t0, out = time.time(), {"summary": {}, "result": {}}
    uid = getattr(job, "user_id", None)
    try:
        yield out
    except AppError as e:
        record(kind, title, params, "error", {}, {}, e.message, time.time() - t0, uid)
        raise
    except Exception as e:  # noqa: BLE001
        record(kind, title, params, "error", {}, {}, f"{type(e).__name__}: {e}", time.time() - t0, uid)
        raise
    out["id"] = record(kind, title, params, "done", out["summary"], out["result"], None, time.time() - t0, uid)


def _row(o, full: bool = False) -> dict:
    d = {"id": o.id, "kind": o.kind, "title": o.title, "params": o.params, "status": o.status, "summary": o.summary,
         "error": o.error, "seconds": o.seconds, "user_id": o.user_id,
         "created_at": o.created_at.isoformat() if o.created_at else None}
    if full:
        d["result"] = o.result
    return d


def list_runs(db, kind: str | None = None, limit: int = 50) -> list[dict]:
    from app.db.domain_models import BacktestRun
    q = db.query(BacktestRun)
    if kind:
        q = q.filter(BacktestRun.kind == kind)
    return [_row(o) for o in q.order_by(BacktestRun.id.desc()).limit(limit).all()]


def get_run(db, run_id: int) -> dict:
    from app.db.domain_models import BacktestRun
    o = db.get(BacktestRun, run_id)
    if o is None:
        raise NotFound("backtest run not found")
    return _row(o, full=True)


def delete_run(db, run_id: int, user) -> None:
    from app.db.domain_models import BacktestRun
    o = db.get(BacktestRun, run_id)
    if o is None:
        raise NotFound("backtest run not found")
    if user.role != "admin" and o.user_id != user.id:
        raise AppError("Only the person who ran it or an admin can delete a run.", status=403, code="forbidden")
    db.delete(o)
