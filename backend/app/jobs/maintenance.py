"""Housekeeping task: prune expired refresh tokens and old job history."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import delete, or_

from app.db.base import session_scope, utcnow
from app.db.models import JobRecord, RefreshToken

JOB_HISTORY_DAYS = 30


def prune() -> dict:
    now = utcnow()
    with session_scope() as db:
        tokens = db.execute(delete(RefreshToken).where(
            or_(RefreshToken.expires_at < now, RefreshToken.revoked.is_(True)))).rowcount
        jobs = db.execute(delete(JobRecord).where(
            JobRecord.started_at < now - timedelta(days=JOB_HISTORY_DAYS))).rowcount
    return {"refresh_tokens_removed": tokens, "job_records_removed": jobs}
