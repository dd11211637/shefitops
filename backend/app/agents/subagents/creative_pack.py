from typing import Any

from sqlalchemy.orm import Session

from app.agents.runner_base import SubAgentResult, run_structured_subagent
from app.agents.schemas import CreativePack
from app.core.enums import ErrorCode
from app.core.errors import AppError
from app.data.metrics_service import resolve_product
from app.harness.llm_client import LLMClient
from app.harness.tools import tool_get_reject_experiences, tool_search_kb


def run_creative_pack_agent(
    db: Session,
    *,
    sku_identifier: str | int,
    research_brief: dict[str, Any],
    product_brief: dict[str, Any] | None = None,
    goal_text: str = "Generate A/B ad headlines, TikTok 3s hook script, and main image prompt",
    platform: str = "all",
    max_retries: int = 2,
    extra_instructions: str | None = None,
    llm_client: LLMClient | None = None,
    plan_id: int | None = None,
    step_id: int | None = None,
    created_by: int | None = None,
) -> SubAgentResult:
    """03 Creative Pack SubAgent (minimal tools: search_kb + upstream research_brief)."""
    product = resolve_product(db, sku_identifier)
    if product is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"Product '{sku_identifier}' not found",
            status_code=404,
        )

    kb_res = tool_search_kb(
        db,
        query=f"{product.category} tiktok meta ads compliance brand visual",
        category=product.category,
        platform=platform,
        exclude_doc_types={"reject_experience"},
        top_k=5,
    )
    negative_examples = tool_get_reject_experiences(
        db,
        category=product.category,
        platform=platform,
        top_k=3,
    )
    tool_calls = [
        {
            "tool": "search_kb",
            "args": {
                "category": product.category,
                "platform": platform,
                "topic": "tiktok/meta compliance & visual",
            },
            "summary": f"hits={kb_res['total']}, fallback={kb_res['rag_fallback']}",
        },
        {
            "tool": "get_reject_experiences",
            "args": {"category": product.category, "platform": platform},
            "summary": f"negative_examples={len(negative_examples)}",
        },
    ]

    insufficient_evidence = bool(research_brief.get("insufficient_evidence", False))

    verified_listing = (
        product_brief.get("verified_listing_copy") if isinstance(product_brief, dict) else None
    )

    user_payload = {
        "goal_text": goal_text,
        "product": {
            "sku_code": product.sku_code,
            "title": product.title,
            "category": product.category,
            "fabric_spec": product.fabric_spec,
        },
        "research_brief": research_brief,
        "product_brief": product_brief,
        "verified_listing_copy": verified_listing,
        "kb_references": [
            {
                "doc_key": item["doc_key"],
                "doc_type": item["doc_type"],
                "platform": item.get("platform", "general"),
                "content": item["content"],
            }
            for item in kb_res["items"]
        ],
        "negative_examples": negative_examples,
    }

    extra_parts: list[str] = []
    if extra_instructions:
        extra_parts.append(extra_instructions)
    if verified_listing:
        extra_parts.append(
            "STRICT ALIGNMENT: Base all ad headlines, TikTok scripts, and fit_stance strictly "
            "on the Guardrails-verified final listing copy in user_payload.verified_listing_copy."
        )
    if negative_examples:
        extra_parts.append(
            "AVOID repeating the historical rejection mistakes listed in "
            "user_payload.negative_examples (避坑指南)."
        )
    combined_instructions = "\n".join(extra_parts) if extra_parts else None

    return run_structured_subagent(
        db,
        agent_name="creative_pack",
        skill_key="creative_pack",
        schema_cls=CreativePack,
        user_payload=user_payload,
        tool_calls=tool_calls,
        category=product.category,
        platform=platform,
        insufficient_evidence=insufficient_evidence,
        rag_fallback=kb_res.get("rag_fallback"),
        llm_client=llm_client,
        plan_id=plan_id,
        step_id=step_id,
        store_id=product.store_id,
        sku_id=product.id,
        created_by=created_by,
        extra_instructions=combined_instructions,
        max_retries=max_retries,
    )
