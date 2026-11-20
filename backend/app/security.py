"""Password hashing, JWT tokens and role checks used by the routers."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from fastapi import Depends, Request
from passlib.context import CryptContext

from app.config import settings
from app.errors import ApiError

_pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")
ALGORITHM = "HS256"


def hash_password(plain: str) -> str:
    return _pwd.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return _pwd.verify(plain, hashed)
    except ValueError:
        return False


@dataclass
class CurrentUser:
    id: int
    role: str  # 'customer' | 'admin' | 'branch_staff'
    branch_id: int | None = None


def create_token(user_id: int, role: str, branch_id: int | None = None) -> str:
    now = datetime.now(timezone.utc)
    claims: dict[str, Any] = {
        "sub": str(user_id),
        "role": role,
        "iat": now,
        "exp": now + timedelta(minutes=settings.jwt_expire_minutes),
    }
    if branch_id is not None:
        claims["branch_id"] = branch_id
    return jwt.encode(claims, settings.jwt_secret, algorithm=ALGORITHM)


def decode_token(token: str) -> CurrentUser:
    try:
        claims = jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise ApiError(401, "TOKEN_EXPIRED", "Your session has expired. Please log in again.") from exc
    except jwt.InvalidTokenError as exc:
        raise ApiError(401, "INVALID_TOKEN", "The login token is not valid.") from exc
    return CurrentUser(id=int(claims["sub"]), role=claims["role"], branch_id=claims.get("branch_id"))


def _bearer(request: Request) -> str | None:
    header = request.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return None


def optional_user(request: Request) -> CurrentUser | None:
    token = _bearer(request)
    return decode_token(token) if token else None


def current_user(request: Request) -> CurrentUser:
    token = _bearer(request)
    if not token:
        raise ApiError(401, "NOT_AUTHENTICATED", "Please log in first.")
    return decode_token(token)


def require_customer(user: CurrentUser = Depends(current_user)) -> CurrentUser:
    if user.role != "customer":
        raise ApiError(403, "FORBIDDEN", "This action is for customers only.")
    return user


def optional_customer(user: CurrentUser | None = Depends(optional_user)) -> CurrentUser | None:
    # A staff token on the customer search is treated as an anonymous visitor.
    return user if user and user.role == "customer" else None


def require_admin(user: CurrentUser = Depends(current_user)) -> CurrentUser:
    if user.role != "admin":
        raise ApiError(403, "FORBIDDEN", "Admins only.")
    return user


def require_staff_or_admin(user: CurrentUser = Depends(current_user)) -> CurrentUser:
    if user.role not in ("admin", "branch_staff"):
        raise ApiError(403, "FORBIDDEN", "Staff or admins only.")
    return user


def check_branch(user: CurrentUser, branch_id: int) -> None:
    """Branch staff may only touch their own branch; admins may touch any."""
    if user.role == "branch_staff" and user.branch_id != branch_id:
        raise ApiError(403, "WRONG_BRANCH", "You can only manage bookings of your own branch.")
