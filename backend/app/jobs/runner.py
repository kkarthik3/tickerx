"""Background job runner.

Semantics ported from dalal-street-dashboard (``server.py`` JOBS): a slow request runs as a
job; asking for the same thing twice joins the running job; a job finished in the last 20 s is
reused; progress is reported as (done, total, what); finished jobs are kept for an hour.
Additions: results are pushed on the ``jobs`` WebSocket topic and every finished job is
recorded in the ``jobs`` table.
"""
from __future__ import annotations

import inspect
import json
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable

from app.core.errors import AppError, Forbidden, NotFound
from app.core.logging import get_logger
from app.db.base import session_scope, utcnow
from app.db.models import JobRecord
from app.realtime.hub import HUB

log = get_logger("app.jobs")
REUSE_SECONDS = 20
ROLE_RANK = {"viewer": 0, "trader": 1, "admin": 2}


@dataclass
class JobSpec:
    name: str
    fn: Callable[..., Any]
    label: str
    min_role: str = "viewer"
    label_param: str | None = None  # e.g. "symbol" → "Stock analysis · RELIANCE"
    per_user: bool = False  # the job reads the caller's own data: run for the caller only, result for the caller only


@dataclass
class Job:
    id: str
    key: str
    name: str
    label: str
    params: dict
    user_id: int | None
    state: str = "running"  # running | done | error
    started: float = field(default_factory=time.time)
    ended: float | None = None
    done: int = 0
    total: int = 0
    what: str = ""
    result: Any = None
    error: str | None = None
    per_user: bool = False

    def visible_to(self, user_id: int) -> bool:
        """A per-user job's progress and result belong to the user who started it."""
        return not self.per_user or self.user_id == user_id

    def view(self, with_result: bool = False) -> dict:
        v = {"id": self.id, "name": self.name, "label": self.label, "params": self.params,
             "state": self.state, "started": self.started, "ended": self.ended,
             "progress": {"done": self.done, "total": self.total, "what": self.what},
             "error": self.error}
        if with_result and self.state == "done":
            v["result"] = self.result
        return v


class JobProgress:
    """Handed to job functions that accept a ``job`` parameter."""

    def __init__(self, runner: "JobRunner", job: Job) -> None:
        self._runner, self._job = runner, job

    @property
    def user_id(self) -> int | None:
        """Who started the job (``None`` for the scheduler), for jobs that record what they did."""
        return self._job.user_id

    def progress(self, done: int, total: int, what: str = "") -> None:
        self._job.done, self._job.total, self._job.what = done, total, what
        self._runner.publish(self._job)


class JobRunner:
    def __init__(self, workers: int = 4, retention_seconds: int = 3600) -> None:
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="job")
        self._specs: dict[str, JobSpec] = {}
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._retention = retention_seconds

    # registry -------------------------------------------------------------
    def register(self, name: str, fn: Callable[..., Any], label: str, min_role: str = "viewer",
                 label_param: str | None = None, per_user: bool = False) -> None:
        """``per_user``: the function takes ``user_id`` and works on that user's own data. The runner passes the
        caller's id (a ``user_id`` in the request is ignored), never hands one user's job to another, and sends
        its progress only to the caller's windows."""
        self._specs[name] = JobSpec(name, fn, label, min_role, label_param, per_user)

    @staticmethod
    def publish(job: Job) -> None:
        HUB.publish("jobs", job.view(), user_id=job.user_id if job.per_user else None)

    def specs(self) -> list[dict]:
        return [{"name": s.name, "label": s.label, "min_role": s.min_role} for s in self._specs.values()]

    # lifecycle ------------------------------------------------------------
    def _purge(self) -> None:
        cutoff = time.time() - self._retention
        for jid in [j.id for j in self._jobs.values() if j.ended and j.ended < cutoff]:
            self._jobs.pop(jid, None)

    def start(self, name: str, params: dict | None, user_id: int | None = None, role: str = "admin") -> Job:
        spec = self._specs.get(name)
        if spec is None:
            raise NotFound(f"Unknown job '{name}'")
        if ROLE_RANK[role] < ROLE_RANK[spec.min_role]:
            raise Forbidden(f"Job '{name}' requires role '{spec.min_role}'")
        params = dict(params or {})
        if spec.per_user:
            if user_id is None:
                raise Forbidden(f"Job '{name}' runs for a signed-in user only")
            params.pop("user_id", None)
        key = name + ":" + json.dumps(params, sort_keys=True, default=str) + (f":u{user_id}" if spec.per_user else "")
        with self._lock:
            self._purge()
            for j in self._jobs.values():
                if j.key == key and (j.state == "running" or
                                     (j.state == "done" and j.ended and time.time() - j.ended < REUSE_SECONDS)):
                    return j
            label = spec.label
            if spec.label_param and params.get(spec.label_param):
                label += f" · {params[spec.label_param]}"
            job = Job(id=uuid.uuid4().hex[:12], key=key, name=name, label=label, params=params,
                      user_id=user_id, per_user=spec.per_user)
            self._jobs[job.id] = job
        self.publish(job)
        self._pool.submit(self._run, spec, job)
        return job

    def _run(self, spec: JobSpec, job: Job) -> None:
        kwargs = dict(job.params)
        if spec.per_user:
            kwargs["user_id"] = job.user_id
        if "job" in inspect.signature(spec.fn).parameters:
            kwargs["job"] = JobProgress(self, job)
        try:
            job.result = spec.fn(**kwargs)
            job.state = "done"
        except AppError as e:
            job.state, job.error = "error", e.message
        except Exception as e:  # noqa: BLE001 - job failures must never kill the worker
            job.state, job.error = "error", f"{type(e).__name__}: {e}"
            log.error("job %s failed\n%s", job.name, traceback.format_exc())
        job.ended = time.time()
        self.publish(job)
        try:
            with session_scope() as db:
                db.add(JobRecord(id=job.id, name=job.name, label=job.label, state=job.state,
                                 params=job.params, error=job.error, user_id=job.user_id,
                                 ended_at=utcnow()))
        except Exception:  # noqa: BLE001
            log.exception("could not record job %s", job.id)

    def get(self, job_id: str, user_id: int | None = None) -> Job:
        """With ``user_id``, another user's per-user job is reported as unknown."""
        job = self._jobs.get(job_id)
        if job is None or (user_id is not None and not job.visible_to(user_id)):
            raise NotFound("Job expired or unknown", code="job_expired")
        return job

    def list(self, user_id: int | None = None, limit: int = 15) -> list[dict]:
        with self._lock:
            jobs = sorted(self._jobs.values(), key=lambda j: j.started, reverse=True)
        if user_id is not None:
            jobs = [j for j in jobs if j.user_id in (user_id, None) and j.visible_to(user_id)]
        return [j.view() for j in jobs[:limit]]

    def run_sync(self, name: str, params: dict | None = None) -> Any:
        """Run a registered job inline (used by the scheduler and tests)."""
        spec = self._specs[name]
        return spec.fn(**(params or {}))

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


RUNNER: JobRunner | None = None


def runner() -> JobRunner:
    if RUNNER is None:
        raise RuntimeError("Job runner not started")
    return RUNNER


def init_runner(workers: int, retention: int) -> JobRunner:
    global RUNNER
    RUNNER = JobRunner(workers, retention)
    return RUNNER
