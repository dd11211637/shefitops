from typing import Any

from sqlalchemy.orm import Session

from app.agents.runner_base import SubAgentResult, run_structured_subagent
from app.agents.schemas import InventoryAlertOutput
from app.core.config import get_settings
from app.core.enums import ErrorCode, StepStatus
from app.core.errors import AppError
from app.data.metrics_service import assess_inventory_risk, resolve_product
from app.harness.llm_client import LLMClient
from app.harness.skill_loader import load_skill
from app.harness.tools import tool_get_sku_inventory


def run_inventory_alert_agent(
    db: Session,
    *,
    sku_identifier: str | int,
    safety_stock_days: float = 14.0,
    goal_text: str = "Assess SKU inventory safety days, stockout risk, and ads scale-up gate",
    allowed_store_ids: list[int] | None = None,
    extra_instructions: str | None = None,
    llm_client: LLMClient | None = None,
    deterministic_only: bool = False,
    plan_id: int | None = None,
    step_id: int | None = None,
    created_by: int | None = None,
) -> SubAgentResult:
    """Inventory Alert SubAgent (minimal tools: get_sku_inventory + deterministic risk calc)."""
    product = resolve_product(db, sku_identifier)
    if product is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"Product '{sku_identifier}' not found",
            status_code=404,
        )

    inventory = tool_get_sku_inventory(
        db, sku_identifier=product.id, allowed_store_ids=allowed_store_ids
    )
    assessment = assess_inventory_risk(
        sku_code=product.sku_code,
        stock_qty=int(inventory["stock_qty"]),
        size_stock_json=dict(inventory.get("size_stock_json") or {}),
        days_of_supply=inventory.get("days_of_supply"),
        safety_stock_days=safety_stock_days,
        orders_7d=int(inventory.get("orders_7d") or 0),
        return_rate_7d_pct=inventory.get("return_rate_7d_pct"),
    )

    tool_calls = [
        {
            "tool": "get_sku_inventory",
            "args": {"sku_code": product.sku_code, "safety_stock_days": safety_stock_days},
            "summary": (
                f"stock={inventory['stock_qty']}, dos={assessment['days_of_supply']}, "
                f"risk={assessment['risk_level']}, "
                f"block_ads_scale_up={assessment['block_ads_scale_up']}"
            ),
        }
    ]

    settings = get_settings()
    # Deterministic path when explicitly requested, or when no LLM client & no API key exist
    if deterministic_only or (llm_client is None and not settings.llm_api_key.strip()):
        loaded_skill = load_skill(db, "inventory_alert")
        validated = InventoryAlertOutput.model_validate(
            {
                "sku": assessment["sku"],
                "days_of_supply": assessment["days_of_supply"],
                "safety_stock_days": assessment["safety_stock_days"],
                "risk_level": assessment["risk_level"],
                "recommended_action": assessment["recommended_action"],
                "block_ads_scale_up": assessment["block_ads_scale_up"],
                "stockout_sizes": assessment["stockout_sizes"],
                "low_stock_sizes": assessment["low_stock_sizes"],
                "evidence": assessment["evidence"],
            }
        )
        payload = validated.model_dump(mode="json")
        return SubAgentResult(
            agent_name="inventory_alert",
            skill_key=loaded_skill.skill_key,
            skill_version=loaded_skill.version,
            status=StepStatus.SUCCEEDED.value,
            output_json=payload,
            first_attempt_json=payload,
            validation_history_json=[
                {"attempt": 1, "passed": True, "issues": [], "warns": []}
            ],
            tool_calls_json=tool_calls,
            model="deterministic_metrics_engine",
            retry_count=0,
        )

    user_payload: dict[str, Any] = {
        "goal_text": goal_text,
        "product": {
            "sku_code": product.sku_code,
            "title": product.title,
            "category": product.category,
            "price_usd": float(product.price_usd),
            "cost_usd": float(product.cost_usd),
        },
        "inventory_snapshot": inventory,
        "deterministic_assessment": assessment,
    }

    return run_structured_subagent(
        db,
        agent_name="inventory_alert",
        skill_key="inventory_alert",
        schema_cls=InventoryAlertOutput,
        user_payload=user_payload,
        tool_calls=tool_calls,
        category=product.category,
        platform="all",
        inventory_risk_level=str(assessment["risk_level"]),
        return_rate_pct=inventory.get("return_rate_7d_pct"),
        llm_client=llm_client,
        plan_id=plan_id,
        step_id=step_id,
        store_id=product.store_id,
        sku_id=product.id,
        created_by=created_by,
        extra_instructions=extra_instructions,
    )
