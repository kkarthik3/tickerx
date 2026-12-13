"""System endpoints: health, status, market clock, jobs, scheduler."""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text

from app import __version__
from app.core import market_hours
from app.core.errors import NotFound
from app.core.security import DB, AdminUser, CurrentUser
from app.db.models import ScheduledTask
from app.jobs.runner import runner
from app.jobs.scheduler import SCHEDULER
from app.modules import module_status
from app.realtime.hub import HUB

router = APIRouter(tags=["system"])


@router.get("/health")
def health(db: DB) -> dict:
    """Public liveness/readiness probe."""
    db.execute(text("SELECT 1"))
    return {"status": "ok", "version": __version__}


@router.get("/system/status")
def status(_: CurrentUser) -> dict:
    return {"version": __version__, "clock": market_hours.clock(), "ws_clients": HUB.client_count,
            "modules": module_status()}


@router.get("/market/clock")
def clock(_: CurrentUser) -> dict:
    return market_hours.clock()


@router.get("/market/holidays")
def holidays(_: CurrentUser) -> dict:
    return {"holidays": market_hours.holidays(), "source": market_hours.clock()["holiday_source"]}


# Jobs ----------------------------------------------------------------------------
class JobStart(BaseModel):
    name: str
    params: dict = {}


@router.get("/jobs")
def list_jobs(user: CurrentUser) -> dict:
    return {"jobs": runner().list(user_id=None if user.role == "admin" else user.id)}


@router.get("/jobs/specs")
def job_specs(_: CurrentUser) -> list[dict]:
    return runner().specs()


@router.post("/jobs", status_code=202)
def start_job(body: JobStart, user: CurrentUser) -> dict:
    return runner().start(body.name, body.params, user_id=user.id, role=user.role).view()


@router.get("/jobs/{job_id}")
def get_job(job_id: str, user: CurrentUser) -> dict:
    return runner().get(job_id, user_id=user.id).view(with_result=True)


# Scheduler -----------------------------------------------------------------------
class TaskUpdate(BaseModel):
    enabled: bool | None = None
    interval_seconds: int | None = None


@router.get("/scheduler")
def scheduler_tasks(_: CurrentUser, db: DB) -> list[dict]:
    return SCHEDULER.describe(db)


@router.patch("/scheduler/{name}")
def update_task(name: str, body: TaskUpdate, admin: AdminUser, db: DB) -> list[dict]:
    from app.core.audit import audit
    row = db.get(ScheduledTask, name)
    if row is None:
        raise NotFound("Unknown task")
    if body.enabled is not None:
        row.enabled = body.enabled
    if body.interval_seconds is not None:
        row.interval_seconds = max(5, body.interval_seconds)
    audit(db, admin, "scheduler.update", name, **body.model_dump(exclude_none=True))
    db.flush()
    return SCHEDULER.describe(db)


@router.post("/scheduler/{name}/run")
async def run_task(name: str, _: AdminUser) -> dict:
    if name not in SCHEDULER.names():
        raise NotFound("Unknown task")
    return {"name": name, "status": await SCHEDULER.run_now(name)}
