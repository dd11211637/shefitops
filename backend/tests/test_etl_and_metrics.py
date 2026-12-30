import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import delete, func, select

from app.core.enums import EtlDataDomain, RejectReason
from app.data.connectors import (
    AmazonSPConnector,
    ConnectorBatch,
    LocalFileConnector,
    MetaAdsConnector,
    ShopifyConnector,
)
from app.data.etl import (
    compute_review_hash,
    has_encoding_corruption,
    is_empty_or_noisy_text,
    run_etl_batch,
    tag_pain_points,
)
from app.data.metrics_service import (
    compute_days_of_supply,
    compute_inventory_risk_level,
    get_sku_overview,
    safe_pct,
    safe_ratio,
)
from app.db.models import (
    EtlBatch,
    EtlQuarantine,
    Product,
    Review,
    ReviewQuarantine,
    Store,
)
from app.db.session import get_session_factory

REPO_ROOT = Path(__file__).resolve().parents[2]
DIRTY_CSV = REPO_ROOT / "data" / "seeds" / "dirty_batch_sample.csv"


def test_external_connector_stubs_raise_not_implemented() -> None:
    for cls in (ShopifyConnector, AmazonSPConnector, MetaAdsConnector):
        conn = cls()
        with pytest.raises(NotImplementedError):
            conn.fetch(EtlDataDomain.SALES)


def test_pain_point_tagging_across_categories() -> None:
    shape_tags = tag_pain_points(
        "The waistband keeps rolling down and pinches my ribs, runs small.", "shapewear"
    )
    assert "roll_down" in shape_tags
    assert "digging_pain" in shape_tags
    assert "runs_small" in shape_tags

    jeans_tags = tag_pain_points("Huge waist gap in the back and no stretch at all.", "jeans")
    assert "waist_gap" in jeans_tags
    assert "fabric_stiff" in jeans_tags

    swim_tags = tag_pain_points("Thin lining turns see-through and pads bunch.", "swimwear")
    assert "see_through" in swim_tags
    assert "padding_issue" in swim_tags

    intim_tags = tag_pain_points("Band is too tight and the strap falls down.", "intimates")
    assert "band_tight" in intim_tags
    assert "strap_support" in intim_tags


def test_metrics_zero_division_safety() -> None:
    assert safe_pct(5, 0) is None
    assert safe_pct(2, 5, digits=1) == 40.0
    assert safe_ratio(100, 0) is None
    assert safe_ratio(150, 100, digits=2) == 1.5

    dos, status = compute_days_of_supply(stock_qty=40, units_7d=0)
    assert dos is None
    assert status == "no_recent_sales"

    dos_ok, status_ok = compute_days_of_supply(stock_qty=28, units_7d=56)
    assert dos_ok == 3.5
    assert status_ok == "ok"

    risk_out, low_out = compute_inventory_risk_level(10, {"S": 5, "M": 0, "L": 5}, 5.0)
    assert risk_out == "stockout"
    assert "M" in low_out

    risk_high, low_high = compute_inventory_risk_level(28, {"S": 10, "M": 3, "L": 2}, 3.5)
    assert risk_high == "high"
    assert set(low_high) == {"L", "M"}


def test_text_cleanliness_helpers() -> None:
    assert has_encoding_corruption("bad \ufffd text") is True
    assert has_encoding_corruption("normal review text") is False
    assert is_empty_or_noisy_text("") is True
    assert is_empty_or_noisy_text("!!!???") is True
    assert is_empty_or_noisy_text("ok") is True
    assert is_empty_or_noisy_text("Great fit!") is False
    h1 = compute_review_hash("SW-JEANS-001", "Great  Fit!", "r1")
    h2 = compute_review_hash("SW-JEANS-001", " great fit! ", "r1")
    assert h1 == h2


def test_etl_idempotency_and_quarantine_db_integration() -> None:
    """Verify 2x idempotency (0 new rows on 2nd run) and dirty batch quarantine classification."""
    assert DIRTY_CSV.exists(), f"Missing dirty sample CSV at {DIRTY_CSV}"
    uid_suffix = uuid.uuid4().hex[:8]
    test_sku = f"TEST-SKU-{uid_suffix}"
    test_store = f"test_store_{uid_suffix}"
    created_batch_ids: list[int] = []

    with get_session_factory()() as db:
        store = Store(
            store_code=test_store,
            name="Test Store",
            platform="shopify",
            data_origin="synthetic_demo",
        )
        db.add(store)
        db.flush()
        product = Product(
            sku_code=test_sku,
            store_id=store.id,
            title="Test Shapewear",
            category="shapewear",
            cost_usd=10,
            price_usd=40,
            stock_qty=50,
            size_stock_json={"S": 15, "M": 20, "L": 15},
            data_origin="synthetic_demo",
        )
        db.add(product)
        db.commit()

        try:
            # 1. Idempotency: run identical batch twice
            now_iso = datetime.now(UTC).isoformat()
            clean_records = [
                {
                    "review_uid": f"rev_idem_{uid_suffix}_1",
                    "source_review_id": f"idem_{uid_suffix}_1",
                    "sku_code": test_sku,
                    "rating": 2,
                    "title": "Rolls down",
                    "body": "The waistband rolls down when I sit and pinches.",
                    "recommended": False,
                    "source": "shopify_reviews",
                    "data_origin": "synthetic_demo",
                    "reviewed_at": now_iso,
                },
                {
                    "review_uid": f"rev_idem_{uid_suffix}_2",
                    "source_review_id": f"idem_{uid_suffix}_2",
                    "sku_code": test_sku,
                    "rating": 5,
                    "title": "Love it",
                    "body": "Super smooth and comfortable all day long.",
                    "recommended": True,
                    "source": "shopify_reviews",
                    "data_origin": "synthetic_demo",
                    "reviewed_at": now_iso,
                },
            ]
            b1 = run_etl_batch(
                db,
                ConnectorBatch("test", EtlDataDomain.REVIEWS, "idem.json", clean_records),
            )
            created_batch_ids.append(b1.batch_id)
            assert b1.inserted_rows == 2
            assert b1.duplicate_rows == 0
            assert b1.quarantined_rows == 0

            b2 = run_etl_batch(
                db,
                ConnectorBatch("test", EtlDataDomain.REVIEWS, "idem.json", clean_records),
            )
            created_batch_ids.append(b2.batch_id)
            assert b2.inserted_rows == 0
            assert b2.duplicate_rows == 2
            assert b2.quarantined_rows == 0

            # 2. Dirty CSV quarantine: verify all 8 reject_reason codes are captured
            connector = LocalFileConnector()
            dirty_batch = connector.fetch(EtlDataDomain.REVIEWS, file_path=DIRTY_CSV)
            b_dirty = run_etl_batch(db, dirty_batch, quarantine_duplicates=True)
            created_batch_ids.append(b_dirty.batch_id)
            assert b_dirty.total_rows == 20
            assert b_dirty.quarantined_rows >= 19

            reasons = dict(
                db.execute(
                    select(ReviewQuarantine.reject_reason, func.count(ReviewQuarantine.id))
                    .where(ReviewQuarantine.batch_id == b_dirty.batch_id)
                    .group_by(ReviewQuarantine.reject_reason)
                ).all()
            )
            expected_reasons = {
                RejectReason.DUPLICATE_HASH.value,
                RejectReason.EMPTY_OR_NOISY_TEXT.value,
                RejectReason.INVALID_RATING.value,
                RejectReason.UNKNOWN_SKU.value,
                RejectReason.MISSING_REQUIRED_FIELD.value,
                RejectReason.ENCODING_CORRUPTION.value,
                RejectReason.INVALID_DATE.value,
                RejectReason.NEGATIVE_METRIC.value,
            }
            assert expected_reasons.issubset(set(reasons.keys()))

            # 3. Negative metric in ads_daily_facts -> etl_quarantine
            b_ads = run_etl_batch(
                db,
                ConnectorBatch(
                    "test",
                    EtlDataDomain.ADS,
                    "dirty_ads.json",
                    [
                        {
                            "store_code": test_store,
                            "sku_code": test_sku,
                            "ad_platform": "meta_ads",
                            "campaign_id": "CMP-BAD",
                            "fact_date": "2026-12-29",
                            "spend_usd": "-12.50",
                            "impressions": 100,
                            "clicks": 5,
                            "conversions": 0,
                            "attributed_revenue_usd": "0.00",
                        }
                    ],
                ),
            )
            created_batch_ids.append(b_ads.batch_id)
            assert b_ads.inserted_rows == 0
            assert b_ads.quarantined_rows == 1
            etl_q = db.scalar(
                select(EtlQuarantine).where(EtlQuarantine.batch_id == b_ads.batch_id)
            )
            assert etl_q is not None
            assert etl_q.reject_reason == RejectReason.NEGATIVE_METRIC.value
        finally:
            db.execute(delete(ReviewQuarantine).where(ReviewQuarantine.batch_id.in_(created_batch_ids)))
            db.execute(delete(EtlQuarantine).where(EtlQuarantine.batch_id.in_(created_batch_ids)))
            db.execute(delete(Review).where(Review.sku_id == product.id))
            db.execute(delete(Product).where(Product.id == product.id))
            db.execute(delete(Store).where(Store.id == store.id))
            db.execute(delete(EtlBatch).where(EtlBatch.id.in_(created_batch_ids)))
            db.commit()


def test_seeded_scenarios_a_and_b_overview() -> None:
    """Verify seeded SW-SHAPE-001 (Scenario A) and SW-SWIM-002 (Scenario B) metrics."""
    with get_session_factory()() as db:
        shape_overview = get_sku_overview(db, sku_identifier="SW-SHAPE-001", window_days=7)
        if shape_overview is None:
            pytest.skip("Seed data not yet loaded")

        assert shape_overview["metrics_summary_7d"]["bad_review_rate_7d_pct"] >= 40.0
        assert shape_overview["inventory"]["inventory_risk_level"] in ("high", "stockout")
        assert shape_overview["metrics_summary_7d"]["roas_7d"] < 1.0
        top_pains = shape_overview["reviews_pain_points"]["top_pain_points"]
        pain_keys = {p["pain_point"] for p in top_pains}
        assert "roll_down" in pain_keys

        swim_overview = get_sku_overview(db, sku_identifier="SW-SWIM-002", window_days=30)
        assert swim_overview is not None
        assert swim_overview["reviews_pain_points_30d"]["sample_count"] == 3
        assert swim_overview["reviews_pain_points_30d"]["insufficient_evidence"] is True
        assert swim_overview["reviews_pain_points_30d"]["bad_review_rate_pct"] is None
