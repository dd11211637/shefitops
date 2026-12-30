"""Unified Harness CLI entrypoint (`python -m app.cli ...`)."""

from __future__ import annotations

import argparse
import json

from sqlalchemy import select

from app.agents.subagents import (
    run_ads_diagnosis_agent,
    run_creative_pack_agent,
    run_listing_optimize_agent,
    run_product_research_agent,
)
from app.core.security import seed_default_users
from app.db.models import SkillRegistry, Store
from app.db.session import get_session_factory
from app.harness.checkpointer import init_checkpointer_tables
from app.harness.kb_service import seed_kb_documents
from app.harness.rules_service import scan_compliance, seed_compliance_rules
from app.harness.skill_loader import sync_skills_registry
from app.harness.tools import (
    run_whitelisted_analytics,
    tool_get_ads_performance,
    tool_get_market_signals,
    tool_get_sku_inventory,
    tool_get_sku_pain_points,
    tool_search_kb,
)


def _print_json(data: object) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="SheFitOps Harness CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser(
        "seed-harness",
        help="Seed users, KB docs, skills, compliance rules & checkpoints",
    )
    sub.add_parser("list-skills", help="List registered skills from skills_registry")

    p_kb = sub.add_parser("search-kb", help="Hybrid RAG search against KB")
    p_kb.add_argument("--query", required=True)
    p_kb.add_argument("--category", default=None)
    p_kb.add_argument("--doc-type", default=None)
    p_kb.add_argument("--top-k", type=int, default=5)

    p_pain = sub.add_parser("pain-points", help="Query SKU review pain points")
    p_pain.add_argument("--sku", required=True)
    p_pain.add_argument("--window-days", type=int, default=30)

    p_inv = sub.add_parser("inventory", help="Query SKU inventory and days of supply")
    p_inv.add_argument("--sku", required=True)

    p_ads = sub.add_parser("ads-performance", help="Query SKU ads performance")
    p_ads.add_argument("--sku", required=True)
    p_ads.add_argument("--window-days", type=int, default=7)

    p_sig = sub.add_parser("market-signals", help="Query public market signals")
    p_sig.add_argument("--category", default=None)
    p_sig.add_argument("--sku", default=None)
    p_sig.add_argument("--limit", type=int, default=10)

    p_scan = sub.add_parser("scan-compliance", help="Scan text against active compliance rules")
    p_scan.add_argument("--text", required=True)
    p_scan.add_argument("--category", default="all")
    p_scan.add_argument("--platform", default="all")

    p_ask = sub.add_parser("ask-analytics", help="Run whitelisted analytics template")
    p_ask.add_argument("--template", required=True)
    p_ask.add_argument("--params", default="{}")

    p_sub = sub.add_parser("run-subagent", help="Run a single specialized subagent on a SKU")
    p_sub.add_argument(
        "--agent",
        required=True,
        choices=["product_research", "listing_optimize", "creative_pack", "ads_diagnosis"],
    )
    p_sub.add_argument("--sku", required=True)
    p_sub.add_argument("--window-days", type=int, default=7)
    p_sub.add_argument("--goal", default="Optimize SKU conversion and reduce returns")

    args = parser.parse_args()

    with get_session_factory()() as db:
        if args.command == "seed-harness":
            users_res = seed_default_users(db)
            skills_res = sync_skills_registry(db)
            rules_res = seed_compliance_rules(db)
            kb_res = seed_kb_documents(db)
            cp_res = init_checkpointer_tables()
            _print_json(
                {
                    "users": users_res,
                    "skills": skills_res,
                    "compliance_rules": rules_res,
                    "kb": kb_res,
                    "checkpointer": cp_res,
                }
            )
            return

        if args.command == "list-skills":
            skills = db.scalars(
                select(SkillRegistry).order_by(SkillRegistry.skill_key.asc())
            ).all()
            _print_json(
                [
                    {
                        "skill_key": s.skill_key,
                        "name": s.name,
                        "version": s.version,
                        "owner_agent": s.owner_agent,
                        "is_enabled": s.is_enabled,
                        "content_sha256": s.content_sha256,
                    }
                    for s in skills
                ]
            )
            return

        if args.command == "search-kb":
            _print_json(
                tool_search_kb(
                    db,
                    query=args.query,
                    category=args.category,
                    doc_type=args.doc_type,
                    top_k=args.top_k,
                )
            )
            return

        if args.command == "pain-points":
            _print_json(
                tool_get_sku_pain_points(
                    db, sku_identifier=args.sku, window_days=args.window_days
                )
            )
            return

        if args.command == "inventory":
            _print_json(tool_get_sku_inventory(db, sku_identifier=args.sku))
            return

        if args.command == "ads-performance":
            _print_json(
                tool_get_ads_performance(
                    db, sku_identifier=args.sku, window_days=args.window_days
                )
            )
            return

        if args.command == "market-signals":
            _print_json(
                tool_get_market_signals(
                    db, category=args.category, sku_identifier=args.sku, limit=args.limit
                )
            )
            return

        if args.command == "scan-compliance":
            _print_json(
                scan_compliance(
                    db, args.text, category=args.category, platform=args.platform
                )
            )
            return

        if args.command == "ask-analytics":
            all_stores = list(db.scalars(select(Store.id)).all())
            parsed_params = json.loads(args.params)
            _print_json(
                run_whitelisted_analytics(
                    db,
                    template_key=args.template,
                    params=parsed_params,
                    allowed_store_ids=[int(s) for s in all_stores],
                )
            )
            return

        if args.command == "run-subagent":
            if args.agent == "product_research":
                res = run_product_research_agent(
                    db,
                    sku_identifier=args.sku,
                    window_days=args.window_days,
                    goal_text=args.goal,
                )
            else:
                # Build upstream research_brief automatically for standalone CLI testing
                research = run_product_research_agent(
                    db,
                    sku_identifier=args.sku,
                    window_days=args.window_days,
                    goal_text=args.goal,
                )
                brief = research.output_json or {}
                if args.agent == "listing_optimize":
                    res = run_listing_optimize_agent(
                        db, sku_identifier=args.sku, research_brief=brief, goal_text=args.goal
                    )
                elif args.agent == "creative_pack":
                    res = run_creative_pack_agent(
                        db, sku_identifier=args.sku, research_brief=brief, goal_text=args.goal
                    )
                else:
                    res = run_ads_diagnosis_agent(
                        db,
                        sku_identifier=args.sku,
                        research_brief=brief,
                        window_days=args.window_days,
                        goal_text=args.goal,
                    )
            db.commit()
            _print_json(res.to_dict())
            return


if __name__ == "__main__":
    main()
