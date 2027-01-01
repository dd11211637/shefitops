from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.enums import AdPlatform

InventoryRiskLevel = Literal["low", "medium", "high", "stockout"]
FitGuidanceHint = Literal["size_up", "true_to_size", "size_down", "unknown"]
FitStance = Literal["size_up", "true_to_size", "size_down", "unspecified"]
AdsRecommendation = Literal["scale", "test_cautious", "hold", "pause"]


# ---------------------------------------------------------------------
# Inventory Alert -> InventoryAlertOutput
# ---------------------------------------------------------------------
class InventoryAlertOutput(BaseModel):
    sku: str = Field(min_length=2, max_length=64)
    days_of_supply: float | None = Field(default=None, ge=0.0)
    safety_stock_days: float = Field(default=14.0, ge=1.0)
    risk_level: InventoryRiskLevel
    recommended_action: str = Field(min_length=3, max_length=500)
    block_ads_scale_up: bool
    stockout_sizes: list[str] = Field(default_factory=list)
    low_stock_sizes: list[str] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------
# Shared Cross-Agent Context -> ProductBrief
# ---------------------------------------------------------------------
class ProductBrief(BaseModel):
    sku_code: str = Field(min_length=2, max_length=64)
    target_category: str = Field(min_length=2, max_length=32)
    target_platform: str = Field(default="shopify", min_length=2, max_length=32)
    core_pain_points: list[str] = Field(default_factory=list)
    differentiated_selling_points: list[str] = Field(default_factory=list)
    compliance_constraints: list[str] = Field(default_factory=list)
    fit_guidance_hint: FitGuidanceHint = "unknown"
    inventory_risk_level: InventoryRiskLevel = "low"
    insufficient_evidence: bool = False
    verified_listing_copy: dict[str, Any] | None = None


# ---------------------------------------------------------------------
# 01 Product Research -> OpportunityReport
# ---------------------------------------------------------------------
class PainPointEvidence(BaseModel):
    pain_point: str = Field(min_length=1, max_length=64)
    count: int = Field(ge=0)
    share_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    evidence_review_ids: list[str] = Field(default_factory=list)
    sample_quotes: list[str] = Field(default_factory=list)


class MarketSignalSummaryItem(BaseModel):
    source: str = Field(min_length=1, max_length=48)
    signal_id: str = Field(min_length=1, max_length=64)
    insight: str = Field(min_length=3, max_length=400)


class OpportunityReport(BaseModel):
    sku_code: str = Field(min_length=2, max_length=64)
    window_days: int = Field(ge=1, le=365)
    sample_count: int = Field(ge=0)
    insufficient_evidence: bool
    bad_review_rate_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    top_pain_points: list[PainPointEvidence] = Field(default_factory=list)
    market_signals_summary: list[MarketSignalSummaryItem] = Field(default_factory=list)
    inventory_risk_level: InventoryRiskLevel
    fit_guidance_hint: FitGuidanceHint
    data_origin_note: str = Field(min_length=3, max_length=500)


# ---------------------------------------------------------------------
# 02 Listing Optimize -> ListingDraft
# ---------------------------------------------------------------------
class SizeFaqItem(BaseModel):
    question: str = Field(min_length=3, max_length=250)
    answer: str = Field(min_length=3, max_length=500)


class ListingDraft(BaseModel):
    title: str = Field(min_length=5, max_length=200)
    bullets: list[str] = Field(min_length=3, max_length=5)
    size_faq: list[SizeFaqItem] = Field(min_length=1)
    seo_keywords: list[str] = Field(min_length=5, max_length=15)
    fit_stance: FitStance
    cited_review_ids: list[str] = Field(default_factory=list)
    claimed_percentages: list[float] = Field(default_factory=list)

    @field_validator("bullets")
    @classmethod
    def validate_bullet_lengths(cls, bullets: list[str]) -> list[str]:
        for idx, bullet in enumerate(bullets):
            cleaned = bullet.strip()
            if not cleaned:
                raise ValueError(f"bullets[{idx}] must not be empty")
            if len(cleaned) > 250:
                raise ValueError(
                    f"bullets[{idx}] exceeds 250 characters ({len(cleaned)} chars)"
                )
        return bullets


# ---------------------------------------------------------------------
# 03 Creative Pack -> CreativePack
# ---------------------------------------------------------------------
class ScriptScene(BaseModel):
    sec: str = Field(min_length=1, max_length=32)
    visual: str = Field(min_length=3, max_length=300)
    voiceover: str = Field(min_length=3, max_length=300)


class TikTokScript(BaseModel):
    hook_3s: str = Field(min_length=3, max_length=200)
    scenes: list[ScriptScene] = Field(min_length=2, max_length=10)
    cta: str = Field(min_length=3, max_length=200)


class MainImagePrompt(BaseModel):
    subject: str = Field(min_length=3, max_length=300)
    lighting: str = Field(min_length=3, max_length=200)
    callout_badges: list[str] = Field(min_length=1, max_length=6)
    negative_prompt: str = Field(min_length=3, max_length=400)


class CreativePack(BaseModel):
    ad_headline_a: str = Field(min_length=3, max_length=80)
    ad_headline_b: str = Field(min_length=3, max_length=80)
    tiktok_script: TikTokScript
    fit_stance: FitStance
    main_image_prompt: MainImagePrompt


# ---------------------------------------------------------------------
# 04 Ads Diagnosis -> AdsPlan
# ---------------------------------------------------------------------
class ChannelAllocation(BaseModel):
    ad_platform: AdPlatform
    share_pct: float = Field(ge=0.0, le=100.0)
    objective: str = Field(min_length=3, max_length=200)


class CitedMetrics(BaseModel):
    roas: float | None = None
    return_rate_pct: float | None = None
    days_of_supply: float | None = None


class AdsPlan(BaseModel):
    recommendation: AdsRecommendation
    daily_budget_usd: float = Field(ge=0.0)
    channel_allocations: list[ChannelAllocation] = Field(default_factory=list)
    stop_loss_rules: list[str] = Field(min_length=2)
    cited_metrics: CitedMetrics
    rationale_zh: str = Field(min_length=5, max_length=1500)

    @model_validator(mode="after")
    def validate_budget_allocations(self) -> "AdsPlan":
        if self.recommendation != "pause":
            if not self.channel_allocations:
                raise ValueError(
                    "channel_allocations must not be empty when recommendation != 'pause'"
                )
            total_share = sum(item.share_pct for item in self.channel_allocations)
            if not (99.9 <= total_share <= 100.1):
                raise ValueError(
                    f"channel_allocations share_pct sum must be between 99.9 and 100.1 "
                    f"(got {total_share:.2f})"
                )
        return self
