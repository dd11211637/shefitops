import operator
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.conflict_checker import arbitrate_conflicts, detect_cross_artifact_conflicts
from app.agents.runner_base import SubAgentResult
from app.agents.schemas import ProductBrief
from app.agents.subagents import (
    run_ads_diagnosis_agent,
    run_creative_pack_agent,
    run_inventory_alert_agent,
    run_listing_optimize_agent,
    run_product_research_agent,
)
from app.core.config import get_settings
from app.core.enums import ErrorCode, PlanMode, PlanStatus, StepStatus, TriggerSource
from app.core.errors import AppError
from app.data.metrics_service import resolve_product
from app.db.models import ComplianceRule, Product, PublishTask, Store, TaskPlan, TaskStep
from app.db.session import get_session_factory
from app.harness.approval_service import create_publish_task_for_plan
from app.harness.checkpointer import get_checkpointer_context
from app.harness.llm_client import LLMClient

STEP_DEFINITIONS: list[tuple[str, str, str, list[str]]] = [
    ("product_research", "product_research", "product_research", []),
    ("inventory_alert", "inventory_alert", "inventory_alert", ["product_research"]),
    ("listing_optimize", "listing_optimize", "listing_optimize", ["product_research"]),
    ("creative_pack", "creative_pack", "creative_pack", ["product_research"]),
    (
        "ads_diagnosis",
        "ads_diagnosis",
        "ads_diagnosis",
        ["product_research", "inventory_alert", "listing_optimize", "creative_pack"],
    ),
]


def _merge_dicts(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    merged = dict(left or {})
    merged.update(right or {})
    return merged


class PlanGraphState(TypedDict):
    plan_id: int
    sku_id: int
    sku_code: str
    category: str
    target_platform: str
    store_id: int
    window_days: int
    goal_text: str
    plan_mode: str
    strict_brief_chain: bool
    active_steps: list[str]
    allowed_store_ids: list[int] | None
    created_by: int | None
    extra_instructions: dict[str, str]
    product_brief: Annotated[dict[str, Any], _merge_dicts]
    step_outputs: Annotated[dict[str, Any], _merge_dicts]
    step_statuses: Annotated[dict[str, str], _merge_dicts]
    execution_trace: Annotated[list[str], operator.add]
    halted: bool


def _build_initial_product_brief(
    db: Session,
    *,
    product: Product,
    store: Store | None,
    research_output: dict[str, Any],
) -> dict[str, Any]:
    rules = db.scalars(
        select(ComplianceRule)
        .where(
            ComplianceRule.is_active.is_(True),
            ComplianceRule.severity == "BLOCK",
            ComplianceRule.category.in_([product.category, "all"]),
        )
        .order_by(ComplianceRule.id.asc())
        .limit(8)
    ).all()
    constraints = [f"{r.rule_code}: {r.name}" for r in rules]
    pains = [
        str(p.get("pain_point"))
        for p in (research_output.get("top_pain_points") or [])
        if p.get("pain_point")
    ]
    selling_points = [
        str(s.get("insight"))
        for s in (research_output.get("market_signals_summary") or [])
        if s.get("insight")
    ]
    brief = ProductBrief(
        sku_code=product.sku_code,
        target_category=product.category,
        target_platform=store.platform if store else "shopify",
        core_pain_points=pains,
        differentiated_selling_points=selling_points,
        compliance_constraints=constraints,
        fit_guidance_hint=str(research_output.get("fit_guidance_hint") or "unknown"),
        inventory_risk_level=str(research_output.get("inventory_risk_level") or "low"),
        insufficient_evidence=bool(research_output.get("insufficient_evidence", False)),
        verified_listing_copy=None,
    )
    return brief.model_dump(mode="json")


def _persist_step_result(
    db: Session,
    plan_id: int,
    step_key: str,
    res: SubAgentResult,
    *,
    started_at: datetime,
) -> None:
    step = db.scalar(
        select(TaskStep).where(TaskStep.plan_id == plan_id, TaskStep.step_key == step_key)
    )
    if step is None:
        return
    step.skill_version = res.skill_version
    step.status = res.status
    step.retry_count = int(step.retry_count) + res.retry_count
    step.model = res.model
    step.prompt_tokens = int(step.prompt_tokens) + res.prompt_tokens
    step.completion_tokens = int(step.completion_tokens) + res.completion_tokens
    step.cost_usd = Decimal(str(step.cost_usd)) + res.cost_usd
    step.latency_ms = int(step.latency_ms) + res.latency_ms
    step.tool_calls_json = res.tool_calls_json
    if step.first_attempt_json is None and res.first_attempt_json is not None:
        step.first_attempt_json = res.first_attempt_json
    step.output_json = res.output_json
    existing_hist = list(step.validation_history_json or [])
    step.validation_history_json = existing_hist + list(res.validation_history_json)
    step.error_reason = res.error_reason
    step.started_at = step.started_at or started_at
    step.finished_at = datetime.now(UTC)
    db.commit()


def _pause_downstream_steps(db: Session, plan_id: int, failed_step_key: str) -> list[str]:
    steps = db.scalars(select(TaskStep).where(TaskStep.plan_id == plan_id)).all()
    paused: list[str] = []
    # Transitive dependency closure
    blocked_roots = {failed_step_key}
    changed = True
    while changed:
        changed = False
        for step in steps:
            deps = set(step.depends_on_json or [])
            if step.step_key not in blocked_roots and deps & blocked_roots:
                blocked_roots.add(step.step_key)
                changed = True

    for step in steps:
        if step.step_key in blocked_roots and step.step_key != failed_step_key:
            if step.status not in (StepStatus.SUCCEEDED.value, StepStatus.SKIPPED.value):
                step.status = StepStatus.PAUSED_BY_DEPENDENCY.value
                step.error_reason = (
                    f"Paused because upstream step '{failed_step_key}' did not succeed"
                )
                paused.append(step.step_key)

    plan = db.get(TaskPlan, plan_id)
    if plan is not None:
        plan.status = PlanStatus.PARTIAL_PAUSED.value if paused else PlanStatus.NEEDS_HUMAN.value
        plan.updated_at = datetime.now(UTC)
    db.commit()
    return paused


def _refresh_plan_totals(db: Session, plan_id: int) -> None:
    plan = db.get(TaskPlan, plan_id)
    if plan is None:
        return
    steps = db.scalars(select(TaskStep).where(TaskStep.plan_id == plan_id)).all()
    plan.total_prompt_tokens = sum(int(s.prompt_tokens) for s in steps)
    plan.total_completion_tokens = sum(int(s.completion_tokens) for s in steps)
    plan.total_cost_usd = sum((Decimal(str(s.cost_usd)) for s in steps), Decimal("0"))
    plan.total_latency_ms = sum(int(s.latency_ms) for s in steps)
    plan.updated_at = datetime.now(UTC)
    db.commit()


def _build_orchestrator_graph(
    *,
    llm_clients: dict[str, LLMClient] | None = None,
    default_llm_client: LLMClient | None = None,
    strict_brief_chain: bool = False,
):
    """Build LangGraph StateGraph with true 02//03 parallel fan-out/fan-in."""

    def _client_for(step_key: str) -> LLMClient | None:
        if llm_clients and step_key in llm_clients:
            return llm_clients[step_key]
        return default_llm_client

    def node_product_research(state: PlanGraphState) -> dict[str, Any]:
        step_key = "product_research"
        if state["step_statuses"].get(step_key) == StepStatus.SUCCEEDED.value:
            return {"execution_trace": [f"{step_key}:reused"]}
        if step_key not in state["active_steps"]:
            return {
                "step_statuses": {step_key: StepStatus.SKIPPED.value},
                "execution_trace": [f"{step_key}:skipped"],
            }

        started = datetime.now(UTC)
        with get_session_factory()() as db:
            step = db.scalar(
                select(TaskStep).where(
                    TaskStep.plan_id == state["plan_id"], TaskStep.step_key == step_key
                )
            )
            if step is not None:
                step.status = StepStatus.RUNNING.value
                step.started_at = started
                db.commit()

            try:
                res = run_product_research_agent(
                    db,
                    sku_identifier=state["sku_id"],
                    window_days=state["window_days"],
                    goal_text=state["goal_text"],
                    allowed_store_ids=state["allowed_store_ids"],
                    llm_client=_client_for(step_key),
                    plan_id=state["plan_id"],
                    step_id=step.id if step else None,
                    created_by=state["created_by"],
                )
                _persist_step_result(db, state["plan_id"], step_key, res, started_at=started)
            except Exception as exc:
                if step is not None:
                    step.status = StepStatus.FAILED.value
                    step.error_reason = str(exc)
                    step.finished_at = datetime.now(UTC)
                    db.commit()
                paused = _pause_downstream_steps(db, state["plan_id"], step_key)
                _refresh_plan_totals(db, state["plan_id"])
                statuses = {step_key: StepStatus.FAILED.value}
                statuses.update({p: StepStatus.PAUSED_BY_DEPENDENCY.value for p in paused})
                return {
                    "step_statuses": statuses,
                    "halted": True,
                    "execution_trace": [f"{step_key}:failed"],
                }

            if res.status != StepStatus.SUCCEEDED.value:
                paused = _pause_downstream_steps(db, state["plan_id"], step_key)
                _refresh_plan_totals(db, state["plan_id"])
                statuses = {step_key: res.status}
                statuses.update({p: StepStatus.PAUSED_BY_DEPENDENCY.value for p in paused})
                return {
                    "step_statuses": statuses,
                    "halted": True,
                    "execution_trace": [f"{step_key}:{res.status.lower()}"],
                }

            product = db.get(Product, state["sku_id"])
            store = db.get(Store, state["store_id"])
            initial_brief = (
                _build_initial_product_brief(
                    db,
                    product=product,
                    store=store,
                    research_output=res.output_json or {},
                )
                if product is not None
                else {}
            )
            return {
                "product_brief": initial_brief,
                "step_outputs": {step_key: res.output_json},
                "step_statuses": {step_key: StepStatus.SUCCEEDED.value},
                "halted": False,
                "execution_trace": [f"{step_key}:succeeded"],
            }

    def node_inventory_alert(state: PlanGraphState) -> dict[str, Any]:
        step_key = "inventory_alert"
        if state["step_statuses"].get(step_key) == StepStatus.SUCCEEDED.value:
            return {"execution_trace": [f"{step_key}:reused"]}
        if step_key not in state["active_steps"]:
            return {
                "step_statuses": {step_key: StepStatus.SKIPPED.value},
                "execution_trace": [f"{step_key}:skipped"],
            }

        started = datetime.now(UTC)
        with get_session_factory()() as db:
            step = db.scalar(
                select(TaskStep).where(
                    TaskStep.plan_id == state["plan_id"], TaskStep.step_key == step_key
                )
            )
            if step is not None:
                step.status = StepStatus.RUNNING.value
                step.input_ref_json = {"upstream": ["product_research"]}
                step.started_at = started
                db.commit()

            try:
                client = _client_for(step_key)
                use_deterministic = (
                    llm_clients is not None
                    and step_key not in llm_clients
                    and default_llm_client is None
                )
                res = run_inventory_alert_agent(
                    db,
                    sku_identifier=state["sku_id"],
                    goal_text=state["goal_text"],
                    allowed_store_ids=state["allowed_store_ids"],
                    extra_instructions=state["extra_instructions"].get(step_key),
                    llm_client=client,
                    deterministic_only=use_deterministic,
                    plan_id=state["plan_id"],
                    step_id=step.id if step else None,
                    created_by=state["created_by"],
                )
                _persist_step_result(db, state["plan_id"], step_key, res, started_at=started)
            except Exception as exc:
                if step is not None:
                    step.status = StepStatus.FAILED.value
                    step.error_reason = str(exc)
                    step.finished_at = datetime.now(UTC)
                    db.commit()
                return {
                    "step_statuses": {step_key: StepStatus.FAILED.value},
                    "execution_trace": [f"{step_key}:failed"],
                }

            return {
                "step_outputs": {step_key: res.output_json} if res.output_json else {},
                "step_statuses": {step_key: res.status},
                "execution_trace": [f"{step_key}:{res.status.lower()}"],
            }

    def node_listing_optimize(state: PlanGraphState) -> dict[str, Any]:
        step_key = "listing_optimize"
        if state["step_statuses"].get(step_key) == StepStatus.SUCCEEDED.value:
            return {"execution_trace": [f"{step_key}:reused"]}
        if step_key not in state["active_steps"]:
            return {
                "step_statuses": {step_key: StepStatus.SKIPPED.value},
                "execution_trace": [f"{step_key}:skipped"],
            }

        started = datetime.now(UTC)
        brief = state["step_outputs"].get("product_research") or {}
        with get_session_factory()() as db:
            step = db.scalar(
                select(TaskStep).where(
                    TaskStep.plan_id == state["plan_id"], TaskStep.step_key == step_key
                )
            )
            if step is not None:
                step.status = StepStatus.RUNNING.value
                step.input_ref_json = {"upstream": ["product_research"]}
                step.started_at = started
                db.commit()

            try:
                res = run_listing_optimize_agent(
                    db,
                    sku_identifier=state["sku_id"],
                    research_brief=brief,
                    product_brief=state.get("product_brief") or None,
                    goal_text=state["goal_text"],
                    platform=state.get("target_platform", "all"),
                    extra_instructions=state["extra_instructions"].get(step_key),
                    llm_client=_client_for(step_key),
                    plan_id=state["plan_id"],
                    step_id=step.id if step else None,
                    created_by=state["created_by"],
                )
                _persist_step_result(db, state["plan_id"], step_key, res, started_at=started)
            except Exception as exc:
                if step is not None:
                    step.status = StepStatus.FAILED.value
                    step.error_reason = str(exc)
                    step.finished_at = datetime.now(UTC)
                    db.commit()
                return {
                    "step_statuses": {step_key: StepStatus.FAILED.value},
                    "execution_trace": [f"{step_key}:failed"],
                }

            brief_update: dict[str, Any] = {}
            if res.status == StepStatus.SUCCEEDED.value and res.output_json:
                brief_update = {
                    "verified_listing_copy": res.output_json,
                    "differentiated_selling_points": list(
                        res.output_json.get("bullets") or []
                    ),
                }

            return {
                "product_brief": brief_update,
                "step_outputs": {step_key: res.output_json} if res.output_json else {},
                "step_statuses": {step_key: res.status},
                "execution_trace": [f"{step_key}:{res.status.lower()}"],
            }

    def node_creative_pack(state: PlanGraphState) -> dict[str, Any]:
        step_key = "creative_pack"
        if state["step_statuses"].get(step_key) == StepStatus.SUCCEEDED.value:
            return {"execution_trace": [f"{step_key}:reused"]}
        if step_key not in state["active_steps"]:
            return {
                "step_statuses": {step_key: StepStatus.SKIPPED.value},
                "execution_trace": [f"{step_key}:skipped"],
            }

        started = datetime.now(UTC)
        brief = state["step_outputs"].get("product_research") or {}
        shared_brief = dict(state.get("product_brief") or {})
        if (
            not shared_brief.get("verified_listing_copy")
            and state["step_outputs"].get("listing_optimize")
        ):
            shared_brief["verified_listing_copy"] = state["step_outputs"]["listing_optimize"]

        # In strict_brief_chain mode, never run creative_pack if listing_optimize failed Guardrails
        if (
            state.get("strict_brief_chain")
            and "listing_optimize" in state["active_steps"]
            and state["step_statuses"].get("listing_optimize") != StepStatus.SUCCEEDED.value
        ):
            with get_session_factory()() as db:
                step = db.scalar(
                    select(TaskStep).where(
                        TaskStep.plan_id == state["plan_id"], TaskStep.step_key == step_key
                    )
                )
                if step is not None:
                    step.status = StepStatus.PAUSED_BY_DEPENDENCY.value
                    step.error_reason = (
                        "Paused: creative_pack requires Guardrails-verified ProductBrief listing"
                    )
                    db.commit()
            return {
                "step_statuses": {step_key: StepStatus.PAUSED_BY_DEPENDENCY.value},
                "execution_trace": [f"{step_key}:paused_by_listing"],
            }

        with get_session_factory()() as db:
            step = db.scalar(
                select(TaskStep).where(
                    TaskStep.plan_id == state["plan_id"], TaskStep.step_key == step_key
                )
            )
            if step is not None:
                step.status = StepStatus.RUNNING.value
                upstream = (
                    ["product_research", "listing_optimize"]
                    if shared_brief.get("verified_listing_copy")
                    else ["product_research"]
                )
                step.input_ref_json = {
                    "upstream": upstream,
                    "has_product_brief": bool(shared_brief),
                }
                step.started_at = started
                db.commit()

            try:
                res = run_creative_pack_agent(
                    db,
                    sku_identifier=state["sku_id"],
                    research_brief=brief,
                    product_brief=shared_brief or None,
                    goal_text=state["goal_text"],
                    platform=state.get("target_platform", "all"),
                    extra_instructions=state["extra_instructions"].get(step_key),
                    llm_client=_client_for(step_key),
                    plan_id=state["plan_id"],
                    step_id=step.id if step else None,
                    created_by=state["created_by"],
                )
                _persist_step_result(db, state["plan_id"], step_key, res, started_at=started)
            except Exception as exc:
                if step is not None:
                    step.status = StepStatus.FAILED.value
                    step.error_reason = str(exc)
                    step.finished_at = datetime.now(UTC)
                    db.commit()
                return {
                    "step_statuses": {step_key: StepStatus.FAILED.value},
                    "execution_trace": [f"{step_key}:failed"],
                }

            return {
                "step_outputs": {step_key: res.output_json} if res.output_json else {},
                "step_statuses": {step_key: res.status},
                "execution_trace": [f"{step_key}:{res.status.lower()}"],
            }

    def node_cross_check(state: PlanGraphState) -> dict[str, Any]:
        """Fan-in barrier after 02//03: checks pause & cross-artifact fit/evidence conflicts."""
        statuses = dict(state["step_statuses"])
        outputs = dict(state["step_outputs"])

        with get_session_factory()() as db:
            for key in ("inventory_alert", "listing_optimize", "creative_pack"):
                if statuses.get(key) in (StepStatus.FAILED.value, StepStatus.NEEDS_HUMAN.value):
                    paused = _pause_downstream_steps(db, state["plan_id"], key)
                    _refresh_plan_totals(db, state["plan_id"])
                    updates = {p: StepStatus.PAUSED_BY_DEPENDENCY.value for p in paused}
                    return {
                        "step_statuses": updates,
                        "halted": True,
                        "execution_trace": [f"cross_check:paused_by_{key}"],
                    }

            conflicts = detect_cross_artifact_conflicts(
                db,
                category=state["category"],
                research_output=outputs.get("product_research"),
                listing_output=outputs.get("listing_optimize"),
                creative_output=outputs.get("creative_pack"),
                ads_output=None,
            )
            if not conflicts:
                return {"halted": False, "execution_trace": ["cross_check:passed"]}

            plan = db.get(TaskPlan, state["plan_id"])
            if plan is not None:
                plan.conflict_report_json = [c.to_dict() for c in conflicts]
                db.commit()

            # Attempt targeted conflict resolution rewrite on creative_pack (or listing_optimize)
            max_retries = get_settings().llm_max_business_retries
            for conflict in conflicts:
                target_step_key = (
                    "creative_pack"
                    if "creative_pack" in conflict.involved_steps
                    else conflict.involved_steps[0]
                )
                step = db.scalar(
                    select(TaskStep).where(
                        TaskStep.plan_id == state["plan_id"],
                        TaskStep.step_key == target_step_key,
                    )
                )
                if step is None or int(step.retry_count) >= max_retries:
                    continue

                hint_msg = (
                    f"CROSS-ARTIFACT CONFLICT [{conflict.conflict_code}]: {conflict.message} "
                    f"Required resolution: {conflict.suggested_action}"
                )
                started = datetime.now(UTC)
                if target_step_key == "creative_pack":
                    res = run_creative_pack_agent(
                        db,
                        sku_identifier=state["sku_id"],
                        research_brief=outputs.get("product_research") or {},
                        product_brief=state.get("product_brief") or None,
                        goal_text=state["goal_text"],
                        platform=state.get("target_platform", "all"),
                        extra_instructions=hint_msg,
                        llm_client=_client_for(target_step_key),
                        plan_id=state["plan_id"],
                        step_id=step.id,
                        created_by=state["created_by"],
                    )
                else:
                    res = run_listing_optimize_agent(
                        db,
                        sku_identifier=state["sku_id"],
                        research_brief=outputs.get("product_research") or {},
                        product_brief=state.get("product_brief") or None,
                        goal_text=state["goal_text"],
                        platform=state.get("target_platform", "all"),
                        extra_instructions=hint_msg,
                        llm_client=_client_for(target_step_key),
                        plan_id=state["plan_id"],
                        step_id=step.id,
                        created_by=state["created_by"],
                    )
                _persist_step_result(db, state["plan_id"], target_step_key, res, started_at=started)
                if res.status == StepStatus.SUCCEEDED.value and res.output_json:
                    outputs[target_step_key] = res.output_json
                    statuses[target_step_key] = StepStatus.SUCCEEDED.value

            # Re-verify after conflict resolution rewrite
            remaining = detect_cross_artifact_conflicts(
                db,
                category=state["category"],
                research_output=outputs.get("product_research"),
                listing_output=outputs.get("listing_optimize"),
                creative_output=outputs.get("creative_pack"),
                ads_output=None,
            )
            if remaining:
                if plan is not None:
                    plan.conflict_report_json = [c.to_dict() for c in remaining]
                    db.commit()
                culprit = remaining[0].involved_steps[-1]
                step = db.scalar(
                    select(TaskStep).where(
                        TaskStep.plan_id == state["plan_id"], TaskStep.step_key == culprit
                    )
                )
                if step is not None:
                    step.status = StepStatus.NEEDS_HUMAN.value
                    step.error_reason = remaining[0].message
                    db.commit()
                paused = _pause_downstream_steps(db, state["plan_id"], culprit)
                _refresh_plan_totals(db, state["plan_id"])
                updates = {culprit: StepStatus.NEEDS_HUMAN.value}
                updates.update({p: StepStatus.PAUSED_BY_DEPENDENCY.value for p in paused})
                return {
                    "step_outputs": outputs,
                    "step_statuses": updates,
                    "halted": True,
                    "execution_trace": ["cross_check:conflict_unresolved"],
                }

            return {
                "step_outputs": outputs,
                "step_statuses": statuses,
                "halted": False,
                "execution_trace": ["cross_check:conflict_resolved"],
            }

    def node_ads_diagnosis(state: PlanGraphState) -> dict[str, Any]:
        step_key = "ads_diagnosis"
        if state["step_statuses"].get(step_key) == StepStatus.SUCCEEDED.value:
            return {"execution_trace": [f"{step_key}:reused"]}
        if step_key not in state["active_steps"]:
            return {
                "step_statuses": {step_key: StepStatus.SKIPPED.value},
                "execution_trace": [f"{step_key}:skipped"],
            }

        started = datetime.now(UTC)
        outputs = state["step_outputs"]
        with get_session_factory()() as db:
            step = db.scalar(
                select(TaskStep).where(
                    TaskStep.plan_id == state["plan_id"], TaskStep.step_key == step_key
                )
            )
            if step is not None:
                step.status = StepStatus.RUNNING.value
                step.input_ref_json = {
                    "upstream": [
                        "product_research",
                        "inventory_alert",
                        "listing_optimize",
                        "creative_pack",
                    ]
                }
                step.started_at = started
                db.commit()

            try:
                res = run_ads_diagnosis_agent(
                    db,
                    sku_identifier=state["sku_id"],
                    research_brief=outputs.get("product_research") or {},
                    listing_draft=outputs.get("listing_optimize"),
                    creative_pack=outputs.get("creative_pack"),
                    inventory_alert=outputs.get("inventory_alert"),
                    window_days=state["window_days"],
                    goal_text=state["goal_text"],
                    allowed_store_ids=state["allowed_store_ids"],
                    extra_instructions=state["extra_instructions"].get(step_key),
                    llm_client=_client_for(step_key),
                    plan_id=state["plan_id"],
                    step_id=step.id if step else None,
                    created_by=state["created_by"],
                )
                _persist_step_result(db, state["plan_id"], step_key, res, started_at=started)
            except Exception as exc:
                if step is not None:
                    step.status = StepStatus.FAILED.value
                    step.error_reason = str(exc)
                    step.finished_at = datetime.now(UTC)
                    db.commit()
                _pause_downstream_steps(db, state["plan_id"], step_key)
                _refresh_plan_totals(db, state["plan_id"])
                return {
                    "step_statuses": {step_key: StepStatus.FAILED.value},
                    "halted": True,
                    "execution_trace": [f"{step_key}:failed"],
                }

            if res.status != StepStatus.SUCCEEDED.value:
                _pause_downstream_steps(db, state["plan_id"], step_key)
                _refresh_plan_totals(db, state["plan_id"])
                return {
                    "step_statuses": {step_key: res.status},
                    "halted": True,
                    "execution_trace": [f"{step_key}:{res.status.lower()}"],
                }

            return {
                "step_outputs": {step_key: res.output_json},
                "step_statuses": {step_key: StepStatus.SUCCEEDED.value},
                "halted": False,
                "execution_trace": [f"{step_key}:succeeded"],
            }

    def node_final_verify(state: PlanGraphState) -> dict[str, Any]:
        outputs = state["step_outputs"]
        with get_session_factory()() as db:
            plan = db.get(TaskPlan, state["plan_id"])
            product = db.get(Product, state["sku_id"])
            store = db.get(Store, state["store_id"])
            if plan is None or product is None or store is None:
                return {"halted": True, "execution_trace": ["final_verify:missing_entities"]}

            conflicts = detect_cross_artifact_conflicts(
                db,
                category=state["category"],
                research_output=outputs.get("product_research"),
                listing_output=outputs.get("listing_optimize"),
                creative_output=outputs.get("creative_pack"),
                ads_output=outputs.get("ads_diagnosis"),
                inventory_output=outputs.get("inventory_alert"),
                price_usd=float(product.price_usd) if product.price_usd is not None else None,
                cost_usd=float(product.cost_usd) if product.cost_usd is not None else None,
            )

            if conflicts:
                arbitration = arbitrate_conflicts(conflicts)
                plan.conflict_report_json = arbitration["conflicts"]
                plan.final_summary_json = {
                    "arbitration": arbitration,
                    "sku_code": product.sku_code,
                    "execution_trace": list(state["execution_trace"]),
                }
                plan.status = PlanStatus.NEEDS_HUMAN.value
                plan.updated_at = datetime.now(UTC)
                db.commit()
                _refresh_plan_totals(db, state["plan_id"])
                return {"halted": True, "execution_trace": ["final_verify:conflict_blocked"]}

            final_brief = dict(state.get("product_brief") or {})
            if outputs.get("listing_optimize"):
                final_brief["verified_listing_copy"] = outputs["listing_optimize"]

            proposed_payload = {
                "product_brief": final_brief or None,
                "research_brief": outputs.get("product_research"),
                "inventory_alert": outputs.get("inventory_alert"),
                "listing_draft": outputs.get("listing_optimize"),
                "creative_pack": outputs.get("creative_pack"),
                "ads_plan": outputs.get("ads_diagnosis"),
            }
            publish_task = create_publish_task_for_plan(
                db,
                plan=plan,
                product=product,
                store=store,
                proposed_payload=proposed_payload,
            )
            plan.status = PlanStatus.AWAITING_APPROVAL.value
            plan.final_summary_json = {
                "publish_task_id": publish_task.id,
                "action_hash": publish_task.action_hash,
                "sku_code": product.sku_code,
                "product_brief": final_brief or None,
                "steps_completed": [
                    k for k, v in state["step_statuses"].items() if v == StepStatus.SUCCEEDED.value
                ],
                "execution_trace": list(state["execution_trace"]),
            }
            plan.updated_at = datetime.now(UTC)
            db.commit()
            _refresh_plan_totals(db, state["plan_id"])
            return {
                "halted": False,
                "execution_trace": [f"final_verify:awaiting_approval:{publish_task.id}"],
            }

    def route_after_research(state: PlanGraphState) -> list[str] | str:
        if state.get("halted"):
            return END
        if strict_brief_chain:
            return "inventory_alert"
        return ["inventory_alert", "listing_optimize", "creative_pack"]

    def route_after_cross_check(state: PlanGraphState) -> str:
        if state.get("halted"):
            return END
        return "ads_diagnosis"

    def route_after_ads(state: PlanGraphState) -> str:
        if state.get("halted"):
            return END
        return "final_verify"

    builder = StateGraph(PlanGraphState)
    builder.add_node("product_research", node_product_research)
    builder.add_node("inventory_alert", node_inventory_alert)
    builder.add_node("listing_optimize", node_listing_optimize)
    builder.add_node("creative_pack", node_creative_pack)
    builder.add_node("cross_check", node_cross_check)
    builder.add_node("ads_diagnosis", node_ads_diagnosis)
    builder.add_node("final_verify", node_final_verify)

    builder.add_edge(START, "product_research")
    if strict_brief_chain:
        builder.add_conditional_edges(
            "product_research",
            route_after_research,
            {"inventory_alert": "inventory_alert", END: END},
        )
        builder.add_edge("inventory_alert", "listing_optimize")
        builder.add_edge("listing_optimize", "creative_pack")
        builder.add_edge("creative_pack", "cross_check")
    else:
        builder.add_conditional_edges(
            "product_research",
            route_after_research,
            ["inventory_alert", "listing_optimize", "creative_pack", END],
        )
        builder.add_edge("inventory_alert", "cross_check")
        builder.add_edge("listing_optimize", "cross_check")
        builder.add_edge("creative_pack", "cross_check")
    builder.add_conditional_edges(
        "cross_check",
        route_after_cross_check,
        {"ads_diagnosis": "ads_diagnosis", END: END},
    )
    builder.add_conditional_edges(
        "ads_diagnosis",
        route_after_ads,
        {"final_verify": "final_verify", END: END},
    )
    builder.add_edge("final_verify", END)
    return builder


def create_and_run_plan(
    db: Session,
    *,
    sku_identifier: str | int,
    plan_mode: PlanMode = PlanMode.NEW_LAUNCH,
    trigger_source: TriggerSource = TriggerSource.MANUAL,
    goal_text: str = "Execute full SKU diagnosis, listing/creative optimization, and ads plan",
    window_days: int = 7,
    target_steps: list[str] | None = None,
    allowed_store_ids: list[int] | None = None,
    created_by: int | None = None,
    llm_clients: dict[str, LLMClient] | None = None,
    default_llm_client: LLMClient | None = None,
    strict_brief_chain: bool = False,
) -> dict[str, Any]:
    """Create TaskPlan + TaskSteps and run LangGraph DAG with PostgresSaver persistence."""
    product = resolve_product(db, sku_identifier)
    if product is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"Product '{sku_identifier}' not found",
            status_code=404,
        )
    if allowed_store_ids is not None and product.store_id not in allowed_store_ids:
        raise AppError(
            error_code=ErrorCode.FORBIDDEN_STORE_SCOPE,
            message=f"Product '{product.sku_code}' is outside your allowed store scope",
            status_code=403,
        )

    if plan_mode == PlanMode.PATROL_PARTIAL and target_steps:
        expanded = ["product_research", *target_steps]
        if "ads_diagnosis" in target_steps and "inventory_alert" not in expanded:
            expanded.insert(1, "inventory_alert")
        active_steps = list(dict.fromkeys(expanded))
    else:
        active_steps = [s[0] for s in STEP_DEFINITIONS]

    plan = TaskPlan(
        task_uid=f"plan_{uuid.uuid4().hex[:16]}",
        thread_id=f"thr_{uuid.uuid4().hex[:16]}",
        store_id=product.store_id,
        sku_id=product.id,
        plan_mode=plan_mode.value,
        trigger_source=trigger_source.value,
        goal_text=goal_text,
        status=PlanStatus.RUNNING.value,
        created_by=created_by,
    )
    db.add(plan)
    db.flush()

    for step_key, agent_name, skill_key, deps in STEP_DEFINITIONS:
        initial_status = (
            StepStatus.PENDING.value
            if step_key in active_steps
            else StepStatus.SKIPPED.value
        )
        db.add(
            TaskStep(
                plan_id=plan.id,
                step_key=step_key,
                agent_name=agent_name,
                skill_key=skill_key,
                depends_on_json=deps,
                status=initial_status,
            )
        )
    db.commit()

    store = db.get(Store, product.store_id)
    initial_state: PlanGraphState = {
        "plan_id": plan.id,
        "sku_id": product.id,
        "sku_code": product.sku_code,
        "category": product.category,
        "target_platform": store.platform if store else "all",
        "store_id": product.store_id,
        "window_days": window_days,
        "goal_text": goal_text,
        "plan_mode": plan_mode.value,
        "strict_brief_chain": strict_brief_chain,
        "active_steps": active_steps,
        "allowed_store_ids": allowed_store_ids,
        "created_by": created_by,
        "extra_instructions": {},
        "product_brief": {},
        "step_outputs": {},
        "step_statuses": {
            s[0]: (
                StepStatus.PENDING.value if s[0] in active_steps else StepStatus.SKIPPED.value
            )
            for s in STEP_DEFINITIONS
        },
        "execution_trace": [],
        "halted": False,
    }

    builder = _build_orchestrator_graph(
        llm_clients=llm_clients,
        default_llm_client=default_llm_client,
        strict_brief_chain=strict_brief_chain,
    )
    with get_checkpointer_context() as checkpointer:
        graph = builder.compile(checkpointer=checkpointer)
        graph.invoke(
            initial_state,
            config={"configurable": {"thread_id": plan.thread_id}},
        )

    db.expire_all()
    return serialize_plan_detail(db, plan.id)


def resume_plan(
    db: Session,
    *,
    plan_id: int,
    override_patch: dict[str, Any] | None = None,
    allowed_store_ids: list[int] | None = None,
    actor_id: int | None = None,
    llm_clients: dict[str, LLMClient] | None = None,
    default_llm_client: LLMClient | None = None,
) -> dict[str, Any]:
    """Resume a paused/failed plan from the failed node while reusing SUCCEEDED upstream steps."""
    plan = db.get(TaskPlan, plan_id)
    if plan is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"Task plan {plan_id} not found",
            status_code=404,
        )
    if allowed_store_ids is not None and plan.store_id not in allowed_store_ids:
        raise AppError(
            error_code=ErrorCode.FORBIDDEN_STORE_SCOPE,
            message=f"Plan {plan_id} is outside your allowed store scope",
            status_code=403,
        )
    if plan.status in (PlanStatus.COMPLETED.value, PlanStatus.AWAITING_APPROVAL.value):
        raise AppError(
            error_code=ErrorCode.INVALID_STATE_TRANSITION,
            message=f"Plan {plan_id} in status '{plan.status}' cannot be resumed",
            status_code=409,
        )

    product = db.get(Product, plan.sku_id)
    assert product is not None
    steps = db.scalars(select(TaskStep).where(TaskStep.plan_id == plan.id)).all()

    patch = override_patch or {}
    manual_outputs = patch.get("manual_step_outputs") or {}
    extra_instructions = patch.get("extra_instructions") or {}

    reused_outputs: dict[str, Any] = {}
    reused_statuses: dict[str, str] = {}
    active_steps: list[str] = []

    for step in steps:
        if step.step_key in manual_outputs and isinstance(manual_outputs[step.step_key], dict):
            step.output_json = manual_outputs[step.step_key]
            step.status = StepStatus.SUCCEEDED.value
            step.error_reason = None
            step.finished_at = datetime.now(UTC)

        if step.status == StepStatus.SUCCEEDED.value:
            reused_outputs[step.step_key] = step.output_json
            reused_statuses[step.step_key] = StepStatus.SUCCEEDED.value
            active_steps.append(step.step_key)
        elif step.status == StepStatus.SKIPPED.value:
            reused_statuses[step.step_key] = StepStatus.SKIPPED.value
        else:
            step.status = StepStatus.PENDING.value
            step.error_reason = None
            reused_statuses[step.step_key] = StepStatus.PENDING.value
            active_steps.append(step.step_key)

    plan.status = PlanStatus.RUNNING.value
    plan.updated_at = datetime.now(UTC)
    db.commit()

    store = db.get(Store, plan.store_id)
    reused_brief: dict[str, Any] = {}
    if reused_outputs.get("product_research"):
        reused_brief = _build_initial_product_brief(
            db,
            product=product,
            store=store,
            research_output=reused_outputs["product_research"],
        )
        if reused_outputs.get("listing_optimize"):
            reused_brief["verified_listing_copy"] = reused_outputs["listing_optimize"]

    resume_state: PlanGraphState = {
        "plan_id": plan.id,
        "sku_id": product.id,
        "sku_code": product.sku_code,
        "category": product.category,
        "target_platform": store.platform if store else "all",
        "store_id": product.store_id,
        "window_days": int(patch.get("window_days", 7)),
        "goal_text": str(patch.get("goal_text") or plan.goal_text),
        "plan_mode": plan.plan_mode,
        "strict_brief_chain": False,
        "active_steps": active_steps,
        "allowed_store_ids": allowed_store_ids,
        "created_by": actor_id or plan.created_by,
        "extra_instructions": dict(extra_instructions),
        "product_brief": reused_brief,
        "step_outputs": reused_outputs,
        "step_statuses": reused_statuses,
        "execution_trace": [],
        "halted": False,
    }

    builder = _build_orchestrator_graph(
        llm_clients=llm_clients, default_llm_client=default_llm_client
    )
    with get_checkpointer_context() as checkpointer:
        graph = builder.compile(checkpointer=checkpointer)
        graph.invoke(
            resume_state,
            config={"configurable": {"thread_id": plan.thread_id}},
        )

    db.expire_all()
    return serialize_plan_detail(db, plan.id)


def serialize_plan_detail(db: Session, plan_id: int) -> dict[str, Any]:
    plan = db.get(TaskPlan, plan_id)
    if plan is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"Task plan {plan_id} not found",
            status_code=404,
        )
    product = db.get(Product, plan.sku_id)
    steps = db.scalars(
        select(TaskStep).where(TaskStep.plan_id == plan.id).order_by(TaskStep.id.asc())
    ).all()
    publish_tasks = db.scalars(
        select(PublishTask).where(PublishTask.plan_id == plan.id).order_by(PublishTask.id.desc())
    ).all()

    return {
        "id": plan.id,
        "task_uid": plan.task_uid,
        "thread_id": plan.thread_id,
        "store_id": plan.store_id,
        "sku_id": plan.sku_id,
        "sku_code": product.sku_code if product else "",
        "plan_mode": plan.plan_mode,
        "trigger_source": plan.trigger_source,
        "goal_text": plan.goal_text,
        "status": plan.status,
        "conflict_report_json": plan.conflict_report_json,
        "final_summary_json": plan.final_summary_json,
        "total_prompt_tokens": plan.total_prompt_tokens,
        "total_completion_tokens": plan.total_completion_tokens,
        "total_cost_usd": float(plan.total_cost_usd),
        "total_latency_ms": plan.total_latency_ms,
        "created_at": plan.created_at.isoformat(),
        "updated_at": plan.updated_at.isoformat(),
        "steps": [
            {
                "id": s.id,
                "step_key": s.step_key,
                "agent_name": s.agent_name,
                "skill_key": s.skill_key,
                "skill_version": s.skill_version,
                "depends_on_json": s.depends_on_json,
                "status": s.status,
                "retry_count": s.retry_count,
                "model": s.model,
                "prompt_tokens": s.prompt_tokens,
                "completion_tokens": s.completion_tokens,
                "cost_usd": float(s.cost_usd),
                "latency_ms": s.latency_ms,
                "tool_calls_json": s.tool_calls_json,
                "first_attempt_json": s.first_attempt_json,
                "output_json": s.output_json,
                "validation_history_json": s.validation_history_json,
                "error_reason": s.error_reason,
                "started_at": s.started_at.isoformat() if s.started_at else None,
                "finished_at": s.finished_at.isoformat() if s.finished_at else None,
            }
            for s in steps
        ],
        "publish_tasks": [
            {
                "id": pt.id,
                "status": pt.status,
                "action_hash": pt.action_hash,
                "target_channel": pt.target_channel,
                "base_listing_version": pt.base_listing_version,
                "active_rule_version": pt.active_rule_version,
                "expires_at": pt.expires_at.isoformat(),
            }
            for pt in publish_tasks
        ],
    }
