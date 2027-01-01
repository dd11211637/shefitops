from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import desc, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import MarketSignal, Product, Review, Store


def _to_float(val: Any) -> float | None:
    if val is None:
        return None
    if isinstance(val, Decimal):
        return float(val)
    return float(val)


def safe_pct(numerator: float | int, denominator: float | int, digits: int = 1) -> float | None:
    if denominator <= 0:
        return None
    return round((float(numerator) / float(denominator)) * 100.0, digits)


def safe_ratio(numerator: float | int, denominator: float | int, digits: int = 2) -> float | None:
    if denominator <= 0:
        return None
    return round(float(numerator) / float(denominator), digits)


def compute_days_of_supply(stock_qty: int, units_7d: int) -> tuple[float | None, str]:
    if units_7d <= 0:
        return None, "no_recent_sales"
    avg_daily = units_7d / 7.0
    return round(stock_qty / avg_daily, 1), "ok"


def compute_inventory_risk_level(
    stock_qty: int,
    size_stock_json: dict[str, Any],
    days_of_supply: float | None,
) -> tuple[str, list[str]]:
    core_sizes = ("S", "M", "L")
    low_sizes = [
        sz for sz, qty in size_stock_json.items() if isinstance(qty, (int, float)) and qty <= 5
    ]
    zero_core = any(
        isinstance(size_stock_json.get(sz), (int, float)) and size_stock_json.get(sz) == 0
        for sz in core_sizes
    )
    low_core = any(
        isinstance(size_stock_json.get(sz), (int, float)) and size_stock_json.get(sz, 999) <= 5
        for sz in ("M", "L")
    )

    if stock_qty == 0 or zero_core:
        return "stockout", sorted(low_sizes)
    if (days_of_supply is not None and days_of_supply < 7.0) or low_core:
        return "high", sorted(low_sizes)
    if (days_of_supply is not None and days_of_supply < 14.0) or stock_qty < 50:
        return "medium", sorted(low_sizes)
    return "low", sorted(low_sizes)


def assess_inventory_risk(
    *,
    sku_code: str,
    stock_qty: int,
    size_stock_json: dict[str, Any],
    days_of_supply: float | None,
    safety_stock_days: float = 14.0,
    orders_7d: int = 0,
    return_rate_7d_pct: float | None = None,
) -> dict[str, Any]:
    """Deterministic safety-stock & stockout risk assessment aligned with inventory_alert SKILL."""
    core_sizes = ("S", "M", "L")
    zero_core_sizes = sorted(
        sz
        for sz in core_sizes
        if isinstance(size_stock_json.get(sz), (int, float)) and size_stock_json.get(sz) == 0
    )
    low_stock_sizes = sorted(
        sz
        for sz, qty in size_stock_json.items()
        if isinstance(qty, (int, float)) and qty <= 5
    )
    core_under_ten = sorted(
        sz
        for sz in core_sizes
        if isinstance(size_stock_json.get(sz), (int, float)) and size_stock_json.get(sz, 999) < 10
    )

    dos_status = "ok" if days_of_supply is not None else "no_recent_sales"
    high_return = return_rate_7d_pct is not None and return_rate_7d_pct >= 20.0

    if stock_qty == 0 or len(zero_core_sizes) >= 2 or (zero_core_sizes and stock_qty <= 15):
        risk_level = "stockout"
    elif (
        (days_of_supply is not None and days_of_supply < safety_stock_days)
        or bool(zero_core_sizes)
        or (bool(core_under_ten) and high_return)
    ):
        risk_level = "high"
    elif (days_of_supply is not None and days_of_supply <= 28.0) or stock_qty < 50:
        risk_level = "medium"
    else:
        risk_level = "low"

    block_ads_scale_up = risk_level in ("high", "stockout") or (
        days_of_supply is not None and days_of_supply < safety_stock_days
    )

    compromise_options: list[str] = []
    if risk_level == "stockout":
        recommended_action = (
            "URGENT: Pause ads scale-up immediately, cap or pause paid spend, "
            "and trigger emergency restock for stockout core sizes."
        )
        compromise_options = [
            "立即暂停广告放量并将投放降级为 pause/hold，防止无效流量浪费",
            "对紧缺核心尺码（S/M/L）加急补货并同步标注预售或到货提醒",
            "若仍有余码可售，小幅提价 5%-10% 控制流速并仅保留高意向再营销",
        ]
    elif block_ads_scale_up:
        recommended_action = (
            "BLOCK ADS SCALE-UP: Cap or reduce daily ad budget by 30%-50%, "
            "consider a 5%-8% price increase to slow sell-through, and schedule replenishment."
        )
        compromise_options = [
            "强制拦截广告扩量，将投放建议降级为 hold 或保守测试",
            "将当前广告日预算下调 30%-50%，延长剩余库存可售天数至安全线以上",
            "小幅提价 5%-8% 控制日销流速，同时发起补货采购单",
        ]
    elif dos_status == "no_recent_sales":
        recommended_action = (
            "No recent 7d sales velocity; keep conservative budget observation "
            "and verify listing/traffic health before scaling."
        )
    elif risk_level == "medium":
        recommended_action = (
            "Monitor daily sell-through velocity and prepare standard replenishment "
            "before days_of_supply drops below safety threshold."
        )
    else:
        recommended_action = (
            "Inventory level is healthy above safety stock days; normal ads scaling is permitted."
        )

    avg_daily_units = round(orders_7d / 7.0, 2) if orders_7d > 0 else 0.0
    return {
        "sku": sku_code,
        "days_of_supply": days_of_supply,
        "days_of_supply_status": dos_status,
        "safety_stock_days": float(safety_stock_days),
        "risk_level": risk_level,
        "block_ads_scale_up": block_ads_scale_up,
        "recommended_action": recommended_action,
        "compromise_options": compromise_options,
        "stockout_sizes": zero_core_sizes,
        "low_stock_sizes": low_stock_sizes,
        "evidence": {
            "stock_qty": int(stock_qty),
            "avg_daily_units_7d": avg_daily_units,
            "orders_7d": int(orders_7d),
            "days_of_supply": days_of_supply,
            "days_of_supply_status": dos_status,
            "safety_stock_days": float(safety_stock_days),
            "size_stock_json": dict(size_stock_json or {}),
            "zero_core_sizes": zero_core_sizes,
            "low_stock_sizes": low_stock_sizes,
            "return_rate_7d_pct": return_rate_7d_pct,
        },
    }


def resolve_product(db: Session, sku_identifier: str | int) -> Product | None:
    if isinstance(sku_identifier, int) or str(sku_identifier).isdigit():
        return db.get(Product, int(sku_identifier))
    return db.scalar(select(Product).where(Product.sku_code == str(sku_identifier).strip()))


def list_products_with_summary(
    db: Session,
    *,
    store_ids: list[int] | None = None,
    category: str | None = None,
    search: str | None = None,
) -> list[dict[str, Any]]:
    clauses = ["p.is_active = TRUE"]
    params: dict[str, Any] = {}

    if store_ids is not None:
        if not store_ids:
            return []
        clauses.append("p.store_id = ANY(:store_ids)")
        params["store_ids"] = store_ids
    if category:
        clauses.append("p.category = :category")
        params["category"] = category
    if search:
        clauses.append("(p.sku_code ILIKE :search OR p.title ILIKE :search)")
        params["search"] = f"%{search.strip()}%"

    where_sql = " AND ".join(clauses)
    sql = text(
        f"""
        SELECT
            p.id AS sku_id,
            p.sku_code,
            p.store_id,
            v.store_code,
            p.title,
            p.category,
            p.cost_usd,
            p.price_usd,
            p.stock_qty,
            p.size_stock_json,
            p.listing_version,
            p.data_origin,
            v.reviews_7d,
            v.bad_reviews_7d,
            v.bad_review_rate_7d_pct,
            v.orders_7d,
            v.returns_7d,
            v.return_rate_7d_pct,
            v.days_of_supply,
            v.spend_7d,
            v.revenue_7d,
            v.ctr_7d_pct,
            v.cvr_7d_pct,
            v.cpa_7d_usd,
            v.roas_7d
        FROM products p
        JOIN v_sku_metrics_summary v ON v.sku_id = p.id
        WHERE {where_sql}
        ORDER BY p.id ASC
        """
    )
    rows = db.execute(sql, params).mappings().all()
    items: list[dict[str, Any]] = []
    for row in rows:
        dos = _to_float(row["days_of_supply"])
        risk_level, low_sizes = compute_inventory_risk_level(
            int(row["stock_qty"]), row["size_stock_json"] or {}, dos
        )
        items.append(
            {
                "sku_id": row["sku_id"],
                "sku_code": row["sku_code"],
                "store_id": row["store_id"],
                "store_code": row["store_code"],
                "title": row["title"],
                "category": row["category"],
                "cost_usd": _to_float(row["cost_usd"]),
                "price_usd": _to_float(row["price_usd"]),
                "stock_qty": row["stock_qty"],
                "size_stock_json": row["size_stock_json"] or {},
                "low_stock_sizes": low_sizes,
                "inventory_risk_level": risk_level,
                "listing_version": row["listing_version"],
                "data_origin": row["data_origin"],
                "metrics_7d": {
                    "reviews_7d": int(row["reviews_7d"] or 0),
                    "bad_reviews_7d": int(row["bad_reviews_7d"] or 0),
                    "bad_review_rate_7d_pct": _to_float(row["bad_review_rate_7d_pct"]),
                    "orders_7d": int(row["orders_7d"] or 0),
                    "returns_7d": int(row["returns_7d"] or 0),
                    "return_rate_7d_pct": _to_float(row["return_rate_7d_pct"]),
                    "days_of_supply": dos,
                    "spend_7d": _to_float(row["spend_7d"]) or 0.0,
                    "revenue_7d": _to_float(row["revenue_7d"]) or 0.0,
                    "ctr_7d_pct": _to_float(row["ctr_7d_pct"]),
                    "cvr_7d_pct": _to_float(row["cvr_7d_pct"]),
                    "cpa_7d_usd": _to_float(row["cpa_7d_usd"]),
                    "roas_7d": _to_float(row["roas_7d"]),
                },
            }
        )
    return items


def get_sku_pain_points(
    db: Session,
    *,
    sku_id: int,
    window_days: int = 30,
) -> dict[str, Any]:
    settings = get_settings()
    cutoff = datetime.now(UTC) - timedelta(days=window_days)
    reviews = db.scalars(
        select(Review)
        .where(Review.sku_id == sku_id, Review.reviewed_at >= cutoff)
        .order_by(desc(Review.reviewed_at))
    ).all()

    total_reviews = len(reviews)
    bad_reviews = [r for r in reviews if r.rating <= settings.bad_review_max_rating]
    insufficient = total_reviews < settings.min_evidence_reviews

    tag_review_ids: dict[str, list[str]] = defaultdict(list)
    tag_quotes: dict[str, list[str]] = defaultdict(list)
    for rev in bad_reviews:
        for tag in set(rev.pain_tags_json or []):
            tag_review_ids[str(tag)].append(rev.review_uid)
            if len(tag_quotes[str(tag)]) < 3:
                tag_quotes[str(tag)].append(rev.body[:200])

    pain_points: list[dict[str, Any]] = []
    for tag, review_uids in sorted(
        tag_review_ids.items(), key=lambda kv: (-len(kv[1]), kv[0])
    ):
        pain_points.append(
            {
                "pain_point": tag,
                "count": len(review_uids),
                "share_pct": (
                    None if insufficient else safe_pct(len(review_uids), total_reviews, digits=1)
                ),
                "evidence_review_ids": review_uids,
                "sample_quotes": tag_quotes[tag],
            }
        )

    origins = sorted({r.data_origin for r in reviews})
    return {
        "window_days": window_days,
        "sample_count": total_reviews,
        "bad_review_count": len(bad_reviews),
        "insufficient_evidence": insufficient,
        "bad_review_rate_pct": (
            None if insufficient else safe_pct(len(bad_reviews), total_reviews, digits=1)
        ),
        "top_pain_points": pain_points,
        "data_origins": origins,
    }


def get_sku_overview(
    db: Session,
    *,
    sku_identifier: str | int,
    window_days: int = 7,
) -> dict[str, Any] | None:
    product = resolve_product(db, sku_identifier)
    if product is None:
        return None

    store = db.get(Store, product.store_id)
    summary_row = db.execute(
        text("SELECT * FROM v_sku_metrics_summary WHERE sku_id = :sku_id"),
        {"sku_id": product.id},
    ).mappings().first()

    pain_summary = get_sku_pain_points(db, sku_id=product.id, window_days=window_days)
    pain_summary_30d = get_sku_pain_points(db, sku_id=product.id, window_days=30)

    since_date = date.today() - timedelta(days=window_days)
    ads_rows = db.execute(
        text(
            """
            SELECT
                ad_platform,
                campaign_id,
                MAX(campaign_name) AS campaign_name,
                SUM(spend_usd) AS spend_usd,
                SUM(impressions) AS impressions,
                SUM(clicks) AS clicks,
                SUM(conversions) AS conversions,
                SUM(attributed_revenue_usd) AS attributed_revenue_usd,
                MAX(data_origin) AS data_origin
            FROM ads_daily_facts
            WHERE sku_id = :sku_id AND fact_date >= :since_date
            GROUP BY ad_platform, campaign_id
            ORDER BY SUM(spend_usd) DESC
            """
        ),
        {"sku_id": product.id, "since_date": since_date},
    ).mappings().all()

    ads_campaigns: list[dict[str, Any]] = []
    for row in ads_rows:
        spend = _to_float(row["spend_usd"]) or 0.0
        rev = _to_float(row["attributed_revenue_usd"]) or 0.0
        impr = int(row["impressions"] or 0)
        clicks = int(row["clicks"] or 0)
        conv = int(row["conversions"] or 0)
        ads_campaigns.append(
            {
                "ad_platform": row["ad_platform"],
                "campaign_id": row["campaign_id"],
                "campaign_name": row["campaign_name"],
                "spend_usd": round(spend, 2),
                "impressions": impr,
                "clicks": clicks,
                "conversions": conv,
                "attributed_revenue_usd": round(rev, 2),
                "ctr_pct": safe_pct(clicks, impr, digits=2),
                "cvr_pct": safe_pct(conv, clicks, digits=2),
                "cpa_usd": safe_ratio(spend, conv, digits=2),
                "roas": safe_ratio(rev, spend, digits=2),
                "data_origin": row["data_origin"],
            }
        )

    signals = db.scalars(
        select(MarketSignal)
        .where(
            (MarketSignal.sku_id == product.id) | (MarketSignal.category == product.category)
        )
        .order_by(desc(MarketSignal.observed_date), desc(MarketSignal.id))
        .limit(20)
    ).all()

    comp_prices = [
        _to_float(sig.competitor_price_usd)
        for sig in signals
        if sig.competitor_price_usd is not None and _to_float(sig.competitor_price_usd) is not None
    ]
    comp_prices_clean = [p for p in comp_prices if p is not None and p > 0]
    our_price = _to_float(product.price_usd) or 0.0

    public_price_benchmark: dict[str, Any] | None = None
    if comp_prices_clean:
        min_p = round(min(comp_prices_clean), 2)
        max_p = round(max(comp_prices_clean), 2)
        avg_p = round(sum(comp_prices_clean) / len(comp_prices_clean), 2)
        if our_price < avg_p * 0.8:
            pos_label = "平替性价比带"
        elif our_price > avg_p * 1.2:
            pos_label = "高端溢价带"
        else:
            pos_label = "主流竞争带"
        span = max(max_p - min_p, 1.0)
        pos_pct = round(max(0.0, min(100.0, ((our_price - min_p) / span) * 100.0)), 1)
        public_price_benchmark = {
            "sample_count": len(comp_prices_clean),
            "our_price_usd": our_price,
            "min_price_usd": min_p,
            "avg_price_usd": avg_p,
            "max_price_usd": max_p,
            "position_label": pos_label,
            "position_pct": pos_pct,
        }

    dos = _to_float(summary_row["days_of_supply"]) if summary_row else None
    dos_status = "ok" if dos is not None else "no_recent_sales"
    risk_level, low_sizes = compute_inventory_risk_level(
        product.stock_qty, product.size_stock_json or {}, dos
    )

    return {
        "product": {
            "sku_id": product.id,
            "sku_code": product.sku_code,
            "store_id": product.store_id,
            "store_code": store.store_code if store else "",
            "store_platform": store.platform if store else "",
            "title": product.title,
            "category": product.category,
            "cost_usd": _to_float(product.cost_usd),
            "price_usd": _to_float(product.price_usd),
            "fabric_spec": product.fabric_spec,
            "listing_version": product.listing_version,
            "current_listing_json": product.current_listing_json,
            "data_origin": product.data_origin,
        },
        "metrics_summary_7d": {
            "reviews_7d": int(summary_row["reviews_7d"] or 0) if summary_row else 0,
            "bad_reviews_7d": int(summary_row["bad_reviews_7d"] or 0) if summary_row else 0,
            "bad_review_rate_7d_pct": (
                _to_float(summary_row["bad_review_rate_7d_pct"]) if summary_row else None
            ),
            "orders_7d": int(summary_row["orders_7d"] or 0) if summary_row else 0,
            "returns_7d": int(summary_row["returns_7d"] or 0) if summary_row else 0,
            "return_rate_7d_pct": (
                _to_float(summary_row["return_rate_7d_pct"]) if summary_row else None
            ),
            "days_of_supply": dos,
            "days_of_supply_status": dos_status,
            "spend_7d": _to_float(summary_row["spend_7d"]) if summary_row else 0.0,
            "revenue_7d": _to_float(summary_row["revenue_7d"]) if summary_row else 0.0,
            "ctr_7d_pct": _to_float(summary_row["ctr_7d_pct"]) if summary_row else None,
            "cvr_7d_pct": _to_float(summary_row["cvr_7d_pct"]) if summary_row else None,
            "cpa_7d_usd": _to_float(summary_row["cpa_7d_usd"]) if summary_row else None,
            "roas_7d": _to_float(summary_row["roas_7d"]) if summary_row else None,
        },
        "reviews_pain_points": pain_summary,
        "reviews_pain_points_30d": pain_summary_30d,
        "inventory": {
            "stock_qty": product.stock_qty,
            "size_stock_json": product.size_stock_json or {},
            "low_stock_sizes": low_sizes,
            "days_of_supply": dos,
            "days_of_supply_status": dos_status,
            "inventory_risk_level": risk_level,
        },
        "ads_campaigns": ads_campaigns,
        "public_price_benchmark": public_price_benchmark,
        "market_signals": [
            {
                "signal_uid": sig.signal_uid,
                "signal_source": sig.signal_source,
                "category": sig.category,
                "keyword_or_topic": sig.keyword_or_topic,
                "metric_name": sig.metric_name,
                "metric_value": _to_float(sig.metric_value),
                "competitor_price_usd": _to_float(sig.competitor_price_usd),
                "summary_text": sig.summary_text,
                "observed_date": sig.observed_date.isoformat(),
                "data_origin": sig.data_origin,
            }
            for sig in signals
        ],
    }
