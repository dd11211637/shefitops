import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_repo_root
from app.core.enums import ErrorCode, RuleMatchType, RuleSeverity
from app.core.errors import AppError
from app.db.models import ComplianceRule, SystemMeta

_REPO_ROOT = get_repo_root()
_RULES_SEED_PATH = _REPO_ROOT / "data" / "seeds" / "compliance_rules_seed.json"

_REDOS_SUSPECT_RE = re.compile(r"\((?:[^()]*[+*][^()]*)\)[+*{]")
_COMPILED_CACHE: dict[tuple[str, str], re.Pattern[str]] = {}


def validate_rule_pattern(pattern: str, match_type: str) -> None:
    if not pattern or not pattern.strip():
        raise AppError(
            error_code=ErrorCode.INVALID_REQUEST,
            message="Compliance rule pattern must not be empty",
            status_code=400,
        )
    if len(pattern) > 500:
        raise AppError(
            error_code=ErrorCode.INVALID_REQUEST,
            message="Compliance rule pattern exceeds 500 characters",
            status_code=400,
        )
    if match_type == RuleMatchType.REGEX.value:
        if _REDOS_SUSPECT_RE.search(pattern):
            raise AppError(
                error_code=ErrorCode.INVALID_REQUEST,
                message="Unsafe nested quantifier regex pattern rejected (ReDoS guard)",
                status_code=400,
            )
        try:
            re.compile(pattern, re.IGNORECASE)
        except re.error as exc:
            raise AppError(
                error_code=ErrorCode.INVALID_REQUEST,
                message=f"Invalid regex pattern: {exc}",
                status_code=400,
            ) from exc


def _compile_rule(rule: ComplianceRule) -> re.Pattern[str]:
    key = (rule.pattern, rule.match_type)
    cached = _COMPILED_CACHE.get(key)
    if cached is not None:
        return cached
    if rule.match_type == RuleMatchType.KEYWORD.value:
        compiled = re.compile(re.escape(rule.pattern), re.IGNORECASE)
    else:
        compiled = re.compile(rule.pattern, re.IGNORECASE)
    _COMPILED_CACHE[key] = compiled
    return compiled


def get_active_rule_version(db: Session) -> int:
    meta = db.get(SystemMeta, "active_rule_version")
    if meta is None:
        return 1
    return int(meta.value_text)


def bump_active_rule_version(db: Session) -> int:
    """Atomically increment system_meta.active_rule_version inside the caller's transaction."""
    meta = db.scalar(
        select(SystemMeta).where(SystemMeta.key == "active_rule_version").with_for_update()
    )
    if meta is None:
        meta = SystemMeta(key="active_rule_version", value_text="2", updated_at=datetime.now(UTC))
        db.add(meta)
        db.flush()
        return 2
    next_version = int(meta.value_text) + 1
    meta.value_text = str(next_version)
    meta.updated_at = datetime.now(UTC)
    db.flush()
    return next_version


def seed_compliance_rules(db: Session, seed_path: Path = _RULES_SEED_PATH) -> dict[str, int]:
    if not seed_path.exists():
        return {"created": 0, "existing": 0}
    rules_data = json.loads(seed_path.read_text(encoding="utf-8"))
    created = 0
    existing = 0
    for item in rules_data:
        validate_rule_pattern(item["pattern"], item["match_type"])
        row = db.scalar(
            select(ComplianceRule).where(ComplianceRule.rule_code == item["rule_code"])
        )
        if row is not None:
            existing += 1
            continue
        db.add(
            ComplianceRule(
                rule_code=item["rule_code"],
                name=item["name"],
                pattern=item["pattern"],
                match_type=item["match_type"],
                severity=item["severity"],
                category=item.get("category", "all"),
                platform=item.get("platform", "all"),
                suggestion=item["suggestion"],
                policy_ref=item.get("policy_ref", ""),
                is_active=True,
                version=1,
            )
        )
        created += 1
    db.commit()
    return {"created": created, "existing": existing}


def create_compliance_rule(
    db: Session,
    *,
    data: dict[str, Any],
    updated_by: int | None = None,
) -> tuple[ComplianceRule, int]:
    validate_rule_pattern(data["pattern"], data["match_type"])
    exists = db.scalar(
        select(ComplianceRule).where(ComplianceRule.rule_code == data["rule_code"])
    )
    if exists is not None:
        raise AppError(
            error_code=ErrorCode.INVALID_REQUEST,
            message=f"Rule code '{data['rule_code']}' already exists",
            status_code=400,
        )

    rule = ComplianceRule(
        rule_code=data["rule_code"],
        name=data["name"],
        pattern=data["pattern"],
        match_type=data["match_type"],
        severity=data["severity"],
        category=data.get("category", "all"),
        platform=data.get("platform", "all"),
        suggestion=data["suggestion"],
        policy_ref=data.get("policy_ref", ""),
        is_active=data.get("is_active", True),
        version=1,
        updated_by=updated_by,
    )
    db.add(rule)
    db.flush()
    new_ver = bump_active_rule_version(db)
    return rule, new_ver


def update_compliance_rule(
    db: Session,
    *,
    rule_id: int,
    data: dict[str, Any],
    updated_by: int | None = None,
) -> tuple[ComplianceRule, int]:
    rule = db.get(ComplianceRule, rule_id)
    if rule is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"Compliance rule {rule_id} not found",
            status_code=404,
        )

    new_pattern = data.get("pattern", rule.pattern)
    new_match_type = data.get("match_type", rule.match_type)
    validate_rule_pattern(new_pattern, new_match_type)

    for field in (
        "name",
        "pattern",
        "match_type",
        "severity",
        "category",
        "platform",
        "suggestion",
        "policy_ref",
        "is_active",
    ):
        if field in data and data[field] is not None:
            setattr(rule, field, data[field])

    rule.version += 1
    rule.updated_by = updated_by
    rule.updated_at = datetime.now(UTC)
    db.flush()
    new_ver = bump_active_rule_version(db)
    return rule, new_ver


def delete_compliance_rule(db: Session, *, rule_id: int) -> int:
    rule = db.get(ComplianceRule, rule_id)
    if rule is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"Compliance rule {rule_id} not found",
            status_code=404,
        )
    db.delete(rule)
    db.flush()
    return bump_active_rule_version(db)


def _extract_text_fields(obj: Any, prefix: str = "text") -> list[tuple[str, str]]:
    if isinstance(obj, str):
        return [(prefix, obj)]
    if isinstance(obj, dict):
        items: list[tuple[str, str]] = []
        for k, v in obj.items():
            items.extend(_extract_text_fields(v, f"{prefix}.{k}"))
        return items
    if isinstance(obj, list):
        items = []
        for idx, v in enumerate(obj):
            items.extend(_extract_text_fields(v, f"{prefix}[{idx}]"))
        return items
    return []


def scan_compliance(
    db: Session,
    text_or_dict: str | dict[str, Any] | list[Any],
    *,
    category: str = "all",
    platform: str = "all",
) -> dict[str, Any]:
    """Deterministic compliance scanner returning BLOCK and WARN hits."""
    rules = db.scalars(
        select(ComplianceRule)
        .where(ComplianceRule.is_active.is_(True))
        .order_by(ComplianceRule.id.asc())
    ).all()

    fields = _extract_text_fields(text_or_dict)
    blocks: list[dict[str, Any]] = []
    warns: list[dict[str, Any]] = []

    for rule in rules:
        if rule.category != "all" and category != "all" and rule.category != category:
            continue
        if rule.platform != "all" and platform != "all" and rule.platform != platform:
            continue
        compiled = _compile_rule(rule)
        for field_path, value in fields:
            match = compiled.search(value)
            if not match:
                continue
            hit = {
                "rule_code": rule.rule_code,
                "name": rule.name,
                "severity": rule.severity,
                "category": rule.category,
                "platform": rule.platform,
                "field_path": field_path,
                "matched_text": match.group(0),
                "suggestion": rule.suggestion,
                "policy_ref": rule.policy_ref or "",
            }
            if rule.severity == RuleSeverity.BLOCK.value:
                blocks.append(hit)
            else:
                warns.append(hit)

    return {
        "passed": len(blocks) == 0,
        "active_rule_version": get_active_rule_version(db),
        "block_count": len(blocks),
        "warn_count": len(warns),
        "blocks": blocks,
        "warns": warns,
    }
