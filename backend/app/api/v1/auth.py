"""Authentication endpoints: first-run setup, login, token refresh, logout, profile."""
from __future__ import annotations

import threading
import time

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.core.audit import audit
from app.core.errors import AppError, Conflict, Unauthorized
from app.core.security import (DB, CurrentUser, create_access_token, hash_password,
                               issue_refresh_token, revoke_refresh_token, rotate_refresh_token,
                               validate_password, verify_password)
from app.db.base import utcnow
from app.db.models import User

router = APIRouter(prefix="/auth", tags=["auth"])

# Login throttling: at most 5 failures per (ip, username) per 5 minutes
_FAILS: dict[tuple[str, str], list[float]] = {}
_FAIL_LOCK = threading.Lock()
MAX_FAILS, WINDOW = 5, 300


def _check_throttle(key: tuple[str, str]) -> None:
    with _FAIL_LOCK:
        recent = [t for t in _FAILS.get(key, []) if t > time.time() - WINDOW]
        _FAILS[key] = recent
        if len(recent) >= MAX_FAILS:
            raise AppError("Too many failed logins, try again in a few minutes",
                           code="login_throttled", status=429)


def _record_fail(key: tuple[str, str]) -> None:
    with _FAIL_LOCK:
        _FAILS.setdefault(key, []).append(time.time())


class UserOut(BaseModel):
    id: int
    username: str
    display_name: str
    role: str
    is_active: bool
    preferences: dict

    @classmethod
    def of(cls, u: User) -> "UserOut":
        return cls(id=u.id, username=u.username, display_name=u.display_name, role=u.role,
                   is_active=u.is_active, preferences=u.preferences or {})


class SetupIn(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str
    display_name: str = ""


class LoginIn(BaseModel):
    username: str
    password: str


class RefreshIn(BaseModel):
    refresh_token: str


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user: UserOut


class PasswordIn(BaseModel):
    current_password: str
    new_password: str


@router.get("/status")
def auth_status(db: DB) -> dict:
    """Public: tells the UI whether first-run admin setup is still needed."""
    return {"setup_required": (db.scalar(select(func.count()).select_from(User)) or 0) == 0}


@router.post("/setup", response_model=TokenOut)
def setup(body: SetupIn, db: DB) -> TokenOut:
    if (db.scalar(select(func.count()).select_from(User)) or 0) > 0:
        raise Conflict("Setup already completed", code="setup_done")
    validate_password(body.password)
    user = User(username=body.username, display_name=body.display_name or body.username,
                password_hash=hash_password(body.password), role="admin", last_login_at=utcnow())
    db.add(user)
    db.flush()
    audit(db, user, "auth.setup", user.username)
    return TokenOut(access_token=create_access_token(user), refresh_token=issue_refresh_token(db, user),
                    user=UserOut.of(user))


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, request: Request, db: DB) -> TokenOut:
    key = (request.client.host if request.client else "?", body.username.lower())
    _check_throttle(key)
    user = db.scalar(select(User).where(func.lower(User.username) == body.username.lower()))
    if user is None or not user.is_active or not verify_password(body.password, user.password_hash):
        _record_fail(key)
        raise Unauthorized("Invalid username or password", code="invalid_credentials")
    user.last_login_at = utcnow()
    audit(db, user, "auth.login", user.username)
    return TokenOut(access_token=create_access_token(user), refresh_token=issue_refresh_token(db, user),
                    user=UserOut.of(user))


@router.post("/refresh", response_model=TokenOut)
def refresh(body: RefreshIn, db: DB) -> TokenOut:
    user, new_refresh = rotate_refresh_token(db, body.refresh_token)
    return TokenOut(access_token=create_access_token(user), refresh_token=new_refresh, user=UserOut.of(user))


@router.post("/logout")
def logout(body: RefreshIn, db: DB) -> dict:
    revoke_refresh_token(db, body.refresh_token)
    return {"ok": True}


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> UserOut:
    return UserOut.of(user)


@router.put("/me/password")
def change_password(body: PasswordIn, user: CurrentUser, db: DB) -> dict:
    if not verify_password(body.current_password, user.password_hash):
        raise Unauthorized("Current password is wrong", code="invalid_credentials")
    validate_password(body.new_password)
    u = db.merge(user)
    u.password_hash = hash_password(body.new_password)
    audit(db, u, "auth.password_change", u.username)
    return {"ok": True}


@router.put("/me/preferences", response_model=UserOut)
def set_preferences(prefs: dict, user: CurrentUser, db: DB) -> UserOut:
    u = db.merge(user)
    merged = dict(u.preferences or {})
    merged.update(prefs)
    u.preferences = merged
    return UserOut.of(u)
