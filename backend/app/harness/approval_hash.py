import hashlib
import json
from dataclasses import dataclass
from typing import Any

from app.core.enums import ErrorCode


def compute_action_hash(
    sku_code: str,
    store_code: str,
    base_listing_version: int,
    active_rule_version: int,
    skill_versions: dict[str, str],
    target_channel: str,
    proposed_payload: dict[str, Any],
) -> str:
    """Deterministic SHA-256 tamper & drift guard per DATA_CONTRACTS.md section 4."""
    canonical_obj = {
        "sku_code": sku_code,
        "store_code": store_code,
        "base_listing_version": base_listing_version,
        "active_rule_version": active_rule_version,
        "skill_versions": dict(sorted(skill_versions.items())),
        "target_channel": target_channel,
        "proposed_payload": proposed_payload,
    }
    raw = json.dumps(canonical_obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass(slots=True)
class ApprovalDriftCheckResult:
    ok: bool
    error_code: ErrorCode | None = None
    message: str = ""
    recomputed_hash: str = ""


def verify_approval_hash_and_drift(
    *,
    expected_action_hash: str,
    stored_action_hash: str,
    sku_code: str,
    store_code: str,
    task_base_listing_version: int,
    current_listing_version: int,
    task_active_rule_version: int,
    current_active_rule_version: int,
    task_skill_versions: dict[str, str],
    current_skill_versions: dict[str, str],
    target_channel: str,
    proposed_payload: dict[str, Any],
) -> ApprovalDriftCheckResult:
    """Verify both client-supplied hash and live DB version drift."""
    if expected_action_hash != stored_action_hash:
        return ApprovalDriftCheckResult(
            ok=False,
            error_code=ErrorCode.HASH_MISMATCH,
            message="Provided expected_action_hash does not match stored publish task hash",
            recomputed_hash=stored_action_hash,
        )

    if current_listing_version != task_base_listing_version:
        return ApprovalDriftCheckResult(
            ok=False,
            error_code=ErrorCode.LISTING_VERSION_DRIFT,
            message=(
                f"Product listing_version drifted from {task_base_listing_version} "
                f"to {current_listing_version}"
            ),
        )

    if current_active_rule_version != task_active_rule_version:
        return ApprovalDriftCheckResult(
            ok=False,
            error_code=ErrorCode.RULE_VERSION_DRIFT,
            message=(
                f"Compliance active_rule_version drifted from {task_active_rule_version} "
                f"to {current_active_rule_version}"
            ),
        )

    if dict(sorted(current_skill_versions.items())) != dict(sorted(task_skill_versions.items())):
        return ApprovalDriftCheckResult(
            ok=False,
            error_code=ErrorCode.SKILL_VERSION_DRIFT,
            message="Enabled skill versions drifted since approval task was created",
        )

    recomputed = compute_action_hash(
        sku_code=sku_code,
        store_code=store_code,
        base_listing_version=current_listing_version,
        active_rule_version=current_active_rule_version,
        skill_versions=current_skill_versions,
        target_channel=target_channel,
        proposed_payload=proposed_payload,
    )
    if recomputed != stored_action_hash:
        return ApprovalDriftCheckResult(
            ok=False,
            error_code=ErrorCode.HASH_MISMATCH,
            message="Recomputed action_hash does not match stored publish task hash",
            recomputed_hash=recomputed,
        )

    return ApprovalDriftCheckResult(ok=True, recomputed_hash=recomputed)
