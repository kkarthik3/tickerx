"""Audit trail for state changes (replaces dalal-street-dashboard's state/audit.log)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.db.models import AuditLog, User

from .logging import get_logger

log = get_logger("app.audit")


def audit(db: Session, user: User | None, action: str, target: str = "", **details) -> None:
    db.add(AuditLog(user_id=user.id if user else None,
                    username=user.username if user else "system",
                    action=action, target=target, details=details))
    log.info("audit %s %s", action, target,
             extra={"extra_fields": {"user": user.username if user else "system"}})
