import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.harness.rules_service import scan_compliance

_PCT_CLAIM_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*%(?!\s*(?:cotton|nylon|elastane|spandex|polyamide|polyester|modal|rayon|viscose|lycra|recycled))",
    re.IGNORECASE,
)

# Enterprise conflict arbitration priority matrix (lower rank = higher priority):
# Inventory Stockout Risk (1) > Compliance Risk (2) > Margin Floor (3) > Ads Growth (4)
CONFLICT_PRIORITY_MATRIX: dict[str, int] = {
    "inventory": 1,
    "compliance": 2,
    "margin": 3,
    "ads_growth": 4,
}


@dataclass(slots=True)
class ConflictItem:
    conflict_code: str
    involved_steps: list[str]
    message: str
    suggested_action: str
    priority_domain: str = "compliance"
    priority_rank: int = 2
    compromise_plan: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "conflict_code": self.conflict_code,
            "involved_steps": self.involved_steps,
            "message": self.message,
            "suggested_action": self.suggested_action,
            "priority_domain": self.priority_domain,
            "priority_rank": self.priority_rank,
            "compromise_plan": list(self.compromise_plan),
        }


def _has_percentage_claim(obj: Any) -> bool:
    if isinstance(obj, str):
        return _PCT_CLAIM_RE.search(obj) is not None
    if isinstance(obj, dict):
        return any(_has_percentage_claim(v) for k, v in obj.items() if k != "negative_prompt")
    if isinstance(obj, list):
        return any(_has_percentage_claim(v) for v in obj)
    return False


def _is_ads_scale_up(ads_output: dict[str, Any] | None) -> bool:
    if not ads_output:
        return False
    rec = str(ads_output.get("recommendation") or "").strip().lower()
    return rec == "scale"


def detect_cross_artifact_conflicts(
    db: Session,
    *,
    category: str,
    research_output: dict[str, Any] | None,
    listing_output: dict[str, Any] | None,
    creative_output: dict[str, Any] | None,
    ads_output: dict[str, Any] | None,
    inventory_output: dict[str, Any] | None = None,
    return_rate_pct: float | None = None,
    price_usd: float | None = None,
    cost_usd: float | None = None,
    margin_floor_pct: float = 20.0,
) -> list[ConflictItem]:
    """Deterministic cross-artifact conflict detector & priority arbitrator.

    Priority Matrix (highest to lowest):
      1. inventory  (stockout / safety-stock risk)
      2. compliance (platform BLOCK rules / evidence integrity / fit consistency)
      3. margin     (high return rate / net margin floor)
      4. ads_growth (budget scaling)
    """
    conflicts: list[ConflictItem] = []

    # -----------------------------------------------------------------
    # Priority 1: INVENTORY > all downstream ads growth
    # -----------------------------------------------------------------
    if ads_output and _is_ads_scale_up(ads_output):
        inv_block = bool((inventory_output or {}).get("block_ads_scale_up", False))
        inv_risk = str(
            (inventory_output or {}).get("risk_level")
            or (research_output or {}).get("inventory_risk_level")
            or "low"
        )
        dos = (inventory_output or {}).get("days_of_supply")
        if inv_block or inv_risk in ("high", "stockout"):
            involved = (
                ["inventory_alert", "ads_diagnosis"]
                if inventory_output is not None
                else ["ads_diagnosis"]
            )
            compromise_plan = [
                "立即拦截并暂停广告扩量（将 recommendation 降级为 hold 或 pause）",
                "将日预算下调 30%-50%（仅保留高意向再营销流量），延长现有库存可售天数",
                "小幅提价 5%-10% 控制日销流速，同步触发核心尺码紧急补货",
            ]
            dos_note = f", days_of_supply={dos}" if dos is not None else ""
            conflicts.append(
                ConflictItem(
                    conflict_code="INVENTORY_VS_ADS_CONFLICT",
                    involved_steps=involved,
                    message=(
                        f"[Priority: Inventory > Ads Growth] Ads recommendation='scale' "
                        f"(daily_budget_usd={ads_output.get('daily_budget_usd')}) "
                        f"is blocked by inventory_risk_level='{inv_risk}', "
                        f"block_ads_scale_up={inv_block}{dos_note}."
                    ),
                    suggested_action=(
                        "Force-block ads scale-up; downgrade ads_diagnosis recommendation "
                        "to 'hold' or 'pause' and apply compromise plan."
                    ),
                    priority_domain="inventory",
                    priority_rank=CONFLICT_PRIORITY_MATRIX["inventory"],
                    compromise_plan=compromise_plan,
                )
            )

    # -----------------------------------------------------------------
    # Priority 2: COMPLIANCE (BLOCK rules, evidence claims, fit stance)
    # -----------------------------------------------------------------
    for step_key, artifact in (
        ("listing_optimize", listing_output),
        ("creative_pack", creative_output),
    ):
        if not artifact:
            continue
        scan_target = dict(artifact)
        if isinstance(scan_target.get("main_image_prompt"), dict):
            mip = dict(scan_target["main_image_prompt"])
            mip.pop("negative_prompt", None)
            scan_target["main_image_prompt"] = mip
        comp = scan_compliance(db, scan_target, category=category, platform="all")
        if not comp["passed"]:
            hit_codes = ", ".join(h["rule_code"] for h in comp["blocks"])
            conflicts.append(
                ConflictItem(
                    conflict_code="COMPLIANCE_BLOCK_HIT",
                    involved_steps=[step_key],
                    message=f"Step '{step_key}' hit compliance BLOCK rules: {hit_codes}.",
                    suggested_action="Rewrite flagged copy following compliance suggestions.",
                    priority_domain="compliance",
                    priority_rank=CONFLICT_PRIORITY_MATRIX["compliance"],
                    compromise_plan=[
                        f"清除 {step_key} 命中的违规词 ({hit_codes}) 并替换为合规表述",
                    ],
                )
            )

    if listing_output and creative_output:
        fit_02 = str(listing_output.get("fit_stance") or "unspecified")
        fit_03 = str(creative_output.get("fit_stance") or "unspecified")
        if fit_02 != "unspecified" and fit_03 != "unspecified" and fit_02 != fit_03:
            hint = str((research_output or {}).get("fit_guidance_hint") or fit_02)
            conflicts.append(
                ConflictItem(
                    conflict_code="FIT_STANCE_CONFLICT",
                    involved_steps=["listing_optimize", "creative_pack"],
                    message=(
                        f"Listing fit_stance='{fit_02}' conflicts with "
                        f"CreativePack fit_stance='{fit_03}' (research hint='{hint}')."
                    ),
                    suggested_action=(
                        f"Align both listing_optimize and creative_pack to fit_stance='{hint}'."
                    ),
                    priority_domain="compliance",
                    priority_rank=CONFLICT_PRIORITY_MATRIX["compliance"],
                    compromise_plan=[
                        f"统一 Listing 与素材尺码口径为 '{hint}'，降低退货纠纷",
                    ],
                )
            )

    if research_output and bool(research_output.get("insufficient_evidence", False)):
        offending_steps: list[str] = []
        if listing_output and (
            bool(listing_output.get("claimed_percentages"))
            or _has_percentage_claim(listing_output)
        ):
            offending_steps.append("listing_optimize")
        if creative_output and _has_percentage_claim(creative_output):
            offending_steps.append("creative_pack")
        if offending_steps:
            conflicts.append(
                ConflictItem(
                    conflict_code="EVIDENCE_CLAIM_CONFLICT",
                    involved_steps=offending_steps,
                    message=(
                        "01.insufficient_evidence=true, but downstream copy contains "
                        "statistical percentage assertions."
                    ),
                    suggested_action="Remove all percentage claims from offending copy.",
                    priority_domain="compliance",
                    priority_rank=CONFLICT_PRIORITY_MATRIX["compliance"],
                    compromise_plan=[
                        "移除缺乏样本支撑的百分比统计宣称，改用定性卖点描述",
                    ],
                )
            )

    # -----------------------------------------------------------------
    # Priority 3: MARGIN FLOOR > Ads Growth
    # -----------------------------------------------------------------
    if ads_output and _is_ads_scale_up(ads_output):
        bad_rate = (research_output or {}).get("bad_review_rate_pct")
        cited_ret = (ads_output.get("cited_metrics") or {}).get("return_rate_pct")
        eff_ret = return_rate_pct if return_rate_pct is not None else cited_ret
        if (eff_ret is not None and float(eff_ret) >= 25.0) or (
            bad_rate is not None and float(bad_rate) >= 35.0
        ):
            conflicts.append(
                ConflictItem(
                    conflict_code="HIGH_RETURN_VS_SCALE_CONFLICT",
                    involved_steps=["ads_diagnosis"],
                    message=(
                        f"[Priority: Margin > Ads Growth] Ads recommendation='scale' conflicts "
                        f"with high return_rate={eff_ret}% or bad_review_rate={bad_rate}%."
                    ),
                    suggested_action=(
                        "Downgrade ads_diagnosis to 'test_cautious', 'hold', or 'pause'."
                    ),
                    priority_domain="margin",
                    priority_rank=CONFLICT_PRIORITY_MATRIX["margin"],
                    compromise_plan=[
                        "高退货/高差评会严重侵蚀净毛利，暂缓放量并先优化尺码引导与品控",
                    ],
                )
            )

        if price_usd is not None and cost_usd is not None and price_usd > 0:
            gross_margin_pct = round(((price_usd - cost_usd) / price_usd) * 100.0, 1)
            if gross_margin_pct < margin_floor_pct:
                conflicts.append(
                    ConflictItem(
                        conflict_code="MARGIN_FLOOR_CONFLICT",
                        involved_steps=["ads_diagnosis"],
                        message=(
                            f"[Priority: Margin > Ads Growth] Gross margin {gross_margin_pct}% "
                            f"is below margin floor {margin_floor_pct}%; cannot scale ads."
                        ),
                        suggested_action=(
                            "Hold or pause ads scale-up until pricing or unit cost improves."
                        ),
                        priority_domain="margin",
                        priority_rank=CONFLICT_PRIORITY_MATRIX["margin"],
                        compromise_plan=[
                            "暂停广告扩量，优先优化定价或供应链成本以恢复利润底线",
                        ],
                    )
                )

    conflicts.sort(key=lambda item: (item.priority_rank, item.conflict_code))
    return conflicts


def arbitrate_conflicts(conflicts: list[ConflictItem]) -> dict[str, Any]:
    """Summarize prioritized conflict arbitration outcome according to CONFLICT_PRIORITY_MATRIX."""
    if not conflicts:
        return {
            "has_conflicts": False,
            "priority_order": ["inventory", "compliance", "margin", "ads_growth"],
            "winning_priority_domain": None,
            "blocked_steps": [],
            "compromise_plan": [],
            "conflicts": [],
        }

    ordered = sorted(conflicts, key=lambda item: (item.priority_rank, item.conflict_code))
    top = ordered[0]
    blocked_steps = list(dict.fromkeys(s for c in ordered for s in c.involved_steps))
    compromises = list(dict.fromkeys(opt for c in ordered for opt in c.compromise_plan))
    return {
        "has_conflicts": True,
        "priority_order": ["inventory", "compliance", "margin", "ads_growth"],
        "winning_priority_domain": top.priority_domain,
        "winning_priority_rank": top.priority_rank,
        "blocked_steps": blocked_steps,
        "compromise_plan": compromises,
        "conflicts": [c.to_dict() for c in ordered],
    }
