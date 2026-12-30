import hashlib
import json
import re
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.enums import (
    AdPlatform,
    Category,
    DataOrigin,
    EtlBatchStatus,
    EtlDataDomain,
    RejectReason,
    SignalSource,
)
from app.data.connectors.base import ConnectorBatch
from app.db.models import (
    AdsDailyFact,
    EtlBatch,
    EtlQuarantine,
    MarketSignal,
    Product,
    Review,
    ReviewQuarantine,
    SalesDailyFact,
    Store,
)

_REPO_ROOT = Path(__file__).resolve().parents[3]
_TAXONOMY_PATH = _REPO_ROOT / "data" / "seeds" / "pain_point_taxonomy.json"

_VALID_CATEGORIES = {c.value for c in Category}
_VALID_ORIGINS = {o.value for o in DataOrigin}
_VALID_AD_PLATFORMS = {p.value for p in AdPlatform}
_VALID_SIGNAL_SOURCES = {s.value for s in SignalSource}

_CATEGORY_ALIASES = {
    "jeans": Category.JEANS.value,
    "denim": Category.JEANS.value,
    "intimates": Category.INTIMATES.value,
    "lingerie": Category.INTIMATES.value,
    "bras": Category.INTIMATES.value,
    "swim": Category.SWIMWEAR.value,
    "swimwear": Category.SWIMWEAR.value,
    "bikini": Category.SWIMWEAR.value,
    "shapewear": Category.SHAPEWEAR.value,
    "bodysuit": Category.SHAPEWEAR.value,
    "layering": Category.SHAPEWEAR.value,
}

_ALNUM_RE = re.compile(r"[A-Za-z0-9\u4e00-\u9fff]")


@dataclass(slots=True)
class EtlResult:
    batch_id: int
    batch_uid: str
    data_domain: str
    total_rows: int
    inserted_rows: int
    duplicate_rows: int
    quarantined_rows: int
    status: str
    duration_ms: int


@lru_cache(maxsize=1)
def load_pain_point_taxonomy() -> dict[str, list[dict[str, Any]]]:
    if not _TAXONOMY_PATH.exists():
        return {}
    return json.loads(_TAXONOMY_PATH.read_text(encoding="utf-8"))


def normalize_category(raw: Any) -> str | None:
    if raw is None:
        return None
    val = str(raw).strip().lower()
    if val in _VALID_CATEGORIES:
        return val
    return _CATEGORY_ALIASES.get(val)


def has_encoding_corruption(text: str) -> bool:
    if not text:
        return False
    if "\ufffd" in text:
        return True
    control_count = sum(1 for ch in text if ord(ch) < 32 and ch not in ("\t", "\n", "\r"))
    return (control_count / len(text)) > 0.10


def is_empty_or_noisy_text(text: str | None) -> bool:
    if text is None:
        return True
    cleaned = text.strip()
    if len(cleaned) < 3:
        return True
    return _ALNUM_RE.search(cleaned) is None


def compute_review_hash(sku_code: str, body: str, source_review_id: str | None) -> str:
    normalized_body = " ".join(body.strip().lower().split())
    src_id = (source_review_id or "").strip() or "anon"
    raw = f"{sku_code.strip()}|{normalized_body}|{src_id}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def tag_pain_points(text: str, category: str) -> list[str]:
    taxonomy = load_pain_point_taxonomy()
    entries = taxonomy.get(category, [])
    haystack = text.lower()
    matched: list[str] = []
    for entry in entries:
        keywords = entry.get("keywords", [])
        if any(kw.lower() in haystack for kw in keywords):
            matched.append(str(entry["key"]))
    return sorted(set(matched))


def parse_utc_datetime(raw: Any) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.astimezone(UTC) if raw.tzinfo else raw.replace(tzinfo=UTC)
    if isinstance(raw, date):
        return datetime(raw.year, raw.month, raw.day, tzinfo=UTC)
    text_val = str(raw).strip()
    if not text_val:
        return None
    if text_val.endswith("Z"):
        text_val = text_val[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text_val)
        return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(text_val, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


def parse_iso_date(raw: Any) -> date | None:
    dt = parse_utc_datetime(raw)
    return dt.date() if dt is not None else None


def _parse_int(raw: Any) -> int | None:
    if raw is None or str(raw).strip() == "":
        return None
    try:
        val_str = str(raw).strip()
        if "." in val_str:
            f = float(val_str)
            if not f.is_integer():
                return None
            return int(f)
        return int(val_str)
    except (ValueError, TypeError):
        return None


def _parse_decimal(raw: Any) -> Decimal | None:
    if raw is None or str(raw).strip() == "":
        return None
    try:
        return Decimal(str(raw).strip())
    except (InvalidOperation, ValueError, TypeError):
        return None


def _parse_bool(raw: Any, default: bool | None = None) -> bool | None:
    if raw is None or str(raw).strip() == "":
        return default
    if isinstance(raw, bool):
        return raw
    val = str(raw).strip().lower()
    if val in ("1", "true", "yes", "y"):
        return True
    if val in ("0", "false", "no", "n"):
        return False
    return default


def _sanitize_origin(raw: Any, default: str) -> str:
    val = str(raw).strip().lower() if raw is not None else ""
    return val if val in _VALID_ORIGINS else default


def _safe_raw_payload(record: dict[str, Any]) -> dict[str, Any]:
    return {
        str(k): (
            v if isinstance(v, (str, int, float, bool, list, dict)) or v is None else str(v)
        )
        for k, v in record.items()
    }


def run_etl_batch(
    db: Session,
    batch: ConnectorBatch,
    *,
    quarantine_duplicates: bool = False,
) -> EtlResult:
    """Execute the 4-step ETL pipeline for a standardized ConnectorBatch."""
    started = time.perf_counter()
    etl_batch = EtlBatch(
        batch_uid=f"etl_{uuid.uuid4().hex[:16]}",
        connector_name=batch.connector_name,
        data_domain=batch.data_domain.value,
        source_file=batch.source_file,
        total_rows=len(batch.records),
        status=EtlBatchStatus.RUNNING.value,
    )
    db.add(etl_batch)
    db.flush()

    inserted = 0
    duplicates = 0
    quarantined = 0

    try:
        store_by_code = {s.store_code: s for s in db.scalars(select(Store)).all()}
        product_by_sku = {p.sku_code: p for p in db.scalars(select(Product)).all()}

        domain = batch.data_domain
        if domain == EtlDataDomain.REVIEWS:
            inserted, duplicates, quarantined = _ingest_reviews(
                db=db,
                batch_id=etl_batch.id,
                records=batch.records,
                product_by_sku=product_by_sku,
                quarantine_duplicates=quarantine_duplicates,
            )
        elif domain == EtlDataDomain.SALES:
            inserted, duplicates, quarantined = _ingest_sales(
                db=db,
                batch_id=etl_batch.id,
                records=batch.records,
                store_by_code=store_by_code,
                product_by_sku=product_by_sku,
                quarantine_duplicates=quarantine_duplicates,
            )
        elif domain == EtlDataDomain.ADS:
            inserted, duplicates, quarantined = _ingest_ads(
                db=db,
                batch_id=etl_batch.id,
                records=batch.records,
                store_by_code=store_by_code,
                product_by_sku=product_by_sku,
                quarantine_duplicates=quarantine_duplicates,
            )
        elif domain == EtlDataDomain.PUBLIC:
            inserted, duplicates, quarantined = _ingest_market_signals(
                db=db,
                batch_id=etl_batch.id,
                records=batch.records,
                product_by_sku=product_by_sku,
                quarantine_duplicates=quarantine_duplicates,
            )
        elif domain == EtlDataDomain.PRODUCTS:
            inserted, duplicates, quarantined = _ingest_products(
                db=db,
                batch_id=etl_batch.id,
                records=batch.records,
                store_by_code=store_by_code,
                quarantine_duplicates=quarantine_duplicates,
            )
        else:
            raise ValueError(f"Unsupported ETL data_domain: {domain}")

        elapsed_ms = int((time.perf_counter() - started) * 1000)
        etl_batch.inserted_rows = inserted
        etl_batch.duplicate_rows = duplicates
        etl_batch.quarantined_rows = quarantined
        etl_batch.duration_ms = elapsed_ms
        etl_batch.finished_at = datetime.now(UTC)
        etl_batch.status = (
            EtlBatchStatus.PARTIAL_SUCCEEDED.value
            if quarantined > 0
            else EtlBatchStatus.SUCCEEDED.value
        )
        db.commit()

        return EtlResult(
            batch_id=etl_batch.id,
            batch_uid=etl_batch.batch_uid,
            data_domain=etl_batch.data_domain,
            total_rows=etl_batch.total_rows,
            inserted_rows=inserted,
            duplicate_rows=duplicates,
            quarantined_rows=quarantined,
            status=etl_batch.status,
            duration_ms=elapsed_ms,
        )
    except Exception as exc:
        db.rollback()
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        failed_batch = db.get(EtlBatch, etl_batch.id)
        if failed_batch is not None:
            failed_batch.status = EtlBatchStatus.FAILED.value
            failed_batch.error_message = str(exc)
            failed_batch.duration_ms = elapsed_ms
            failed_batch.finished_at = datetime.now(UTC)
            db.commit()
        raise


def _quarantine_review(
    db: Session,
    batch_id: int,
    record: dict[str, Any],
    reason: RejectReason,
    detail: str,
) -> None:
    db.add(
        ReviewQuarantine(
            batch_id=batch_id,
            raw_payload_json=_safe_raw_payload(record),
            reject_reason=reason.value,
            detail=detail,
        )
    )


def _quarantine_etl(
    db: Session,
    batch_id: int,
    data_domain: str,
    record: dict[str, Any],
    reason: RejectReason,
    detail: str,
) -> None:
    db.add(
        EtlQuarantine(
            batch_id=batch_id,
            data_domain=data_domain,
            raw_payload_json=_safe_raw_payload(record),
            reject_reason=reason.value,
            detail=detail,
        )
    )


def _ingest_reviews(
    *,
    db: Session,
    batch_id: int,
    records: list[dict[str, Any]],
    product_by_sku: dict[str, Product],
    quarantine_duplicates: bool,
) -> tuple[int, int, int]:
    inserted = 0
    duplicates = 0
    quarantined = 0
    seen_hashes: set[str] = set()

    for record in records:
        sku_code = str(record.get("sku_code") or "").strip()
        body_raw = record.get("body")
        if body_raw is None:
            body_raw = record.get("review_text")
        body = "" if body_raw is None else str(body_raw)
        title_raw = record.get("title")
        title = (
            None
            if title_raw is None or str(title_raw).strip() == ""
            else str(title_raw).strip()
        )

        if not sku_code:
            _quarantine_review(
                db, batch_id, record, RejectReason.MISSING_REQUIRED_FIELD, "Missing sku_code"
            )
            quarantined += 1
            continue

        if has_encoding_corruption(body) or (title is not None and has_encoding_corruption(title)):
            _quarantine_review(
                db,
                batch_id,
                record,
                RejectReason.ENCODING_CORRUPTION,
                "Detected U+FFFD replacement char or excessive control characters",
            )
            quarantined += 1
            continue

        if is_empty_or_noisy_text(body):
            _quarantine_review(
                db,
                batch_id,
                record,
                RejectReason.EMPTY_OR_NOISY_TEXT,
                "Review body is empty, punctuation-only, or shorter than 3 characters",
            )
            quarantined += 1
            continue

        rating = _parse_int(record.get("rating"))
        if rating is None or rating < 1 or rating > 5:
            _quarantine_review(
                db,
                batch_id,
                record,
                RejectReason.INVALID_RATING,
                f"Invalid rating value: {record.get('rating')!r}",
            )
            quarantined += 1
            continue

        reviewed_at = parse_utc_datetime(record.get("reviewed_at"))
        if reviewed_at is None:
            _quarantine_review(
                db,
                batch_id,
                record,
                RejectReason.INVALID_DATE,
                f"Unparseable reviewed_at: {record.get('reviewed_at')!r}",
            )
            quarantined += 1
            continue

        product = product_by_sku.get(sku_code)
        if product is None:
            _quarantine_review(
                db, batch_id, record, RejectReason.UNKNOWN_SKU, f"Unknown sku_code: {sku_code}"
            )
            quarantined += 1
            continue

        # Check optional negative metrics if present in mixed dirty CSV files
        if record.get("spend_usd") not in (None, ""):
            spend_check = _parse_decimal(record.get("spend_usd"))
            if spend_check is not None and spend_check < 0:
                _quarantine_review(
                    db,
                    batch_id,
                    record,
                    RejectReason.NEGATIVE_METRIC,
                    f"Negative spend_usd: {spend_check}",
                )
                quarantined += 1
                continue

        source_review_id = str(
            record.get("source_review_id") or record.get("review_uid") or ""
        ).strip() or None
        review_hash = compute_review_hash(sku_code, body, source_review_id)
        review_uid = str(record.get("review_uid") or "").strip() or f"rev_{review_hash[:20]}"

        in_batch_dup = review_hash in seen_hashes
        seen_hashes.add(review_hash)

        full_text = f"{title or ''} {body}".strip()
        pain_tags = tag_pain_points(full_text, product.category)

        stmt = (
            pg_insert(Review)
            .values(
                review_uid=review_uid,
                review_hash=review_hash,
                store_id=product.store_id,
                sku_id=product.id,
                rating=rating,
                title=title[:255] if title else None,
                body=body.strip(),
                pain_tags_json=pain_tags,
                recommended=_parse_bool(record.get("recommended")),
                source=str(record.get("source") or "kaggle_womens_reviews").strip()[:48],
                data_origin=_sanitize_origin(
                    record.get("data_origin"), DataOrigin.PUBLIC_SLICE.value
                ),
                is_synthetic_alert=bool(
                    _parse_bool(record.get("is_synthetic_alert"), default=False)
                ),
                batch_id=batch_id,
                reviewed_at=reviewed_at,
            )
            .on_conflict_do_nothing()
            .returning(Review.id)
        )
        inserted_id = db.execute(stmt).scalar_one_or_none()
        if inserted_id is None:
            duplicates += 1
            if quarantine_duplicates or in_batch_dup:
                _quarantine_review(
                    db,
                    batch_id,
                    record,
                    RejectReason.DUPLICATE_HASH,
                    f"Duplicate review hash: {review_hash}",
                )
                quarantined += 1
        else:
            inserted += 1

    return inserted, duplicates, quarantined


def _ingest_sales(
    *,
    db: Session,
    batch_id: int,
    records: list[dict[str, Any]],
    store_by_code: dict[str, Store],
    product_by_sku: dict[str, Product],
    quarantine_duplicates: bool,
) -> tuple[int, int, int]:
    inserted = 0
    duplicates = 0
    quarantined = 0
    seen_keys: set[tuple[int, int, date]] = set()

    for record in records:
        sku_code = str(record.get("sku_code") or "").strip()
        store_code = str(record.get("store_code") or "").strip()
        if not sku_code or not store_code:
            _quarantine_etl(
                db,
                batch_id,
                EtlDataDomain.SALES.value,
                record,
                RejectReason.MISSING_REQUIRED_FIELD,
                "Missing sku_code or store_code",
            )
            quarantined += 1
            continue

        product = product_by_sku.get(sku_code)
        store = store_by_code.get(store_code)
        if product is None or store is None:
            _quarantine_etl(
                db,
                batch_id,
                EtlDataDomain.SALES.value,
                record,
                RejectReason.UNKNOWN_SKU,
                f"Unknown sku_code={sku_code} or store_code={store_code}",
            )
            quarantined += 1
            continue

        fact_date = parse_iso_date(record.get("fact_date"))
        if fact_date is None:
            _quarantine_etl(
                db,
                batch_id,
                EtlDataDomain.SALES.value,
                record,
                RejectReason.INVALID_DATE,
                f"Invalid fact_date: {record.get('fact_date')!r}",
            )
            quarantined += 1
            continue

        orders = _parse_int(record.get("orders", 0))
        units_sold = _parse_int(record.get("units_sold", 0))
        returns = _parse_int(record.get("returns", 0))
        ending_stock = _parse_int(record.get("ending_stock", 0))
        gmv_usd = _parse_decimal(record.get("gmv_usd", 0))
        refund_usd = _parse_decimal(record.get("refund_usd", 0))

        if any(v is None for v in (orders, units_sold, returns, ending_stock, gmv_usd, refund_usd)):
            _quarantine_etl(
                db,
                batch_id,
                EtlDataDomain.SALES.value,
                record,
                RejectReason.MISSING_REQUIRED_FIELD,
                "Invalid or missing numeric sales field",
            )
            quarantined += 1
            continue

        assert orders is not None and units_sold is not None and returns is not None
        assert ending_stock is not None and gmv_usd is not None and refund_usd is not None
        if (
            orders < 0
            or units_sold < 0
            or returns < 0
            or ending_stock < 0
            or gmv_usd < 0
            or refund_usd < 0
        ):
            _quarantine_etl(
                db,
                batch_id,
                EtlDataDomain.SALES.value,
                record,
                RejectReason.NEGATIVE_METRIC,
                "Sales daily fact contains negative metric",
            )
            quarantined += 1
            continue

        key = (store.id, product.id, fact_date)
        in_batch_dup = key in seen_keys
        seen_keys.add(key)

        stmt = (
            pg_insert(SalesDailyFact)
            .values(
                store_id=store.id,
                sku_id=product.id,
                fact_date=fact_date,
                orders=orders,
                units_sold=units_sold,
                gmv_usd=gmv_usd,
                returns=returns,
                refund_usd=refund_usd,
                ending_stock=ending_stock,
                data_origin=_sanitize_origin(
                    record.get("data_origin"), DataOrigin.SYNTHETIC_DEMO.value
                ),
                batch_id=batch_id,
            )
            .on_conflict_do_nothing(constraint="uq_sales_store_sku_date")
            .returning(SalesDailyFact.id)
        )
        inserted_id = db.execute(stmt).scalar_one_or_none()
        if inserted_id is None:
            duplicates += 1
            if quarantine_duplicates or in_batch_dup:
                _quarantine_etl(
                    db,
                    batch_id,
                    EtlDataDomain.SALES.value,
                    record,
                    RejectReason.DUPLICATE_HASH,
                    f"Duplicate sales_daily_facts key: {key}",
                )
                quarantined += 1
        else:
            inserted += 1

    return inserted, duplicates, quarantined


def _ingest_ads(
    *,
    db: Session,
    batch_id: int,
    records: list[dict[str, Any]],
    store_by_code: dict[str, Store],
    product_by_sku: dict[str, Product],
    quarantine_duplicates: bool,
) -> tuple[int, int, int]:
    inserted = 0
    duplicates = 0
    quarantined = 0
    seen_keys: set[tuple[int, int, str, str, date]] = set()

    for record in records:
        sku_code = str(record.get("sku_code") or "").strip()
        store_code = str(record.get("store_code") or "").strip()
        ad_platform = str(record.get("ad_platform") or "").strip().lower()
        campaign_id = str(record.get("campaign_id") or "").strip()

        if (
            not sku_code
            or not store_code
            or not campaign_id
            or ad_platform not in _VALID_AD_PLATFORMS
        ):
            _quarantine_etl(
                db,
                batch_id,
                EtlDataDomain.ADS.value,
                record,
                RejectReason.MISSING_REQUIRED_FIELD,
                "Missing sku_code, store_code, campaign_id, or invalid ad_platform",
            )
            quarantined += 1
            continue

        product = product_by_sku.get(sku_code)
        store = store_by_code.get(store_code)
        if product is None or store is None:
            _quarantine_etl(
                db,
                batch_id,
                EtlDataDomain.ADS.value,
                record,
                RejectReason.UNKNOWN_SKU,
                f"Unknown sku_code={sku_code} or store_code={store_code}",
            )
            quarantined += 1
            continue

        fact_date = parse_iso_date(record.get("fact_date"))
        if fact_date is None:
            _quarantine_etl(
                db,
                batch_id,
                EtlDataDomain.ADS.value,
                record,
                RejectReason.INVALID_DATE,
                f"Invalid fact_date: {record.get('fact_date')!r}",
            )
            quarantined += 1
            continue

        spend_usd = _parse_decimal(record.get("spend_usd", 0))
        impressions = _parse_int(record.get("impressions", 0))
        clicks = _parse_int(record.get("clicks", 0))
        conversions = _parse_int(record.get("conversions", 0))
        attributed_revenue_usd = _parse_decimal(record.get("attributed_revenue_usd", 0))

        if any(
            v is None
            for v in (spend_usd, impressions, clicks, conversions, attributed_revenue_usd)
        ):
            _quarantine_etl(
                db,
                batch_id,
                EtlDataDomain.ADS.value,
                record,
                RejectReason.MISSING_REQUIRED_FIELD,
                "Invalid or missing numeric ads field",
            )
            quarantined += 1
            continue

        assert spend_usd is not None and impressions is not None and clicks is not None
        assert conversions is not None and attributed_revenue_usd is not None
        if (
            spend_usd < 0
            or impressions < 0
            or clicks < 0
            or conversions < 0
            or attributed_revenue_usd < 0
        ):
            _quarantine_etl(
                db,
                batch_id,
                EtlDataDomain.ADS.value,
                record,
                RejectReason.NEGATIVE_METRIC,
                "Ads daily fact contains negative metric",
            )
            quarantined += 1
            continue

        key = (store.id, product.id, ad_platform, campaign_id, fact_date)
        in_batch_dup = key in seen_keys
        seen_keys.add(key)

        stmt = (
            pg_insert(AdsDailyFact)
            .values(
                store_id=store.id,
                sku_id=product.id,
                ad_platform=ad_platform,
                campaign_id=campaign_id,
                campaign_name=str(record.get("campaign_name") or "").strip()[:160],
                fact_date=fact_date,
                spend_usd=spend_usd,
                impressions=impressions,
                clicks=clicks,
                conversions=conversions,
                attributed_revenue_usd=attributed_revenue_usd,
                data_origin=_sanitize_origin(
                    record.get("data_origin"), DataOrigin.SYNTHETIC_DEMO.value
                ),
                batch_id=batch_id,
            )
            .on_conflict_do_nothing(constraint="uq_ads_store_sku_platform_campaign_date")
            .returning(AdsDailyFact.id)
        )
        inserted_id = db.execute(stmt).scalar_one_or_none()
        if inserted_id is None:
            duplicates += 1
            if quarantine_duplicates or in_batch_dup:
                _quarantine_etl(
                    db,
                    batch_id,
                    EtlDataDomain.ADS.value,
                    record,
                    RejectReason.DUPLICATE_HASH,
                    f"Duplicate ads_daily_facts key: {key}",
                )
                quarantined += 1
        else:
            inserted += 1

    return inserted, duplicates, quarantined


def _ingest_market_signals(
    *,
    db: Session,
    batch_id: int,
    records: list[dict[str, Any]],
    product_by_sku: dict[str, Product],
    quarantine_duplicates: bool,
) -> tuple[int, int, int]:
    inserted = 0
    duplicates = 0
    quarantined = 0
    seen_uids: set[str] = set()

    for record in records:
        signal_uid = str(record.get("signal_uid") or "").strip()
        signal_source = str(record.get("signal_source") or "").strip().lower()
        category = normalize_category(record.get("category"))
        keyword_or_topic = str(record.get("keyword_or_topic") or "").strip()
        metric_name = str(record.get("metric_name") or "").strip()
        summary_text = str(record.get("summary_text") or "").strip()

        if (
            not signal_uid
            or signal_source not in _VALID_SIGNAL_SOURCES
            or category is None
            or not keyword_or_topic
            or not metric_name
        ):
            _quarantine_etl(
                db,
                batch_id,
                EtlDataDomain.PUBLIC.value,
                record,
                RejectReason.MISSING_REQUIRED_FIELD,
                "Missing required market signal fields or invalid enum",
            )
            quarantined += 1
            continue

        if has_encoding_corruption(summary_text) or has_encoding_corruption(keyword_or_topic):
            _quarantine_etl(
                db,
                batch_id,
                EtlDataDomain.PUBLIC.value,
                record,
                RejectReason.ENCODING_CORRUPTION,
                "Encoding corruption detected in market signal text",
            )
            quarantined += 1
            continue

        if is_empty_or_noisy_text(summary_text):
            _quarantine_etl(
                db,
                batch_id,
                EtlDataDomain.PUBLIC.value,
                record,
                RejectReason.EMPTY_OR_NOISY_TEXT,
                "Market signal summary_text is empty or noisy",
            )
            quarantined += 1
            continue

        observed_date = parse_iso_date(record.get("observed_date"))
        if observed_date is None:
            _quarantine_etl(
                db,
                batch_id,
                EtlDataDomain.PUBLIC.value,
                record,
                RejectReason.INVALID_DATE,
                f"Invalid observed_date: {record.get('observed_date')!r}",
            )
            quarantined += 1
            continue

        sku_code = str(record.get("sku_code") or "").strip()
        sku_id: int | None = None
        if sku_code:
            product = product_by_sku.get(sku_code)
            if product is None:
                _quarantine_etl(
                    db,
                    batch_id,
                    EtlDataDomain.PUBLIC.value,
                    record,
                    RejectReason.UNKNOWN_SKU,
                    f"Unknown sku_code: {sku_code}",
                )
                quarantined += 1
                continue
            sku_id = product.id

        metric_value = _parse_decimal(record.get("metric_value"))
        competitor_price = _parse_decimal(record.get("competitor_price_usd"))
        if competitor_price is not None and competitor_price < 0:
            _quarantine_etl(
                db,
                batch_id,
                EtlDataDomain.PUBLIC.value,
                record,
                RejectReason.NEGATIVE_METRIC,
                f"Negative competitor_price_usd: {competitor_price}",
            )
            quarantined += 1
            continue

        in_batch_dup = signal_uid in seen_uids
        seen_uids.add(signal_uid)

        stmt = (
            pg_insert(MarketSignal)
            .values(
                signal_uid=signal_uid,
                signal_source=signal_source,
                category=category,
                sku_id=sku_id,
                keyword_or_topic=keyword_or_topic[:160],
                metric_name=metric_name[:64],
                metric_value=metric_value,
                competitor_price_usd=competitor_price,
                summary_text=summary_text,
                source_url=record.get("source_url"),
                data_origin=_sanitize_origin(
                    record.get("data_origin"), DataOrigin.SYNTHETIC_DEMO.value
                ),
                batch_id=batch_id,
                observed_date=observed_date,
            )
            .on_conflict_do_nothing(index_elements=["signal_uid"])
            .returning(MarketSignal.id)
        )
        inserted_id = db.execute(stmt).scalar_one_or_none()
        if inserted_id is None:
            duplicates += 1
            if quarantine_duplicates or in_batch_dup:
                _quarantine_etl(
                    db,
                    batch_id,
                    EtlDataDomain.PUBLIC.value,
                    record,
                    RejectReason.DUPLICATE_HASH,
                    f"Duplicate signal_uid: {signal_uid}",
                )
                quarantined += 1
        else:
            inserted += 1

    return inserted, duplicates, quarantined


def _ingest_products(
    *,
    db: Session,
    batch_id: int,
    records: list[dict[str, Any]],
    store_by_code: dict[str, Store],
    quarantine_duplicates: bool,
) -> tuple[int, int, int]:
    inserted = 0
    duplicates = 0
    quarantined = 0
    seen_skus: set[str] = set()

    for record in records:
        sku_code = str(record.get("sku_code") or "").strip()
        store_code = str(record.get("store_code") or "").strip()
        title = str(record.get("title") or "").strip()
        category = normalize_category(record.get("category"))

        if not sku_code or not store_code or not title or category is None:
            _quarantine_etl(
                db,
                batch_id,
                EtlDataDomain.PRODUCTS.value,
                record,
                RejectReason.MISSING_REQUIRED_FIELD,
                "Missing sku_code, store_code, title, or invalid category",
            )
            quarantined += 1
            continue

        store = store_by_code.get(store_code)
        if store is None:
            _quarantine_etl(
                db,
                batch_id,
                EtlDataDomain.PRODUCTS.value,
                record,
                RejectReason.UNKNOWN_SKU,
                f"Unknown store_code: {store_code}",
            )
            quarantined += 1
            continue

        cost_usd = _parse_decimal(record.get("cost_usd"))
        price_usd = _parse_decimal(record.get("price_usd"))
        stock_qty = _parse_int(record.get("stock_qty", 0))
        if cost_usd is None or price_usd is None or stock_qty is None:
            _quarantine_etl(
                db,
                batch_id,
                EtlDataDomain.PRODUCTS.value,
                record,
                RejectReason.MISSING_REQUIRED_FIELD,
                "Invalid cost_usd, price_usd, or stock_qty",
            )
            quarantined += 1
            continue

        if cost_usd < 0 or price_usd < 0 or stock_qty < 0:
            _quarantine_etl(
                db,
                batch_id,
                EtlDataDomain.PRODUCTS.value,
                record,
                RejectReason.NEGATIVE_METRIC,
                "Negative cost_usd, price_usd, or stock_qty",
            )
            quarantined += 1
            continue

        in_batch_dup = sku_code in seen_skus
        seen_skus.add(sku_code)

        size_stock = record.get("size_stock_json") or {}
        if isinstance(size_stock, str):
            size_stock = json.loads(size_stock)
        listing = record.get("current_listing_json") or {}
        if isinstance(listing, str):
            listing = json.loads(listing)

        stmt = (
            pg_insert(Product)
            .values(
                sku_code=sku_code,
                store_id=store.id,
                title=title[:255],
                category=category,
                cost_usd=cost_usd,
                price_usd=price_usd,
                stock_qty=stock_qty,
                size_stock_json=size_stock,
                fabric_spec=str(record.get("fabric_spec") or ""),
                current_listing_json=listing,
                listing_version=max(1, _parse_int(record.get("listing_version", 1)) or 1),
                data_origin=_sanitize_origin(
                    record.get("data_origin"), DataOrigin.SYNTHETIC_DEMO.value
                ),
                is_active=bool(_parse_bool(record.get("is_active"), default=True)),
            )
            .on_conflict_do_nothing(index_elements=["sku_code"])
            .returning(Product.id)
        )
        inserted_id = db.execute(stmt).scalar_one_or_none()
        if inserted_id is None:
            duplicates += 1
            if quarantine_duplicates or in_batch_dup:
                _quarantine_etl(
                    db,
                    batch_id,
                    EtlDataDomain.PRODUCTS.value,
                    record,
                    RejectReason.DUPLICATE_HASH,
                    f"Duplicate product sku_code: {sku_code}",
                )
                quarantined += 1
        else:
            inserted += 1

    return inserted, duplicates, quarantined
