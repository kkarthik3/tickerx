"""Typed access to the ``settings`` table (global or per-user key/JSON values)."""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Setting


def get_value(db: Session, scope: str, key: str, default: Any = None, user_id: int | None = None) -> Any:
    row = db.scalar(select(Setting).where(Setting.scope == scope, Setting.key == key,
                                          Setting.user_id.is_(None) if user_id is None
                                          else Setting.user_id == user_id))
    return default if row is None else row.value


def set_value(db: Session, scope: str, key: str, value: Any, user_id: int | None = None) -> None:
    row = db.scalar(select(Setting).where(Setting.scope == scope, Setting.key == key,
                                          Setting.user_id.is_(None) if user_id is None
                                          else Setting.user_id == user_id))
    if row is None:
        db.add(Setting(scope=scope, key=key, value=value, user_id=user_id))
    else:
        row.value = value


def scope_values(db: Session, scope: str, user_id: int | None = None) -> dict[str, Any]:
    rows = db.scalars(select(Setting).where(Setting.scope == scope,
                                            Setting.user_id.is_(None) if user_id is None
                                            else Setting.user_id == user_id))
    return {r.key: r.value for r in rows}
