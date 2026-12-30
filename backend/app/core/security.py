from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import bcrypt
import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.enums import ErrorCode, UserRole
from app.core.errors import AppError
from app.db.models import AuditLog, Store, User
from app.db.session import get_db

_bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(slots=True)
class CurrentUser:
    id: int
    username: str
    role: UserRole
    allowed_store_ids: list[int]
    is_active: bool


def hash_password(plain_password: str) -> str:
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(plain_password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(user: User) -> tuple[str, int]:
    settings = get_settings()
    expires_sec = settings.jwt_expire_hours * 3600
    now = datetime.now(UTC)
    payload = {
        "sub": str(user.id),
        "username": user.username,
        "role": user.role,
        "allowed_store_ids": [int(sid) for sid in (user.allowed_store_ids or [])],
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=expires_sec)).timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    return token, expires_sec


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError as exc:
        raise AppError(
            error_code=ErrorCode.UNAUTHORIZED,
            message="Invalid or expired authentication token",
            status_code=401,
        ) from exc


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CurrentUser:
    if credentials is None or not credentials.credentials:
        raise AppError(
            error_code=ErrorCode.UNAUTHORIZED,
            message="Missing Bearer authentication token",
            status_code=401,
        )

    payload = decode_access_token(credentials.credentials)
    sub = payload.get("sub")
    if not sub or not str(sub).isdigit():
        raise AppError(
            error_code=ErrorCode.UNAUTHORIZED,
            message="Invalid token subject",
            status_code=401,
        )

    user = db.get(User, int(sub))
    if user is None or not user.is_active:
        raise AppError(
            error_code=ErrorCode.UNAUTHORIZED,
            message="User account not found or inactive",
            status_code=401,
        )

    return CurrentUser(
        id=user.id,
        username=user.username,
        role=UserRole(user.role),
        allowed_store_ids=[int(sid) for sid in (user.allowed_store_ids or [])],
        is_active=user.is_active,
    )


def require_admin(
    current_user: CurrentUser = Depends(get_current_user),  # noqa: B008
) -> CurrentUser:
    if current_user.role != UserRole.ADMIN:
        raise AppError(
            error_code=ErrorCode.FORBIDDEN_ROLE,
            message="Administrator role is required for this operation",
            status_code=403,
        )
    return current_user


def get_effective_store_ids(db: Session, user: CurrentUser) -> list[int]:
    """Return store IDs visible to the user (admin with empty list sees all active stores)."""
    if user.role == UserRole.ADMIN and not user.allowed_store_ids:
        return list(db.scalars(select(Store.id).where(Store.is_active.is_(True))).all())
    return list(user.allowed_store_ids)


def enforce_store_scope(db: Session, user: CurrentUser, target_store_id: int) -> None:
    allowed = get_effective_store_ids(db, user)
    if target_store_id not in allowed:
        raise AppError(
            error_code=ErrorCode.FORBIDDEN_STORE_SCOPE,
            message=f"Access to store_id={target_store_id} is outside your allowed store scope",
            status_code=403,
        )


def write_audit_log(
    db: Session,
    *,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    detail: dict[str, Any] | None = None,
    actor: CurrentUser | None = None,
    request: Request | None = None,
) -> AuditLog:
    ip_addr = request.client.host if request and request.client else None
    entry = AuditLog(
        actor_id=actor.id if actor else None,
        actor_role=actor.role.value if actor else None,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        detail_json=detail or {},
        ip_addr=ip_addr,
    )
    db.add(entry)
    return entry


def seed_default_users(db: Session) -> dict[str, int]:
    """Idempotently seed demo admin & operator accounts from environment settings."""
    settings = get_settings()
    stores = db.scalars(select(Store).order_by(Store.id.asc())).all()
    all_store_ids = [int(s.id) for s in stores]
    shopify_store_ids = [int(s.id) for s in stores if s.store_code == "shopify_us"]
    operator_stores = shopify_store_ids or all_store_ids[:1]

    created = 0
    existing = 0
    for username, password, role, allowed_ids in (
        (
            settings.seed_admin_username,
            settings.seed_admin_password,
            UserRole.ADMIN.value,
            all_store_ids,
        ),
        (
            settings.seed_operator_username,
            settings.seed_operator_password,
            UserRole.OPERATOR.value,
            operator_stores,
        ),
    ):
        user = db.scalar(select(User).where(User.username == username))
        if user is not None:
            existing += 1
            if not user.allowed_store_ids and allowed_ids:
                user.allowed_store_ids = allowed_ids
            continue
        db.add(
            User(
                username=username,
                password_hash=hash_password(password),
                role=role,
                allowed_store_ids=allowed_ids,
                is_active=True,
            )
        )
        created += 1
    db.commit()
    return {"created": created, "existing": existing}
