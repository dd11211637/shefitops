from typing import Any

from sqlalchemy.orm import Session

from app.agents.runner_base import SubAgentResult, run_structured_subagent
from app.agents.schemas import CreativePack
from app.core.enums import ErrorCode
from app.core.errors import AppError
from app.data.metrics_service import resolve_product
from app.harness.llm_client import LLMClient
from app.harness.tools import tool_search_kb


def run_creative_pack_agent(
    db: Session,
    *,
    sku_identifier: str | int,
    research_brief: dict[str, Any],
    goal_text: str = "Generate A/B ad headlines, TikTok 3s hook script, and main image prompt",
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
        top_k=5,
    )
    tool_calls = [
        {
            "tool": "search_kb",
            "args": {"category": product.category, "topic": "tiktok/meta compliance & visual"},
            "summary": f"hits={kb_res['total']}, fallback={kb_res['rag_fallback']}",
        }
    ]

    insufficient_evidence = bool(research_brief.get("insufficient_evidence", False))

    user_payload = {
        "goal_text": goal_text,
        "product": {
            "sku_code": product.sku_code,
            "title": product.title,
            "category": product.category,
            "fabric_spec": product.fabric_spec,
        },
        "research_brief": research_brief,
        "kb_references": [
            {
                "doc_key": item["doc_key"],
                "doc_type": item["doc_type"],
                "content": item["content"],
            }
            for item in kb_res["items"]
        ],
    }

    return run_structured_subagent(
        db,
        agent_name="creative_pack",
        skill_key="creative_pack",
        schema_cls=CreativePack,
        user_payload=user_payload,
        tool_calls=tool_calls,
        category=product.category,
        platform="all",
        insufficient_evidence=insufficient_evidence,
        rag_fallback=kb_res.get("rag_fallback"),
        llm_client=llm_client,
        plan_id=plan_id,
        step_id=step_id,
        store_id=product.store_id,
        sku_id=product.id,
        created_by=created_by,
        extra_instructions=extra_instructions,
    )
