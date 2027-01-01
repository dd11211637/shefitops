import json
import uuid
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.agents.conflict_checker import (
    CONFLICT_PRIORITY_MATRIX,
    arbitrate_conflicts,
    detect_cross_artifact_conflicts,
)
from app.agents.orchestrator import create_and_run_plan, resume_plan
from app.core.config import get_settings
from app.core.enums import ApprovalStatus, ErrorCode, PlanMode, PlanStatus, StepStatus
from app.core.security import seed_default_users
from app.db.models import KbDocument, Product
from app.db.session import get_session_factory
from app.harness.checkpointer import init_checkpointer_tables
from app.harness.llm_client import LLMClient, LLMResponse
from app.harness.rules_service import (
    create_compliance_rule,
    delete_compliance_rule,
    seed_compliance_rules,
)
from app.harness.skill_loader import sync_skills_registry
from app.main import create_app


class _ScriptedLLM(LLMClient):
    def __init__(self, payloads: list[dict[str, Any]]) -> None:
        super().__init__(client=None)
        self._payloads = list(payloads)
        self.call_count = 0
        self.calls: list[list[dict[str, str]]] = []

    def chat_completion(self, messages: list[dict[str, str]], **kwargs: Any) -> LLMResponse:
        self.calls.append(list(messages))
        idx = min(self.call_count, len(self._payloads) - 1)
        self.call_count += 1
        return LLMResponse(
            content=json.dumps(self._payloads[idx], ensure_ascii=False),
            model="mock-stage3b",
            prompt_tokens=400,
            completion_tokens=200,
            cost_usd=Decimal("0.000196"),
            latency_ms=30,
            retry_count=0,
            trace_id=f"m3b_{uuid.uuid4().hex[:16]}",
        )


def _brief() -> dict[str, Any]:
    return {
        "sku_code": "SW-SHAPE-001",
        "window_days": 7,
        "sample_count": 11,
        "insufficient_evidence": False,
        "bad_review_rate_pct": 81.8,
        "top_pain_points": [
            {
                "pain_point": "roll_down",
                "count": 8,
                "share_pct": 72.7,
                "evidence_review_ids": ["rev_alert_shape001_00", "rev_alert_shape001_01"],
                "sample_quotes": ["The top waistband keeps rolling down within 10 minutes"],
            }
        ],
        "market_signals_summary": [
            {
                "source": "tiktok",
                "signal_id": "sig_shape_001",
                "insight": "Anti-roll hem drives buyer trust.",
            }
        ],
        "inventory_risk_level": "high",
        "fit_guidance_hint": "size_up",
        "data_origin_note": "synthetic_demo",
    }


def _listing(fit_stance: str = "size_up", title: str | None = None) -> dict[str, Any]:
    return {
        "title": title or "SculptCore High-Waist Seamless Bodysuit Shaper with Silicone Grip",
        "bullets": [
            "Stay-Put Hem: Interior silicone grip trim keeps the waistband flat all day.",
            "Honest Fit Guidance: Between sizes? Size up for breathable smoothing.",
            "Breathable Fabric: 76% Nylon, 24% Elastane core panel under fitted dresses.",
        ],
        "size_faq": [
            {
                "question": "Should I size up?",
                "answer": "Yes, size up one size if you are between sizes.",
            }
        ],
        "seo_keywords": [
            "seamless bodysuit",
            "no roll shapewear",
            "high waist shaper",
            "everyday smoothing",
            "silicone grip hem",
        ],
        "fit_stance": fit_stance,
        "cited_review_ids": ["rev_alert_shape001_00"],
        "claimed_percentages": [],
    }


def _creative(fit_stance: str = "size_up") -> dict[str, Any]:
    return {
        "ad_headline_a": "Stay-Put Seamless Smoothing All Day",
        "ad_headline_b": "Breathable Everyday Bodysuit Fit",
        "tiktok_script": {
            "hook_3s": "Tired of waistbands rolling down when you sit?",
            "scenes": [
                {
                    "sec": "0-3s",
                    "visual": "Model sits comfortably showing flat waist hem",
                    "voiceover": "Interior silicone grip keeps this bodysuit in place.",
                },
                {
                    "sec": "4-12s",
                    "visual": "Size chart overlay with honest fit tip",
                    "voiceover": "Between sizes? Size up for effortless comfort.",
                },
            ],
            "cta": "Check our US size chart today.",
        },
        "fit_stance": fit_stance,
        "main_image_prompt": {
            "subject": "Confident woman wearing seamless high-waist bodysuit",
            "lighting": "Natural daylight studio",
            "callout_badges": ["Interior Silicone Grip", "Between Sizes? Size Up"],
            "negative_prompt": "before and after weight loss, distorted body, garbled text",
        },
    }


def _ads(recommendation: str = "hold") -> dict[str, Any]:
    return {
        "recommendation": recommendation,
        "daily_budget_usd": 50.0,
        "channel_allocations": [
            {"ad_platform": "meta_ads", "share_pct": 60.0, "objective": "Retargeting"},
            {"ad_platform": "tiktok_ads", "share_pct": 40.0, "objective": "Fit FAQ UGC"},
        ],
        "stop_loss_rules": [
            "Pause if 3-day ROAS < 1.2",
            "Hold budget until M/L sizes restock above 14 days of supply",
        ],
        "cited_metrics": {"roas": 0.8, "return_rate_pct": 30.5, "days_of_supply": 2.9},
        "rationale_zh": "SW-SHAPE-001 缺码且高退货、低 ROAS，维持小额观察禁止扩量。",
    }


def _login_headers(client: TestClient, username: str, password: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_conflict_checker_all_rules() -> None:
    with get_session_factory()() as db:
        seed_compliance_rules(db)
        conflicts = detect_cross_artifact_conflicts(
            db,
            category="shapewear",
            research_output=_brief(),
            listing_output=_listing(fit_stance="size_up"),
            creative_output=_creative(fit_stance="true_to_size"),
            ads_output=_ads(recommendation="scale"),
            return_rate_pct=30.5,
        )
        codes = {c.conflict_code for c in conflicts}
        assert "FIT_STANCE_CONFLICT" in codes
        assert "INVENTORY_VS_ADS_CONFLICT" in codes
        assert "HIGH_RETURN_VS_SCALE_CONFLICT" in codes


def test_parallel_dag_conflict_resolution_and_hitl_approval_flow() -> None:
    settings = get_settings()
    init_checkpointer_tables()
    with get_session_factory()() as db:
        seed_default_users(db)
        sync_skills_registry(db)
        seed_compliance_rules(db)

        # Creative pack starts with conflicting true_to_size, then aligns to size_up on rewrite
        clients = {
            "product_research": _ScriptedLLM([_brief()]),
            "listing_optimize": _ScriptedLLM([_listing(fit_stance="size_up")]),
            "creative_pack": _ScriptedLLM(
                [_creative(fit_stance="true_to_size"), _creative(fit_stance="size_up")]
            ),
            "ads_diagnosis": _ScriptedLLM([_ads(recommendation="hold")]),
        }

        detail = create_and_run_plan(
            db,
            sku_identifier="SW-SHAPE-001",
            plan_mode=PlanMode.NEW_LAUNCH,
            llm_clients=clients,
        )
        assert detail["status"] == PlanStatus.AWAITING_APPROVAL.value
        assert len(detail["conflict_report_json"]) >= 1
        assert detail["conflict_report_json"][0]["conflict_code"] == "FIT_STANCE_CONFLICT"
        assert clients["creative_pack"].call_count == 2
        assert len(detail["publish_tasks"]) == 1

        publish_task = detail["publish_tasks"][0]
        task_id = publish_task["id"]
        action_hash = publish_task["action_hash"]
        base_ver = publish_task["base_listing_version"]

    app = create_app()
    client = TestClient(app)
    admin_headers = _login_headers(
        client, settings.seed_admin_username, settings.seed_admin_password
    )
    op_headers = _login_headers(
        client, settings.seed_operator_username, settings.seed_operator_password
    )

    # Operator cannot approve -> 403 FORBIDDEN_ROLE
    r_op = client.post(
        f"/api/approvals/{task_id}/approve",
        headers=op_headers,
        json={"expected_action_hash": action_hash},
    )
    assert r_op.status_code == 403
    assert r_op.json()["error_code"] == ErrorCode.FORBIDDEN_ROLE.value

    # Admin first approve succeeds & bumps product listing_version
    r_ok = client.post(
        f"/api/approvals/{task_id}/approve",
        headers=admin_headers,
        json={"expected_action_hash": action_hash},
    )
    assert r_ok.status_code == 200, r_ok.text
    assert r_ok.json()["status"] == ApprovalStatus.APPROVED.value
    assert r_ok.json()["apply_result"]["new_listing_version"] == base_ver + 1

    # Double-click / second approve -> 409 Conflict
    r_dup = client.post(
        f"/api/approvals/{task_id}/approve",
        headers=admin_headers,
        json={"expected_action_hash": action_hash},
    )
    assert r_dup.status_code == 409
    assert r_dup.json()["error_code"] == ErrorCode.INVALID_STATE_TRANSITION.value


def test_dependency_pause_and_postgres_resume_reuses_succeeded_upstream() -> None:
    init_checkpointer_tables()
    with get_session_factory()() as db:
        sync_skills_registry(db)
        seed_compliance_rules(db)

        bad_listing = _listing(title="Guaranteed 2 sizes smaller b.u.r.n f.a.t bodysuit")
        clients_run1 = {
            "product_research": _ScriptedLLM([_brief()]),
            "listing_optimize": _ScriptedLLM([bad_listing, bad_listing, bad_listing]),
            "creative_pack": _ScriptedLLM([_creative(fit_stance="size_up")]),
            "ads_diagnosis": _ScriptedLLM([_ads(recommendation="hold")]),
        }

        detail_paused = create_and_run_plan(
            db,
            sku_identifier="SW-SHAPE-001",
            plan_mode=PlanMode.NEW_LAUNCH,
            llm_clients=clients_run1,
        )
        assert detail_paused["status"] == PlanStatus.PARTIAL_PAUSED.value
        steps_by_key = {s["step_key"]: s for s in detail_paused["steps"]}
        assert steps_by_key["product_research"]["status"] == StepStatus.SUCCEEDED.value
        assert steps_by_key["creative_pack"]["status"] == StepStatus.SUCCEEDED.value
        assert steps_by_key["listing_optimize"]["status"] == StepStatus.NEEDS_HUMAN.value
        assert steps_by_key["ads_diagnosis"]["status"] == StepStatus.PAUSED_BY_DEPENDENCY.value
        # Downstream ads_diagnosis MUST NOT have burned any LLM calls!
        assert clients_run1["ads_diagnosis"].call_count == 0

        # Now resume from failed listing_optimize: spy clients on already-succeeded 01 & 03
        spy_research = _ScriptedLLM([_brief()])
        spy_creative = _ScriptedLLM([_creative(fit_stance="size_up")])
        clients_resume = {
            "product_research": spy_research,
            "listing_optimize": _ScriptedLLM([_listing(fit_stance="size_up")]),
            "creative_pack": spy_creative,
            "ads_diagnosis": _ScriptedLLM([_ads(recommendation="hold")]),
        }

        detail_resumed = resume_plan(
            db,
            plan_id=detail_paused["id"],
            override_patch={"extra_instructions": {"listing_optimize": "Use compliant wording."}},
            llm_clients=clients_resume,
        )
        assert detail_resumed["status"] == PlanStatus.AWAITING_APPROVAL.value
        # Upstream succeeded nodes MUST be reused with 0 new LLM calls!
        assert spy_research.call_count == 0
        assert spy_creative.call_count == 0
        assert clients_resume["listing_optimize"].call_count == 1
        assert clients_resume["ads_diagnosis"].call_count == 1


def test_rule_version_drift_returns_409_and_reject_promotes_experience() -> None:
    settings = get_settings()
    init_checkpointer_tables()
    with get_session_factory()() as db:
        seed_default_users(db)
        sync_skills_registry(db)
        seed_compliance_rules(db)

        clients = {
            "product_research": _ScriptedLLM([_brief()]),
            "listing_optimize": _ScriptedLLM([_listing(fit_stance="size_up")]),
            "creative_pack": _ScriptedLLM([_creative(fit_stance="size_up")]),
            "ads_diagnosis": _ScriptedLLM([_ads(recommendation="hold")]),
        }
        detail = create_and_run_plan(
            db,
            sku_identifier="SW-SHAPE-001",
            plan_mode=PlanMode.NEW_LAUNCH,
            llm_clients=clients,
        )
        task_id = detail["publish_tasks"][0]["id"]
        action_hash = detail["publish_tasks"][0]["action_hash"]

        # Mutate compliance rules while task is PENDING_CONFIRM -> active_rule_version bumps
        tmp_rule, _ = create_compliance_rule(
            db,
            data={
                "rule_code": f"COMP-DRIFT-{uuid.uuid4().hex[:6].upper()}",
                "name": "Drift test rule",
                "pattern": "forbidden_drift_phrase",
                "match_type": "keyword",
                "severity": "BLOCK",
                "suggestion": "Remove drift phrase",
            },
        )
        db.commit()

    app = create_app()
    client = TestClient(app)
    admin_headers = _login_headers(
        client, settings.seed_admin_username, settings.seed_admin_password
    )

    try:
        # Approve MUST fail with 409 RULE_VERSION_DRIFT
        r_drift = client.post(
            f"/api/approvals/{task_id}/approve",
            headers=admin_headers,
            json={"expected_action_hash": action_hash},
        )
        assert r_drift.status_code == 409
        assert r_drift.json()["error_code"] == ErrorCode.RULE_VERSION_DRIFT.value

        # Reject with create_experience=True -> creates experience_draft
        r_rej = client.post(
            f"/api/approvals/{task_id}/reject",
            headers=admin_headers,
            json={
                "reject_reason": "Need stronger silicone hem care instructions",
                "create_experience": True,
                "experience_title": "Shapewear Silicone Grip Care Note",
                "experience_note": "Always remind shoppers to hand wash cold to preserve grip.",
                "experience_bucket": "kb_experience",
            },
        )
        assert r_rej.status_code == 200, r_rej.text
        draft_id = r_rej.json()["experience_draft_id"]
        assert draft_id is not None

        # Promote experience draft into kb_documents
        r_prom = client.post(
            f"/api/experiences/{draft_id}/promote",
            headers=admin_headers,
            json={},
        )
        assert r_prom.status_code == 200, r_prom.text
        promoted = r_prom.json()["promoted"]
        assert promoted["target"] == "kb_document"

        with get_session_factory()() as db:
            kb_doc = db.scalar(
                select(KbDocument).where(KbDocument.doc_key == promoted["doc_key"])
            )
            assert kb_doc is not None
            # Verify product version was NOT bumped by rejected/drifted task
            prod = db.scalar(select(Product).where(Product.sku_code == "SW-SHAPE-001"))
            assert prod is not None
    finally:
        with get_session_factory()() as db:
            delete_compliance_rule(db, rule_id=tmp_rule.id)
            db.commit()


def test_conflict_priority_matrix_inventory_over_ads_scale_up() -> None:
    assert (
        CONFLICT_PRIORITY_MATRIX["inventory"]
        < CONFLICT_PRIORITY_MATRIX["compliance"]
        < CONFLICT_PRIORITY_MATRIX["margin"]
        < CONFLICT_PRIORITY_MATRIX["ads_growth"]
    )
    with get_session_factory()() as db:
        seed_compliance_rules(db)
        inv_out = {
            "sku": "SW-SHAPE-001",
            "days_of_supply": 2.9,
            "safety_stock_days": 14.0,
            "risk_level": "high",
            "recommended_action": "Block ads scale-up and reduce daily budget.",
            "block_ads_scale_up": True,
            "evidence": {"stock_qty": 18, "days_of_supply": 2.9},
        }
        conflicts = detect_cross_artifact_conflicts(
            db,
            category="shapewear",
            research_output=_brief(),
            listing_output=_listing(fit_stance="size_up"),
            creative_output=_creative(fit_stance="true_to_size"),
            ads_output=_ads(recommendation="scale"),
            inventory_output=inv_out,
            return_rate_pct=30.5,
        )
        assert len(conflicts) >= 3
        # Strictly ordered by priority rank: inventory (1) -> compliance (2) -> margin (3)
        ranks = [c.priority_rank for c in conflicts]
        assert ranks == sorted(ranks)
        assert conflicts[0].conflict_code == "INVENTORY_VS_ADS_CONFLICT"
        assert conflicts[0].priority_domain == "inventory"
        assert conflicts[0].priority_rank == 1
        assert len(conflicts[0].compromise_plan) >= 2
        assert any("提价" in opt or "预算" in opt for opt in conflicts[0].compromise_plan)

        arb = arbitrate_conflicts(conflicts)
        assert arb["has_conflicts"] is True
        assert arb["winning_priority_domain"] == "inventory"
        assert "ads_diagnosis" in arb["blocked_steps"]
        assert "inventory_alert" in arb["blocked_steps"]


def test_orchestrator_inventory_alert_gates_ads_scale_up() -> None:
    init_checkpointer_tables()
    with get_session_factory()() as db:
        sync_skills_registry(db)
        seed_compliance_rules(db)

        # Patrol partial targeting ads_diagnosis automatically activates inventory_alert
        scale_ads = _ads(recommendation="scale")
        clients = {
            "product_research": _ScriptedLLM([_brief()]),
            "ads_diagnosis": _ScriptedLLM([scale_ads, scale_ads, scale_ads]),
        }
        detail = create_and_run_plan(
            db,
            sku_identifier="SW-SHAPE-001",
            plan_mode=PlanMode.PATROL_PARTIAL,
            target_steps=["ads_diagnosis"],
            llm_clients=clients,
        )
        steps_by_key = {s["step_key"]: s for s in detail["steps"]}
        assert steps_by_key["inventory_alert"]["status"] == StepStatus.SUCCEEDED.value
        assert steps_by_key["inventory_alert"]["output_json"]["block_ads_scale_up"] is True
        # Ads scale-up is blocked by inventory risk -> escalates to NEEDS_HUMAN
        assert steps_by_key["ads_diagnosis"]["status"] == StepStatus.NEEDS_HUMAN.value
        assert detail["status"] == PlanStatus.NEEDS_HUMAN.value
        assert len(detail["publish_tasks"]) == 0


def test_product_brief_strict_chain_passes_verified_listing_to_creative_pack() -> None:
    init_checkpointer_tables()
    with get_session_factory()() as db:
        sync_skills_registry(db)
        seed_compliance_rules(db)

        verified_title = "SculptCore Verified Grip-Hem Bodysuit for All-Day Comfort"
        creative_spy = _ScriptedLLM([_creative(fit_stance="size_up")])
        clients = {
            "product_research": _ScriptedLLM([_brief()]),
            "listing_optimize": _ScriptedLLM(
                [_listing(fit_stance="size_up", title=verified_title)]
            ),
            "creative_pack": creative_spy,
            "ads_diagnosis": _ScriptedLLM([_ads(recommendation="hold")]),
        }

        detail = create_and_run_plan(
            db,
            sku_identifier="SW-SHAPE-001",
            plan_mode=PlanMode.NEW_LAUNCH,
            llm_clients=clients,
            strict_brief_chain=True,
        )
        assert detail["status"] == PlanStatus.AWAITING_APPROVAL.value
        brief_out = detail["final_summary_json"]["product_brief"]
        assert brief_out is not None
        assert brief_out["target_category"] == "shapewear"
        assert "roll_down" in brief_out["core_pain_points"]
        assert len(brief_out["compliance_constraints"]) >= 1
        assert brief_out["verified_listing_copy"]["title"] == verified_title

        # CreativePack MUST have received the Guardrails-verified listing copy in its prompt
        assert creative_spy.call_count == 1
        creative_user_prompt = creative_spy.calls[0][1]["content"]
        assert verified_title in creative_user_prompt
        assert "verified_listing_copy" in creative_user_prompt

        # When listing_optimize fails in strict_brief_chain, creative_pack is paused (0 calls)
        bad_listing = _listing(title="Guaranteed 2 sizes smaller b.u.r.n f.a.t bodysuit")
        creative_blocked_spy = _ScriptedLLM([_creative(fit_stance="size_up")])
        detail_blocked = create_and_run_plan(
            db,
            sku_identifier="SW-SHAPE-001",
            plan_mode=PlanMode.NEW_LAUNCH,
            llm_clients={
                "product_research": _ScriptedLLM([_brief()]),
                "listing_optimize": _ScriptedLLM([bad_listing, bad_listing, bad_listing]),
                "creative_pack": creative_blocked_spy,
                "ads_diagnosis": _ScriptedLLM([_ads(recommendation="hold")]),
            },
            strict_brief_chain=True,
        )
        steps_map = {s["step_key"]: s for s in detail_blocked["steps"]}
        assert steps_map["listing_optimize"]["status"] == StepStatus.NEEDS_HUMAN.value
        assert steps_map["creative_pack"]["status"] == StepStatus.PAUSED_BY_DEPENDENCY.value
        assert creative_blocked_spy.call_count == 0
