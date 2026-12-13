"""Authentication and authorisation: argon2 password hashes, JWT access tokens, rotating
refresh tokens, role-based access (admin > trader > viewer)."""
from __future__ import annotations

import hashlib
import secrets as pysecrets
from datetime import timedelta
from typing import Annotated

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.base import get_db, utcnow
from app.db.models import ROLES, RefreshToken, User

from .config import get_settings
from .errors import Forbidden, Unauthorized
from .secrets import get_secret, set_secret

_ph = PasswordHasher()
ROLE_RANK = {"viewer": 0, "trader": 1, "admin": 2}
JWT_ALG = "HS256"
_jwt_secret_cache: str | None = None


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return _ph.verify(hashed, password)
    except VerificationError:
        return False
    except Exception:
        return False


def validate_password(password: str) -> None:
    from .errors import AppError
    if len(password) < 10:
        raise AppError("Password must be at least 10 characters", code="weak_password")


def jwt_secret() -> str:
    """UTP_JWT_SECRET if set, else a random secret generated once and kept in the keyring."""
    global _jwt_secret_cache
    if _jwt_secret_cache:
        return _jwt_secret_cache
    s = get_settings().jwt_secret
    if not s:
        s = get_secret("jwt_secret") or ""
        if not s:
            s = pysecrets.token_urlsafe(48)
            set_secret("jwt_secret", s)
    _jwt_secret_cache = s
    return s


def reset_jwt_cache() -> None:
    global _jwt_secret_cache
    _jwt_secret_cache = None


def create_access_token(user: User) -> str:
    now = utcnow()
    payload = {"sub": str(user.id), "usr": user.username, "role": user.role, "iat": now,
               "exp": now + timedelta(minutes=get_settings().access_token_minutes), "typ": "access"}
    return jwt.encode(payload, jwt_secret(), algorithm=JWT_ALG)


def decode_access_token(token: str) -> dict:
    try:
        data = jwt.decode(token, jwt_secret(), algorithms=[JWT_ALG])
    except jwt.ExpiredSignatureError as e:
        raise Unauthorized("Session expired", code="token_expired") from e
    except jwt.PyJWTError as e:
        raise Unauthorized("Invalid token") from e
    if data.get("typ") != "access":
        raise Unauthorized("Invalid token type")
    return data


def _hash_refresh(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_refresh_token(db: Session, user: User) -> str:
    raw = pysecrets.token_urlsafe(48)
    db.add(RefreshToken(user_id=user.id, token_hash=_hash_refresh(raw),
                        expires_at=utcnow() + timedelta(days=get_settings().refresh_token_days)))
    return raw


def rotate_refresh_token(db: Session, raw: str) -> tuple[User, str]:
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == _hash_refresh(raw)))
    if row is None or row.revoked or row.expires_at < utcnow():
        raise Unauthorized("Refresh token invalid or expired", code="refresh_invalid")
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        raise Unauthorized("Account disabled")
    row.revoked = True
    return user, issue_refresh_token(db, user)


def revoke_refresh_token(db: Session, raw: str) -> None:
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == _hash_refresh(raw)))
    if row:
        row.revoked = True


def _bearer(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    raise Unauthorized("Missing bearer token")


def current_user(request: Request, db: Annotated[Session, Depends(get_db)]) -> User:
    data = decode_access_token(_bearer(request))
    user = db.get(User, int(data["sub"]))
    if user is None or not user.is_active:
        raise Unauthorized("Account disabled or removed")
    request.state.user = user
    return user


def require_role(minimum: str):
    if minimum not in ROLES:
        raise ValueError(minimum)

    def _dep(user: Annotated[User, Depends(current_user)]) -> User:
        if ROLE_RANK[user.role] < ROLE_RANK[minimum]:
            raise Forbidden(f"Requires role '{minimum}' or higher")
        return user
    return _dep


CurrentUser = Annotated[User, Depends(current_user)]
TraderUser = Annotated[User, Depends(require_role("trader"))]
AdminUser = Annotated[User, Depends(require_role("admin"))]
DB = Annotated[Session, Depends(get_db)]
