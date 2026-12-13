"""Administration: users & roles, secrets (write-only), global settings, audit log."""
from __future__ import annotations

import re

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.core.audit import audit
from app.core.errors import AppError, Conflict, NotFound
from app.core.secrets import delete_secret, set_secret
from app.core.security import DB, AdminUser, hash_password, validate_password
from app.core.settings_store import scope_values, set_value
from app.db.models import ROLES, AuditLog, SecretIndex, User

from .auth import UserOut

router = APIRouter(tags=["admin"])

RESERVED_SECRETS = {"jwt_secret"}
SECRET_NAME_RE = re.compile(r"^[a-z0-9_]{3,64}$")


# Users -----------------------------------------------------------------------
class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str
    display_name: str = ""
    role: str = "viewer"


class UserUpdate(BaseModel):
    display_name: str | None = None
    role: str | None = None
    is_active: bool | None = None
    password: str | None = None


def _admins(db) -> int:
    return db.scalar(select(func.count()).select_from(User).where(User.role == "admin",
                                                                  User.is_active.is_(True))) or 0


@router.get("/users", response_model=list[UserOut])
def list_users(_: AdminUser, db: DB):
    return [UserOut.of(u) for u in db.scalars(select(User).order_by(User.id))]


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(body: UserCreate, admin: AdminUser, db: DB):
    if body.role not in ROLES:
        raise AppError(f"role must be one of {ROLES}", code="invalid_role")
    if db.scalar(select(User).where(func.lower(User.username) == body.username.lower())):
        raise Conflict("Username already exists")
    validate_password(body.password)
    u = User(username=body.username, display_name=body.display_name or body.username,
             password_hash=hash_password(body.password), role=body.role)
    db.add(u)
    db.flush()
    audit(db, admin, "user.create", u.username, role=u.role)
    return UserOut.of(u)


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: int, body: UserUpdate, admin: AdminUser, db: DB):
    u = db.get(User, user_id)
    if u is None:
        raise NotFound("User not found")
    demoting = (body.role is not None and body.role != "admin") or body.is_active is False
    if u.role == "admin" and demoting and _admins(db) <= 1:
        raise Conflict("Cannot remove the last active admin", code="last_admin")
    if body.role is not None:
        if body.role not in ROLES:
            raise AppError(f"role must be one of {ROLES}", code="invalid_role")
        u.role = body.role
    if body.display_name is not None:
        u.display_name = body.display_name
    if body.is_active is not None:
        u.is_active = body.is_active
    if body.password:
        validate_password(body.password)
        u.password_hash = hash_password(body.password)
    audit(db, admin, "user.update", u.username,
          changes={k: v for k, v in body.model_dump(exclude_none=True).items() if k != "password"},
          password_reset=bool(body.password))
    return UserOut.of(u)


@router.delete("/users/{user_id}")
def delete_user(user_id: int, admin: AdminUser, db: DB):
    u = db.get(User, user_id)
    if u is None:
        raise NotFound("User not found")
    if u.id == admin.id:
        raise Conflict("You cannot delete your own account")
    if u.role == "admin" and _admins(db) <= 1:
        raise Conflict("Cannot remove the last active admin", code="last_admin")
    audit(db, admin, "user.delete", u.username)
    db.delete(u)
    return {"ok": True}


# Secrets ---------------------------------------------------------------------
class SecretIn(BaseModel):
    value: str = Field(min_length=1, max_length=8192)
    provider: str = ""


@router.get("/secrets")
def list_secrets(_: AdminUser, db: DB):
    """Names of stored secrets only; values are write-only."""
    return [{"name": s.name, "provider": s.provider, "updated_at": s.updated_at, "updated_by": s.updated_by}
            for s in db.scalars(select(SecretIndex).order_by(SecretIndex.name))]


def store_secret(db, admin: User, name: str, value: str, provider: str = "") -> None:
    """Store a secret value and record its name (never its value) in ``secrets_index``."""
    if not SECRET_NAME_RE.match(name) or name in RESERVED_SECRETS:
        raise AppError("Invalid secret name", code="invalid_secret_name")
    set_secret(name, value)
    row = db.get(SecretIndex, name)
    if row is None:
        db.add(SecretIndex(name=name, provider=provider, updated_by=admin.username))
    else:
        row.provider, row.updated_by = provider or row.provider, admin.username
    audit(db, admin, "secret.set", name)


@router.put("/secrets/{name}")
def put_secret(name: str, body: SecretIn, admin: AdminUser, db: DB):
    store_secret(db, admin, name, body.value, body.provider)
    return {"ok": True, "name": name}


@router.delete("/secrets/{name}")
def remove_secret(name: str, admin: AdminUser, db: DB):
    if name in RESERVED_SECRETS:
        raise AppError("Reserved secret", code="invalid_secret_name")
    delete_secret(name)
    row = db.get(SecretIndex, name)
    if row:
        db.delete(row)
    audit(db, admin, "secret.delete", name)
    return {"ok": True}


# Global settings ---------------------------------------------------------------
@router.get("/settings/{scope}")
def get_settings_scope(scope: str, _: AdminUser, db: DB):
    return scope_values(db, scope)


@router.put("/settings/{scope}")
def put_settings_scope(scope: str, values: dict, admin: AdminUser, db: DB):
    for k, v in values.items():
        set_value(db, scope, k, v)
    audit(db, admin, "settings.update", scope, keys=sorted(values))
    return scope_values(db, scope)


# Audit -------------------------------------------------------------------------
@router.get("/audit")
def audit_log(_: AdminUser, db: DB, limit: int = Query(100, ge=1, le=1000), action: str | None = None):
    q = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if action:
        q = q.where(AuditLog.action.like(f"{action}%"))
    return [{"id": a.id, "ts": a.ts, "username": a.username, "action": a.action, "target": a.target,
             "details": a.details} for a in db.scalars(q)]
