from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.enums import ErrorCode, UserRole
from app.core.errors import AppError
from app.core.security import (
    CurrentUser,
    create_access_token,
    hash_password,
    require_admin,
    verify_password,
    write_audit_log,
)
from app.db.models import AuditLog, User
from app.db.session import get_db

router = APIRouter(prefix="/api", tags=["auth-and-users"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class UserCreateRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    role: UserRole = UserRole.OPERATOR
    allowed_store_ids: list[int] = Field(default_factory=list)
    is_active: bool = True


class UserPatchRequest(BaseModel):
    role: UserRole | None = None
    allowed_store_ids: list[int] | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)


@router.post("/auth/login")
def login(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    user = db.scalar(select(User).where(User.username == payload.username.strip()))
    if user is None or not user.is_active or not verify_password(
        payload.password, user.password_hash
    ):
        raise AppError(
            error_code=ErrorCode.UNAUTHORIZED,
            message="Invalid username or password",
            status_code=401,
        )

    token, expires_in = create_access_token(user)
    actor = CurrentUser(
        id=user.id,
        username=user.username,
        role=UserRole(user.role),
        allowed_store_ids=[int(sid) for sid in (user.allowed_store_ids or [])],
        is_active=user.is_active,
    )
    write_audit_log(
        db,
        action="auth.login",
        resource_type="user",
        resource_id=str(user.id),
        detail={"username": user.username},
        actor=actor,
        request=request,
    )
    db.commit()
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": expires_in,
        "user": {
            "id": user.id,
            "username": user.username,
            "role": user.role,
            "allowed_store_ids": actor.allowed_store_ids,
        },
    }


@router.get("/users")
def list_users(
    _admin: CurrentUser = Depends(require_admin),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    users = db.scalars(select(User).order_by(User.id.asc())).all()
    return {
        "items": [
            {
                "id": u.id,
                "username": u.username,
                "role": u.role,
                "allowed_store_ids": u.allowed_store_ids,
                "is_active": u.is_active,
                "created_at": u.created_at.isoformat(),
            }
            for u in users
        ]
    }


@router.post("/users", status_code=201)
def create_user(
    payload: UserCreateRequest,
    request: Request,
    admin: CurrentUser = Depends(require_admin),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    exists = db.scalar(select(User).where(User.username == payload.username.strip()))
    if exists is not None:
        raise AppError(
            error_code=ErrorCode.INVALID_REQUEST,
            message=f"Username '{payload.username}' already exists",
            status_code=400,
        )

    user = User(
        username=payload.username.strip(),
        password_hash=hash_password(payload.password),
        role=payload.role.value,
        allowed_store_ids=payload.allowed_store_ids,
        is_active=payload.is_active,
    )
    db.add(user)
    db.flush()
    write_audit_log(
        db,
        action="user.create",
        resource_type="user",
        resource_id=str(user.id),
        detail={"username": user.username, "role": user.role},
        actor=admin,
        request=request,
    )
    db.commit()
    return {
        "id": user.id,
        "username": user.username,
        "role": user.role,
        "allowed_store_ids": user.allowed_store_ids,
        "is_active": user.is_active,
    }


@router.patch("/users/{user_id}")
def patch_user(
    user_id: int,
    payload: UserPatchRequest,
    request: Request,
    admin: CurrentUser = Depends(require_admin),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    user = db.get(User, user_id)
    if user is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"User {user_id} not found",
            status_code=404,
        )

    if payload.role is not None:
        user.role = payload.role.value
    if payload.allowed_store_ids is not None:
        user.allowed_store_ids = payload.allowed_store_ids
    if payload.is_active is not None:
        user.is_active = payload.is_active
    if payload.password is not None:
        user.password_hash = hash_password(payload.password)
    user.updated_at = datetime.now(UTC)

    write_audit_log(
        db,
        action="user.update",
        resource_type="user",
        resource_id=str(user.id),
        detail={
            "role": user.role,
            "allowed_store_ids": user.allowed_store_ids,
            "is_active": user.is_active,
        },
        actor=admin,
        request=request,
    )
    db.commit()
    return {
        "id": user.id,
        "username": user.username,
        "role": user.role,
        "allowed_store_ids": user.allowed_store_ids,
        "is_active": user.is_active,
    }


@router.get("/audit-logs")
def list_audit_logs(
    action: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    _admin: CurrentUser = Depends(require_admin),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    stmt = select(AuditLog).order_by(desc(AuditLog.created_at)).limit(limit)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    rows = db.scalars(stmt).all()
    return {
        "total": len(rows),
        "items": [
            {
                "id": row.id,
                "actor_id": row.actor_id,
                "actor_role": row.actor_role,
                "action": row.action,
                "resource_type": row.resource_type,
                "resource_id": row.resource_id,
                "detail_json": row.detail_json,
                "ip_addr": row.ip_addr,
                "created_at": row.created_at.isoformat(),
            }
            for row in rows
        ],
    }
