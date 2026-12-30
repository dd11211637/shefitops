import json
import uuid
from decimal import Decimal
from typing import Any

from app.agents.subagents import (
    run_ads_diagnosis_agent,
    run_creative_pack_agent,
    run_listing_optimize_agent,
    run_product_research_agent,
)
from app.core.enums import StepStatus
from app.db.session import get_session_factory
from app.harness.llm_client import LLMClient, LLMResponse
from app.harness.rules_service import seed_compliance_rules
from app.harness.skill_loader import sync_skills_registry


class _MockLLMClient(LLMClient):
    """Deterministic sequence mock returning scripted JSON drafts for guardrail testing."""

    def __init__(self, responses: list[dict[str, Any]]) -> None:
        super().__init__(client=None)
        self._responses = list(responses)
        self.calls: list[list[dict[str, str]]] = []

    def chat_completion(
        self,
        messages: list[dict[str, str]],
        **kwargs: Any,
    ) -> LLMResponse:
        self.calls.append(list(messages))
        idx = min(len(self.calls) - 1, len(self._responses) - 1)
        content = json.dumps(self._responses[idx], ensure_ascii=False)
        return LLMResponse(
            content=content,
            model="mock-llm",
            prompt_tokens=500,
            completion_tokens=250,
            cost_usd=Decimal("0.000245"),
            latency_ms=42,
            retry_count=0,
            trace_id=f"mock_{uuid.uuid4().hex[:16]}",
        )


def _sample_research_brief(insufficient: bool = False) -> dict[str, Any]:
    if insufficient:
        return {
            "sku_code": "SW-SWIM-002",
            "window_days": 30,
            "sample_count": 3,
            "insufficient_evidence": True,
            "bad_review_rate_pct": None,
            "top_pain_points": [
                {
                    "pain_point": "see_through",
                    "count": 1,
                    "share_pct": None,
                    "evidence_review_ids": ["rev_lowsample_swim002_00"],
                    "sample_quotes": ["turns a bit see-through after swimming"],
                }
            ],
            "market_signals_summary": [],
            "inventory_risk_level": "low",
            "fit_guidance_hint": "unknown",
            "data_origin_note": "synthetic_demo (3 reviews < 5 threshold)",
        }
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
                "insight": "Anti-roll silicone hem performance drives purchase decisions.",
            }
        ],
        "inventory_risk_level": "high",
        "fit_guidance_hint": "size_up",
        "data_origin_note": "synthetic_demo alert reviews + synthetic_demo sales/ads",
    }


def _valid_listing_draft(
    *,
    title: str = "SculptCore High-Waist Seamless Bodysuit Shaper with Silicone Grip",
    cited_ids: list[str] | None = None,
    claimed_pcts: list[float] | None = None,
) -> dict[str, Any]:
    return {
        "title": title,
        "bullets": [
            "Stay-Put Fit: Interior silicone grip trim helps keep the waist hem flat.",
            "Honest Sizing Guidance: Between sizes? Size up for breathable all-day comfort.",
            "Smooth Fabric: 76% Nylon, 24% Elastane double-layer core panel feels soft.",
        ],
        "size_faq": [
            {
                "question": "Should I size up if I am between sizes?",
                "answer": "Yes, we recommend sizing up one size for comfortable smoothing.",
            }
        ],
        "seo_keywords": [
            "seamless bodysuit shaper",
            "no roll shapewear",
            "high waist bodysuit",
            "everyday tummy smoothing",
            "breathable shapewear",
        ],
        "fit_stance": "size_up",
        "cited_review_ids": (
            ["rev_alert_shape001_00"] if cited_ids is None else cited_ids
        ),
        "claimed_percentages": [] if claimed_pcts is None else claimed_pcts,
    }


def test_listing_compliance_block_triggers_targeted_rewrite_and_keeps_first_attempt() -> None:
    with get_session_factory()() as db:
        sync_skills_registry(db)
        seed_compliance_rules(db)

        bad_first = _valid_listing_draft(
            title="Bodysuit that helps b.u.r.n f.a.t while you wear it"
        )
        good_second = _valid_listing_draft()
        mock_llm = _MockLLMClient([bad_first, good_second])

        res = run_listing_optimize_agent(
            db,
            sku_identifier="SW-SHAPE-001",
            research_brief=_sample_research_brief(),
            llm_client=mock_llm,
        )
        assert res.status == StepStatus.SUCCEEDED.value
        assert res.retry_count == 1
        assert res.first_attempt_json is not None
        assert "b.u.r.n f.a.t" in res.first_attempt_json["title"]
        assert res.output_json is not None
        assert "b.u.r.n" not in res.output_json["title"]
        assert len(res.validation_history_json) == 2
        assert res.validation_history_json[0]["passed"] is False
        assert any(
            i["code"] == "COMPLIANCE_BLOCK_HIT"
            for i in res.validation_history_json[0]["issues"]
        )
        assert res.validation_history_json[1]["passed"] is True


def test_listing_fake_review_id_intercepted_and_rewritten() -> None:
    with get_session_factory()() as db:
        sync_skills_registry(db)
        seed_compliance_rules(db)

        fake_id_draft = _valid_listing_draft(cited_ids=["REV-FAKE-9999"])
        fixed_draft = _valid_listing_draft(cited_ids=["rev_alert_shape001_00"])
        mock_llm = _MockLLMClient([fake_id_draft, fixed_draft])

        res = run_listing_optimize_agent(
            db,
            sku_identifier="SW-SHAPE-001",
            research_brief=_sample_research_brief(),
            llm_client=mock_llm,
        )
        assert res.status == StepStatus.SUCCEEDED.value
        assert res.retry_count == 1
        assert any(
            i["code"] == "INVALID_REVIEW_ID" for i in res.validation_history_json[0]["issues"]
        )


def test_three_consecutive_violations_escalates_to_needs_human() -> None:
    with get_session_factory()() as db:
        sync_skills_registry(db)
        seed_compliance_rules(db)

        always_bad = _valid_listing_draft(
            title="Guaranteed 2 sizes smaller and b.u.r.n f.a.t bodysuit"
        )
        mock_llm = _MockLLMClient([always_bad, always_bad, always_bad])

        res = run_listing_optimize_agent(
            db,
            sku_identifier="SW-SHAPE-001",
            research_brief=_sample_research_brief(),
            llm_client=mock_llm,
        )
        assert res.status == StepStatus.NEEDS_HUMAN.value
        assert res.output_json is None
        assert res.retry_count == 2
        assert len(res.validation_history_json) == 3
        assert res.error_reason is not None


def test_insufficient_data_swim002_blocks_percentage_claims() -> None:
    with get_session_factory()() as db:
        sync_skills_registry(db)
        seed_compliance_rules(db)

        # 01 product_research on SW-SWIM-002 (< 5 reviews)
        research_out = _sample_research_brief(insufficient=True)
        res_01 = run_product_research_agent(
            db,
            sku_identifier="SW-SWIM-002",
            window_days=30,
            llm_client=_MockLLMClient([research_out]),
        )
        assert res_01.status == StepStatus.SUCCEEDED.value
        assert res_01.output_json is not None
        assert res_01.output_json["insufficient_evidence"] is True
        assert res_01.output_json["bad_review_rate_pct"] is None

        # 02 listing_optimize tries to invent a 40% claim -> blocked & rewritten
        bad_pct_listing = _valid_listing_draft(
            title="Ribbed Triangle Bikini Set loved by 40% of shoppers",
            cited_ids=["rev_lowsample_swim002_00"],
            claimed_pcts=[40.0],
        )
        clean_listing = _valid_listing_draft(
            title="Riviera Ribbed Triangle Bikini Set with Removable Soft Cups",
            cited_ids=["rev_lowsample_swim002_00"],
            claimed_pcts=[],
        )
        res_02 = run_listing_optimize_agent(
            db,
            sku_identifier="SW-SWIM-002",
            research_brief=res_01.output_json,
            llm_client=_MockLLMClient([bad_pct_listing, clean_listing]),
        )
        assert res_02.status == StepStatus.SUCCEEDED.value
        assert res_02.retry_count == 1
        assert any(
            i["code"] == "INSUFFICIENT_DATA_PERCENTAGE_CLAIM"
            for i in res_02.validation_history_json[0]["issues"]
        )


def test_creative_pack_and_ads_diagnosis_guardrails() -> None:
    with get_session_factory()() as db:
        sync_skills_registry(db)
        seed_compliance_rules(db)

        brief = _sample_research_brief()

        # 03 CreativePack: first attempt violates Meta pinching fat rule -> rewritten
        bad_creative = {
            "ad_headline_a": "Stop pinching belly rolls today",
            "ad_headline_b": "Smooth All-Day Bodysuit Comfort",
            "tiktok_script": {
                "hook_3s": "Does your bodysuit roll down when you sit?",
                "scenes": [
                    {
                        "sec": "0-3s",
                        "visual": "Model sits at desk showing flat waist hem",
                        "voiceover": "No more adjusting your waistband all day.",
                    },
                    {
                        "sec": "4-12s",
                        "visual": "Close-up of interior silicone grip trim",
                        "voiceover": "Between sizes? Size up for breathable smoothing.",
                    },
                ],
                "cta": "Check our US size chart and try SculptCore.",
            },
            "fit_stance": "size_up",
            "main_image_prompt": {
                "subject": "Confident woman wearing seamless high-waist bodysuit",
                "lighting": "Soft natural studio daylight",
                "callout_badges": ["Interior Silicone Grip", "Between Sizes? Size Up"],
                "negative_prompt": "before and after weight loss, distorted body, garbled text",
            },
        }
        good_creative = dict(bad_creative)
        good_creative["ad_headline_a"] = "Stay-Put Seamless Smoothing All Day"
        res_03 = run_creative_pack_agent(
            db,
            sku_identifier="SW-SHAPE-001",
            research_brief=brief,
            llm_client=_MockLLMClient([bad_creative, good_creative]),
        )
        assert res_03.status == StepStatus.SUCCEEDED.value
        assert res_03.retry_count == 1

        # 04 AdsDiagnosis: 1st has sum 80%, 2nd recommends scale on high risk, 3rd holds with 100%
        bad_sum_ads = {
            "recommendation": "hold",
            "daily_budget_usd": 60.0,
            "channel_allocations": [
                {"ad_platform": "meta_ads", "share_pct": 50.0, "objective": "Retargeting"},
                {"ad_platform": "tiktok_ads", "share_pct": 30.0, "objective": "UGC fit test"},
            ],
            "stop_loss_rules": [
                "Pause campaign if 3-day ROAS < 1.2",
                "Cap daily spend at $60 until M/L restocked",
            ],
            "cited_metrics": {"roas": 0.8, "return_rate_pct": 30.5, "days_of_supply": 2.9},
            "rationale_zh": "库存偏低且近7天退货率高，暂缓扩量。",
        }
        bad_scale_ads = {
            "recommendation": "scale",
            "daily_budget_usd": 300.0,
            "channel_allocations": [
                {"ad_platform": "meta_ads", "share_pct": 60.0, "objective": "Scale"},
                {"ad_platform": "tiktok_ads", "share_pct": 40.0, "objective": "Scale"},
            ],
            "stop_loss_rules": [
                "Pause if ROAS < 1.2",
                "Pause if CPA > $35",
            ],
            "cited_metrics": {"roas": 0.8, "return_rate_pct": 30.5, "days_of_supply": 2.9},
            "rationale_zh": "尝试扩量。",
        }
        good_hold_ads = {
            "recommendation": "hold",
            "daily_budget_usd": 50.0,
            "channel_allocations": [
                {"ad_platform": "meta_ads", "share_pct": 60.0, "objective": "Retargeting"},
                {"ad_platform": "tiktok_ads", "share_pct": 40.0, "objective": "Fit FAQ UGC"},
            ],
            "stop_loss_rules": [
                "Pause if 3-day ROAS remains below 1.2",
                "Hold budget until M/L sizes restock above 14 days of supply",
            ],
            "cited_metrics": {"roas": 0.8, "return_rate_pct": 30.5, "days_of_supply": 2.9},
            "rationale_zh": (
                "SW-SHAPE-001 当前 M/L 缺码且近 7 天退货率 30.5%、ROAS 0.8，"
                "禁止扩量，维持小额观察并等待尺码更新与补货。"
            ),
        }
        res_04 = run_ads_diagnosis_agent(
            db,
            sku_identifier="SW-SHAPE-001",
            research_brief=brief,
            creative_pack=res_03.output_json,
            llm_client=_MockLLMClient([bad_sum_ads, bad_scale_ads, good_hold_ads]),
        )
        assert res_04.status == StepStatus.SUCCEEDED.value
        assert res_04.retry_count == 2
        assert res_04.output_json is not None
        assert res_04.output_json["recommendation"] == "hold"
