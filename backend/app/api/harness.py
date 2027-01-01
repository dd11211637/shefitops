from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import (
    CategoryOrAll,
    DocType,
    ErrorCode,
    RuleMatchType,
    RuleSeverity,
)
from app.core.errors import AppError
from app.core.security import (
    CurrentUser,
    get_current_user,
    get_effective_store_ids,
    require_admin,
    write_audit_log,
)
from app.db.models import ComplianceRule, KbDocument, SkillRegistry
from app.db.session import get_db
from app.harness.kb_service import reindex_all_kb, reindex_document, search_kb
from app.harness.rules_service import (
    create_compliance_rule,
    delete_compliance_rule,
    get_active_rule_version,
    scan_compliance,
    update_compliance_rule,
)
from app.harness.tools import run_whitelisted_analytics

router = APIRouter(prefix="/api", tags=["harness-layer"])


class KbDocCreateRequest(BaseModel):
    doc_key: str = Field(min_length=2, max_length=96)
    title: str = Field(min_length=2, max_length=200)
    doc_type: DocType
    category: CategoryOrAll = CategoryOrAll.ALL
    content_md: str = Field(min_length=5)


class KbDocUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    doc_type: DocType | None = None
    category: CategoryOrAll | None = None
    content_md: str | None = Field(default=None, min_length=5)
    is_active: bool | None = None


class KbSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    category: CategoryOrAll | None = None
    platform: str | None = Field(default=None, max_length=32)
    doc_type: str | None = Field(default=None, max_length=32)
    top_k: int = Field(default=5, ge=1, le=20)


class SkillPatchRequest(BaseModel):
    is_enabled: bool


class ComplianceRuleCreateRequest(BaseModel):
    rule_code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=128)
    pattern: str = Field(min_length=1, max_length=500)
    match_type: RuleMatchType
    severity: RuleSeverity
    category: CategoryOrAll = CategoryOrAll.ALL
    platform: str = Field(default="all", max_length=32)
    suggestion: str = Field(min_length=2)
    policy_ref: str = Field(default="", max_length=255)
    is_active: bool = True


class ComplianceRuleUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=128)
    pattern: str | None = Field(default=None, min_length=1, max_length=500)
    match_type: RuleMatchType | None = None
    severity: RuleSeverity | None = None
    category: CategoryOrAll | None = None
    platform: str | None = Field(default=None, max_length=32)
    suggestion: str | None = None
    policy_ref: str | None = None
    is_active: bool | None = None


class ComplianceScanRequest(BaseModel):
    text: str | dict[str, Any]
    category: str = "all"
    platform: str = "all"


class AnalyticsAskRequest(BaseModel):
    template_key: str = Field(min_length=2, max_length=64)
    params: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------
# Knowledge Base
# ---------------------------------------------------------------------
@router.get("/kb/documents")
def list_kb_documents(
    category: str | None = None,
    doc_type: str | None = None,
    _user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    stmt = select(KbDocument).order_by(KbDocument.id.asc())
    if category:
        stmt = stmt.where(KbDocument.category == category)
    if doc_type:
        stmt = stmt.where(KbDocument.doc_type == doc_type)
    docs = db.scalars(stmt).all()
    return {
        "total": len(docs),
        "items": [
            {
                "id": d.id,
                "doc_key": d.doc_key,
                "title": d.title,
                "doc_type": d.doc_type,
                "category": d.category,
                "content_md": d.content_md,
                "version": d.version,
                "is_active": d.is_active,
                "updated_at": d.updated_at.isoformat(),
            }
            for d in docs
        ],
    }


@router.post("/kb/documents", status_code=201)
def create_kb_document(
    payload: KbDocCreateRequest,
    request: Request,
    admin: CurrentUser = Depends(require_admin),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    exists = db.scalar(select(KbDocument).where(KbDocument.doc_key == payload.doc_key.strip()))
    if exists is not None:
        raise AppError(
            error_code=ErrorCode.INVALID_REQUEST,
            message=f"KB doc_key '{payload.doc_key}' already exists",
            status_code=400,
        )
    doc = KbDocument(
        doc_key=payload.doc_key.strip(),
        title=payload.title.strip(),
        doc_type=payload.doc_type.value,
        category=payload.category.value,
        content_md=payload.content_md,
        version=1,
        is_active=True,
        updated_by=admin.id,
    )
    db.add(doc)
    db.flush()
    chunks_count, rag_fallback = reindex_document(db, doc)
    write_audit_log(
        db,
        action="kb.create",
        resource_type="kb_document",
        resource_id=str(doc.id),
        detail={"doc_key": doc.doc_key, "chunks": chunks_count},
        actor=admin,
        request=request,
    )
    db.commit()
    return {
        "id": doc.id,
        "doc_key": doc.doc_key,
        "version": doc.version,
        "chunks_created": chunks_count,
        "rag_fallback": rag_fallback,
    }


@router.put("/kb/documents/{doc_id}")
def update_kb_document(
    doc_id: int,
    payload: KbDocUpdateRequest,
    request: Request,
    admin: CurrentUser = Depends(require_admin),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    doc = db.get(KbDocument, doc_id)
    if doc is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"KB document {doc_id} not found",
            status_code=404,
        )
    if payload.title is not None:
        doc.title = payload.title.strip()
    if payload.doc_type is not None:
        doc.doc_type = payload.doc_type.value
    if payload.category is not None:
        doc.category = payload.category.value
    if payload.content_md is not None:
        doc.content_md = payload.content_md
    if payload.is_active is not None:
        doc.is_active = payload.is_active
    doc.version += 1
    doc.updated_by = admin.id
    doc.updated_at = datetime.now(UTC)
    db.flush()
    chunks_count, rag_fallback = reindex_document(db, doc)
    write_audit_log(
        db,
        action="kb.update",
        resource_type="kb_document",
        resource_id=str(doc.id),
        detail={"doc_key": doc.doc_key, "version": doc.version},
        actor=admin,
        request=request,
    )
    db.commit()
    return {
        "id": doc.id,
        "doc_key": doc.doc_key,
        "version": doc.version,
        "chunks_created": chunks_count,
        "rag_fallback": rag_fallback,
    }


@router.post("/kb/reindex")
def reindex_kb(
    request: Request,
    admin: CurrentUser = Depends(require_admin),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    res = reindex_all_kb(db)
    write_audit_log(
        db,
        action="kb.reindex",
        resource_type="kb_document",
        detail=res,
        actor=admin,
        request=request,
    )
    db.commit()
    return res


@router.post("/kb/search")
def search_kb_endpoint(
    payload: KbSearchRequest,
    _user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    return search_kb(
        db,
        query=payload.query,
        category=payload.category.value if payload.category else None,
        platform=payload.platform,
        doc_type=payload.doc_type,
        top_k=payload.top_k,
    )


# ---------------------------------------------------------------------
# Skills Registry
# ---------------------------------------------------------------------
@router.get("/skills")
def list_skills(
    _user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    rows = db.scalars(select(SkillRegistry).order_by(SkillRegistry.skill_key.asc())).all()
    return {
        "total": len(rows),
        "items": [
            {
                "id": s.id,
                "skill_key": s.skill_key,
                "name": s.name,
                "version": s.version,
                "owner_agent": s.owner_agent,
                "file_path": s.file_path,
                "content_sha256": s.content_sha256,
                "metadata_json": s.metadata_json,
                "is_enabled": s.is_enabled,
                "synced_at": s.synced_at.isoformat(),
            }
            for s in rows
        ],
    }


@router.patch("/skills/{skill_key}")
def patch_skill(
    skill_key: str,
    payload: SkillPatchRequest,
    request: Request,
    admin: CurrentUser = Depends(require_admin),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    skill = db.scalar(select(SkillRegistry).where(SkillRegistry.skill_key == skill_key))
    if skill is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"Skill '{skill_key}' not found",
            status_code=404,
        )
    skill.is_enabled = payload.is_enabled
    write_audit_log(
        db,
        action="skill.toggle",
        resource_type="skill",
        resource_id=skill.skill_key,
        detail={"is_enabled": skill.is_enabled},
        actor=admin,
        request=request,
    )
    db.commit()
    return {
        "skill_key": skill.skill_key,
        "version": skill.version,
        "is_enabled": skill.is_enabled,
    }


# ---------------------------------------------------------------------
# Compliance Rules (atomic active_rule_version bump on write)
# ---------------------------------------------------------------------
@router.get("/compliance-rules")
def list_compliance_rules(
    severity: str | None = None,
    category: str | None = None,
    _user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    stmt = select(ComplianceRule).order_by(ComplianceRule.id.asc())
    if severity:
        stmt = stmt.where(ComplianceRule.severity == severity)
    if category:
        stmt = stmt.where(ComplianceRule.category == category)
    rows = db.scalars(stmt).all()
    return {
        "active_rule_version": get_active_rule_version(db),
        "total": len(rows),
        "items": [
            {
                "id": r.id,
                "rule_code": r.rule_code,
                "name": r.name,
                "pattern": r.pattern,
                "match_type": r.match_type,
                "severity": r.severity,
                "category": r.category,
                "platform": r.platform,
                "suggestion": r.suggestion,
                "policy_ref": r.policy_ref,
                "is_active": r.is_active,
                "version": r.version,
            }
            for r in rows
        ],
    }


@router.post("/compliance-rules", status_code=201)
def create_rule_endpoint(
    payload: ComplianceRuleCreateRequest,
    request: Request,
    admin: CurrentUser = Depends(require_admin),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    data = payload.model_dump()
    data["match_type"] = payload.match_type.value
    data["severity"] = payload.severity.value
    data["category"] = payload.category.value
    rule, active_ver = create_compliance_rule(db, data=data, updated_by=admin.id)
    write_audit_log(
        db,
        action="compliance_rule.create",
        resource_type="compliance_rule",
        resource_id=str(rule.id),
        detail={"rule_code": rule.rule_code, "active_rule_version": active_ver},
        actor=admin,
        request=request,
    )
    db.commit()
    return {
        "id": rule.id,
        "rule_code": rule.rule_code,
        "version": rule.version,
        "active_rule_version": active_ver,
    }


@router.put("/compliance-rules/{rule_id}")
def update_rule_endpoint(
    rule_id: int,
    payload: ComplianceRuleUpdateRequest,
    request: Request,
    admin: CurrentUser = Depends(require_admin),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    data = payload.model_dump(exclude_unset=True)
    if "match_type" in data and data["match_type"] is not None:
        data["match_type"] = data["match_type"].value
    if "severity" in data and data["severity"] is not None:
        data["severity"] = data["severity"].value
    if "category" in data and data["category"] is not None:
        data["category"] = data["category"].value

    rule, active_ver = update_compliance_rule(db, rule_id=rule_id, data=data, updated_by=admin.id)
    write_audit_log(
        db,
        action="compliance_rule.update",
        resource_type="compliance_rule",
        resource_id=str(rule.id),
        detail={"rule_code": rule.rule_code, "active_rule_version": active_ver},
        actor=admin,
        request=request,
    )
    db.commit()
    return {
        "id": rule.id,
        "rule_code": rule.rule_code,
        "version": rule.version,
        "active_rule_version": active_ver,
    }


@router.delete("/compliance-rules/{rule_id}")
def delete_rule_endpoint(
    rule_id: int,
    request: Request,
    admin: CurrentUser = Depends(require_admin),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    active_ver = delete_compliance_rule(db, rule_id=rule_id)
    write_audit_log(
        db,
        action="compliance_rule.delete",
        resource_type="compliance_rule",
        resource_id=str(rule_id),
        detail={"active_rule_version": active_ver},
        actor=admin,
        request=request,
    )
    db.commit()
    return {"deleted_id": rule_id, "active_rule_version": active_ver}


@router.post("/compliance-rules/scan")
def scan_compliance_endpoint(
    payload: ComplianceScanRequest,
    _user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    return scan_compliance(
        db,
        payload.text,
        category=payload.category,
        platform=payload.platform,
    )


# ---------------------------------------------------------------------
# Controlled Whitelist Analytics
# ---------------------------------------------------------------------
@router.post("/analytics/ask")
def ask_analytics(
    payload: AnalyticsAskRequest,
    current_user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    allowed_store_ids = get_effective_store_ids(db, current_user)
    return run_whitelisted_analytics(
        db,
        template_key=payload.template_key,
        params=payload.params,
        allowed_store_ids=allowed_store_ids,
    )
