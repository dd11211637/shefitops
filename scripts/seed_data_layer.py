"""Seed Stage 1 (01 Data Layer) into PostgreSQL idempotently via ETL pipeline."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy.dialects.postgresql import insert as pg_insert  # noqa: E402

from app.core.enums import EtlDataDomain  # noqa: E402
from app.data.connectors.base import ConnectorBatch  # noqa: E402
from app.data.connectors.local_file import LocalFileConnector  # noqa: E402
from app.data.etl import run_etl_batch  # noqa: E402
from app.db.models import Store  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from scripts.prepare_data import (  # noqa: E402
    DEFAULT_DIRTY_CSV,
    PRODUCTS_CATALOG,
    RAW_DIR,
    SEEDS_DIR,
    build_market_signals,
    build_reviews_fallback_synthetic,
    build_reviews_from_csv,
    build_sales_and_ads_facts,
    write_dirty_batch_sample,
)


def seed_stores() -> dict[str, int]:
    stores_file = SEEDS_DIR / "stores_seed.json"
    rows = json.loads(stores_file.read_text(encoding="utf-8"))
    inserted = 0
    duplicates = 0
    with get_session_factory()() as db:
        for row in rows:
            stmt = (
                pg_insert(Store)
                .values(**row)
                .on_conflict_do_nothing(index_elements=["store_code"])
                .returning(Store.id)
            )
            inserted_id = db.execute(stmt).scalar_one_or_none()
            if inserted_id is None:
                duplicates += 1
            else:
                inserted += 1
        db.commit()
    return {"total_rows": len(rows), "inserted_rows": inserted, "duplicate_rows": duplicates}


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed SheFitOps 01 Data Layer")
    default_csv = RAW_DIR / "womens_ecommerce_clothing_reviews.csv"
    parser.add_argument(
        "--reviews-csv",
        type=Path,
        default=default_csv if default_csv.exists() else None,
        help="Path to Women's E-Commerce Clothing Reviews CSV",
    )
    parser.add_argument(
        "--amazon-shapewear-jsonl",
        type=Path,
        default=None,
        help="Optional Amazon Reviews 2023 shapewear JSONL slice",
    )
    parser.add_argument(
        "--fallback-synthetic",
        action="store_true",
        help="Force synthetic fallback reviews instead of public CSV",
    )
    parser.add_argument(
        "--run-dirty-sample",
        action="store_true",
        help="Also ingest data/seeds/dirty_batch_sample.csv into quarantine",
    )
    args = parser.parse_args()

    dirty_csv_path = write_dirty_batch_sample(DEFAULT_DIRTY_CSV)
    store_summary = seed_stores()

    if args.reviews_csv and args.reviews_csv.exists() and not args.fallback_synthetic:
        reviews = build_reviews_from_csv(
            args.reviews_csv, amazon_shapewear_jsonl=args.amazon_shapewear_jsonl
        )
        review_source_file = str(args.reviews_csv)
    else:
        reviews = build_reviews_fallback_synthetic()
        review_source_file = "fallback_synthetic"

    signals = build_market_signals()
    sales, ads = build_sales_and_ads_facts(days=30, seed=42)

    summary: dict[str, object] = {
        "stores": store_summary,
        "dirty_batch_csv": str(dirty_csv_path),
    }

    with get_session_factory()() as db:
        for domain, source_name, records in (
            (EtlDataDomain.PRODUCTS, "prepare_data:products", PRODUCTS_CATALOG),
            (EtlDataDomain.REVIEWS, review_source_file, reviews),
            (EtlDataDomain.PUBLIC, "prepare_data:market_signals", signals),
            (EtlDataDomain.SALES, "prepare_data:sales_daily_facts", sales),
            (EtlDataDomain.ADS, "prepare_data:ads_daily_facts", ads),
        ):
            res = run_etl_batch(
                db,
                ConnectorBatch(
                    connector_name="seed_script",
                    data_domain=domain,
                    source_file=source_name,
                    records=records,
                ),
            )
            summary[domain.value] = {
                "batch_id": res.batch_id,
                "total_rows": res.total_rows,
                "inserted_rows": res.inserted_rows,
                "duplicate_rows": res.duplicate_rows,
                "quarantined_rows": res.quarantined_rows,
                "status": res.status,
            }

        if args.run_dirty_sample:
            connector = LocalFileConnector()
            dirty_batch = connector.fetch(EtlDataDomain.REVIEWS, file_path=dirty_csv_path)
            dirty_res = run_etl_batch(db, dirty_batch, quarantine_duplicates=True)
            summary["dirty_sample"] = {
                "batch_id": dirty_res.batch_id,
                "total_rows": dirty_res.total_rows,
                "inserted_rows": dirty_res.inserted_rows,
                "duplicate_rows": dirty_res.duplicate_rows,
                "quarantined_rows": dirty_res.quarantined_rows,
                "status": dirty_res.status,
            }

    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
