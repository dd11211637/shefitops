from datetime import UTC, date, datetime, timedelta
from typing import Any

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import desc, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.enums import Category, ErrorCode
from app.core.errors import AppError
from app.data.metrics_service import (
    compute_inventory_risk_level,
    get_sku_overview,
    get_sku_pain_points,
    resolve_product,
    safe_pct,
    safe_ratio,
)
from app.db.models import MarketSignal, Review
from app.harness.kb_service import get_reject_experiences, search_kb


def _check_product_scope(
    db: Session,
    sku_identifier: str | int,
    allowed_store_ids: list[int] | None,
) -> int:
    product = resolve_product(db, sku_identifier)
    if product is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"Product '{sku_identifier}' not found",
            status_code=404,
        )
    if allowed_store_ids is not None and product.store_id not in allowed_store_ids:
        raise AppError(
            error_code=ErrorCode.FORBIDDEN_STORE_SCOPE,
            message=f"Product '{product.sku_code}' is outside your allowed store scope",
            status_code=403,
        )
    return product.id


# ---------------------------------------------------------------------
# 5 Unified Read-Only Tools (used by CLI, REST, and Stage 3 Agents)
# ---------------------------------------------------------------------
def tool_get_market_signals(
    db: Session,
    *,
    category: str | None = None,
    sku_identifier: str | int | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    stmt = select(MarketSignal).order_by(desc(MarketSignal.observed_date)).limit(limit)
    if category:
        stmt = stmt.where(MarketSignal.category == category)
    if sku_identifier is not None:
        product = resolve_product(db, sku_identifier)
        if product is not None:
            stmt = stmt.where(
                (MarketSignal.sku_id == product.id) | (MarketSignal.category == product.category)
            )
    rows = db.scalars(stmt).all()
    return {
        "total": len(rows),
        "items": [
            {
                "signal_uid": s.signal_uid,
                "signal_source": s.signal_source,
                "category": s.category,
                "keyword_or_topic": s.keyword_or_topic,
                "metric_name": s.metric_name,
                "metric_value": float(s.metric_value) if s.metric_value is not None else None,
                "competitor_price_usd": (
                    float(s.competitor_price_usd)
                    if s.competitor_price_usd is not None
                    else None
                ),
                "summary_text": s.summary_text,
                "observed_date": s.observed_date.isoformat(),
                "data_origin": s.data_origin,
            }
            for s in rows
        ],
    }


def tool_get_sku_pain_points(
    db: Session,
    *,
    sku_identifier: str | int,
    window_days: int = 30,
    allowed_store_ids: list[int] | None = None,
) -> dict[str, Any]:
    sku_id = _check_product_scope(db, sku_identifier, allowed_store_ids)
    product = resolve_product(db, sku_id)
    assert product is not None
    summary = get_sku_pain_points(db, sku_id=sku_id, window_days=window_days)
    return {
        "sku_id": product.id,
        "sku_code": product.sku_code,
        "category": product.category,
        **summary,
    }


def tool_get_sku_inventory(
    db: Session,
    *,
    sku_identifier: str | int,
    allowed_store_ids: list[int] | None = None,
) -> dict[str, Any]:
    sku_id = _check_product_scope(db, sku_identifier, allowed_store_ids)
    product = resolve_product(db, sku_id)
    assert product is not None
    row = db.execute(
        text(
            "SELECT days_of_supply, orders_7d, returns_7d, return_rate_7d_pct "
            "FROM v_sku_metrics_summary WHERE sku_id = :sku_id"
        ),
        {"sku_id": sku_id},
    ).mappings().first()
    dos = float(row["days_of_supply"]) if row and row["days_of_supply"] is not None else None
    risk_level, low_sizes = compute_inventory_risk_level(
        product.stock_qty, product.size_stock_json or {}, dos
    )
    return {
        "sku_id": product.id,
        "sku_code": product.sku_code,
        "stock_qty": product.stock_qty,
        "size_stock_json": product.size_stock_json or {},
        "low_stock_sizes": low_sizes,
        "days_of_supply": dos,
        "days_of_supply_status": "ok" if dos is not None else "no_recent_sales",
        "inventory_risk_level": risk_level,
        "orders_7d": int(row["orders_7d"] or 0) if row else 0,
        "returns_7d": int(row["returns_7d"] or 0) if row else 0,
        "return_rate_7d_pct": (
            float(row["return_rate_7d_pct"])
            if row and row["return_rate_7d_pct"] is not None
            else None
        ),
        "data_origin": product.data_origin,
    }


def tool_get_ads_performance(
    db: Session,
    *,
    sku_identifier: str | int,
    window_days: int = 7,
    allowed_store_ids: list[int] | None = None,
) -> dict[str, Any]:
    sku_id = _check_product_scope(db, sku_identifier, allowed_store_ids)
    overview = get_sku_overview(db, sku_identifier=sku_id, window_days=window_days)
    assert overview is not None
    return {
        "sku_id": overview["product"]["sku_id"],
        "sku_code": overview["product"]["sku_code"],
        "window_days": window_days,
        "summary_7d": overview["metrics_summary_7d"],
        "campaigns": overview["ads_campaigns"],
    }


def tool_search_kb(
    db: Session,
    *,
    query: str,
    category: str | None = None,
    platform: str | None = None,
    doc_type: str | None = None,
    include_general: bool = True,
    exclude_doc_types: set[str] | None = None,
    top_k: int = 5,
) -> dict[str, Any]:
    return search_kb(
        db,
        query=query,
        category=category,
        platform=platform,
        doc_type=doc_type,
        include_general=include_general,
        exclude_doc_types=exclude_doc_types,
        top_k=top_k,
    )


def tool_get_reject_experiences(
    db: Session,
    *,
    category: str | None = None,
    platform: str | None = None,
    top_k: int = 3,
) -> list[dict[str, Any]]:
    return get_reject_experiences(db, category=category, platform=platform, top_k=top_k)


# ---------------------------------------------------------------------
# 3 Whitelisted Analytics Query Templates (DATA_CONTRACTS.md section 7)
# ---------------------------------------------------------------------
class TopPainCategoriesParams(BaseModel):
    window_days: int = Field(default=30, ge=7, le=90)
    limit: int = Field(default=10, ge=1, le=10)


class SkuBadReviewRankingParams(BaseModel):
    category: Category | None = None
    window_days: int = Field(default=30, ge=7, le=90)
    limit: int = Field(default=10, ge=1, le=20)


class SkuDailyTrendParams(BaseModel):
    sku_code: str = Field(min_length=2, max_length=64)
    window_days: int = Field(default=30, ge=7, le=90)


def run_whitelisted_analytics(
    db: Session,
    *,
    template_key: str,
    params: dict[str, Any],
    allowed_store_ids: list[int],
) -> dict[str, Any]:
    """Execute one of the 3 strictly whitelisted analytics templates (no free-form SQL)."""
    if not allowed_store_ids:
        return {"template_key": template_key, "items": [], "total": 0}

    if template_key == "top_pain_categories":
        try:
            validated = TopPainCategoriesParams.model_validate(params)
        except ValidationError as exc:
            raise AppError(
                error_code=ErrorCode.INVALID_REQUEST,
                message=f"Invalid parameters for top_pain_categories: {exc.errors()}",
                status_code=400,
            ) from exc
        return _exec_top_pain_categories(db, validated, allowed_store_ids)

    if template_key == "sku_bad_review_ranking":
        try:
            validated_rank = SkuBadReviewRankingParams.model_validate(params)
        except ValidationError as exc:
            raise AppError(
                error_code=ErrorCode.INVALID_REQUEST,
                message=f"Invalid parameters for sku_bad_review_ranking: {exc.errors()}",
                status_code=400,
            ) from exc
        return _exec_sku_bad_review_ranking(db, validated_rank, allowed_store_ids)

    if template_key == "sku_daily_trend":
        try:
            validated_trend = SkuDailyTrendParams.model_validate(params)
        except ValidationError as exc:
            raise AppError(
                error_code=ErrorCode.INVALID_REQUEST,
                message=f"Invalid parameters for sku_daily_trend: {exc.errors()}",
                status_code=400,
            ) from exc
        return _exec_sku_daily_trend(db, validated_trend, allowed_store_ids)

    raise AppError(
        error_code=ErrorCode.UNSUPPORTED_QUERY_TEMPLATE,
        message=f"Unsupported analytics template_key: '{template_key}'",
        status_code=400,
    )


def _exec_top_pain_categories(
    db: Session,
    params: TopPainCategoriesParams,
    allowed_store_ids: list[int],
) -> dict[str, Any]:
    settings = get_settings()
    cutoff = datetime.now(UTC) - timedelta(days=params.window_days)
    rows = db.execute(
        text(
            """
            SELECT p.category, r.pain_tags_json
            FROM reviews r
            JOIN products p ON p.id = r.sku_id
            WHERE r.store_id = ANY(:store_ids)
              AND r.reviewed_at >= :cutoff
              AND r.rating <= :max_rating
            """
        ),
        {
            "store_ids": allowed_store_ids,
            "cutoff": cutoff,
            "max_rating": settings.bad_review_max_rating,
        },
    ).all()

    counts: dict[tuple[str, str], int] = {}
    for category, tags in rows:
        for tag in set(tags or []):
            key = (str(category), str(tag))
            counts[key] = counts.get(key, 0) + 1

    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0][0], kv[0][1]))[: params.limit]
    items = [
        {"category": cat, "pain_point": tag, "bad_review_mentions": cnt}
        for (cat, tag), cnt in ranked
    ]
    return {
        "template_key": "top_pain_categories",
        "window_days": params.window_days,
        "total": len(items),
        "items": items,
    }


def _exec_sku_bad_review_ranking(
    db: Session,
    params: SkuBadReviewRankingParams,
    allowed_store_ids: list[int],
) -> dict[str, Any]:
    settings = get_settings()
    cutoff = datetime.now(UTC) - timedelta(days=params.window_days)
    cat_filter = "AND p.category = :category" if params.category is not None else ""
    sql_params: dict[str, Any] = {
        "store_ids": allowed_store_ids,
        "cutoff": cutoff,
        "max_rating": settings.bad_review_max_rating,
        "limit": params.limit,
    }
    if params.category is not None:
        sql_params["category"] = params.category.value

    rows = db.execute(
        text(
            f"""
            WITH rev AS (
                SELECT
                    sku_id,
                    COUNT(*) AS total_reviews,
                    COUNT(*) FILTER (WHERE rating <= :max_rating) AS bad_reviews
                FROM reviews
                WHERE store_id = ANY(:store_ids)
                  AND reviewed_at >= :cutoff
                GROUP BY sku_id
            )
            SELECT
                p.id AS sku_id,
                p.sku_code,
                p.title,
                p.category,
                p.stock_qty,
                COALESCE(rev.total_reviews, 0) AS total_reviews,
                COALESCE(rev.bad_reviews, 0) AS bad_reviews,
                v.days_of_supply,
                v.roas_7d
            FROM products p
            JOIN v_sku_metrics_summary v ON v.sku_id = p.id
            LEFT JOIN rev ON rev.sku_id = p.id
            WHERE p.store_id = ANY(:store_ids)
              {cat_filter}
            ORDER BY
                (COALESCE(rev.bad_reviews, 0)::numeric
                 / NULLIF(rev.total_reviews, 0)) DESC NULLS LAST,
                COALESCE(rev.bad_reviews, 0) DESC
            LIMIT :limit
            """
        ),
        sql_params,
    ).mappings().all()

    items = [
        {
            "sku_id": r["sku_id"],
            "sku_code": r["sku_code"],
            "title": r["title"],
            "category": r["category"],
            "stock_qty": int(r["stock_qty"]),
            "total_reviews": int(r["total_reviews"]),
            "bad_reviews": int(r["bad_reviews"]),
            "bad_review_rate_pct": safe_pct(int(r["bad_reviews"]), int(r["total_reviews"]), 1),
            "days_of_supply": (
                float(r["days_of_supply"]) if r["days_of_supply"] is not None else None
            ),
            "roas_7d": float(r["roas_7d"]) if r["roas_7d"] is not None else None,
        }
        for r in rows
    ]
    return {
        "template_key": "sku_bad_review_ranking",
        "window_days": params.window_days,
        "total": len(items),
        "items": items,
    }


def _exec_sku_daily_trend(
    db: Session,
    params: SkuDailyTrendParams,
    allowed_store_ids: list[int],
) -> dict[str, Any]:
    sku_id = _check_product_scope(db, params.sku_code, allowed_store_ids)
    since_date = date.today() - timedelta(days=params.window_days)
    since_dt = datetime.now(UTC) - timedelta(days=params.window_days)
    settings = get_settings()

    reviews = db.scalars(
        select(Review).where(Review.sku_id == sku_id, Review.reviewed_at >= since_dt)
    ).all()
    rev_by_day: dict[str, list[int]] = {}
    for rev in reviews:
        day_str = rev.reviewed_at.date().isoformat()
        pair = rev_by_day.setdefault(day_str, [0, 0])
        pair[0] += 1
        if rev.rating <= settings.bad_review_max_rating:
            pair[1] += 1

    sales_rows = db.execute(
        text(
            """
            SELECT fact_date, SUM(orders) AS orders, SUM(returns) AS returns
            FROM sales_daily_facts
            WHERE sku_id = :sku_id AND fact_date >= :since_date
            GROUP BY fact_date
            """
        ),
        {"sku_id": sku_id, "since_date": since_date},
    ).mappings().all()
    sales_by_day = {
        r["fact_date"].isoformat(): (int(r["orders"] or 0), int(r["returns"] or 0))
        for r in sales_rows
    }

    ads_rows = db.execute(
        text(
            """
            SELECT fact_date, SUM(spend_usd) AS spend_usd, SUM(attributed_revenue_usd) AS rev_usd
            FROM ads_daily_facts
            WHERE sku_id = :sku_id AND fact_date >= :since_date
            GROUP BY fact_date
            """
        ),
        {"sku_id": sku_id, "since_date": since_date},
    ).mappings().all()
    ads_by_day = {
        r["fact_date"].isoformat(): (float(r["spend_usd"] or 0), float(r["rev_usd"] or 0))
        for r in ads_rows
    }

    all_days = sorted(set(rev_by_day.keys()) | set(sales_by_day.keys()) | set(ads_by_day.keys()))
    items = []
    for day_str in all_days:
        rc, brc = rev_by_day.get(day_str, [0, 0])
        orders, returns = sales_by_day.get(day_str, (0, 0))
        spend, rev_usd = ads_by_day.get(day_str, (0.0, 0.0))
        items.append(
            {
                "date": day_str,
                "reviews": rc,
                "bad_reviews": brc,
                "orders": orders,
                "returns": returns,
                "spend_usd": round(spend, 2),
                "roas": safe_ratio(rev_usd, spend, 2),
            }
        )

    return {
        "template_key": "sku_daily_trend",
        "sku_code": params.sku_code,
        "window_days": params.window_days,
        "total": len(items),
        "items": items,
    }
