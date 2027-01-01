from typing import Any

from sqlalchemy.orm import Session

from app.agents.runner_base import SubAgentResult, run_structured_subagent
from app.agents.schemas import ListingDraft
from app.core.enums import ErrorCode
from app.core.errors import AppError
from app.data.metrics_service import resolve_product
from app.harness.llm_client import LLMClient
from app.harness.tools import tool_get_reject_experiences, tool_search_kb


def run_listing_optimize_agent(
    db: Session,
    *,
    sku_identifier: str | int,
    research_brief: dict[str, Any],
    product_brief: dict[str, Any] | None = None,
    goal_text: str = "Optimize English listing title, bullets, size FAQ, and SEO keywords",
    platform: str = "all",
    max_retries: int = 2,
    extra_instructions: str | None = None,
    llm_client: LLMClient | None = None,
    plan_id: int | None = None,
    step_id: int | None = None,
    created_by: int | None = None,
) -> SubAgentResult:
    """02 Listing Optimize SubAgent (minimal tools: search_kb + upstream research_brief)."""
    product = resolve_product(db, sku_identifier)
    if product is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"Product '{sku_identifier}' not found",
            status_code=404,
        )

    pain_names = " ".join(
        str(p.get("pain_point", "")) for p in research_brief.get("top_pain_points", [])[:3]
    )
    kb_res = tool_search_kb(
        db,
        query=f"{product.category} brand voice size chart compliance {pain_names}".strip(),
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
                "query": f"{product.category} {pain_names}",
            },
            "summary": f"hits={kb_res['total']}, fallback={kb_res['rag_fallback']}",
        },
        {
            "tool": "get_reject_experiences",
            "args": {"category": product.category, "platform": platform},
            "summary": f"negative_examples={len(negative_examples)}",
        },
    ]

    valid_review_ids = {
        str(rid)
        for pp in research_brief.get("top_pain_points", [])
        for rid in pp.get("evidence_review_ids", [])
    }
    allowed_percentages: set[float] = set()
    if research_brief.get("bad_review_rate_pct") is not None:
        allowed_percentages.add(float(research_brief["bad_review_rate_pct"]))
    for pp in research_brief.get("top_pain_points", []):
        if pp.get("share_pct") is not None:
            allowed_percentages.add(float(pp["share_pct"]))

    insufficient_evidence = bool(research_brief.get("insufficient_evidence", False))

    user_payload = {
        "goal_text": goal_text,
        "product": {
            "sku_code": product.sku_code,
            "title": product.title,
            "category": product.category,
            "price_usd": float(product.price_usd),
            "fabric_spec": product.fabric_spec,
            "current_listing_json": product.current_listing_json,
        },
        "research_brief": research_brief,
        "product_brief": product_brief,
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

    combined_instructions = extra_instructions
    if negative_examples:
        neg_note = (
            "AVOID repeating the historical rejection mistakes listed in "
            "user_payload.negative_examples (避坑指南)."
        )
        combined_instructions = (
            f"{extra_instructions}\n{neg_note}" if extra_instructions else neg_note
        )

    return run_structured_subagent(
        db,
        agent_name="listing_optimize",
        skill_key="listing_optimize",
        schema_cls=ListingDraft,
        user_payload=user_payload,
        tool_calls=tool_calls,
        category=product.category,
        platform=platform,
        valid_review_ids=valid_review_ids,
        allowed_percentages=allowed_percentages,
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
