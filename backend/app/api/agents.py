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
from app.data.metrics_service import get_sku_overview, resolve_product
from app.db.models import ExperienceDraft, Product, PublishTask, TaskPlan
from app.db.session import get_db
from app.harness.approval_service import (
    approve_publish_task,
    promote_experience_draft,
    reject_publish_task,
)
from app.harness.kb_service import search_kb
from app.harness.llm_client import LLMClient
from app.harness.rules_service import scan_compliance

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


class ChatMessageItem(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=8000)


class AgentChatRequest(BaseModel):
    sku_id: str | int = "SW-SHAPE-001"
    messages: list[ChatMessageItem] = Field(min_length=1, max_length=20)
    window_days: int = Field(default=30, ge=1, le=90)


# ---------------------------------------------------------------------
# Interactive Multi-Turn AI Operations Chat (Live DB Grounded)
# ---------------------------------------------------------------------
@router.post("/agent/chat")
def agent_chat(
    payload: AgentChatRequest,
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    product = resolve_product(db, payload.sku_id)
    if product is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"SKU '{payload.sku_id}' not found",
            status_code=404,
        )
    enforce_store_scope(db, current_user, product.store_id)

    overview = get_sku_overview(db, sku_identifier=product.id, window_days=payload.window_days)
    assert overview is not None
    m7 = overview["metrics_summary_7d"]
    inv = overview["inventory"]
    pains = overview["reviews_pain_points"]
    ads = overview["ads_campaigns"]

    last_user_text = next(
        (m.content for m in reversed(payload.messages) if m.role == "user"),
        payload.messages[-1].content,
    )
    rag_res = search_kb(db, query=last_user_text, category=product.category, top_k=3)
    kb_snippets = "\n".join(
        f"- [{h['doc_title']}]: {h['content'][:220]}" for h in rag_res.get("items", [])
    )

    pain_lines = []
    for pp in pains.get("top_pain_points", [])[:4]:
        quote = (pp.get("sample_quotes") or [""])[0]
        share = f"{pp['share_pct']}%" if pp.get("share_pct") is not None else "样本不足不输出占比"
        pain_lines.append(
            f'- {pp["pain_point"]}: {pp["count"]}条 ({share}), 代表评论: "{quote[:120]}"'
        )
    ads_lines = [
        (
            f"- {c['ad_platform']} ({c['campaign_name']}): "
            f"花费${c['spend_usd']}, ROAS={c['roas']}, CPA=${c['cpa_usd']}"
        )
        for c in ads[:3]
    ]

    pain_block = (
        "- 差评痛点:\n" + "\n".join(pain_lines) + "\n"
        if pain_lines
        else "- 暂无高危差评痛点。\n"
    )
    ads_block = "- 近期广告表现:\n" + "\n".join(ads_lines) + "\n" if ads_lines else ""
    kb_block = f"- 品牌知识库参考:\n{kb_snippets}\n" if kb_snippets else ""

    sig_lines = [
        f"- [{s['data_origin']}] {s['keyword_or_topic']}: {s['summary_text'][:160]}"
        for s in overview.get("market_signals", [])[:5]
    ]
    sig_block = "- 同品类公域市场/竞品情报:\n" + "\n".join(sig_lines) + "\n" if sig_lines else ""

    system_prompt = (
        "你是 SheFitOps 欧美跨境女装 AI 运营专家，正在与店铺运营人员进行多轮对话。\n"
        "以下是当前商品从 PostgreSQL 数据库实时查询到的真实经营数据（严禁编造不存在的数据）：\n"
        f"- SKU: {product.sku_code} | 标题: {product.title} | 品类: {product.category}\n"
        f"- 售价: ${product.price_usd} | 成本: ${product.cost_usd} | 面料: {product.fabric_spec}\n"
        f"- 总库存: {inv['stock_qty']} | 分尺码库存: {inv['size_stock_json']} "
        f"| 缺码风险: {inv['inventory_risk_level']}\n"
        f"- 近7天订单: {m7['orders_7d']} | 退货率: {m7['return_rate_7d_pct']}% "
        f"| 差评率: {m7['bad_review_rate_7d_pct']}% | 7天ROAS: {m7['roas_7d']}\n"
        f"- 近{payload.window_days}天有效评论数: {pains['sample_count']}"
        f"（样本不足标志={pains['insufficient_evidence']}）\n"
        f"{pain_block}{ads_block}{sig_block}{kb_block}"
        "\n硬性纪律：\n"
        "1. 所有分析与建议必须基于上述真实商品数据，换一个商品就给出完全对应的结论；"
        "样本不足(<5条)时严禁编造百分比。\n"
        "2. 严禁出现医疗减肥承诺词"
        "（如 cure, medical grade, lose 10 pounds, instant weight loss, 100% guaranteed）。\n"
        "3. 输出清晰、可直接用于跨境电商实操（英文文案、痛点分析、脚本或投放动作），"
        "使用简洁 Markdown 排版。"
    )

    llm_messages = [{"role": "system", "content": system_prompt}] + [
        {"role": m.role, "content": m.content} for m in payload.messages
    ]
    llm = LLMClient()
    res = llm.chat_completion(
        llm_messages,
        temperature=0.35,
        db=db,
        store_id=product.store_id,
        sku_id=product.id,
        run_scope="interactive_chat",
        rag_fallback=rag_res.get("rag_fallback"),
        created_by=current_user.id,
    )

    comp_res = scan_compliance(db, res.content, category=product.category)
    all_hits = comp_res["blocks"] + comp_res["warns"]
    write_audit_log(
        db,
        action="agent.chat",
        resource_type="product",
        resource_id=product.sku_code,
        detail={
            "turns": len(payload.messages),
            "model": res.model,
            "cost_usd": float(res.cost_usd),
        },
        actor=current_user,
        request=request,
    )
    db.commit()

    return {
        "reply": res.content,
        "model": res.model,
        "cost_usd": float(res.cost_usd),
        "latency_ms": res.latency_ms,
        "compliance_warnings": [
            {
                "rule_code": h["rule_code"],
                "severity": h["severity"],
                "description": h["name"],
            }
            for h in all_hits
        ],
        "sku_context": {
            "sku_code": product.sku_code,
            "title": product.title,
            "category": product.category,
            "bad_review_rate_7d_pct": m7["bad_review_rate_7d_pct"],
            "roas_7d": m7["roas_7d"],
            "sample_count": pains["sample_count"],
            "stock_qty": inv["stock_qty"],
            "data_origin": product.data_origin,
        },
    }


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
