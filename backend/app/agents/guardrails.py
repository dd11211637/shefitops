import json
import re
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.agents.schemas import AdsPlan, InventoryAlertOutput, ListingDraft, OpportunityReport
from app.core.config import get_settings
from app.harness.rules_service import scan_compliance

TModel = TypeVar("TModel", bound=BaseModel)

_JSON_FENCE_RE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?```$", re.DOTALL | re.IGNORECASE)
_PCT_CLAIM_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*%(?!\s*(?:cotton|nylon|elastane|spandex|polyamide|polyester|modal|rayon|viscose|lycra|recycled))",
    re.IGNORECASE,
)


@dataclass(slots=True)
class GuardrailIssue:
    code: str
    severity: str
    field: str
    message: str
    suggestion: str = ""
    rule_code: str = ""
    matched_text: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "severity": self.severity,
            "field": self.field,
            "message": self.message,
            "suggestion": self.suggestion,
            "rule_code": self.rule_code,
            "matched_text": self.matched_text,
        }


@dataclass(slots=True)
class GuardrailResult:
    passed: bool
    parsed_payload: dict[str, Any] | None = None
    issues: list[GuardrailIssue] = field(default_factory=list)
    warns: list[dict[str, Any]] = field(default_factory=list)
    compliance_report: dict[str, Any] | None = None


def extract_json_object(raw_text: str | dict[str, Any]) -> dict[str, Any]:
    if isinstance(raw_text, dict):
        return raw_text
    cleaned = raw_text.strip()
    fence_match = _JSON_FENCE_RE.match(cleaned)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        # Attempt to locate the outermost JSON object if extra prose surrounds it
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise
        parsed = json.loads(cleaned[start : end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("Model output must be a JSON object")
    return parsed


def _collect_strings(obj: Any) -> list[tuple[str, str]]:
    if isinstance(obj, str):
        return [("text", obj)]
    if isinstance(obj, dict):
        out: list[tuple[str, str]] = []
        for k, v in obj.items():
            for sub_k, sub_v in _collect_strings(v):
                out.append((f"{k}.{sub_k}" if sub_k != "text" else k, sub_v))
        return out
    if isinstance(obj, list):
        out = []
        for idx, v in enumerate(obj):
            for sub_k, sub_v in _collect_strings(v):
                out.append((f"[{idx}].{sub_k}" if sub_k != "text" else f"[{idx}]", sub_v))
        return out
    return []


def validate_subagent_output(
    db: Session,
    *,
    schema_cls: type[TModel],
    raw_output: str | dict[str, Any],
    category: str = "all",
    platform: str = "all",
    valid_review_ids: set[str] | None = None,
    allowed_percentages: set[float] | None = None,
    insufficient_evidence: bool | None = None,
    inventory_risk_level: str | None = None,
    return_rate_pct: float | None = None,
    bad_review_rate_pct: float | None = None,
) -> GuardrailResult:
    """Deterministic business guardrails for all 4 subagents."""
    issues: list[GuardrailIssue] = []

    # 1. JSON + Pydantic Schema validation
    try:
        raw_dict = extract_json_object(raw_output)
    except Exception as exc:
        return GuardrailResult(
            passed=False,
            issues=[
                GuardrailIssue(
                    code="SCHEMA_JSON_PARSE_ERROR",
                    severity="BLOCK",
                    field="root",
                    message=f"Output is not valid JSON object: {exc}",
                    suggestion="Return a single valid JSON object matching the required schema.",
                )
            ],
        )

    try:
        model_obj = schema_cls.model_validate(raw_dict)
    except ValidationError as exc:
        for err in exc.errors():
            loc = ".".join(str(x) for x in err.get("loc", [])) or "root"
            issues.append(
                GuardrailIssue(
                    code="SCHEMA_VALIDATION_ERROR",
                    severity="BLOCK",
                    field=loc,
                    message=str(err.get("msg", "Invalid field")),
                    suggestion="Fix the field type, length limit, or required constraint.",
                )
            )
        return GuardrailResult(passed=False, parsed_payload=raw_dict, issues=issues)

    payload = model_obj.model_dump(mode="json")

    # 2. Compliance scan (BLOCK blocks; WARN preserved; skip negative_prompt exclusion list)
    scan_target = dict(payload)
    if isinstance(scan_target.get("main_image_prompt"), dict):
        mip = dict(scan_target["main_image_prompt"])
        mip.pop("negative_prompt", None)
        scan_target["main_image_prompt"] = mip
    compliance = scan_compliance(db, scan_target, category=category, platform=platform)
    for hit in compliance["blocks"]:
        issues.append(
            GuardrailIssue(
                code="COMPLIANCE_BLOCK_HIT",
                severity="BLOCK",
                field=hit["field_path"],
                message=(
                    f"Blocked by rule {hit['rule_code']} ({hit['name']}): "
                    f"matched '{hit['matched_text']}'"
                ),
                suggestion=hit["suggestion"],
                rule_code=hit["rule_code"],
                matched_text=hit["matched_text"],
            )
        )

    # 3. Anti-hallucination review_id verification
    if valid_review_ids is not None:
        cited_ids: list[tuple[str, str]] = []
        if isinstance(model_obj, ListingDraft):
            for idx, rid in enumerate(model_obj.cited_review_ids):
                cited_ids.append((f"cited_review_ids[{idx}]", rid))
        elif isinstance(model_obj, OpportunityReport):
            for p_idx, pp in enumerate(model_obj.top_pain_points):
                for r_idx, rid in enumerate(pp.evidence_review_ids):
                    cited_ids.append(
                        (f"top_pain_points[{p_idx}].evidence_review_ids[{r_idx}]", rid)
                    )
        for field_name, rid in cited_ids:
            if rid not in valid_review_ids:
                issues.append(
                    GuardrailIssue(
                        code="INVALID_REVIEW_ID",
                        severity="BLOCK",
                        field=field_name,
                        message=f"Cited review_id '{rid}' does not exist in tool evidence set",
                        suggestion="Only cite review_uid values returned by get_sku_pain_points.",
                    )
                )

    # 4. Insufficient evidence & percentage tolerance check
    tol = get_settings().numeric_tolerance_pct
    if isinstance(model_obj, OpportunityReport) and insufficient_evidence is True:
        if not model_obj.insufficient_evidence:
            issues.append(
                GuardrailIssue(
                    code="INSUFFICIENT_DATA_FLAG_MISSING",
                    severity="BLOCK",
                    field="insufficient_evidence",
                    message="sample_count < 5 requires insufficient_evidence=true",
                    suggestion="Set insufficient_evidence=true and bad_review_rate_pct=null.",
                )
            )
        if model_obj.bad_review_rate_pct is not None:
            issues.append(
                GuardrailIssue(
                    code="INSUFFICIENT_DATA_PERCENTAGE_CLAIM",
                    severity="BLOCK",
                    field="bad_review_rate_pct",
                    message="bad_review_rate_pct must be null when insufficient_evidence=true",
                    suggestion=(
                        "Set bad_review_rate_pct=null and top_pain_points[*].share_pct=null."
                    ),
                )
            )

    if insufficient_evidence is True and not isinstance(model_obj, (OpportunityReport, AdsPlan)):
        if isinstance(model_obj, ListingDraft) and model_obj.claimed_percentages:
            issues.append(
                GuardrailIssue(
                    code="INSUFFICIENT_DATA_PERCENTAGE_CLAIM",
                    severity="BLOCK",
                    field="claimed_percentages",
                    message="Percentage claims are forbidden when insufficient_evidence=true",
                    suggestion=(
                        "Remove statistical percentage assertions and clear claimed_percentages."
                    ),
                )
            )
        for field_path, text_val in _collect_strings(payload):
            if _PCT_CLAIM_RE.search(text_val):
                issues.append(
                    GuardrailIssue(
                        code="INSUFFICIENT_DATA_PERCENTAGE_CLAIM",
                        severity="BLOCK",
                        field=field_path,
                        message=(
                            f"Found statistical percentage assertion in '{field_path}' "
                            "while insufficient_evidence=true"
                        ),
                        suggestion="Remove percentage claims when review sample_count < 5.",
                    )
                )
    elif (
        insufficient_evidence is False
        and allowed_percentages is not None
        and isinstance(model_obj, ListingDraft)
    ):
        for idx, pct in enumerate(model_obj.claimed_percentages):
            if not any(abs(pct - allowed) <= tol for allowed in allowed_percentages):
                issues.append(
                    GuardrailIssue(
                        code="NUMERIC_TOLERANCE_VIOLATION",
                        severity="BLOCK",
                        field=f"claimed_percentages[{idx}]",
                        message=(
                            f"Claimed percentage {pct}% does not match tool metrics "
                            f"{sorted(allowed_percentages)} within ±{tol}%"
                        ),
                        suggestion=(
                            "Use exact percentages from research_brief or omit unverified numbers."
                        ),
                    )
                )

    # 5. InventoryAlertOutput deterministic safety gate check
    if isinstance(model_obj, InventoryAlertOutput):
        must_block = (
            model_obj.risk_level in ("high", "stockout")
            or inventory_risk_level in ("high", "stockout")
            or (
                model_obj.days_of_supply is not None
                and model_obj.days_of_supply < model_obj.safety_stock_days
            )
        )
        if must_block and not model_obj.block_ads_scale_up:
            issues.append(
                GuardrailIssue(
                    code="INVENTORY_BLOCK_FLAG_MISMATCH",
                    severity="BLOCK",
                    field="block_ads_scale_up",
                    message=(
                        f"block_ads_scale_up must be true when risk_level='{model_obj.risk_level}' "
                        f"or days_of_supply ({model_obj.days_of_supply}) < "
                        f"safety_stock_days ({model_obj.safety_stock_days})"
                    ),
                    suggestion="Set block_ads_scale_up=true and recommend capping or pausing ads.",
                )
            )

    # 6. AdsPlan safety checks (stockout/high risk or high return/bad review forbids scale)
    if isinstance(model_obj, AdsPlan) and model_obj.recommendation == "scale":
        if inventory_risk_level in ("high", "stockout"):
            issues.append(
                GuardrailIssue(
                    code="INVENTORY_VS_ADS_CONFLICT",
                    severity="BLOCK",
                    field="recommendation",
                    message=(
                        f"Cannot recommend 'scale' when "
                        f"inventory_risk_level='{inventory_risk_level}'"
                    ),
                    suggestion="Change recommendation to 'hold' or 'pause' until restocked.",
                )
            )
        if (return_rate_pct is not None and return_rate_pct >= 25.0) or (
            bad_review_rate_pct is not None and bad_review_rate_pct >= 35.0
        ):
            issues.append(
                GuardrailIssue(
                    code="HIGH_RETURN_VS_SCALE_CONFLICT",
                    severity="BLOCK",
                    field="recommendation",
                    message=(
                        "Cannot recommend 'scale' when return_rate >= 25% or bad_review_rate >= 35%"
                    ),
                    suggestion="Downgrade recommendation to 'test_cautious', 'hold', or 'pause'.",
                )
            )

    return GuardrailResult(
        passed=len(issues) == 0,
        parsed_payload=payload,
        issues=issues,
        warns=compliance["warns"],
        compliance_report=compliance,
    )


def build_retry_feedback_prompt(issues: list[GuardrailIssue]) -> str:
    lines = [
        "Your previous JSON draft failed deterministic validation. "
        "Perform a targeted self-correction to fix EVERY violation below and return ONLY "
        "the corrected JSON object:"
    ]
    for idx, issue in enumerate(issues, start=1):
        rule_part = f" rule_id={issue.rule_code}" if issue.rule_code else ""
        term_part = f" matched='{issue.matched_text}'" if issue.matched_text else ""
        sug = f" | Fix Suggestion: {issue.suggestion}" if issue.suggestion else ""
        lines.append(
            f"{idx}. [{issue.code}]{rule_part}{term_part} field={issue.field}: "
            f"{issue.message}{sug}"
        )
    return "\n".join(lines)
