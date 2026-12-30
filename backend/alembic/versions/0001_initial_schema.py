"""Initial SheFitOps schema (22 tables, extensions, and v_sku_metrics_summary view).

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-30 14:15:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision: str = "0001_initial_schema"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_V_SKU_METRICS_SUMMARY_SQL = """
CREATE OR REPLACE VIEW v_sku_metrics_summary AS
WITH sales_agg AS (
    SELECT
        sku_id,
        store_id,
        SUM(orders) FILTER (WHERE fact_date >= CURRENT_DATE - INTERVAL '7 days') AS orders_7d,
        SUM(units_sold) FILTER (WHERE fact_date >= CURRENT_DATE - INTERVAL '7 days') AS units_7d,
        SUM(gmv_usd) FILTER (WHERE fact_date >= CURRENT_DATE - INTERVAL '7 days') AS gmv_7d,
        SUM(returns) FILTER (WHERE fact_date >= CURRENT_DATE - INTERVAL '7 days') AS returns_7d,
        SUM(orders) FILTER (WHERE fact_date >= CURRENT_DATE - INTERVAL '30 days') AS orders_30d,
        SUM(returns) FILTER (WHERE fact_date >= CURRENT_DATE - INTERVAL '30 days') AS returns_30d
    FROM sales_daily_facts
    GROUP BY sku_id, store_id
),
ads_agg AS (
    SELECT
        sku_id,
        store_id,
        SUM(spend_usd) FILTER (WHERE fact_date >= CURRENT_DATE - INTERVAL '7 days') AS spend_7d,
        SUM(impressions) FILTER (
            WHERE fact_date >= CURRENT_DATE - INTERVAL '7 days'
        ) AS impressions_7d,
        SUM(clicks) FILTER (WHERE fact_date >= CURRENT_DATE - INTERVAL '7 days') AS clicks_7d,
        SUM(conversions) FILTER (
            WHERE fact_date >= CURRENT_DATE - INTERVAL '7 days'
        ) AS conversions_7d,
        SUM(attributed_revenue_usd) FILTER (
            WHERE fact_date >= CURRENT_DATE - INTERVAL '7 days'
        ) AS revenue_7d
    FROM ads_daily_facts
    GROUP BY sku_id, store_id
),
rev_agg AS (
    SELECT
        sku_id,
        store_id,
        COUNT(*) FILTER (WHERE reviewed_at >= NOW() - INTERVAL '7 days') AS reviews_7d,
        COUNT(*) FILTER (
            WHERE reviewed_at >= NOW() - INTERVAL '7 days' AND rating <= 3
        ) AS bad_reviews_7d,
        COUNT(*) FILTER (WHERE reviewed_at >= NOW() - INTERVAL '30 days') AS reviews_30d,
        COUNT(*) FILTER (
            WHERE reviewed_at >= NOW() - INTERVAL '30 days' AND rating <= 3
        ) AS bad_reviews_30d
    FROM reviews
    GROUP BY sku_id, store_id
)
SELECT
    p.id AS sku_id,
    p.sku_code,
    p.store_id,
    s.store_code,
    p.category,
    p.price_usd,
    p.stock_qty,
    COALESCE(r.reviews_7d, 0) AS reviews_7d,
    COALESCE(r.bad_reviews_7d, 0) AS bad_reviews_7d,
    ROUND(
        COALESCE(r.bad_reviews_7d, 0)::numeric / NULLIF(r.reviews_7d, 0) * 100, 1
    ) AS bad_review_rate_7d_pct,
    COALESCE(sa.orders_7d, 0) AS orders_7d,
    COALESCE(sa.returns_7d, 0) AS returns_7d,
    ROUND(
        COALESCE(sa.returns_7d, 0)::numeric / NULLIF(sa.orders_7d, 0) * 100, 1
    ) AS return_rate_7d_pct,
    ROUND(
        p.stock_qty::numeric / NULLIF(COALESCE(sa.units_7d, 0)::numeric / 7.0, 0), 1
    ) AS days_of_supply,
    COALESCE(a.spend_7d, 0) AS spend_7d,
    COALESCE(a.revenue_7d, 0) AS revenue_7d,
    ROUND(
        COALESCE(a.clicks_7d, 0)::numeric / NULLIF(a.impressions_7d, 0) * 100, 2
    ) AS ctr_7d_pct,
    ROUND(
        COALESCE(a.conversions_7d, 0)::numeric / NULLIF(a.clicks_7d, 0) * 100, 2
    ) AS cvr_7d_pct,
    ROUND(
        COALESCE(a.spend_7d, 0)::numeric / NULLIF(a.conversions_7d, 0), 2
    ) AS cpa_7d_usd,
    ROUND(
        COALESCE(a.revenue_7d, 0)::numeric / NULLIF(a.spend_7d, 0), 2
    ) AS roas_7d
FROM products p
JOIN stores s ON s.id = p.store_id
LEFT JOIN sales_agg sa ON sa.sku_id = p.id AND sa.store_id = p.store_id
LEFT JOIN ads_agg a ON a.sku_id = p.id AND a.store_id = p.store_id
LEFT JOIN rev_agg r ON r.sku_id = p.id AND r.store_id = p.store_id;
"""


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")

    op.create_table(
        "system_meta",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value_text", sa.Text(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )
    op.execute(
        "INSERT INTO system_meta (key, value_text) "
        "VALUES ('active_rule_version', '1') ON CONFLICT (key) DO NOTHING"
    )

    op.create_table(
        "stores",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("store_code", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("platform", sa.String(32), nullable=False),
        sa.Column("region", sa.String(16), nullable=False, server_default=sa.text("'US'")),
        sa.Column("currency", sa.String(8), nullable=False, server_default=sa.text("'USD'")),
        sa.Column(
            "data_origin",
            sa.String(24),
            nullable=False,
            server_default=sa.text("'synthetic_demo'"),
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("TRUE")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint(
            "platform IN ('shopify', 'amazon', 'walmart', 'tiktok_shop')",
            name="ck_stores_platform",
        ),
        sa.CheckConstraint(
            "data_origin IN ('public_slice', 'synthetic_demo', 'live_api')",
            name="ck_stores_data_origin",
        ),
    )

    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("username", sa.String(64), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column(
            "allowed_store_ids",
            JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("TRUE")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint("role IN ('operator', 'admin')", name="ck_users_role"),
    )

    op.create_table(
        "etl_batches",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("batch_uid", sa.String(64), nullable=False, unique=True),
        sa.Column("connector_name", sa.String(64), nullable=False),
        sa.Column("data_domain", sa.String(32), nullable=False),
        sa.Column("source_file", sa.String(255), nullable=True),
        sa.Column("total_rows", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("inserted_rows", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("duplicate_rows", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("quarantined_rows", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("status", sa.String(24), nullable=False, server_default=sa.text("'RUNNING'")),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "data_domain IN ('public', 'sales', 'ads', 'reviews', 'products')",
            name="ck_etl_batches_data_domain",
        ),
        sa.CheckConstraint(
            "status IN ('RUNNING', 'SUCCEEDED', 'PARTIAL_SUCCEEDED', 'FAILED')",
            name="ck_etl_batches_status",
        ),
    )

    op.create_table(
        "products",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("sku_code", sa.String(64), nullable=False, unique=True),
        sa.Column(
            "store_id",
            sa.BigInteger(),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("category", sa.String(24), nullable=False),
        sa.Column("cost_usd", sa.Numeric(10, 2), nullable=False),
        sa.Column("price_usd", sa.Numeric(10, 2), nullable=False),
        sa.Column("stock_qty", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "size_stock_json",
            JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("fabric_spec", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column(
            "current_listing_json",
            JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("listing_version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column(
            "data_origin",
            sa.String(24),
            nullable=False,
            server_default=sa.text("'synthetic_demo'"),
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("TRUE")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint(
            "category IN ('jeans', 'intimates', 'swimwear', 'shapewear')",
            name="ck_products_category",
        ),
        sa.CheckConstraint("cost_usd >= 0", name="ck_products_cost_usd"),
        sa.CheckConstraint("price_usd >= 0", name="ck_products_price_usd"),
        sa.CheckConstraint("stock_qty >= 0", name="ck_products_stock_qty"),
        sa.CheckConstraint("listing_version >= 1", name="ck_products_listing_version"),
        sa.CheckConstraint(
            "data_origin IN ('public_slice', 'synthetic_demo', 'live_api')",
            name="ck_products_data_origin",
        ),
    )
    op.create_index("idx_products_store_cat", "products", ["store_id", "category"])

    op.create_table(
        "reviews",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("review_uid", sa.String(64), nullable=False, unique=True),
        sa.Column("review_hash", sa.CHAR(64), nullable=False, unique=True),
        sa.Column(
            "store_id",
            sa.BigInteger(),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "sku_id",
            sa.BigInteger(),
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rating", sa.SmallInteger(), nullable=False),
        sa.Column("title", sa.String(255), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "pain_tags_json",
            JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("recommended", sa.Boolean(), nullable=True),
        sa.Column("source", sa.String(48), nullable=False),
        sa.Column(
            "data_origin",
            sa.String(24),
            nullable=False,
            server_default=sa.text("'public_slice'"),
        ),
        sa.Column(
            "is_synthetic_alert",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column(
            "batch_id",
            sa.BigInteger(),
            sa.ForeignKey("etl_batches.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint("rating BETWEEN 1 AND 5", name="ck_reviews_rating"),
        sa.CheckConstraint(
            "data_origin IN ('public_slice', 'synthetic_demo', 'live_api')",
            name="ck_reviews_data_origin",
        ),
    )
    op.create_index("idx_reviews_sku_date", "reviews", ["sku_id", sa.desc("reviewed_at")])
    op.create_index("idx_reviews_store_rating", "reviews", ["store_id", "rating"])

    op.create_table(
        "reviews_quarantine",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "batch_id",
            sa.BigInteger(),
            sa.ForeignKey("etl_batches.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("raw_payload_json", JSONB(), nullable=False),
        sa.Column("reject_reason", sa.String(48), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )
    op.create_index(
        "idx_reviews_quarantine_batch", "reviews_quarantine", ["batch_id", "reject_reason"]
    )

    op.create_table(
        "etl_quarantine",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "batch_id",
            sa.BigInteger(),
            sa.ForeignKey("etl_batches.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("data_domain", sa.String(32), nullable=False),
        sa.Column("raw_payload_json", JSONB(), nullable=False),
        sa.Column("reject_reason", sa.String(48), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )
    op.create_index(
        "idx_etl_quarantine_batch",
        "etl_quarantine",
        ["batch_id", "data_domain", "reject_reason"],
    )

    op.create_table(
        "market_signals",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("signal_uid", sa.String(64), nullable=False, unique=True),
        sa.Column("signal_source", sa.String(32), nullable=False),
        sa.Column("category", sa.String(24), nullable=False),
        sa.Column(
            "sku_id",
            sa.BigInteger(),
            sa.ForeignKey("products.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("keyword_or_topic", sa.String(160), nullable=False),
        sa.Column("metric_name", sa.String(64), nullable=False),
        sa.Column("metric_value", sa.Numeric(14, 4), nullable=True),
        sa.Column("competitor_price_usd", sa.Numeric(10, 2), nullable=True),
        sa.Column("summary_text", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column(
            "data_origin",
            sa.String(24),
            nullable=False,
            server_default=sa.text("'synthetic_demo'"),
        ),
        sa.Column(
            "batch_id",
            sa.BigInteger(),
            sa.ForeignKey("etl_batches.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("observed_date", sa.Date(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint(
            "signal_source IN ('seller_sprite', 'sif', 'x', 'reddit', 'tiktok', "
            "'google_trends', 'amazon_reviews_2023', 'kaggle_womens_reviews')",
            name="ck_market_signals_source",
        ),
        sa.CheckConstraint(
            "category IN ('jeans', 'intimates', 'swimwear', 'shapewear')",
            name="ck_market_signals_category",
        ),
        sa.CheckConstraint(
            "data_origin IN ('public_slice', 'synthetic_demo', 'live_api')",
            name="ck_market_signals_data_origin",
        ),
    )
    op.create_index(
        "idx_market_signals_cat_date", "market_signals", ["category", sa.desc("observed_date")]
    )

    op.create_table(
        "sales_daily_facts",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "store_id",
            sa.BigInteger(),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "sku_id",
            sa.BigInteger(),
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("fact_date", sa.Date(), nullable=False),
        sa.Column("orders", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("units_sold", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("gmv_usd", sa.Numeric(12, 2), nullable=False, server_default=sa.text("0")),
        sa.Column("returns", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("refund_usd", sa.Numeric(12, 2), nullable=False, server_default=sa.text("0")),
        sa.Column("ending_stock", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "data_origin",
            sa.String(24),
            nullable=False,
            server_default=sa.text("'synthetic_demo'"),
        ),
        sa.Column(
            "batch_id",
            sa.BigInteger(),
            sa.ForeignKey("etl_batches.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint("orders >= 0", name="ck_sales_orders"),
        sa.CheckConstraint("units_sold >= 0", name="ck_sales_units_sold"),
        sa.CheckConstraint("gmv_usd >= 0", name="ck_sales_gmv_usd"),
        sa.CheckConstraint("returns >= 0", name="ck_sales_returns"),
        sa.CheckConstraint("refund_usd >= 0", name="ck_sales_refund_usd"),
        sa.CheckConstraint("ending_stock >= 0", name="ck_sales_ending_stock"),
        sa.CheckConstraint(
            "data_origin IN ('public_slice', 'synthetic_demo', 'live_api')",
            name="ck_sales_data_origin",
        ),
        sa.UniqueConstraint("store_id", "sku_id", "fact_date", name="uq_sales_store_sku_date"),
    )
    op.create_index(
        "idx_sales_facts_sku_date",
        "sales_daily_facts",
        ["sku_id", sa.desc("fact_date")],
    )

    op.create_table(
        "ads_daily_facts",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "store_id",
            sa.BigInteger(),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "sku_id",
            sa.BigInteger(),
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("ad_platform", sa.String(24), nullable=False),
        sa.Column("campaign_id", sa.String(64), nullable=False),
        sa.Column("campaign_name", sa.String(160), nullable=False, server_default=sa.text("''")),
        sa.Column("fact_date", sa.Date(), nullable=False),
        sa.Column("spend_usd", sa.Numeric(12, 2), nullable=False, server_default=sa.text("0")),
        sa.Column("impressions", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("clicks", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("conversions", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "attributed_revenue_usd",
            sa.Numeric(12, 2),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "data_origin",
            sa.String(24),
            nullable=False,
            server_default=sa.text("'synthetic_demo'"),
        ),
        sa.Column(
            "batch_id",
            sa.BigInteger(),
            sa.ForeignKey("etl_batches.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint(
            "ad_platform IN ('google_ads', 'meta_ads', 'tiktok_ads', 'amazon_ads')",
            name="ck_ads_platform",
        ),
        sa.CheckConstraint("spend_usd >= 0", name="ck_ads_spend_usd"),
        sa.CheckConstraint("impressions >= 0", name="ck_ads_impressions"),
        sa.CheckConstraint("clicks >= 0", name="ck_ads_clicks"),
        sa.CheckConstraint("conversions >= 0", name="ck_ads_conversions"),
        sa.CheckConstraint("attributed_revenue_usd >= 0", name="ck_ads_attributed_revenue_usd"),
        sa.CheckConstraint(
            "data_origin IN ('public_slice', 'synthetic_demo', 'live_api')",
            name="ck_ads_data_origin",
        ),
        sa.UniqueConstraint(
            "store_id",
            "sku_id",
            "ad_platform",
            "campaign_id",
            "fact_date",
            name="uq_ads_store_sku_platform_campaign_date",
        ),
    )
    op.create_index("idx_ads_facts_sku_date", "ads_daily_facts", ["sku_id", sa.desc("fact_date")])

    op.create_table(
        "kb_documents",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("doc_key", sa.String(96), nullable=False, unique=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("doc_type", sa.String(24), nullable=False),
        sa.Column("category", sa.String(24), nullable=False, server_default=sa.text("'all'")),
        sa.Column("content_md", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("TRUE")),
        sa.Column(
            "updated_by",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint(
            "doc_type IN ('brand', 'product', 'size_chart', 'compliance', 'experience')",
            name="ck_kb_documents_doc_type",
        ),
        sa.CheckConstraint(
            "category IN ('all', 'jeans', 'intimates', 'swimwear', 'shapewear')",
            name="ck_kb_documents_category",
        ),
    )

    op.create_table(
        "kb_chunks",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "doc_id",
            sa.BigInteger(),
            sa.ForeignKey("kb_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("section_path", sa.String(255), nullable=True, server_default=sa.text("''")),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("doc_type", sa.String(24), nullable=False),
        sa.Column("category", sa.String(24), nullable=False),
        sa.Column("embedding", Vector(1024), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.UniqueConstraint("doc_id", "chunk_index", name="uq_kb_chunks_doc_chunk"),
    )
    op.create_index("idx_kb_chunks_filter", "kb_chunks", ["category", "doc_type"])

    op.create_table(
        "compliance_rules",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("rule_code", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("pattern", sa.Text(), nullable=False),
        sa.Column("match_type", sa.String(16), nullable=False),
        sa.Column("severity", sa.String(12), nullable=False),
        sa.Column("category", sa.String(24), nullable=False, server_default=sa.text("'all'")),
        sa.Column("platform", sa.String(32), nullable=False, server_default=sa.text("'all'")),
        sa.Column("suggestion", sa.Text(), nullable=False),
        sa.Column("policy_ref", sa.String(255), nullable=True, server_default=sa.text("''")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("TRUE")),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column(
            "updated_by",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint("match_type IN ('keyword', 'regex')", name="ck_compliance_match_type"),
        sa.CheckConstraint("severity IN ('BLOCK', 'WARN')", name="ck_compliance_severity"),
        sa.CheckConstraint(
            "category IN ('all', 'jeans', 'intimates', 'swimwear', 'shapewear')",
            name="ck_compliance_category",
        ),
    )

    op.create_table(
        "skills_registry",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("skill_key", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("version", sa.String(32), nullable=False),
        sa.Column("owner_agent", sa.String(64), nullable=False),
        sa.Column("file_path", sa.String(255), nullable=False),
        sa.Column("content_sha256", sa.CHAR(64), nullable=False),
        sa.Column(
            "metadata_json",
            JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.text("TRUE")),
        sa.Column(
            "synced_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )

    op.create_table(
        "experience_drafts",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("source_type", sa.String(32), nullable=False),
        sa.Column("source_ref_id", sa.BigInteger(), nullable=True),
        sa.Column("category", sa.String(24), nullable=False, server_default=sa.text("'all'")),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("trigger_context", sa.Text(), nullable=False),
        sa.Column("proposed_rule_or_note", sa.Text(), nullable=False),
        sa.Column("target_bucket", sa.String(24), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'DRAFT'")),
        sa.Column(
            "created_by",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "promoted_by",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column("promoted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "source_type IN ('approval_reject', 'manual_fix', 'conflict_resolution', "
            "'patrol_note')",
            name="ck_experience_source_type",
        ),
        sa.CheckConstraint(
            "category IN ('all', 'jeans', 'intimates', 'swimwear', 'shapewear')",
            name="ck_experience_category",
        ),
        sa.CheckConstraint(
            "target_bucket IN ('kb_experience', 'compliance_rule', 'skill_note')",
            name="ck_experience_target_bucket",
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'PROMOTED', 'DISCARDED')",
            name="ck_experience_status",
        ),
    )

    op.create_table(
        "task_plans",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("task_uid", sa.String(64), nullable=False, unique=True),
        sa.Column("thread_id", sa.String(64), nullable=False, unique=True),
        sa.Column(
            "store_id",
            sa.BigInteger(),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "sku_id",
            sa.BigInteger(),
            sa.ForeignKey("products.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("plan_mode", sa.String(24), nullable=False),
        sa.Column("trigger_source", sa.String(24), nullable=False),
        sa.Column("goal_text", sa.Text(), nullable=False),
        sa.Column("status", sa.String(28), nullable=False, server_default=sa.text("'PENDING'")),
        sa.Column(
            "conflict_report_json",
            JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "final_summary_json",
            JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "total_prompt_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column(
            "total_completion_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column(
            "total_cost_usd", sa.Numeric(12, 6), nullable=False, server_default=sa.text("0")
        ),
        sa.Column("total_latency_ms", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "created_by",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint(
            "plan_mode IN ('new_launch', 'patrol_partial')",
            name="ck_task_plans_plan_mode",
        ),
        sa.CheckConstraint(
            "trigger_source IN ('manual', 'patrol', 'eval')",
            name="ck_task_plans_trigger_source",
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'AWAITING_APPROVAL', 'COMPLETED', "
            "'PARTIAL_PAUSED', 'NEEDS_HUMAN', 'FAILED')",
            name="ck_task_plans_status",
        ),
    )
    op.create_index(
        "idx_task_plans_store_status", "task_plans", ["store_id", "status", sa.desc("created_at")]
    )

    op.create_table(
        "task_steps",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "plan_id",
            sa.BigInteger(),
            sa.ForeignKey("task_plans.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("step_key", sa.String(48), nullable=False),
        sa.Column("agent_name", sa.String(64), nullable=False),
        sa.Column("skill_key", sa.String(64), nullable=True),
        sa.Column("skill_version", sa.String(32), nullable=True),
        sa.Column(
            "depends_on_json",
            JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("status", sa.String(28), nullable=False, server_default=sa.text("'PENDING'")),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("model", sa.String(64), nullable=True),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("completion_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("cost_usd", sa.Numeric(12, 6), nullable=False, server_default=sa.text("0")),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "input_ref_json",
            JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "tool_calls_json",
            JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("first_attempt_json", JSONB(), nullable=True),
        sa.Column("output_json", JSONB(), nullable=True),
        sa.Column(
            "validation_history_json",
            JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("error_reason", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'RETRYING', 'SUCCEEDED', 'FAILED', "
            "'NEEDS_HUMAN', 'PAUSED_BY_DEPENDENCY', 'SKIPPED')",
            name="ck_task_steps_status",
        ),
        sa.UniqueConstraint("plan_id", "step_key", name="uq_task_steps_plan_step"),
    )
    op.create_index("idx_task_steps_plan", "task_steps", ["plan_id", "status"])

    op.create_table(
        "agent_runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("trace_id", sa.String(64), nullable=False, unique=True),
        sa.Column(
            "plan_id",
            sa.BigInteger(),
            sa.ForeignKey("task_plans.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "step_id",
            sa.BigInteger(),
            sa.ForeignKey("task_steps.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "store_id",
            sa.BigInteger(),
            sa.ForeignKey("stores.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "sku_id",
            sa.BigInteger(),
            sa.ForeignKey("products.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "run_scope", sa.String(32), nullable=False, server_default=sa.text("'sub_agent'")
        ),
        sa.Column("model", sa.String(64), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("completion_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("cost_usd", sa.Numeric(12, 6), nullable=False, server_default=sa.text("0")),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("rag_fallback", sa.String(32), nullable=True),
        sa.Column("status", sa.String(28), nullable=False),
        sa.Column("error_reason", sa.Text(), nullable=True),
        sa.Column(
            "created_by",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )
    op.create_index("idx_agent_runs_created", "agent_runs", [sa.desc("created_at")])

    op.create_table(
        "publish_tasks",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "plan_id",
            sa.BigInteger(),
            sa.ForeignKey("task_plans.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "store_id",
            sa.BigInteger(),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "sku_id",
            sa.BigInteger(),
            sa.ForeignKey("products.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("base_listing_version", sa.Integer(), nullable=False),
        sa.Column("active_rule_version", sa.Integer(), nullable=False),
        sa.Column(
            "skill_versions_json",
            JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "target_channel",
            sa.String(32),
            nullable=False,
            server_default=sa.text("'shopify_catalog'"),
        ),
        sa.Column("proposed_payload_json", JSONB(), nullable=False),
        sa.Column("action_hash", sa.CHAR(64), nullable=False),
        sa.Column(
            "status",
            sa.String(24),
            nullable=False,
            server_default=sa.text("'PENDING_CONFIRM'"),
        ),
        sa.Column("reject_reason", sa.Text(), nullable=True),
        sa.Column("apply_error", sa.Text(), nullable=True),
        sa.Column(
            "reviewed_by",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint(
            "status IN ('PENDING_CONFIRM', 'APPROVED', 'REJECTED', 'EXPIRED', 'FAILED_APPLY')",
            name="ck_publish_tasks_status",
        ),
    )
    op.create_index(
        "idx_publish_tasks_status", "publish_tasks", ["status", "store_id", sa.desc("created_at")]
    )
    op.create_index("idx_publish_tasks_hash", "publish_tasks", ["action_hash"])

    op.create_table(
        "patrol_alerts",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "store_id",
            sa.BigInteger(),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "sku_id",
            sa.BigInteger(),
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("alert_type", sa.String(32), nullable=False),
        sa.Column("trigger_key", sa.String(128), nullable=False),
        sa.Column("metrics_snapshot_json", JSONB(), nullable=False),
        sa.Column(
            "plan_id",
            sa.BigInteger(),
            sa.ForeignKey("task_plans.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(24), nullable=False, server_default=sa.text("'OPEN'")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint(
            "alert_type IN ('bad_review_spike', 'pain_point_spike', 'low_roas', 'stockout_risk')",
            name="ck_patrol_alerts_type",
        ),
        sa.CheckConstraint(
            "status IN ('OPEN', 'HANDLED', 'COOLDOWN_SKIPPED')",
            name="ck_patrol_alerts_status",
        ),
    )
    op.create_index(
        "idx_patrol_alerts_sku_key",
        "patrol_alerts",
        ["sku_id", "trigger_key", sa.desc("created_at")],
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "actor_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("actor_role", sa.String(24), nullable=True),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("resource_type", sa.String(48), nullable=False),
        sa.Column("resource_id", sa.String(64), nullable=True),
        sa.Column(
            "detail_json",
            JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("ip_addr", sa.String(64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )
    op.create_index("idx_audit_logs_action_time", "audit_logs", ["action", sa.desc("created_at")])

    op.execute(_V_SKU_METRICS_SUMMARY_SQL)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS v_sku_metrics_summary")

    op.drop_table("audit_logs")
    op.drop_table("patrol_alerts")
    op.drop_table("publish_tasks")
    op.drop_table("agent_runs")
    op.drop_table("task_steps")
    op.drop_table("task_plans")
    op.drop_table("experience_drafts")
    op.drop_table("skills_registry")
    op.drop_table("compliance_rules")
    op.drop_table("kb_chunks")
    op.drop_table("kb_documents")
    op.drop_table("ads_daily_facts")
    op.drop_table("sales_daily_facts")
    op.drop_table("market_signals")
    op.drop_table("etl_quarantine")
    op.drop_table("reviews_quarantine")
    op.drop_table("reviews")
    op.drop_table("products")
    op.drop_table("etl_batches")
    op.drop_table("users")
    op.drop_table("stores")
    op.drop_table("system_meta")

    op.execute("DROP EXTENSION IF EXISTS vector")
    op.execute("DROP EXTENSION IF EXISTS pgcrypto")
