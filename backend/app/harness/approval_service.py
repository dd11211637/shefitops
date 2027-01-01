from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import Request
from sqlalchemy import desc, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.enums import (
    ApprovalStatus,
    DocType,
    ErrorCode,
    ExperienceSourceType,
    ExperienceStatus,
    ExperienceTargetBucket,
    PlanStatus,
    RuleMatchType,
    RuleSeverity,
)
from app.core.errors import AppError
from app.core.security import CurrentUser, enforce_store_scope, write_audit_log
from app.db.models import ExperienceDraft, KbDocument, Product, PublishTask, Store, TaskPlan
from app.harness.adapters.publisher import get_publisher
from app.harness.approval_hash import compute_action_hash, verify_approval_hash_and_drift
from app.harness.kb_service import reindex_document
from app.harness.rules_service import create_compliance_rule, get_active_rule_version
from app.harness.skill_loader import get_enabled_skill_versions


def create_publish_task_for_plan(
    db: Session,
    *,
    plan: TaskPlan,
    product: Product,
    store: Store,
    proposed_payload: dict[str, Any],
    target_channel: str = "shopify_catalog",
) -> PublishTask:
    """Create a PENDING_CONFIRM publish task with deterministic action_hash and 72h TTL."""
    settings = get_settings()
    active_rule_ver = get_active_rule_version(db)
    skill_versions = get_enabled_skill_versions(db)

    action_hash = compute_action_hash(
        sku_code=product.sku_code,
        store_code=store.store_code,
        base_listing_version=product.listing_version,
        active_rule_version=active_rule_ver,
        skill_versions=skill_versions,
        target_channel=target_channel,
        proposed_payload=proposed_payload,
    )
    task = PublishTask(
        plan_id=plan.id,
        store_id=store.id,
        sku_id=product.id,
        base_listing_version=product.listing_version,
        active_rule_version=active_rule_ver,
        skill_versions_json=skill_versions,
        target_channel=target_channel,
        proposed_payload_json=proposed_payload,
        action_hash=action_hash,
        status=ApprovalStatus.PENDING_CONFIRM.value,
        expires_at=datetime.now(UTC) + timedelta(hours=settings.approval_ttl_hours),
    )
    db.add(task)
    db.flush()
    return task


def create_idempotent_publish_task(
    db: Session,
    *,
    plan: TaskPlan,
    product: Product,
    store: Store,
    proposed_payload: dict[str, Any],
    target_channel: str = "shopify_catalog",
    dedup_key: str | None = None,
) -> tuple[PublishTask, bool]:
    """Create a PENDING_CONFIRM publish task idempotently (no duplicates for same anomaly/hash).

    Returns (publish_task, created_flag).
    """
    settings = get_settings()
    active_rule_ver = get_active_rule_version(db)
    skill_versions = get_enabled_skill_versions(db)
    now = datetime.now(UTC)

    payload_copy = dict(proposed_payload)
    if dedup_key:
        payload_copy.setdefault("dedup_key", dedup_key)

    action_hash = compute_action_hash(
        sku_code=product.sku_code,
        store_code=store.store_code,
        base_listing_version=product.listing_version,
        active_rule_version=active_rule_ver,
        skill_versions=skill_versions,
        target_channel=target_channel,
        proposed_payload=payload_copy,
    )

    # 1. Check exact action_hash match among active PENDING_CONFIRM tasks
    existing_by_hash = db.scalar(
        select(PublishTask)
        .where(
            PublishTask.sku_id == product.id,
            PublishTask.store_id == store.id,
            PublishTask.target_channel == target_channel,
            PublishTask.action_hash == action_hash,
            PublishTask.status == ApprovalStatus.PENDING_CONFIRM.value,
            PublishTask.expires_at >= now,
        )
        .order_by(desc(PublishTask.id))
        .limit(1)
    )
    if existing_by_hash is not None:
        return existing_by_hash, False

    # 2. Check dedup_key match among active PENDING_CONFIRM tasks (same patrol anomaly)
    if dedup_key:
        pending_tasks = db.scalars(
            select(PublishTask)
            .where(
                PublishTask.sku_id == product.id,
                PublishTask.store_id == store.id,
                PublishTask.target_channel == target_channel,
                PublishTask.status == ApprovalStatus.PENDING_CONFIRM.value,
                PublishTask.expires_at >= now,
            )
            .order_by(desc(PublishTask.id))
        ).all()
        for existing in pending_tasks:
            existing_payload = existing.proposed_payload_json or {}
            if existing_payload.get("dedup_key") == dedup_key:
                return existing, False

    task = PublishTask(
        plan_id=plan.id,
        store_id=store.id,
        sku_id=product.id,
        base_listing_version=product.listing_version,
        active_rule_version=active_rule_ver,
        skill_versions_json=skill_versions,
        target_channel=target_channel,
        proposed_payload_json=payload_copy,
        action_hash=action_hash,
        status=ApprovalStatus.PENDING_CONFIRM.value,
        expires_at=now + timedelta(hours=settings.approval_ttl_hours),
    )
    db.add(task)
    db.flush()
    return task, True


def approve_publish_task(
    db: Session,
    *,
    task_id: int,
    expected_action_hash: str,
    admin: CurrentUser,
    request: Request | None = None,
) -> dict[str, Any]:
    """Atomic, idempotent HITL approval with dual hash/drift check and conditional UPDATE."""
    task = db.get(PublishTask, task_id)
    if task is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"Publish task {task_id} not found",
            status_code=404,
        )

    enforce_store_scope(db, admin, task.store_id)

    if task.status != ApprovalStatus.PENDING_CONFIRM.value:
        raise AppError(
            error_code=ErrorCode.INVALID_STATE_TRANSITION,
            message=f"Publish task {task_id} is already in status '{task.status}'",
            status_code=409,
        )

    now = datetime.now(UTC)
    if task.expires_at < now:
        task.status = ApprovalStatus.EXPIRED.value
        db.commit()
        raise AppError(
            error_code=ErrorCode.INVALID_STATE_TRANSITION,
            message=f"Publish task {task_id} has expired at {task.expires_at.isoformat()}",
            status_code=409,
        )

    product = db.get(Product, task.sku_id)
    store = db.get(Store, task.store_id)
    if product is None or store is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Associated product or store not found",
            status_code=404,
        )

    current_rule_ver = get_active_rule_version(db)
    current_skills = get_enabled_skill_versions(db)
    drift = verify_approval_hash_and_drift(
        expected_action_hash=expected_action_hash,
        stored_action_hash=task.action_hash,
        sku_code=product.sku_code,
        store_code=store.store_code,
        task_base_listing_version=task.base_listing_version,
        current_listing_version=product.listing_version,
        task_active_rule_version=task.active_rule_version,
        current_active_rule_version=current_rule_ver,
        task_skill_versions=dict(task.skill_versions_json or {}),
        current_skill_versions=current_skills,
        target_channel=task.target_channel,
        proposed_payload=dict(task.proposed_payload_json or {}),
    )
    if not drift.ok:
        raise AppError(
            error_code=drift.error_code or ErrorCode.HASH_MISMATCH,
            message=drift.message,
            status_code=409,
        )

    # Atomic conditional UPDATE prevents concurrent double-confirm races
    upd = (
        update(PublishTask)
        .where(
            PublishTask.id == task_id,
            PublishTask.status == ApprovalStatus.PENDING_CONFIRM.value,
        )
        .values(
            status=ApprovalStatus.APPROVED.value,
            reviewed_by=admin.id,
            reviewed_at=now,
        )
        .returning(PublishTask.id)
    )
    claimed_id = db.execute(upd).scalar_one_or_none()
    if claimed_id is None:
        db.rollback()
        raise AppError(
            error_code=ErrorCode.INVALID_STATE_TRANSITION,
            message=f"Publish task {task_id} was already processed concurrently",
            status_code=409,
        )

    try:
        publisher = get_publisher()
        apply_result = publisher.publish(db, task, product)
    except Exception as exc:
        db.rollback()
        failed_task = db.get(PublishTask, task_id)
        if failed_task is not None:
            failed_task.status = ApprovalStatus.FAILED_APPLY.value
            failed_task.apply_error = str(exc)
            failed_task.reviewed_by = admin.id
            failed_task.reviewed_at = now
            db.commit()
        raise AppError(
            error_code=ErrorCode.INTERNAL_SERVER_ERROR,
            message=f"Publisher apply failed: {exc}",
            status_code=500,
        ) from exc

    plan = db.get(TaskPlan, task.plan_id)
    if plan is not None:
        plan.status = PlanStatus.COMPLETED.value
        plan.updated_at = now

    write_audit_log(
        db,
        action="approval.approve",
        resource_type="publish_task",
        resource_id=str(task.id),
        detail={
            "plan_id": task.plan_id,
            "sku_code": product.sku_code,
            "action_hash": task.action_hash,
            "apply_result": apply_result,
        },
        actor=admin,
        request=request,
    )
    db.commit()
    return {
        "task_id": task.id,
        "status": ApprovalStatus.APPROVED.value,
        "action_hash": task.action_hash,
        "apply_result": apply_result,
    }


def reject_publish_task(
    db: Session,
    *,
    task_id: int,
    reject_reason: str,
    admin: CurrentUser,
    create_experience: bool = False,
    experience_title: str | None = None,
    experience_note: str | None = None,
    experience_bucket: ExperienceTargetBucket = ExperienceTargetBucket.KB_EXPERIENCE,
    request: Request | None = None,
) -> dict[str, Any]:
    task = db.get(PublishTask, task_id)
    if task is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"Publish task {task_id} not found",
            status_code=404,
        )
    enforce_store_scope(db, admin, task.store_id)

    now = datetime.now(UTC)
    upd = (
        update(PublishTask)
        .where(
            PublishTask.id == task_id,
            PublishTask.status == ApprovalStatus.PENDING_CONFIRM.value,
        )
        .values(
            status=ApprovalStatus.REJECTED.value,
            reject_reason=reject_reason,
            reviewed_by=admin.id,
            reviewed_at=now,
        )
        .returning(PublishTask.id)
    )
    claimed_id = db.execute(upd).scalar_one_or_none()
    if claimed_id is None:
        raise AppError(
            error_code=ErrorCode.INVALID_STATE_TRANSITION,
            message=f"Publish task {task_id} is no longer PENDING_CONFIRM",
            status_code=409,
        )

    plan = db.get(TaskPlan, task.plan_id)
    if plan is not None:
        plan.status = PlanStatus.NEEDS_HUMAN.value
        plan.updated_at = now

    experience_id: int | None = None
    if create_experience:
        product = db.get(Product, task.sku_id)
        draft = ExperienceDraft(
            source_type=ExperienceSourceType.APPROVAL_REJECT.value,
            source_ref_id=task.id,
            category=product.category if product else "all",
            title=experience_title or f"Approval reject learning (task #{task.id})",
            trigger_context=(
                f"Rejected publish_task #{task.id} (plan #{task.plan_id}): {reject_reason}"
            ),
            proposed_rule_or_note=experience_note or reject_reason,
            target_bucket=experience_bucket.value,
            status=ExperienceStatus.DRAFT.value,
            created_by=admin.id,
        )
        db.add(draft)
        db.flush()
        experience_id = draft.id

    write_audit_log(
        db,
        action="approval.reject",
        resource_type="publish_task",
        resource_id=str(task.id),
        detail={"reject_reason": reject_reason, "experience_draft_id": experience_id},
        actor=admin,
        request=request,
    )
    db.commit()
    return {
        "task_id": task.id,
        "status": ApprovalStatus.REJECTED.value,
        "reject_reason": reject_reason,
        "experience_draft_id": experience_id,
    }


def promote_experience_draft(
    db: Session,
    *,
    draft_id: int,
    admin: CurrentUser,
    rule_code: str | None = None,
    rule_pattern: str | None = None,
    request: Request | None = None,
) -> dict[str, Any]:
    """Promote an ExperienceDraft into kb_documents (reindexed) or compliance_rules."""
    draft = db.get(ExperienceDraft, draft_id)
    if draft is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"Experience draft {draft_id} not found",
            status_code=404,
        )
    if draft.status != ExperienceStatus.DRAFT.value:
        raise AppError(
            error_code=ErrorCode.INVALID_STATE_TRANSITION,
            message=f"Experience draft {draft_id} is already '{draft.status}'",
            status_code=409,
        )

    now = datetime.now(UTC)
    promoted_target: dict[str, Any] = {}

    if draft.target_bucket == ExperienceTargetBucket.COMPLIANCE_RULE.value:
        code = rule_code or f"COMP-EXP-{draft.id:04d}"
        pattern = rule_pattern or draft.proposed_rule_or_note[:120]
        rule, active_ver = create_compliance_rule(
            db,
            data={
                "rule_code": code,
                "name": draft.title[:128],
                "pattern": pattern,
                "match_type": RuleMatchType.KEYWORD.value,
                "severity": RuleSeverity.BLOCK.value,
                "category": draft.category,
                "platform": "all",
                "suggestion": draft.proposed_rule_or_note,
                "policy_ref": f"experience_draft:{draft.id}",
            },
            updated_by=admin.id,
        )
        promoted_target = {
            "target": "compliance_rule",
            "rule_id": rule.id,
            "rule_code": rule.rule_code,
            "active_rule_version": active_ver,
        }
    else:
        doc_key = f"exp_promoted_{draft.id}"
        content_md = (
            f"# {draft.title}\n\n"
            f"## 触发场景\n{draft.trigger_context}\n\n"
            f"## 沉淀规范与建议\n{draft.proposed_rule_or_note}\n"
        )
        doc = KbDocument(
            doc_key=doc_key,
            title=draft.title[:200],
            doc_type=DocType.EXPERIENCE.value,
            category=draft.category,
            content_md=content_md,
            version=1,
            is_active=True,
            updated_by=admin.id,
        )
        db.add(doc)
        db.flush()
        chunks_count, rag_fallback = reindex_document(db, doc)
        promoted_target = {
            "target": "kb_document",
            "doc_id": doc.id,
            "doc_key": doc.doc_key,
            "chunks_created": chunks_count,
            "rag_fallback": rag_fallback,
        }

    draft.status = ExperienceStatus.PROMOTED.value
    draft.promoted_by = admin.id
    draft.promoted_at = now

    write_audit_log(
        db,
        action="experience.promote",
        resource_type="experience_draft",
        resource_id=str(draft.id),
        detail=promoted_target,
        actor=admin,
        request=request,
    )
    db.commit()
    return {
        "draft_id": draft.id,
        "status": draft.status,
        "promoted": promoted_target,
    }
