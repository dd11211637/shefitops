"""Live public market intelligence connectors (01 Data Layer).

All connectors implement ``BaseDataConnector`` and emit standardized
``market_signals`` records tagged with ``data_origin='live_api'``:

1. ``ShopifyCompetitorConnector`` — pulls live product titles, USD pricing, and
   size ranges from public US DTC women's apparel Shopify stores (Popilush, Knix,
   Good American, Andie Swim, or any user-supplied Shopify store domain).
2. ``GoogleSuggestConnector`` — pulls live US shopper autocomplete search demand
   for core women's apparel keywords across all 4 categories.
3. ``GoogleNewsRssConnector`` — pulls recent US apparel/fashion trend headlines
   from Google News RSS.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.enums import DataOrigin, EtlDataDomain
from app.data.connectors.base import BaseDataConnector, ConnectorBatch
from app.db.models import EtlBatch, MarketSignal

logger = logging.getLogger(__name__)

_UA = "SheFitOpsResearchBot/1.0 (+https://github.com/shefitops)"
_HTML_TAG_RE = re.compile(r"<[^>]+>")

# Verified public Shopify US DTC women's apparel benchmarks per category
DEFAULT_SHOPIFY_BENCHMARKS: dict[str, tuple[str, str]] = {
    "shapewear": ("Popilush", "https://www.popilush.com"),
    "intimates": ("Knix", "https://knix.com"),
    "jeans": ("Good American", "https://www.goodamerican.com"),
    "swimwear": ("Andie Swim", "https://andieswim.com"),
}

DEFAULT_SEARCH_SEEDS: dict[str, list[str]] = {
    "shapewear": ["seamless shapewear", "shapewear no roll down"],
    "intimates": ["wireless push up bra", "seamless comfort bra"],
    "jeans": ["no gap jeans women", "curvy high waist jeans"],
    "swimwear": ["tummy control swimsuit", "non see through swimsuit"],
}

DEFAULT_NEWS_QUERIES: dict[str, str] = {
    "shapewear": "women shapewear trend US",
    "intimates": "wireless bra intimates trend US",
    "jeans": "women denim jeans trend US",
    "swimwear": "women swimwear trend US",
}


def _make_uid(prefix: str, key: str) -> str:
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]
    return f"{prefix}_{digest}"


def _fetch_text(url: str, timeout: int = 10) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


class ShopifyCompetitorConnector(BaseDataConnector):
    """Fetches public product & pricing benchmarks from Shopify DTC stores."""

    name = "shopify_competitor_public"

    def fetch(
        self,
        data_domain: EtlDataDomain = EtlDataDomain.PUBLIC,
        **kwargs: Any,
    ) -> ConnectorBatch:
        categories: list[str] = kwargs.get("categories") or list(DEFAULT_SHOPIFY_BENCHMARKS.keys())
        per_store_limit: int = int(kwargs.get("limit_per_store", 4))
        custom_domain: str | None = kwargs.get("custom_shopify_domain")
        custom_category: str = kwargs.get("custom_category", "shapewear")

        targets: list[tuple[str, str, str]] = []
        if custom_domain:
            cleaned = custom_domain.strip().rstrip("/")
            if not cleaned.startswith("http"):
                cleaned = f"https://{cleaned}"
            brand = urllib.parse.urlparse(cleaned).netloc.replace("www.", "")
            targets.append((custom_category, brand, cleaned))
        else:
            for cat in categories:
                if cat in DEFAULT_SHOPIFY_BENCHMARKS:
                    brand, base_url = DEFAULT_SHOPIFY_BENCHMARKS[cat]
                    targets.append((cat, brand, base_url))

        records: list[dict[str, Any]] = []
        today = date.today()
        for cat, brand, base_url in targets:
            url = f"{base_url}/products.json?limit={per_store_limit}"
            try:
                raw = _fetch_text(url, timeout=10)
                products = json.loads(raw).get("products", [])
                for prod in products[:per_store_limit]:
                    title = str(prod.get("title") or "").strip()
                    handle = str(prod.get("handle") or "").strip()
                    if not title:
                        continue
                    variants = prod.get("variants") or []
                    prices: list[Decimal] = []
                    sizes: list[str] = []
                    for v in variants:
                        p_raw = v.get("price")
                        if p_raw is not None:
                            try:
                                prices.append(Decimal(str(p_raw)))
                            except InvalidOperation:
                                pass
                        opt = v.get("option1") or v.get("title")
                        if opt and str(opt) not in sizes and len(sizes) < 8:
                            sizes.append(str(opt))
                    price_val = min(prices) if prices else None
                    prod_url = f"{base_url}/products/{handle}" if handle else base_url
                    summary = (
                        f"竞品 {brand} 实时在售：{title}"
                        + (f"，售价 ${price_val}" if price_val is not None else "")
                        + (f"，可选规格/尺码：{', '.join(sizes[:6])}" if sizes else "")
                    )
                    uid_key = f"{brand}:{handle or title}:{today}"
                    records.append(
                        {
                            "signal_uid": _make_uid("live_dtc", uid_key),
                            "signal_source": "seller_sprite",
                            "category": cat,
                            "sku_id": None,
                            "keyword_or_topic": f"[{brand}] {title}"[:160],
                            "metric_name": "dtc_competitor_price_usd",
                            "metric_value": price_val,
                            "competitor_price_usd": price_val,
                            "summary_text": summary[:1000],
                            "source_url": prod_url[:500],
                            "data_origin": DataOrigin.LIVE_API.value,
                            "observed_date": today,
                        }
                    )
            except Exception as exc:
                logger.warning("Shopify competitor fetch failed for %s (%s): %s", brand, url, exc)

        return ConnectorBatch(
            connector_name=self.name,
            data_domain=data_domain,
            source_file=None,
            records=records,
        )


class GoogleSuggestConnector(BaseDataConnector):
    """Fetches real-time US shopper autocomplete search queries from Google Suggest."""

    name = "google_suggest_public"

    def fetch(
        self,
        data_domain: EtlDataDomain = EtlDataDomain.PUBLIC,
        **kwargs: Any,
    ) -> ConnectorBatch:
        categories: list[str] = kwargs.get("categories") or list(DEFAULT_SEARCH_SEEDS.keys())
        records: list[dict[str, Any]] = []
        today = date.today()

        for cat in categories:
            for seed in DEFAULT_SEARCH_SEEDS.get(cat, []):
                q = urllib.parse.quote_plus(seed)
                url = f"https://suggestqueries.google.com/complete/search?client=firefox&q={q}"
                try:
                    raw = _fetch_text(url, timeout=8)
                    parsed = json.loads(raw)
                    suggestions = parsed[1] if isinstance(parsed, list) and len(parsed) > 1 else []
                    top_terms = [str(s) for s in suggestions[:6]]
                    if not top_terms:
                        continue
                    summary = (
                        f"Google 美国站实时搜索联想词（核心词「{seed}」）："
                        + "、".join(top_terms)
                    )
                    records.append(
                        {
                            "signal_uid": _make_uid("live_gsug", f"{cat}:{seed}:{today}"),
                            "signal_source": "google_trends",
                            "category": cat,
                            "sku_id": None,
                            "keyword_or_topic": f"搜索热词: {seed}"[:160],
                            "metric_name": "google_suggest_count",
                            "metric_value": Decimal(len(top_terms)),
                            "competitor_price_usd": None,
                            "summary_text": summary,
                            "source_url": f"https://www.google.com/search?q={q}",
                            "data_origin": DataOrigin.LIVE_API.value,
                            "observed_date": today,
                        }
                    )
                except Exception as exc:
                    logger.warning("Google Suggest fetch failed for '%s': %s", seed, exc)

        return ConnectorBatch(
            connector_name=self.name,
            data_domain=data_domain,
            source_file=None,
            records=records,
        )


class GoogleNewsRssConnector(BaseDataConnector):
    """Fetches recent US women's apparel & fashion market headlines via Google News RSS."""

    name = "google_news_rss_public"

    def fetch(
        self,
        data_domain: EtlDataDomain = EtlDataDomain.PUBLIC,
        **kwargs: Any,
    ) -> ConnectorBatch:
        categories: list[str] = kwargs.get("categories") or list(DEFAULT_NEWS_QUERIES.keys())
        per_cat_limit: int = int(kwargs.get("limit_per_cat", 2))
        records: list[dict[str, Any]] = []
        today = date.today()

        for cat in categories:
            query_text = DEFAULT_NEWS_QUERIES.get(cat)
            if not query_text:
                continue
            q = urllib.parse.quote_plus(query_text)
            url = f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
            try:
                xml_text = _fetch_text(url, timeout=10)
                root = ET.fromstring(xml_text)
                items = root.findall(".//item")[:per_cat_limit]
                for idx, item in enumerate(items, start=1):
                    title = (item.findtext("title") or "").strip()
                    link = (item.findtext("link") or "").strip()
                    pub_date = (item.findtext("pubDate") or "").strip()
                    if not title:
                        continue
                    clean_title = _HTML_TAG_RE.sub("", title)
                    when = pub_date or today.isoformat()
                    records.append(
                        {
                            "signal_uid": _make_uid("live_news", f"{cat}:{clean_title}:{today}"),
                            "signal_source": "google_trends",
                            "category": cat,
                            "sku_id": None,
                            "keyword_or_topic": f"欧美行业动态: {clean_title}"[:160],
                            "metric_name": "us_fashion_news_rank",
                            "metric_value": Decimal(idx),
                            "competitor_price_usd": None,
                            "summary_text": f"欧美市场资讯（{when}）：{clean_title}",
                            "source_url": link[:500] if link else None,
                            "data_origin": DataOrigin.LIVE_API.value,
                            "observed_date": today,
                        }
                    )
            except Exception as exc:
                logger.warning("Google News RSS fetch failed for '%s': %s", cat, exc)

        return ConnectorBatch(
            connector_name=self.name,
            data_domain=data_domain,
            source_file=None,
            records=records,
        )


def sync_public_market_signals(
    db: Session,
    *,
    sources: list[str] | None = None,
    categories: list[str] | None = None,
    custom_shopify_domain: str | None = None,
    custom_category: str = "shapewear",
) -> dict[str, Any]:
    """Run selected live public connectors and idempotently persist to ``market_signals``."""
    started = time.perf_counter()
    selected = set(sources or ["shopify_competitor", "google_suggest", "google_news"])
    target_cats = categories or ["shapewear", "intimates", "jeans", "swimwear"]

    batches: list[ConnectorBatch] = []
    if "shopify_competitor" in selected:
        batches.append(
            ShopifyCompetitorConnector().fetch(
                EtlDataDomain.PUBLIC,
                categories=target_cats,
                custom_shopify_domain=custom_shopify_domain,
                custom_category=custom_category,
            )
        )
    if "google_suggest" in selected:
        batches.append(GoogleSuggestConnector().fetch(EtlDataDomain.PUBLIC, categories=target_cats))
    if "google_news" in selected:
        batches.append(GoogleNewsRssConnector().fetch(EtlDataDomain.PUBLIC, categories=target_cats))

    total_fetched = sum(len(b.records) for b in batches)
    inserted = 0
    duplicates = 0
    by_connector: dict[str, int] = {}

    for batch in batches:
        by_connector[batch.connector_name] = len(batch.records)
        for rec in batch.records:
            stmt = (
                pg_insert(MarketSignal)
                .values(**rec)
                .on_conflict_do_nothing(index_elements=["signal_uid"])
                .returning(MarketSignal.id)
            )
            res = db.execute(stmt).scalar_one_or_none()
            if res is None:
                duplicates += 1
            else:
                inserted += 1

    duration_ms = int((time.perf_counter() - started) * 1000)
    batch_row = EtlBatch(
        batch_uid=f"pub_{uuid.uuid4().hex[:14]}",
        connector_name="public_intel_sync",
        data_domain=EtlDataDomain.PUBLIC.value,
        source_file=custom_shopify_domain or "live_public_feeds",
        total_rows=total_fetched,
        inserted_rows=inserted,
        duplicate_rows=duplicates,
        quarantined_rows=0,
        status="SUCCEEDED" if total_fetched > 0 else "PARTIAL",
        duration_ms=duration_ms,
        finished_at=datetime.now(UTC),
    )
    db.add(batch_row)
    db.flush()

    return {
        "batch_uid": batch_row.batch_uid,
        "fetched": total_fetched,
        "inserted": inserted,
        "duplicates": duplicates,
        "by_connector": by_connector,
        "duration_ms": duration_ms,
    }
