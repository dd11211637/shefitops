from typing import Any

from sqlalchemy.orm import Session

from app.agents.runner_base import SubAgentResult, run_structured_subagent
from app.agents.schemas import AdsPlan
from app.core.enums import ErrorCode
from app.core.errors import AppError
from app.data.metrics_service import resolve_product
from app.harness.llm_client import LLMClient
from app.harness.tools import (
    tool_get_ads_performance,
    tool_get_sku_inventory,
    tool_search_kb,
)


def run_ads_diagnosis_agent(
    db: Session,
    *,
    sku_identifier: str | int,
    research_brief: dict[str, Any],
    listing_draft: dict[str, Any] | None = None,
    creative_pack: dict[str, Any] | None = None,
    inventory_alert: dict[str, Any] | None = None,
    window_days: int = 7,
    goal_text: str = "Diagnose ads ROAS/returns/stock and propose channel budget & stop-loss plan",
    allowed_store_ids: list[int] | None = None,
    extra_instructions: str | None = None,
    llm_client: LLMClient | None = None,
    plan_id: int | None = None,
    step_id: int | None = None,
    created_by: int | None = None,
) -> SubAgentResult:
    """04 Ads Diagnosis SubAgent (minimal tools: ads_performance, inventory, search_kb)."""
    product = resolve_product(db, sku_identifier)
    if product is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"Product '{sku_identifier}' not found",
            status_code=404,
        )

    ads_perf = tool_get_ads_performance(
        db,
        sku_identifier=product.id,
        window_days=window_days,
        allowed_store_ids=allowed_store_ids,
    )
    inventory = tool_get_sku_inventory(
        db, sku_identifier=product.id, allowed_store_ids=allowed_store_ids
    )
    kb_res = tool_search_kb(
        db,
        query=f"{product.category} ads ROAS return rate stop loss",
        category=product.category,
        top_k=3,
    )

    tool_calls = [
        {
            "tool": "get_ads_performance",
            "args": {"sku_code": product.sku_code, "window_days": window_days},
            "summary": f"roas_7d={ads_perf['summary_7d'].get('roas_7d')}, "
            f"campaigns={len(ads_perf['campaigns'])}",
        },
        {
            "tool": "get_sku_inventory",
            "args": {"sku_code": product.sku_code},
            "summary": f"stock={inventory['stock_qty']}, "
            f"dos={inventory['days_of_supply']}, risk={inventory['inventory_risk_level']}",
        },
        {
            "tool": "search_kb",
            "args": {"category": product.category, "topic": "ads & returns"},
            "summary": f"hits={kb_res['total']}, fallback={kb_res['rag_fallback']}",
        },
    ]

    user_payload = {
        "goal_text": goal_text,
        "product": {
            "sku_code": product.sku_code,
            "title": product.title,
            "category": product.category,
            "price_usd": float(product.price_usd),
            "cost_usd": float(product.cost_usd),
        },
        "research_brief": research_brief,
        "listing_draft_summary": {
            "title": listing_draft.get("title") if listing_draft else None,
            "fit_stance": listing_draft.get("fit_stance") if listing_draft else None,
            "seo_keywords": listing_draft.get("seo_keywords", []) if listing_draft else [],
        },
        "creative_pack_summary": {
            "ad_headline_a": creative_pack.get("ad_headline_a") if creative_pack else None,
            "ad_headline_b": creative_pack.get("ad_headline_b") if creative_pack else None,
            "fit_stance": creative_pack.get("fit_stance") if creative_pack else None,
        },
        "ads_performance": ads_perf,
        "inventory": inventory,
        "inventory_alert": inventory_alert,
        "kb_references": [
            {"doc_key": item["doc_key"], "content": item["content"]} for item in kb_res["items"]
        ],
    }

    effective_risk = str(
        (inventory_alert or {}).get("risk_level") or inventory["inventory_risk_level"]
    )
    if (inventory_alert or {}).get("block_ads_scale_up") is True and effective_risk not in (
        "high",
        "stockout",
    ):
        effective_risk = "high"

    return run_structured_subagent(
        db,
        agent_name="ads_diagnosis",
        skill_key="ads_diagnosis",
        schema_cls=AdsPlan,
        user_payload=user_payload,
        tool_calls=tool_calls,
        category=product.category,
        platform="all",
        inventory_risk_level=effective_risk,
        return_rate_pct=inventory.get("return_rate_pct")
        or ads_perf["summary_7d"].get("return_rate_7d_pct"),
        bad_review_rate_pct=research_brief.get("bad_review_rate_pct")
        or ads_perf["summary_7d"].get("bad_review_rate_7d_pct"),
        rag_fallback=kb_res.get("rag_fallback"),
        llm_client=llm_client,
        plan_id=plan_id,
        step_id=step_id,
        store_id=product.store_id,
        sku_id=product.id,
        created_by=created_by,
        extra_instructions=extra_instructions,
    )
