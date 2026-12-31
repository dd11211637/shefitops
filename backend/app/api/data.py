from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.core.enums import ErrorCode, EtlDataDomain
from app.core.errors import AppError
from app.core.security import (
    CurrentUser,
    enforce_store_scope,
    get_current_user,
    get_effective_store_ids,
    require_admin,
    write_audit_log,
)
from app.data.connectors.local_file import LocalFileConnector
from app.data.connectors.public_intel import sync_public_market_signals
from app.data.etl import run_etl_batch
from app.data.metrics_service import (
    get_sku_overview,
    list_products_with_summary,
    resolve_product,
)
from app.db.models import (
    EtlBatch,
    EtlQuarantine,
    MarketSignal,
    Review,
    ReviewQuarantine,
    Store,
)
from app.db.session import get_db

router = APIRouter(prefix="/api", tags=["data-layer"])

_REPO_ROOT = Path(__file__).resolve().parents[3]
_ALLOWED_DATA_ROOT = (_REPO_ROOT / "data").resolve()


class EtlImportRequest(BaseModel):
    data_domain: EtlDataDomain
    file_path: str
    quarantine_duplicates: bool = False


class PublicIntelSyncRequest(BaseModel):
    sources: list[str] | None = None
    categories: list[str] | None = None
    custom_shopify_domain: str | None = None
    custom_category: str = "shapewear"


@router.get("/stores")
def list_stores(
    current_user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    allowed_ids = get_effective_store_ids(db, current_user)
    if not allowed_ids:
        return {"items": []}
    stores = db.scalars(
        select(Store).where(Store.id.in_(allowed_ids)).order_by(Store.id.asc())
    ).all()
    return {
        "items": [
            {
                "id": s.id,
                "store_code": s.store_code,
                "name": s.name,
                "platform": s.platform,
                "region": s.region,
                "currency": s.currency,
                "data_origin": s.data_origin,
                "is_active": s.is_active,
            }
            for s in stores
        ]
    }


@router.get("/products")
def list_products(
    store_id: int | None = None,
    category: str | None = None,
    search: str | None = None,
    current_user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    if store_id is not None:
        enforce_store_scope(db, current_user, store_id)
        store_ids = [store_id]
    else:
        store_ids = get_effective_store_ids(db, current_user)

    items = list_products_with_summary(
        db,
        store_ids=store_ids,
        category=category,
        search=search,
    )
    return {"items": items, "total": len(items)}


@router.get("/products/{sku_id}/overview")
def product_overview(
    sku_id: str,
    window_days: int = Query(default=7, ge=1, le=90),
    current_user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    product = resolve_product(db, sku_id)
    if product is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"Product '{sku_id}' not found",
            status_code=404,
        )
    enforce_store_scope(db, current_user, product.store_id)
    overview = get_sku_overview(db, sku_identifier=product.id, window_days=window_days)
    assert overview is not None
    return overview


@router.get("/products/{sku_id}/reviews")
def product_reviews(
    sku_id: str,
    window_days: int = Query(default=30, ge=1, le=365),
    rating_max: int | None = Query(default=None, ge=1, le=5),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    product = resolve_product(db, sku_id)
    if product is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"Product '{sku_id}' not found",
            status_code=404,
        )
    enforce_store_scope(db, current_user, product.store_id)

    cutoff = datetime.now(UTC) - timedelta(days=window_days)
    stmt = (
        select(Review)
        .where(Review.sku_id == product.id, Review.reviewed_at >= cutoff)
        .order_by(desc(Review.reviewed_at))
        .limit(limit)
    )
    if rating_max is not None:
        stmt = stmt.where(Review.rating <= rating_max)

    rows = db.scalars(stmt).all()
    return {
        "sku_id": product.id,
        "sku_code": product.sku_code,
        "total": len(rows),
        "items": [
            {
                "id": r.id,
                "review_uid": r.review_uid,
                "rating": r.rating,
                "title": r.title,
                "body": r.body,
                "pain_tags_json": r.pain_tags_json,
                "recommended": r.recommended,
                "source": r.source,
                "data_origin": r.data_origin,
                "is_synthetic_alert": r.is_synthetic_alert,
                "reviewed_at": r.reviewed_at.isoformat(),
            }
            for r in rows
        ],
    }


@router.get("/market-signals")
def list_market_signals(
    category: str | None = None,
    sku_id: int | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    current_user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    if sku_id is not None:
        product = resolve_product(db, sku_id)
        if product is None:
            raise AppError(
                error_code=ErrorCode.RESOURCE_NOT_FOUND,
                message=f"Product '{sku_id}' not found",
                status_code=404,
            )
        enforce_store_scope(db, current_user, product.store_id)

    stmt = select(MarketSignal).order_by(desc(MarketSignal.observed_date)).limit(limit)
    if category:
        stmt = stmt.where(MarketSignal.category == category)
    if sku_id is not None:
        stmt = stmt.where(MarketSignal.sku_id == sku_id)
    rows = db.scalars(stmt).all()
    return {
        "total": len(rows),
        "items": [
            {
                "id": s.id,
                "signal_uid": s.signal_uid,
                "signal_source": s.signal_source,
                "category": s.category,
                "sku_id": s.sku_id,
                "keyword_or_topic": s.keyword_or_topic,
                "metric_name": s.metric_name,
                "metric_value": float(s.metric_value) if s.metric_value is not None else None,
                "competitor_price_usd": (
                    float(s.competitor_price_usd)
                    if s.competitor_price_usd is not None
                    else None
                ),
                "summary_text": s.summary_text,
                "source_url": s.source_url,
                "data_origin": s.data_origin,
                "observed_date": s.observed_date.isoformat(),
            }
            for s in rows
        ],
    }


@router.post("/market-signals/sync")
def sync_public_signals_endpoint(
    payload: PublicIntelSyncRequest,
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    result = sync_public_market_signals(
        db,
        sources=payload.sources,
        categories=payload.categories,
        custom_shopify_domain=payload.custom_shopify_domain,
        custom_category=payload.custom_category,
    )
    write_audit_log(
        db,
        action="market_signals.sync_public",
        resource_type="market_signal",
        resource_id=result["batch_uid"],
        detail=result,
        actor=current_user,
        request=request,
    )
    db.commit()
    return result


@router.post("/etl/import")
def trigger_etl_import(
    payload: EtlImportRequest,
    request: Request,
    admin: CurrentUser = Depends(require_admin),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    raw_path = Path(payload.file_path)
    resolved = raw_path.resolve() if raw_path.is_absolute() else (_REPO_ROOT / raw_path).resolve()
    try:
        resolved.relative_to(_ALLOWED_DATA_ROOT)
    except ValueError as exc:
        raise AppError(
            error_code=ErrorCode.INVALID_REQUEST,
            message="file_path must reside inside the repository data/ directory",
            status_code=400,
        ) from exc

    if not resolved.exists():
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"File not found: {payload.file_path}",
            status_code=404,
        )

    connector = LocalFileConnector()
    batch = connector.fetch(payload.data_domain, file_path=resolved)
    result = run_etl_batch(
        db,
        batch,
        quarantine_duplicates=payload.quarantine_duplicates,
    )
    write_audit_log(
        db,
        action="etl.import",
        resource_type="etl_batch",
        resource_id=str(result.batch_id),
        detail={
            "data_domain": result.data_domain,
            "inserted_rows": result.inserted_rows,
            "quarantined_rows": result.quarantined_rows,
        },
        actor=admin,
        request=request,
    )
    db.commit()
    return {
        "batch_id": result.batch_id,
        "batch_uid": result.batch_uid,
        "data_domain": result.data_domain,
        "total_rows": result.total_rows,
        "inserted_rows": result.inserted_rows,
        "duplicate_rows": result.duplicate_rows,
        "quarantined_rows": result.quarantined_rows,
        "status": result.status,
        "duration_ms": result.duration_ms,
    }


@router.get("/etl/batches")
def list_etl_batches(
    data_domain: str | None = None,
    limit: int = Query(default=30, ge=1, le=200),
    _user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    stmt = select(EtlBatch).order_by(desc(EtlBatch.started_at)).limit(limit)
    if data_domain:
        stmt = stmt.where(EtlBatch.data_domain == data_domain)
    rows = db.scalars(stmt).all()
    return {
        "total": len(rows),
        "items": [
            {
                "id": b.id,
                "batch_uid": b.batch_uid,
                "connector_name": b.connector_name,
                "data_domain": b.data_domain,
                "source_file": b.source_file,
                "total_rows": b.total_rows,
                "inserted_rows": b.inserted_rows,
                "duplicate_rows": b.duplicate_rows,
                "quarantined_rows": b.quarantined_rows,
                "status": b.status,
                "error_message": b.error_message,
                "duration_ms": b.duration_ms,
                "started_at": b.started_at.isoformat(),
                "finished_at": b.finished_at.isoformat() if b.finished_at else None,
            }
            for b in rows
        ],
    }


@router.get("/etl/quarantine")
def list_etl_quarantine(
    batch_id: int | None = None,
    reject_reason: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    _user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    rev_stmt = select(ReviewQuarantine).order_by(desc(ReviewQuarantine.created_at)).limit(limit)
    etl_stmt = select(EtlQuarantine).order_by(desc(EtlQuarantine.created_at)).limit(limit)
    rev_count_stmt = select(
        ReviewQuarantine.reject_reason, func.count(ReviewQuarantine.id)
    ).group_by(ReviewQuarantine.reject_reason)
    etl_count_stmt = select(
        EtlQuarantine.reject_reason, func.count(EtlQuarantine.id)
    ).group_by(EtlQuarantine.reject_reason)

    if batch_id is not None:
        rev_stmt = rev_stmt.where(ReviewQuarantine.batch_id == batch_id)
        etl_stmt = etl_stmt.where(EtlQuarantine.batch_id == batch_id)
        rev_count_stmt = rev_count_stmt.where(ReviewQuarantine.batch_id == batch_id)
        etl_count_stmt = etl_count_stmt.where(EtlQuarantine.batch_id == batch_id)
    if reject_reason:
        rev_stmt = rev_stmt.where(ReviewQuarantine.reject_reason == reject_reason)
        etl_stmt = etl_stmt.where(EtlQuarantine.reject_reason == reject_reason)

    rev_rows = db.scalars(rev_stmt).all()
    etl_rows = db.scalars(etl_stmt).all()

    by_reason: dict[str, int] = {}
    for reason, cnt in db.execute(rev_count_stmt).all():
        by_reason[reason] = by_reason.get(reason, 0) + int(cnt)
    for reason, cnt in db.execute(etl_count_stmt).all():
        by_reason[reason] = by_reason.get(reason, 0) + int(cnt)

    return {
        "by_reason": by_reason,
        "reviews_quarantine": [
            {
                "id": q.id,
                "batch_id": q.batch_id,
                "reject_reason": q.reject_reason,
                "detail": q.detail,
                "raw_payload_json": q.raw_payload_json,
                "created_at": q.created_at.isoformat(),
            }
            for q in rev_rows
        ],
        "etl_quarantine": [
            {
                "id": q.id,
                "batch_id": q.batch_id,
                "data_domain": q.data_domain,
                "reject_reason": q.reject_reason,
                "detail": q.detail,
                "raw_payload_json": q.raw_payload_json,
                "created_at": q.created_at.isoformat(),
            }
            for q in etl_rows
        ],
    }
