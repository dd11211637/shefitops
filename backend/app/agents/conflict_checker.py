import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.harness.rules_service import scan_compliance

_PCT_CLAIM_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*%(?!\s*(?:cotton|nylon|elastane|spandex|polyamide|polyester|modal|rayon|viscose|lycra|recycled))",
    re.IGNORECASE,
)


@dataclass(slots=True)
class ConflictItem:
    conflict_code: str
    involved_steps: list[str]
    message: str
    suggested_action: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "conflict_code": self.conflict_code,
            "involved_steps": self.involved_steps,
            "message": self.message,
            "suggested_action": self.suggested_action,
        }


def _has_percentage_claim(obj: Any) -> bool:
    if isinstance(obj, str):
        return _PCT_CLAIM_RE.search(obj) is not None
    if isinstance(obj, dict):
        return any(_has_percentage_claim(v) for k, v in obj.items() if k != "negative_prompt")
    if isinstance(obj, list):
        return any(_has_percentage_claim(v) for v in obj)
    return False


def detect_cross_artifact_conflicts(
    db: Session,
    *,
    category: str,
    research_output: dict[str, Any] | None,
    listing_output: dict[str, Any] | None,
    creative_output: dict[str, Any] | None,
    ads_output: dict[str, Any] | None,
    return_rate_pct: float | None = None,
) -> list[ConflictItem]:
    """Deterministic cross-artifact conflict detector (DATA_CONTRACTS.md section 6)."""
    conflicts: list[ConflictItem] = []

    # 1. FIT_STANCE_CONFLICT: 02.fit_stance != 03.fit_stance (both non-'unspecified')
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
                )
            )

    # 2. INVENTORY_VS_ADS_CONFLICT
    if research_output and ads_output:
        inv_risk = str(research_output.get("inventory_risk_level") or "low")
        rec = str(ads_output.get("recommendation") or "")
        if inv_risk in ("high", "stockout") and rec == "scale":
            conflicts.append(
                ConflictItem(
                    conflict_code="INVENTORY_VS_ADS_CONFLICT",
                    involved_steps=["ads_diagnosis"],
                    message=(
                        f"Ads recommendation='scale' conflicts with "
                        f"inventory_risk_level='{inv_risk}'."
                    ),
                    suggested_action="Downgrade ads_diagnosis recommendation to 'hold' or 'pause'.",
                )
            )

    # 3. HIGH_RETURN_VS_SCALE_CONFLICT
    if ads_output and str(ads_output.get("recommendation") or "") == "scale":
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
                        f"Ads recommendation='scale' conflicts with high return_rate={eff_ret}% "
                        f"or bad_review_rate={bad_rate}%."
                    ),
                    suggested_action=(
                        "Downgrade ads_diagnosis to 'test_cautious', 'hold', or 'pause'."
                    ),
                )
            )

    # 4. EVIDENCE_CLAIM_CONFLICT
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
                )
            )

    # 5. COMPLIANCE_BLOCK_HIT across listing & creative outputs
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
                )
            )

    return conflicts
