from typing import Any

from sqlalchemy.orm import Session

from app.agents.runner_base import SubAgentResult, run_structured_subagent
from app.agents.schemas import OpportunityReport
from app.core.enums import ErrorCode
from app.core.errors import AppError
from app.data.metrics_service import resolve_product
from app.harness.llm_client import LLMClient
from app.harness.tools import (
    tool_get_market_signals,
    tool_get_sku_inventory,
    tool_get_sku_pain_points,
    tool_search_kb,
)


def run_product_research_agent(
    db: Session,
    *,
    sku_identifier: str | int,
    window_days: int = 30,
    goal_text: str = "Analyze SKU pain points, market signals, and inventory risk",
    allowed_store_ids: list[int] | None = None,
    llm_client: LLMClient | None = None,
    plan_id: int | None = None,
    step_id: int | None = None,
    created_by: int | None = None,
) -> SubAgentResult:
    """01 Product Research SubAgent (minimal tools: signals, pain_points, inventory, search_kb)."""
    product = resolve_product(db, sku_identifier)
    if product is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"Product '{sku_identifier}' not found",
            status_code=404,
        )

    pain_points = tool_get_sku_pain_points(
        db,
        sku_identifier=product.id,
        window_days=window_days,
        allowed_store_ids=allowed_store_ids,
    )
    signals = tool_get_market_signals(
        db, category=product.category, sku_identifier=product.id, limit=6
    )
    inventory = tool_get_sku_inventory(
        db, sku_identifier=product.id, allowed_store_ids=allowed_store_ids
    )
    kb_res = tool_search_kb(
        db,
        query=f"{product.category} sizing fit pain points returns",
        category=product.category,
        top_k=4,
    )

    tool_calls: list[dict[str, Any]] = [
        {
            "tool": "get_sku_pain_points",
            "args": {"sku_code": product.sku_code, "window_days": window_days},
            "summary": f"sample_count={pain_points['sample_count']}, "
            f"insufficient={pain_points['insufficient_evidence']}",
        },
        {
            "tool": "get_market_signals",
            "args": {"category": product.category, "sku_code": product.sku_code},
            "summary": f"total={signals['total']}",
        },
        {
            "tool": "get_sku_inventory",
            "args": {"sku_code": product.sku_code},
            "summary": f"stock={inventory['stock_qty']}, risk={inventory['inventory_risk_level']}",
        },
        {
            "tool": "search_kb",
            "args": {"category": product.category},
            "summary": f"hits={kb_res['total']}, fallback={kb_res['rag_fallback']}",
        },
    ]

    valid_review_ids = {
        rid
        for pp in pain_points["top_pain_points"]
        for rid in pp.get("evidence_review_ids", [])
    }

    user_payload = {
        "goal_text": goal_text,
        "product": {
            "sku_code": product.sku_code,
            "title": product.title,
            "category": product.category,
            "price_usd": float(product.price_usd),
            "fabric_spec": product.fabric_spec,
            "data_origin": product.data_origin,
        },
        "sku_pain_points": pain_points,
        "market_signals": signals["items"],
        "inventory": inventory,
        "kb_references": [
            {"doc_key": item["doc_key"], "content": item["content"]} for item in kb_res["items"]
        ],
    }

    return run_structured_subagent(
        db,
        agent_name="product_research",
        skill_key="product_research",
        schema_cls=OpportunityReport,
        user_payload=user_payload,
        tool_calls=tool_calls,
        category=product.category,
        platform="all",
        valid_review_ids=valid_review_ids,
        insufficient_evidence=bool(pain_points["insufficient_evidence"]),
        rag_fallback=kb_res.get("rag_fallback"),
        llm_client=llm_client,
        plan_id=plan_id,
        step_id=step_id,
        store_id=product.store_id,
        sku_id=product.id,
        created_by=created_by,
    )
