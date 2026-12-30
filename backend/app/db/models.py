from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    desc,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


# ---------------------------------------------------------------------
# Global runtime metadata
# ---------------------------------------------------------------------
class SystemMeta(Base):
    __tablename__ = "system_meta"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value_text: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


# ---------------------------------------------------------------------
# Auth, RBAC & Store Isolation
# ---------------------------------------------------------------------
class Store(Base):
    __tablename__ = "stores"
    __table_args__ = (
        CheckConstraint(
            "platform IN ('shopify', 'amazon', 'walmart', 'tiktok_shop')",
            name="ck_stores_platform",
        ),
        CheckConstraint(
            "data_origin IN ('public_slice', 'synthetic_demo', 'live_api')",
            name="ck_stores_data_origin",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    store_code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    platform: Mapped[str] = mapped_column(String(32), nullable=False)
    region: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'US'"))
    currency: Mapped[str] = mapped_column(String(8), nullable=False, server_default=text("'USD'"))
    data_origin: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'synthetic_demo'")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('operator', 'admin')", name="ck_users_role"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    allowed_store_ids: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


# ---------------------------------------------------------------------
# 01 Data Layer: Master Products, ETL Batches, 3 Data Domains & Quarantine
# ---------------------------------------------------------------------
class EtlBatch(Base):
    __tablename__ = "etl_batches"
    __table_args__ = (
        CheckConstraint(
            "data_domain IN ('public', 'sales', 'ads', 'reviews', 'products')",
            name="ck_etl_batches_data_domain",
        ),
        CheckConstraint(
            "status IN ('RUNNING', 'SUCCEEDED', 'PARTIAL_SUCCEEDED', 'FAILED')",
            name="ck_etl_batches_status",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    batch_uid: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    connector_name: Mapped[str] = mapped_column(String(64), nullable=False)
    data_domain: Mapped[str] = mapped_column(String(32), nullable=False)
    source_file: Mapped[str | None] = mapped_column(String(255), nullable=True)
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    inserted_rows: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    duplicate_rows: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    quarantined_rows: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'RUNNING'")
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint(
            "category IN ('jeans', 'intimates', 'swimwear', 'shapewear')",
            name="ck_products_category",
        ),
        CheckConstraint("cost_usd >= 0", name="ck_products_cost_usd"),
        CheckConstraint("price_usd >= 0", name="ck_products_price_usd"),
        CheckConstraint("stock_qty >= 0", name="ck_products_stock_qty"),
        CheckConstraint("listing_version >= 1", name="ck_products_listing_version"),
        CheckConstraint(
            "data_origin IN ('public_slice', 'synthetic_demo', 'live_api')",
            name="ck_products_data_origin",
        ),
        Index("idx_products_store_cat", "store_id", "category"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    sku_code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    store_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("stores.id", ondelete="RESTRICT"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(24), nullable=False)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    price_usd: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    stock_qty: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    size_stock_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    fabric_spec: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    current_listing_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    listing_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    data_origin: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'synthetic_demo'")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class Review(Base):
    __tablename__ = "reviews"
    __table_args__ = (
        CheckConstraint("rating BETWEEN 1 AND 5", name="ck_reviews_rating"),
        CheckConstraint(
            "data_origin IN ('public_slice', 'synthetic_demo', 'live_api')",
            name="ck_reviews_data_origin",
        ),
        Index("idx_reviews_sku_date", "sku_id", desc("reviewed_at")),
        Index("idx_reviews_store_rating", "store_id", "rating"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    review_uid: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    review_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False, unique=True)
    store_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("stores.id", ondelete="RESTRICT"), nullable=False
    )
    sku_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    pain_tags_json: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    recommended: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    source: Mapped[str] = mapped_column(String(48), nullable=False)
    data_origin: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'public_slice'")
    )
    is_synthetic_alert: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    batch_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("etl_batches.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class ReviewQuarantine(Base):
    __tablename__ = "reviews_quarantine"
    __table_args__ = (
        Index("idx_reviews_quarantine_batch", "batch_id", "reject_reason"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    batch_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("etl_batches.id", ondelete="SET NULL"), nullable=True
    )
    raw_payload_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    reject_reason: Mapped[str] = mapped_column(String(48), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class EtlQuarantine(Base):
    __tablename__ = "etl_quarantine"
    __table_args__ = (
        Index("idx_etl_quarantine_batch", "batch_id", "data_domain", "reject_reason"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    batch_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("etl_batches.id", ondelete="SET NULL"), nullable=True
    )
    data_domain: Mapped[str] = mapped_column(String(32), nullable=False)
    raw_payload_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    reject_reason: Mapped[str] = mapped_column(String(48), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class MarketSignal(Base):
    __tablename__ = "market_signals"
    __table_args__ = (
        CheckConstraint(
            "signal_source IN ('seller_sprite', 'sif', 'x', 'reddit', 'tiktok', "
            "'google_trends', 'amazon_reviews_2023', 'kaggle_womens_reviews')",
            name="ck_market_signals_source",
        ),
        CheckConstraint(
            "category IN ('jeans', 'intimates', 'swimwear', 'shapewear')",
            name="ck_market_signals_category",
        ),
        CheckConstraint(
            "data_origin IN ('public_slice', 'synthetic_demo', 'live_api')",
            name="ck_market_signals_data_origin",
        ),
        Index("idx_market_signals_cat_date", "category", desc("observed_date")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    signal_uid: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    signal_source: Mapped[str] = mapped_column(String(32), nullable=False)
    category: Mapped[str] = mapped_column(String(24), nullable=False)
    sku_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("products.id", ondelete="SET NULL"), nullable=True
    )
    keyword_or_topic: Mapped[str] = mapped_column(String(160), nullable=False)
    metric_name: Mapped[str] = mapped_column(String(64), nullable=False)
    metric_value: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    competitor_price_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    summary_text: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    data_origin: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'synthetic_demo'")
    )
    batch_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("etl_batches.id", ondelete="SET NULL"), nullable=True
    )
    observed_date: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class SalesDailyFact(Base):
    __tablename__ = "sales_daily_facts"
    __table_args__ = (
        CheckConstraint("orders >= 0", name="ck_sales_orders"),
        CheckConstraint("units_sold >= 0", name="ck_sales_units_sold"),
        CheckConstraint("gmv_usd >= 0", name="ck_sales_gmv_usd"),
        CheckConstraint("returns >= 0", name="ck_sales_returns"),
        CheckConstraint("refund_usd >= 0", name="ck_sales_refund_usd"),
        CheckConstraint("ending_stock >= 0", name="ck_sales_ending_stock"),
        CheckConstraint(
            "data_origin IN ('public_slice', 'synthetic_demo', 'live_api')",
            name="ck_sales_data_origin",
        ),
        UniqueConstraint("store_id", "sku_id", "fact_date", name="uq_sales_store_sku_date"),
        Index("idx_sales_facts_sku_date", "sku_id", desc("fact_date")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    store_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("stores.id", ondelete="RESTRICT"), nullable=False
    )
    sku_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    fact_date: Mapped[date] = mapped_column(Date, nullable=False)
    orders: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    units_sold: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    gmv_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("0")
    )
    returns: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    refund_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("0")
    )
    ending_stock: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    data_origin: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'synthetic_demo'")
    )
    batch_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("etl_batches.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class AdsDailyFact(Base):
    __tablename__ = "ads_daily_facts"
    __table_args__ = (
        CheckConstraint(
            "ad_platform IN ('google_ads', 'meta_ads', 'tiktok_ads', 'amazon_ads')",
            name="ck_ads_platform",
        ),
        CheckConstraint("spend_usd >= 0", name="ck_ads_spend_usd"),
        CheckConstraint("impressions >= 0", name="ck_ads_impressions"),
        CheckConstraint("clicks >= 0", name="ck_ads_clicks"),
        CheckConstraint("conversions >= 0", name="ck_ads_conversions"),
        CheckConstraint("attributed_revenue_usd >= 0", name="ck_ads_attributed_revenue_usd"),
        CheckConstraint(
            "data_origin IN ('public_slice', 'synthetic_demo', 'live_api')",
            name="ck_ads_data_origin",
        ),
        UniqueConstraint(
            "store_id",
            "sku_id",
            "ad_platform",
            "campaign_id",
            "fact_date",
            name="uq_ads_store_sku_platform_campaign_date",
        ),
        Index("idx_ads_facts_sku_date", "sku_id", desc("fact_date")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    store_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("stores.id", ondelete="RESTRICT"), nullable=False
    )
    sku_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    ad_platform: Mapped[str] = mapped_column(String(24), nullable=False)
    campaign_id: Mapped[str] = mapped_column(String(64), nullable=False)
    campaign_name: Mapped[str] = mapped_column(
        String(160), nullable=False, server_default=text("''")
    )
    fact_date: Mapped[date] = mapped_column(Date, nullable=False)
    spend_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("0")
    )
    impressions: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    clicks: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    conversions: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    attributed_revenue_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("0")
    )
    data_origin: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'synthetic_demo'")
    )
    batch_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("etl_batches.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


# ---------------------------------------------------------------------
# 02 Harness Layer: KB, Chunks (pgvector), Rules, Skills, Experiences
# ---------------------------------------------------------------------
class KbDocument(Base):
    __tablename__ = "kb_documents"
    __table_args__ = (
        CheckConstraint(
            "doc_type IN ('brand', 'product', 'size_chart', 'compliance', 'experience')",
            name="ck_kb_documents_doc_type",
        ),
        CheckConstraint(
            "category IN ('all', 'jeans', 'intimates', 'swimwear', 'shapewear')",
            name="ck_kb_documents_category",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    doc_key: Mapped[str] = mapped_column(String(96), nullable=False, unique=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    doc_type: Mapped[str] = mapped_column(String(24), nullable=False)
    category: Mapped[str] = mapped_column(String(24), nullable=False, server_default=text("'all'"))
    content_md: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    updated_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class KbChunk(Base):
    __tablename__ = "kb_chunks"
    __table_args__ = (
        UniqueConstraint("doc_id", "chunk_index", name="uq_kb_chunks_doc_chunk"),
        Index("idx_kb_chunks_filter", "category", "doc_type"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    doc_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("kb_documents.id", ondelete="CASCADE"), nullable=False
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    section_path: Mapped[str | None] = mapped_column(
        String(255), nullable=True, server_default=text("''")
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    doc_type: Mapped[str] = mapped_column(String(24), nullable=False)
    category: Mapped[str] = mapped_column(String(24), nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1024), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class ComplianceRule(Base):
    __tablename__ = "compliance_rules"
    __table_args__ = (
        CheckConstraint("match_type IN ('keyword', 'regex')", name="ck_compliance_match_type"),
        CheckConstraint("severity IN ('BLOCK', 'WARN')", name="ck_compliance_severity"),
        CheckConstraint(
            "category IN ('all', 'jeans', 'intimates', 'swimwear', 'shapewear')",
            name="ck_compliance_category",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    rule_code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    pattern: Mapped[str] = mapped_column(Text, nullable=False)
    match_type: Mapped[str] = mapped_column(String(16), nullable=False)
    severity: Mapped[str] = mapped_column(String(12), nullable=False)
    category: Mapped[str] = mapped_column(String(24), nullable=False, server_default=text("'all'"))
    platform: Mapped[str] = mapped_column(String(32), nullable=False, server_default=text("'all'"))
    suggestion: Mapped[str] = mapped_column(Text, nullable=False)
    policy_ref: Mapped[str | None] = mapped_column(
        String(255), nullable=True, server_default=text("''")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    updated_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class SkillRegistry(Base):
    __tablename__ = "skills_registry"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    skill_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    owner_agent: Mapped[str] = mapped_column(String(64), nullable=False)
    file_path: Mapped[str] = mapped_column(String(255), nullable=False)
    content_sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class ExperienceDraft(Base):
    __tablename__ = "experience_drafts"
    __table_args__ = (
        CheckConstraint(
            "source_type IN ('approval_reject', 'manual_fix', 'conflict_resolution', "
            "'patrol_note')",
            name="ck_experience_source_type",
        ),
        CheckConstraint(
            "category IN ('all', 'jeans', 'intimates', 'swimwear', 'shapewear')",
            name="ck_experience_category",
        ),
        CheckConstraint(
            "target_bucket IN ('kb_experience', 'compliance_rule', 'skill_note')",
            name="ck_experience_target_bucket",
        ),
        CheckConstraint(
            "status IN ('DRAFT', 'PROMOTED', 'DISCARDED')",
            name="ck_experience_status",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_ref_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    category: Mapped[str] = mapped_column(String(24), nullable=False, server_default=text("'all'"))
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    trigger_context: Mapped[str] = mapped_column(Text, nullable=False)
    proposed_rule_or_note: Mapped[str] = mapped_column(Text, nullable=False)
    target_bucket: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'DRAFT'"))
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    promoted_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    promoted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# ---------------------------------------------------------------------
# 03 Agent Layer: Task Plans, Steps, Runs, Approvals, Patrol & Audits
# ---------------------------------------------------------------------
class TaskPlan(Base):
    __tablename__ = "task_plans"
    __table_args__ = (
        CheckConstraint(
            "plan_mode IN ('new_launch', 'patrol_partial')",
            name="ck_task_plans_plan_mode",
        ),
        CheckConstraint(
            "trigger_source IN ('manual', 'patrol', 'eval')",
            name="ck_task_plans_trigger_source",
        ),
        CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'AWAITING_APPROVAL', 'COMPLETED', "
            "'PARTIAL_PAUSED', 'NEEDS_HUMAN', 'FAILED')",
            name="ck_task_plans_status",
        ),
        Index("idx_task_plans_store_status", "store_id", "status", desc("created_at")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    task_uid: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    thread_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    store_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("stores.id", ondelete="RESTRICT"), nullable=False
    )
    sku_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    plan_mode: Mapped[str] = mapped_column(String(24), nullable=False)
    trigger_source: Mapped[str] = mapped_column(String(24), nullable=False)
    goal_text: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(28), nullable=False, server_default=text("'PENDING'")
    )
    conflict_report_json: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    final_summary_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    total_prompt_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    total_completion_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    total_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, server_default=text("0")
    )
    total_latency_ms: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class TaskStep(Base):
    __tablename__ = "task_steps"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'RETRYING', 'SUCCEEDED', 'FAILED', "
            "'NEEDS_HUMAN', 'PAUSED_BY_DEPENDENCY', 'SKIPPED')",
            name="ck_task_steps_status",
        ),
        UniqueConstraint("plan_id", "step_key", name="uq_task_steps_plan_step"),
        Index("idx_task_steps_plan", "plan_id", "status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    plan_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("task_plans.id", ondelete="CASCADE"), nullable=False
    )
    step_key: Mapped[str] = mapped_column(String(48), nullable=False)
    agent_name: Mapped[str] = mapped_column(String(64), nullable=False)
    skill_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    skill_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    depends_on_json: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    status: Mapped[str] = mapped_column(
        String(28), nullable=False, server_default=text("'PENDING'")
    )
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    completion_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, server_default=text("0")
    )
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    input_ref_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    tool_calls_json: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    first_attempt_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    output_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    validation_history_json: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    error_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentRun(Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        Index("idx_agent_runs_created", desc("created_at")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    plan_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("task_plans.id", ondelete="SET NULL"), nullable=True
    )
    step_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("task_steps.id", ondelete="SET NULL"), nullable=True
    )
    store_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("stores.id", ondelete="SET NULL"), nullable=True
    )
    sku_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("products.id", ondelete="SET NULL"), nullable=True
    )
    run_scope: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'sub_agent'")
    )
    model: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    completion_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, server_default=text("0")
    )
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    rag_fallback: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(28), nullable=False)
    error_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class PublishTask(Base):
    __tablename__ = "publish_tasks"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING_CONFIRM', 'APPROVED', 'REJECTED', 'EXPIRED', 'FAILED_APPLY')",
            name="ck_publish_tasks_status",
        ),
        Index("idx_publish_tasks_status", "status", "store_id", desc("created_at")),
        Index("idx_publish_tasks_hash", "action_hash"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    plan_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("task_plans.id", ondelete="RESTRICT"), nullable=False
    )
    store_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("stores.id", ondelete="RESTRICT"), nullable=False
    )
    sku_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    base_listing_version: Mapped[int] = mapped_column(Integer, nullable=False)
    active_rule_version: Mapped[int] = mapped_column(Integer, nullable=False)
    skill_versions_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    target_channel: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'shopify_catalog'")
    )
    proposed_payload_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    action_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'PENDING_CONFIRM'")
    )
    reject_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    apply_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class PatrolAlert(Base):
    __tablename__ = "patrol_alerts"
    __table_args__ = (
        CheckConstraint(
            "alert_type IN ('bad_review_spike', 'pain_point_spike', 'low_roas', 'stockout_risk')",
            name="ck_patrol_alerts_type",
        ),
        CheckConstraint(
            "status IN ('OPEN', 'HANDLED', 'COOLDOWN_SKIPPED')",
            name="ck_patrol_alerts_status",
        ),
        Index("idx_patrol_alerts_sku_key", "sku_id", "trigger_key", desc("created_at")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    store_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("stores.id", ondelete="RESTRICT"), nullable=False
    )
    sku_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    alert_type: Mapped[str] = mapped_column(String(32), nullable=False)
    trigger_key: Mapped[str] = mapped_column(String(128), nullable=False)
    metrics_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    plan_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("task_plans.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default=text("'OPEN'"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("idx_audit_logs_action_time", "action", desc("created_at")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_role: Mapped[str | None] = mapped_column(String(24), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(48), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    detail_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    ip_addr: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
