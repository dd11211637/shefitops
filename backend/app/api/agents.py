from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.agents.orchestrator import create_and_run_plan, resume_plan, serialize_plan_detail
from app.core.enums import (
    ErrorCode,
    ExperienceTargetBucket,
    PlanMode,
    TriggerSource,
    UserRole,
)
from app.core.errors import AppError
from app.core.security import (
    CurrentUser,
    enforce_store_scope,
    get_current_user,
    get_effective_store_ids,
    require_admin,
    write_audit_log,
)
from app.db.models import ExperienceDraft, Product, PublishTask, TaskPlan
from app.db.session import get_db
from app.harness.approval_service import (
    approve_publish_task,
    promote_experience_draft,
    reject_publish_task,
)

router = APIRouter(prefix="/api", tags=["agent-orchestration-and-hitl"])


class CreatePlanRequest(BaseModel):
    sku_id: str | int
    mode: PlanMode = PlanMode.NEW_LAUNCH
    goal_text: str = Field(
        default="Analyze SKU pain points, optimize listing & creative pack, and build ads plan",
        min_length=3,
        max_length=1000,
    )
    window_days: int = Field(default=7, ge=1, le=90)
    target_steps: list[str] | None = None


class ResumePlanRequest(BaseModel):
    override_patch: dict[str, Any] = Field(default_factory=dict)


class ApproveRequest(BaseModel):
    expected_action_hash: str = Field(min_length=64, max_length=64)


class RejectRequest(BaseModel):
    reject_reason: str = Field(min_length=2, max_length=1000)
    create_experience: bool = False
    experience_title: str | None = Field(default=None, max_length=200)
    experience_note: str | None = None
    experience_bucket: ExperienceTargetBucket = ExperienceTargetBucket.KB_EXPERIENCE


class PromoteExperienceRequest(BaseModel):
    rule_code: str | None = Field(default=None, max_length=64)
    rule_pattern: str | None = Field(default=None, max_length=500)


# ---------------------------------------------------------------------
# Agent Task Plans (DAG Orchestration & Resume)
# ---------------------------------------------------------------------
@router.post("/agent/plans", status_code=201)
def create_agent_plan(
    payload: CreatePlanRequest,
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    allowed_stores = get_effective_store_ids(db, current_user)
    detail = create_and_run_plan(
        db,
        sku_identifier=payload.sku_id,
        plan_mode=payload.mode,
        trigger_source=TriggerSource.MANUAL,
        goal_text=payload.goal_text,
        window_days=payload.window_days,
        target_steps=payload.target_steps,
        allowed_store_ids=allowed_stores,
        created_by=current_user.id,
    )
    write_audit_log(
        db,
        action="agent_plan.create",
        resource_type="task_plan",
        resource_id=str(detail["id"]),
        detail={"sku_code": detail["sku_code"], "mode": payload.mode.value},
        actor=current_user,
        request=request,
    )
    db.commit()
    return detail


@router.get("/agent/plans")
def list_agent_plans(
    status: str | None = None,
    limit: int = Query(default=30, ge=1, le=200),
    current_user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    allowed_stores = get_effective_store_ids(db, current_user)
    if not allowed_stores:
        return {"total": 0, "items": []}

    stmt = (
        select(TaskPlan, Product.sku_code)
        .join(Product, Product.id == TaskPlan.sku_id)
        .where(TaskPlan.store_id.in_(allowed_stores))
        .order_by(desc(TaskPlan.created_at))
        .limit(limit)
    )
    if current_user.role == UserRole.OPERATOR:
        stmt = stmt.where(TaskPlan.created_by == current_user.id)
    if status:
        stmt = stmt.where(TaskPlan.status == status)

    rows = db.execute(stmt).all()
    return {
        "total": len(rows),
        "items": [
            {
                "id": p.id,
                "task_uid": p.task_uid,
                "thread_id": p.thread_id,
                "store_id": p.store_id,
                "sku_id": p.sku_id,
                "sku_code": sku_code,
                "plan_mode": p.plan_mode,
                "trigger_source": p.trigger_source,
                "goal_text": p.goal_text,
                "status": p.status,
                "conflict_count": len(p.conflict_report_json or []),
                "total_cost_usd": float(p.total_cost_usd),
                "total_latency_ms": p.total_latency_ms,
                "created_at": p.created_at.isoformat(),
            }
            for p, sku_code in rows
        ],
    }


@router.get("/agent/plans/{plan_id}")
def get_agent_plan(
    plan_id: int,
    current_user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    plan = db.get(TaskPlan, plan_id)
    if plan is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"Task plan {plan_id} not found",
            status_code=404,
        )
    enforce_store_scope(db, current_user, plan.store_id)
    if current_user.role == UserRole.OPERATOR and plan.created_by != current_user.id:
        raise AppError(
            error_code=ErrorCode.FORBIDDEN_ROLE,
            message="Operators can only inspect their own plans",
            status_code=403,
        )
    return serialize_plan_detail(db, plan_id)


@router.post("/agent/plans/{plan_id}/resume")
def resume_agent_plan(
    plan_id: int,
    payload: ResumePlanRequest,
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    plan = db.get(TaskPlan, plan_id)
    if plan is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"Task plan {plan_id} not found",
            status_code=404,
        )
    enforce_store_scope(db, current_user, plan.store_id)
    if current_user.role == UserRole.OPERATOR and plan.created_by != current_user.id:
        raise AppError(
            error_code=ErrorCode.FORBIDDEN_ROLE,
            message="Operators can only resume their own plans",
            status_code=403,
        )

    allowed_stores = get_effective_store_ids(db, current_user)
    detail = resume_plan(
        db,
        plan_id=plan_id,
        override_patch=payload.override_patch,
        allowed_store_ids=allowed_stores,
        actor_id=current_user.id,
    )
    write_audit_log(
        db,
        action="agent_plan.resume",
        resource_type="task_plan",
        resource_id=str(plan_id),
        detail={"new_status": detail["status"]},
        actor=current_user,
        request=request,
    )
    db.commit()
    return detail


# ---------------------------------------------------------------------
# HITL Approvals (action_hash + atomic conditional UPDATE)
# ---------------------------------------------------------------------
@router.get("/approvals")
def list_approvals(
    status: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    current_user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    allowed_stores = get_effective_store_ids(db, current_user)
    if not allowed_stores:
        return {"total": 0, "items": []}

    stmt = (
        select(PublishTask, Product.sku_code)
        .join(Product, Product.id == PublishTask.sku_id)
        .where(PublishTask.store_id.in_(allowed_stores))
        .order_by(desc(PublishTask.created_at))
        .limit(limit)
    )
    if status:
        stmt = stmt.where(PublishTask.status == status)

    rows = db.execute(stmt).all()
    return {
        "total": len(rows),
        "items": [
            {
                "id": t.id,
                "plan_id": t.plan_id,
                "store_id": t.store_id,
                "sku_id": t.sku_id,
                "sku_code": sku_code,
                "status": t.status,
                "action_hash": t.action_hash,
                "base_listing_version": t.base_listing_version,
                "active_rule_version": t.active_rule_version,
                "target_channel": t.target_channel,
                "reject_reason": t.reject_reason,
                "expires_at": t.expires_at.isoformat(),
                "created_at": t.created_at.isoformat(),
            }
            for t, sku_code in rows
        ],
    }


@router.get("/approvals/{task_id}")
def get_approval(
    task_id: int,
    current_user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    task = db.get(PublishTask, task_id)
    if task is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"Publish task {task_id} not found",
            status_code=404,
        )
    enforce_store_scope(db, current_user, task.store_id)
    product = db.get(Product, task.sku_id)
    return {
        "id": task.id,
        "plan_id": task.plan_id,
        "store_id": task.store_id,
        "sku_id": task.sku_id,
        "sku_code": product.sku_code if product else "",
        "status": task.status,
        "action_hash": task.action_hash,
        "base_listing_version": task.base_listing_version,
        "active_rule_version": task.active_rule_version,
        "skill_versions_json": task.skill_versions_json,
        "target_channel": task.target_channel,
        "proposed_payload_json": task.proposed_payload_json,
        "reject_reason": task.reject_reason,
        "apply_error": task.apply_error,
        "reviewed_by": task.reviewed_by,
        "reviewed_at": task.reviewed_at.isoformat() if task.reviewed_at else None,
        "expires_at": task.expires_at.isoformat(),
        "created_at": task.created_at.isoformat(),
    }


@router.post("/approvals/{task_id}/approve")
def approve_task_endpoint(
    task_id: int,
    payload: ApproveRequest,
    request: Request,
    admin: CurrentUser = Depends(require_admin),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    return approve_publish_task(
        db,
        task_id=task_id,
        expected_action_hash=payload.expected_action_hash,
        admin=admin,
        request=request,
    )


@router.post("/approvals/{task_id}/reject")
def reject_task_endpoint(
    task_id: int,
    payload: RejectRequest,
    request: Request,
    admin: CurrentUser = Depends(require_admin),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    return reject_publish_task(
        db,
        task_id=task_id,
        reject_reason=payload.reject_reason,
        admin=admin,
        create_experience=payload.create_experience,
        experience_title=payload.experience_title,
        experience_note=payload.experience_note,
        experience_bucket=payload.experience_bucket,
        request=request,
    )


# ---------------------------------------------------------------------
# Experience Drafts & Promotion
# ---------------------------------------------------------------------
@router.get("/experiences")
def list_experiences(
    status: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    _user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    stmt = select(ExperienceDraft).order_by(desc(ExperienceDraft.created_at)).limit(limit)
    if status:
        stmt = stmt.where(ExperienceDraft.status == status)
    rows = db.scalars(stmt).all()
    return {
        "total": len(rows),
        "items": [
            {
                "id": d.id,
                "source_type": d.source_type,
                "source_ref_id": d.source_ref_id,
                "category": d.category,
                "title": d.title,
                "trigger_context": d.trigger_context,
                "proposed_rule_or_note": d.proposed_rule_or_note,
                "target_bucket": d.target_bucket,
                "status": d.status,
                "created_at": d.created_at.isoformat(),
                "promoted_at": d.promoted_at.isoformat() if d.promoted_at else None,
            }
            for d in rows
        ],
    }


@router.post("/experiences/{draft_id}/promote")
def promote_experience_endpoint(
    draft_id: int,
    payload: PromoteExperienceRequest,
    request: Request,
    admin: CurrentUser = Depends(require_admin),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    return promote_experience_draft(
        db,
        draft_id=draft_id,
        admin=admin,
        rule_code=payload.rule_code,
        rule_pattern=payload.rule_pattern,
        request=request,
    )
