"""Prepare deterministic Stage 1 datasets (products, reviews, signals, sales, ads, dirty CSV)."""

from __future__ import annotations

import argparse
import csv
from datetime import UTC, date, datetime, timedelta
import json
from pathlib import Path
import random
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SEEDS_DIR = REPO_ROOT / "data" / "seeds"
RAW_DIR = REPO_ROOT / "data" / "raw"
DEFAULT_DIRTY_CSV = SEEDS_DIR / "dirty_batch_sample.csv"

PRODUCTS_CATALOG: list[dict[str, Any]] = [
    # ---- Shapewear (3 SKUs) ----
    {
        "sku_code": "SW-SHAPE-001",
        "store_code": "shopify_us",
        "title": "SculptCore High-Waist Seamless Bodysuit Shaper",
        "category": "shapewear",
        "cost_usd": "14.50",
        "price_usd": "54.00",
        "stock_qty": 28,
        "size_stock_json": {"XS": 8, "S": 10, "M": 3, "L": 2, "XL": 5},
        "fabric_spec": "76% Nylon, 24% Elastane; double-layer core panel; silicone grip hem",
        "current_listing_json": {
            "title": "SculptCore High-Waist Seamless Bodysuit Shaper",
            "bullets": [
                "Targeted tummy smoothing for everyday outfits",
                "Breathable gusset with snap closure",
                "Seamless edges under fitted dresses",
            ],
            "fit_stance": "true_to_size",
        },
        "data_origin": "synthetic_demo",
    },
    {
        "sku_code": "SW-SHAPE-002",
        "store_code": "amazon_us",
        "title": "AirSmooth Mid-Thigh Anti-Chafe Shaping Shorts",
        "category": "shapewear",
        "cost_usd": "11.20",
        "price_usd": "39.00",
        "stock_qty": 165,
        "size_stock_json": {"XS": 25, "S": 40, "M": 45, "L": 35, "XL": 20},
        "fabric_spec": "78% Recycled Nylon, 22% Spandex; laser-cut leg openings",
        "current_listing_json": {"title": "AirSmooth Mid-Thigh Anti-Chafe Shaping Shorts"},
        "data_origin": "synthetic_demo",
    },
    {
        "sku_code": "SW-SHAPE-003",
        "store_code": "shopify_us",
        "title": "CloudSculpt Open-Bust Full Slip Dress Shaper",
        "category": "shapewear",
        "cost_usd": "15.80",
        "price_usd": "58.00",
        "stock_qty": 110,
        "size_stock_json": {"XS": 18, "S": 28, "M": 26, "L": 22, "XL": 16},
        "fabric_spec": "74% Polyamide, 26% Elastane; adjustable straps",
        "current_listing_json": {"title": "CloudSculpt Open-Bust Full Slip Dress Shaper"},
        "data_origin": "synthetic_demo",
    },
    # ---- Swimwear (3 SKUs) ----
    {
        "sku_code": "SW-SWIM-001",
        "store_code": "shopify_us",
        "title": "Solana Ruched High-Rise One-Piece Swimsuit",
        "category": "swimwear",
        "cost_usd": "13.00",
        "price_usd": "56.00",
        "stock_qty": 140,
        "size_stock_json": {"XS": 20, "S": 35, "M": 40, "L": 30, "XL": 15},
        "fabric_spec": "82% Recycled Nylon, 18% Elastane; UPF 50+; full front lining",
        "current_listing_json": {"title": "Solana Ruched High-Rise One-Piece Swimsuit"},
        "data_origin": "synthetic_demo",
    },
    {
        "sku_code": "SW-SWIM-002",
        "store_code": "amazon_us",
        "title": "Riviera Ribbed Triangle Bikini Set",
        "category": "swimwear",
        "cost_usd": "10.50",
        "price_usd": "44.00",
        "stock_qty": 95,
        "size_stock_json": {"XS": 15, "S": 25, "M": 25, "L": 20, "XL": 10},
        "fabric_spec": "85% Nylon, 15% Spandex ribbed knit; removable soft cups",
        "current_listing_json": {"title": "Riviera Ribbed Triangle Bikini Set"},
        "data_origin": "synthetic_demo",
    },
    {
        "sku_code": "SW-SWIM-003",
        "store_code": "shopify_us",
        "title": "Marina Square-Neck Tankini Swim Top",
        "category": "swimwear",
        "cost_usd": "11.80",
        "price_usd": "48.00",
        "stock_qty": 130,
        "size_stock_json": {"XS": 20, "S": 30, "M": 35, "L": 28, "XL": 17},
        "fabric_spec": "80% Polyamide, 20% Elastane; chlorine-resistant",
        "current_listing_json": {"title": "Marina Square-Neck Tankini Swim Top"},
        "data_origin": "synthetic_demo",
    },
    # ---- Jeans (4 SKUs) ----
    {
        "sku_code": "SW-JEANS-001",
        "store_code": "shopify_us",
        "title": "CurveFit High-Rise Straight Leg Stretch Jeans",
        "category": "jeans",
        "cost_usd": "18.50",
        "price_usd": "78.00",
        "stock_qty": 190,
        "size_stock_json": {"24": 25, "26": 40, "28": 50, "30": 45, "32": 30},
        "fabric_spec": "79% Cotton, 19% Polyester, 2% Elastane; 11oz comfort stretch denim",
        "current_listing_json": {"title": "CurveFit High-Rise Straight Leg Stretch Jeans"},
        "data_origin": "synthetic_demo",
    },
    {
        "sku_code": "SW-JEANS-002",
        "store_code": "amazon_us",
        "title": "ContourWaist Wide-Leg Vintage Wash Jeans",
        "category": "jeans",
        "cost_usd": "19.20",
        "price_usd": "82.00",
        "stock_qty": 150,
        "size_stock_json": {"24": 20, "26": 35, "28": 40, "30": 35, "32": 20},
        "fabric_spec": "92% Cotton, 6% Elasterell-P, 2% Elastane; 31-inch inseam",
        "current_listing_json": {"title": "ContourWaist Wide-Leg Vintage Wash Jeans"},
        "data_origin": "synthetic_demo",
    },
    {
        "sku_code": "SW-JEANS-003",
        "store_code": "shopify_us",
        "title": "FlexAnkle Mid-Rise Sculpting Skinny Jeans",
        "category": "jeans",
        "cost_usd": "16.80",
        "price_usd": "68.00",
        "stock_qty": 120,
        "size_stock_json": {"24": 18, "26": 28, "28": 32, "30": 26, "32": 16},
        "fabric_spec": "74% Cotton, 24% Modal, 2% Elastane; 27-inch ankle inseam",
        "current_listing_json": {"title": "FlexAnkle Mid-Rise Sculpting Skinny Jeans"},
        "data_origin": "synthetic_demo",
    },
    {
        "sku_code": "SW-JEANS-004",
        "store_code": "amazon_us",
        "title": "StudioFlare High-Waist Bootcut Denim",
        "category": "jeans",
        "cost_usd": "18.90",
        "price_usd": "76.00",
        "stock_qty": 135,
        "size_stock_json": {"24": 20, "26": 30, "28": 35, "30": 30, "32": 20},
        "fabric_spec": "85% Cotton, 13% Polyester, 2% Spandex; contour waistband",
        "current_listing_json": {"title": "StudioFlare High-Waist Bootcut Denim"},
        "data_origin": "synthetic_demo",
    },
    # ---- Intimates (4 SKUs) ----
    {
        "sku_code": "SW-INTIM-001",
        "store_code": "shopify_us",
        "title": "FeatherLift Wireless Everyday T-Shirt Bra",
        "category": "intimates",
        "cost_usd": "9.80",
        "price_usd": "42.00",
        "stock_qty": 210,
        "size_stock_json": {"32B": 35, "34C": 55, "36C": 55, "36D": 40, "38D": 25},
        "fabric_spec": "75% Nylon, 25% Elastane; brushed microfiber; 4-row hook-and-eye",
        "current_listing_json": {"title": "FeatherLift Wireless Everyday T-Shirt Bra"},
        "data_origin": "synthetic_demo",
    },
    {
        "sku_code": "SW-INTIM-002",
        "store_code": "amazon_us",
        "title": "SoftLace Full-Coverage Minimizer Underwire Bra",
        "category": "intimates",
        "cost_usd": "10.60",
        "price_usd": "46.00",
        "stock_qty": 145,
        "size_stock_json": {"32C": 25, "34D": 40, "36D": 40, "38DD": 25, "40DD": 15},
        "fabric_spec": "80% Polyamide, 20% Elastane; cushioned underwire; wide straps",
        "current_listing_json": {"title": "SoftLace Full-Coverage Minimizer Underwire Bra"},
        "data_origin": "synthetic_demo",
    },
    {
        "sku_code": "SW-INTIM-003",
        "store_code": "shopify_us",
        "title": "SecondSkin No-Show Modal Hipster Briefs 3-Pack",
        "category": "intimates",
        "cost_usd": "7.20",
        "price_usd": "32.00",
        "stock_qty": 260,
        "size_stock_json": {"XS": 40, "S": 65, "M": 70, "L": 55, "XL": 30},
        "fabric_spec": "90% Micro Modal, 10% Elastane; 100% cotton gusset",
        "current_listing_json": {"title": "SecondSkin No-Show Modal Hipster Briefs 3-Pack"},
        "data_origin": "synthetic_demo",
    },
    {
        "sku_code": "SW-INTIM-004",
        "store_code": "amazon_us",
        "title": "CloudBralette Seamless Lounge Scoop Bralette",
        "category": "intimates",
        "cost_usd": "8.10",
        "price_usd": "34.00",
        "stock_qty": 175,
        "size_stock_json": {"XS": 30, "S": 45, "M": 45, "L": 35, "XL": 20},
        "fabric_spec": "84% Nylon, 16% Spandex; removable molded pads",
        "current_listing_json": {"title": "CloudBralette Seamless Lounge Scoop Bralette"},
        "data_origin": "synthetic_demo",
    },
]

_SCENARIO_A_ALERT_REVIEWS: list[tuple[int, str, str, int]] = [
    (
        1,
        "Rolls down every time I sit",
        "The top waistband keeps rolling down within 10 minutes and digs in hard at the ribs. "
        "Definitely runs small—wish I had sized up.",
        1,
    ),
    (
        2,
        "Severe roll down and pinching",
        "Really wanted to love this bodysuit but it rolls down constantly and causes a painful "
        "pinch around the waist. Way too tight in size M.",
        1,
    ),
    (
        2,
        "Won't stay up at the waist",
        "Cute fabric, smooth finish, but the waist edge won't stay up and slides down when "
        "walking. Leaves red marks after an hour.",
        2,
    ),
    (
        1,
        "Too tight and hard to get on",
        "Runs small! I ordered my usual L and couldn't pull up past my hips without feeling "
        "suffocating. Also rolls down when bending.",
        2,
    ),
    (
        2,
        "Rolling waistband ruined my outfit",
        "The silicone strip doesn't hold and the top rolls down under my dress. Feels hot and "
        "sweaty after two hours.",
        3,
    ),
    (
        1,
        "Pinches ribs and rolls",
        "Digs in under the bust and keeps rolling down. Returning because M is sold out in "
        "exchange sizes anyway.",
        4,
    ),
    (
        3,
        "Good smoothing but edges roll",
        "Nice compression around the lower belly, however the upper hem still starts rolling "
        "whenever I sit at my desk.",
        4,
    ),
    (
        2,
        "Runs small and leaves marks",
        "Too tight around the thighs and waist, digs in and leaves marks. Recommend to size up "
        "one full size.",
        5,
    ),
    (
        1,
        "Keeps sliding down all day",
        "Slides down and rolls down repeatedly. Hard to get on and pinch marks on my sides.",
        6,
    ),
    (
        5,
        "Great once I sized up",
        "Sized up from M to L and the smoothing is comfortable for a full wedding evening.",
        3,
    ),
    (
        4,
        "Nice fabric, snug fit",
        "Soft seamless material and zero visible panty lines. Snug fit so check the size chart.",
        5,
    ),
]

_SCENARIO_B_SWIM002_REVIEWS: list[tuple[int, str, str, int]] = [
    (
        2,
        "Slightly sheer when wet",
        "Love the ribbed texture, but the light cream color turns a bit see-through after "
        "swimming and the pads shift.",
        4,
    ),
    (
        4,
        "Cute bikini top",
        "Nice ribbed knit and comfortable tie straps for lounging by the pool.",
        11,
    ),
    (
        3,
        "Runs a little small",
        "Bottoms ride up slightly and the top runs small in the bust—consider sizing up.",
        18,
    ),
]

_PRIORITY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "jeans": ("waist", "gap", "stretch", "small", "tight", "sizing", "long", "short", "stiff"),
    "intimates": ("cup", "band", "strap", "wire", "itch", "fit", "small", "tight", "support"),
    "swimwear": ("sheer", "see-through", "pad", "coverage", "ride up", "small", "tight", "fade"),
    "shapewear": ("smooth", "tight", "compression", "bodysuit", "roll", "pinch", "digs", "small"),
}

_FALLBACK_SYNTHETIC_REVIEWS: dict[str, list[tuple[int, str, str]]] = {
    "jeans": [
        (2, "Back waist gap", "Great hip fit but huge waist gap in the back when sitting down."),
        (2, "Runs small in waist", "Couldn't zip my normal size 28, runs small and feels rigid."),
        (5, "Flattering straight leg", "Soft stretch denim, true to size and holds shape all day."),
        (3, "Too long for petite", "Nice wash but the inseam is too long and drags on sneakers."),
        (4, "Comfortable stretch", "Minimal waist gap and comfortable fabric for daily wear."),
    ],
    "intimates": [
        (2, "Band digs in", "The band is too tight around the ribcage and the wire is uncomfortable."),
        (2, "Straps keep slipping", "Cup fit is okay but the strap falls down with almost no support."),
        (5, "Soft wireless comfort", "Feels like a second skin under t-shirts with zero gapping."),
        (3, "Scratchy lace trim", "Pretty style but the lace feels itchy near the clasp."),
        (4, "True to size bra", "Good everyday lift and smooth cups under thin knits."),
    ],
    "swimwear": [
        (2, "See-through lining", "Cute color dry, but thin lining turns sheer when wet and pads bunch."),
        (2, "Rides up in back", "No coverage in the rear, rides up immediately in the pool."),
        (5, "Supportive one-piece", "Flattering ruching, UPF fabric feels thick and not see-through."),
        (3, "Torso runs short", "Runs small for long torsos, recommend sizing up one size."),
        (4, "Great vacation suit", "Holds up well in saltwater with no color fade so far."),
    ],
    "shapewear": [
        (2, "Rolls down at waist", "Compression feels okay but the top rolls down and pinches ribs."),
        (3, "Runs small", "Hard to get on in my usual size, had to size up for comfort."),
        (5, "Invisible under dress", "Smooth seamless finish with breathable gusset and zero roll."),
        (2, "Hot fabric", "Traps heat and feels sweaty after a couple hours indoors."),
        (4, "Smooths nicely", "Light everyday smoothing without visible lines under silk."),
    ],
}


def _anchor_utc() -> datetime:
    today = date.today()
    return datetime(today.year, today.month, today.day, 12, 0, 0, tzinfo=UTC)


def build_reviews_from_csv(
    csv_path: Path,
    *,
    amazon_shapewear_jsonl: Path | None = None,
    seed: int = 42,
) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    anchor = _anchor_utc()

    buckets: dict[str, list[dict[str, Any]]] = {
        "jeans": [],
        "intimates": [],
        "swimwear": [],
        "shapewear": [],
    }

    with csv_path.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            body = str(row.get("review_text") or row.get("Review Text") or "").strip()
            if len(body) < 15:
                continue
            class_name = str(row.get("class_name") or row.get("Class Name") or "").strip().lower()
            dept_name = (
                str(row.get("department_name") or row.get("Department Name") or "").strip().lower()
            )
            rating_raw = row.get("rating") or row.get("Rating")
            try:
                rating = int(float(str(rating_raw)))
            except (ValueError, TypeError):
                continue
            if rating < 1 or rating > 5:
                continue

            item = {
                "source_review_id": f"kag_{row.get('row_id') or row.get('Clothing ID') or rng.randint(1, 999999)}",
                "rating": rating,
                "title": str(row.get("title") or row.get("Title") or "").strip() or None,
                "body": body,
                "recommended": str(row.get("recommended_ind") or row.get("Recommended IND") or "1")
                == "1",
                "source": "kaggle_womens_reviews",
                "data_origin": "public_slice",
            }
            if class_name == "jeans":
                buckets["jeans"].append(item)
            elif class_name == "intimates" or dept_name == "intimate":
                if any(
                    kw in body.lower()
                    for kw in ("smooth", "tight", "compression", "bodysuit", "shaper", "tummy")
                ):
                    buckets["shapewear"].append(item)
                else:
                    buckets["intimates"].append(item)
            elif class_name == "swim":
                buckets["swimwear"].append(item)
            elif class_name == "layering" and any(
                kw in body.lower() for kw in ("smooth", "tight", "compression", "bodysuit")
            ):
                buckets["shapewear"].append(item)

    if amazon_shapewear_jsonl and amazon_shapewear_jsonl.exists():
        with amazon_shapewear_jsonl.open("r", encoding="utf-8", errors="replace") as fh:
            for idx, line in enumerate(fh):
                if idx >= 80:
                    break
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                body = str(obj.get("text") or obj.get("reviewText") or "").strip()
                if len(body) < 15:
                    continue
                rating = int(float(obj.get("rating") or obj.get("overall") or 4))
                buckets["shapewear"].insert(
                    0,
                    {
                        "source_review_id": f"amz23_{idx}",
                        "rating": max(1, min(5, rating)),
                        "title": str(obj.get("title") or "").strip() or None,
                        "body": body,
                        "recommended": rating >= 4,
                        "source": "amazon_reviews_2023",
                        "data_origin": "public_slice",
                    },
                )

    def _select_prioritized(items: list[dict[str, Any]], cat: str, count: int) -> list[dict[str, Any]]:
        kws = _PRIORITY_KEYWORDS[cat]
        priority = [it for it in items if any(kw in it["body"].lower() for kw in kws)]
        others = [it for it in items if it not in priority]
        # Keep balanced mix of low-star (<=3) and high-star (4-5)
        low = [it for it in priority if it["rating"] <= 3] + [
            it for it in others if it["rating"] <= 3
        ]
        high = [it for it in priority if it["rating"] >= 4] + [
            it for it in others if it["rating"] >= 4
        ]
        target_low = min(len(low), int(count * 0.4))
        target_high = min(len(high), count - target_low)
        chosen = low[:target_low] + high[:target_high]
        if len(chosen) < count:
            remaining = [it for it in items if it not in chosen]
            chosen.extend(remaining[: count - len(chosen)])
        return chosen[:count]

    skus_by_cat: dict[str, list[str]] = {
        "jeans": ["SW-JEANS-001", "SW-JEANS-002", "SW-JEANS-003", "SW-JEANS-004"],
        "intimates": ["SW-INTIM-001", "SW-INTIM-002", "SW-INTIM-003", "SW-INTIM-004"],
        "swimwear": ["SW-SWIM-001", "SW-SWIM-003"],  # SW-SWIM-002 reserved for Scenario B (3 reviews)
        "shapewear": ["SW-SHAPE-001", "SW-SHAPE-002", "SW-SHAPE-003"],
    }
    target_counts = {"jeans": 84, "intimates": 84, "swimwear": 76, "shapewear": 42}

    records: list[dict[str, Any]] = []
    for cat, target_n in target_counts.items():
        selected = _select_prioritized(buckets[cat], cat, target_n)
        cat_skus = skus_by_cat[cat]
        for idx, item in enumerate(selected):
            sku_code = cat_skus[idx % len(cat_skus)]
            # For SW-SHAPE-001 keep public reviews in days 8..29 so Scenario A dominates last 7 days
            if sku_code == "SW-SHAPE-001":
                days_ago = 8 + (idx % 21)
            else:
                days_ago = 1 + (idx % 28)
            reviewed_at = anchor - timedelta(days=days_ago, hours=(idx * 3) % 12)
            records.append(
                {
                    "review_uid": f"rev_pub_{cat[:3]}_{idx:04d}",
                    "source_review_id": item["source_review_id"],
                    "sku_code": sku_code,
                    "rating": item["rating"],
                    "title": item["title"],
                    "body": item["body"],
                    "recommended": item["recommended"],
                    "source": item["source"],
                    "data_origin": item["data_origin"],
                    "is_synthetic_alert": False,
                    "reviewed_at": reviewed_at.isoformat(),
                }
            )

    records.extend(_build_scenario_reviews(anchor))
    return records


def build_reviews_fallback_synthetic() -> list[dict[str, Any]]:
    anchor = _anchor_utc()
    skus_by_cat: dict[str, list[str]] = {
        "jeans": ["SW-JEANS-001", "SW-JEANS-002", "SW-JEANS-003", "SW-JEANS-004"],
        "intimates": ["SW-INTIM-001", "SW-INTIM-002", "SW-INTIM-003", "SW-INTIM-004"],
        "swimwear": ["SW-SWIM-001", "SW-SWIM-003"],
        "shapewear": ["SW-SHAPE-001", "SW-SHAPE-002", "SW-SHAPE-003"],
    }
    records: list[dict[str, Any]] = []
    for cat, templates in _FALLBACK_SYNTHETIC_REVIEWS.items():
        cat_skus = skus_by_cat[cat]
        for idx in range(60):
            rating, title, body = templates[idx % len(templates)]
            sku_code = cat_skus[idx % len(cat_skus)]
            days_ago = 8 + (idx % 21) if sku_code == "SW-SHAPE-001" else 1 + (idx % 28)
            reviewed_at = anchor - timedelta(days=days_ago, hours=(idx * 2) % 12)
            records.append(
                {
                    "review_uid": f"rev_syn_{cat[:3]}_{idx:04d}",
                    "source_review_id": f"syn_{cat}_{idx:04d}",
                    "sku_code": sku_code,
                    "rating": rating,
                    "title": title,
                    "body": f"{body} (batch ref #{idx + 1})",
                    "recommended": rating >= 4,
                    "source": "kaggle_womens_reviews",
                    "data_origin": "synthetic_demo",
                    "is_synthetic_alert": False,
                    "reviewed_at": reviewed_at.isoformat(),
                }
            )
    records.extend(_build_scenario_reviews(anchor))
    return records


def _build_scenario_reviews(anchor: datetime) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    # Scenario A: SW-SHAPE-001 recent 7d spike in roll_down / digging_pain / runs_small
    for idx, (rating, title, body, days_ago) in enumerate(_SCENARIO_A_ALERT_REVIEWS):
        reviewed_at = anchor - timedelta(days=days_ago, hours=idx % 6)
        records.append(
            {
                "review_uid": f"rev_alert_shape001_{idx:02d}",
                "source_review_id": f"alert_shape001_{idx:02d}",
                "sku_code": "SW-SHAPE-001",
                "rating": rating,
                "title": title,
                "body": body,
                "recommended": rating >= 4,
                "source": "shopify_reviews",
                "data_origin": "synthetic_demo",
                "is_synthetic_alert": True,
                "reviewed_at": reviewed_at.isoformat(),
            }
        )

    # Scenario B: SW-SWIM-002 strictly 3 reviews (< 5 evidence threshold)
    for idx, (rating, title, body, days_ago) in enumerate(_SCENARIO_B_SWIM002_REVIEWS):
        reviewed_at = anchor - timedelta(days=days_ago, hours=idx)
        records.append(
            {
                "review_uid": f"rev_lowsample_swim002_{idx:02d}",
                "source_review_id": f"lowsample_swim002_{idx:02d}",
                "sku_code": "SW-SWIM-002",
                "rating": rating,
                "title": title,
                "body": body,
                "recommended": rating >= 4,
                "source": "amazon_reviews_2023",
                "data_origin": "synthetic_demo",
                "is_synthetic_alert": False,
                "reviewed_at": reviewed_at.isoformat(),
            }
        )
    return records


def build_market_signals() -> list[dict[str, Any]]:
    today = date.today()
    raw_signals = [
        (
            "sig_shape_001",
            "tiktok",
            "shapewear",
            "SW-SHAPE-001",
            "no-roll seamless bodysuit",
            "hashtag_views_growth_pct",
            "42.5000",
            "62.00",
            "TikTok shoppers increasingly compare anti-roll silicone hem performance before buying.",
            2,
        ),
        (
            "sig_shape_002",
            "reddit",
            "shapewear",
            "SW-SHAPE-001",
            "shapewear sizing between sizes",
            "thread_mentions_7d",
            "184.0000",
            "58.00",
            "r/femalefashionadvice threads highlight sizing up when between sizes to avoid rib pinch.",
            4,
        ),
        (
            "sig_shape_003",
            "seller_sprite",
            "shapewear",
            "SW-SHAPE-002",
            "anti-chafe shaping shorts",
            "monthly_search_volume",
            "74200.0000",
            "38.99",
            "Mid-thigh laser-cut shaping shorts show steady US demand with low return complaints.",
            5,
        ),
        (
            "sig_shape_004",
            "google_trends",
            "shapewear",
            "SW-SHAPE-003",
            "breathable everyday shapewear",
            "trend_index",
            "86.0000",
            "59.00",
            "Search interest shifts from heavy compression toward breathable all-day smoothing.",
            7,
        ),
        (
            "sig_swim_001",
            "tiktok",
            "swimwear",
            "SW-SWIM-001",
            "full lining ruched one piece",
            "engagement_rate_pct",
            "6.8000",
            "59.00",
            "Try-on hauls emphasize double-lined non-sheer fabric and UPF 50+ sun protection.",
            3,
        ),
        (
            "sig_swim_002",
            "sif",
            "swimwear",
            "SW-SWIM-002",
            "ribbed triangle bikini",
            "keyword_cpc_usd",
            "1.4500",
            "46.00",
            "Competitive keyword CPC rising ahead of resort season; pad stability drives 5-star reviews.",
            6,
        ),
        (
            "sig_swim_003",
            "reddit",
            "swimwear",
            "SW-SWIM-003",
            "long torso one piece swimwear",
            "thread_mentions_7d",
            "92.0000",
            "52.00",
            "Buyers ask for explicit torso length measurements to prevent shoulder pull.",
            9,
        ),
        (
            "sig_jeans_001",
            "seller_sprite",
            "jeans",
            "SW-JEANS-001",
            "no waist gap curvy jeans",
            "monthly_search_volume",
            "98500.0000",
            "79.50",
            "Curvy-fit contour waistband queries grew 28% QoQ in US women's denim.",
            2,
        ),
        (
            "sig_jeans_002",
            "x",
            "jeans",
            "SW-JEANS-002",
            "wide leg stretch denim inseam",
            "sentiment_positive_pct",
            "74.2000",
            "84.00",
            "Shoppers praise petite/regular/tall inseam options as top conversion driver.",
            5,
        ),
        (
            "sig_jeans_003",
            "google_trends",
            "jeans",
            "SW-JEANS-003",
            "high rise ankle stretch jeans",
            "trend_index",
            "79.0000",
            "72.00",
            "Consistent year-round demand for 2% elastane recovery denim.",
            8,
        ),
        (
            "sig_intim_001",
            "reddit",
            "intimates",
            "SW-INTIM-001",
            "wireless t-shirt bra support",
            "thread_mentions_7d",
            "215.0000",
            "44.00",
            "r/ABraThatFits users favor wide side wings and clear US/UK cup conversion charts.",
            3,
        ),
        (
            "sig_intim_002",
            "seller_sprite",
            "intimates",
            "SW-INTIM-002",
            "full coverage minimizer bra",
            "monthly_search_volume",
            "63400.0000",
            "48.00",
            "Cushioned underwire and non-slip straps top positive review attributes.",
            6,
        ),
        (
            "sig_intim_003",
            "tiktok",
            "intimates",
            "SW-INTIM-003",
            "modal no show underwear pack",
            "hashtag_views_growth_pct",
            "35.0000",
            "34.00",
            "Breathable modal multi-packs convert well when paired with seamless leggings content.",
            7,
        ),
    ]

    return [
        {
            "signal_uid": uid,
            "signal_source": src,
            "category": cat,
            "sku_code": sku,
            "keyword_or_topic": topic,
            "metric_name": m_name,
            "metric_value": m_val,
            "competitor_price_usd": c_price,
            "summary_text": summary,
            "source_url": f"https://signals.shefitops.demo/{src}/{uid}",
            "data_origin": "synthetic_demo",
            "observed_date": (today - timedelta(days=days_ago)).isoformat(),
        }
        for uid, src, cat, sku, topic, m_name, m_val, c_price, summary, days_ago in raw_signals
    ]


def build_sales_and_ads_facts(days: int = 30, seed: int = 42) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rng = random.Random(seed)
    today = date.today()
    sales_rows: list[dict[str, Any]] = []
    ads_rows: list[dict[str, Any]] = []

    for prod in PRODUCTS_CATALOG:
        sku = prod["sku_code"]
        store = prod["store_code"]
        price = float(prod["price_usd"])
        base_stock = int(prod["stock_qty"])

        for d_offset in range(days, 0, -1):
            fact_date = (today - timedelta(days=d_offset)).isoformat()
            is_recent_7d = d_offset <= 7

            if sku == "SW-SHAPE-001":
                # Scenario A: ~8-10 orders/day -> ~60 units/7d vs stock_qty=28 -> days_of_supply ~3.3
                orders = rng.randint(7, 10) if is_recent_7d else rng.randint(5, 8)
                units = orders + rng.randint(0, 2)
                # High return rate in recent 7d (~30%)
                returns = max(2, int(round(orders * 0.32))) if is_recent_7d else max(0, int(round(orders * 0.12)))
                ending_stock = max(base_stock, base_stock + (d_offset * 4))
            elif sku == "SW-SWIM-002":
                orders = rng.randint(2, 4)
                units = orders
                returns = 0 if rng.random() > 0.12 else 1
                ending_stock = base_stock + d_offset
            else:
                orders = rng.randint(4, 9)
                units = orders + rng.randint(0, 2)
                returns = max(0, int(round(orders * rng.uniform(0.06, 0.14))))
                ending_stock = base_stock + d_offset * 2

            gmv = round(units * price, 2)
            refund = round(returns * price, 2)
            sales_rows.append(
                {
                    "store_code": store,
                    "sku_code": sku,
                    "fact_date": fact_date,
                    "orders": orders,
                    "units_sold": units,
                    "gmv_usd": f"{gmv:.2f}",
                    "returns": returns,
                    "refund_usd": f"{refund:.2f}",
                    "ending_stock": ending_stock,
                    "data_origin": "synthetic_demo",
                }
            )

            # Ads facts: 1-2 campaigns per SKU
            if sku == "SW-SHAPE-001":
                # High-spend low-ROAS Meta campaign (ROAS ~ 0.65 in recent 7d)
                spend_meta = round(rng.uniform(130.0, 155.0), 2) if is_recent_7d else round(rng.uniform(75.0, 95.0), 2)
                impr_meta = rng.randint(9000, 12500)
                clicks_meta = int(impr_meta * rng.uniform(0.011, 0.015))
                conv_meta = rng.randint(1, 2) if is_recent_7d else rng.randint(3, 5)
                rev_meta = round(conv_meta * price, 2)
                ads_rows.append(
                    {
                        "store_code": store,
                        "sku_code": sku,
                        "ad_platform": "meta_ads",
                        "campaign_id": "CMP-META-SHAPE001",
                        "campaign_name": "Meta Broad Prospecting - SculptCore Bodysuit",
                        "fact_date": fact_date,
                        "spend_usd": f"{spend_meta:.2f}",
                        "impressions": impr_meta,
                        "clicks": clicks_meta,
                        "conversions": conv_meta,
                        "attributed_revenue_usd": f"{rev_meta:.2f}",
                        "data_origin": "synthetic_demo",
                    }
                )
                spend_tt = round(rng.uniform(45.0, 60.0), 2)
                impr_tt = rng.randint(5000, 7500)
                clicks_tt = int(impr_tt * rng.uniform(0.014, 0.019))
                conv_tt = rng.randint(1, 2)
                rev_tt = round(conv_tt * price, 2)
                ads_rows.append(
                    {
                        "store_code": store,
                        "sku_code": sku,
                        "ad_platform": "tiktok_ads",
                        "campaign_id": "CMP-TT-SHAPE001",
                        "campaign_name": "TikTok Spark UGC - SculptCore",
                        "fact_date": fact_date,
                        "spend_usd": f"{spend_tt:.2f}",
                        "impressions": impr_tt,
                        "clicks": clicks_tt,
                        "conversions": conv_tt,
                        "attributed_revenue_usd": f"{rev_tt:.2f}",
                        "data_origin": "synthetic_demo",
                    }
                )
            else:
                platform = "amazon_ads" if store == "amazon_us" else "meta_ads"
                spend = round(rng.uniform(35.0, 80.0), 2)
                impr = rng.randint(4000, 9500)
                clicks = int(impr * rng.uniform(0.016, 0.028))
                roas_target = rng.uniform(2.1, 3.8)
                rev = round(spend * roas_target, 2)
                conv = max(1, int(round(rev / price)))
                ads_rows.append(
                    {
                        "store_code": store,
                        "sku_code": sku,
                        "ad_platform": platform,
                        "campaign_id": f"CMP-{platform[:4].upper()}-{sku}",
                        "campaign_name": f"{platform} Evergreen - {sku}",
                        "fact_date": fact_date,
                        "spend_usd": f"{spend:.2f}",
                        "impressions": impr,
                        "clicks": clicks,
                        "conversions": conv,
                        "attributed_revenue_usd": f"{rev:.2f}",
                        "data_origin": "synthetic_demo",
                    }
                )

    return sales_rows, ads_rows


def write_dirty_batch_sample(output_path: Path = DEFAULT_DIRTY_CSV) -> Path:
    """Generate 20 deterministic dirty review records covering all 8 reject_reason codes."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    now_iso = _anchor_utc().isoformat()

    fieldnames = [
        "review_uid",
        "source_review_id",
        "sku_code",
        "rating",
        "title",
        "body",
        "recommended",
        "source",
        "data_origin",
        "reviewed_at",
        "spend_usd",
    ]

    # First row is valid so row 2 can trigger in-batch DUPLICATE_HASH; remaining 18 trigger all other reasons.
    rows: list[dict[str, Any]] = [
        # 1. Valid anchor row (inserted once; its duplicate below triggers DUPLICATE_HASH)
        {
            "review_uid": "rev_dirty_dup_anchor_01",
            "source_review_id": "dirty_dup_01",
            "sku_code": "SW-JEANS-001",
            "rating": 4,
            "title": "Good fit jeans",
            "body": "Comfortable stretch denim with nice waist contour.",
            "recommended": "true",
            "source": "kaggle_womens_reviews",
            "data_origin": "synthetic_demo",
            "reviewed_at": now_iso,
            "spend_usd": "",
        },
        # 2-3. DUPLICATE_HASH (2 rows)
        {
            "review_uid": "rev_dirty_dup_copy_01",
            "source_review_id": "dirty_dup_01",
            "sku_code": "SW-JEANS-001",
            "rating": 4,
            "title": "Good fit jeans",
            "body": "Comfortable stretch denim with nice waist contour.",
            "recommended": "true",
            "source": "kaggle_womens_reviews",
            "data_origin": "synthetic_demo",
            "reviewed_at": now_iso,
            "spend_usd": "",
        },
        {
            "review_uid": "rev_dirty_dup_copy_02",
            "source_review_id": "dirty_dup_01",
            "sku_code": "SW-JEANS-001",
            "rating": 4,
            "title": "Good fit jeans",
            "body": "   comfortable   stretch denim with nice waist contour. ",
            "recommended": "true",
            "source": "kaggle_womens_reviews",
            "data_origin": "synthetic_demo",
            "reviewed_at": now_iso,
            "spend_usd": "",
        },
        # 4-6. EMPTY_OR_NOISY_TEXT (3 rows)
        {
            "review_uid": "rev_dirty_empty_01",
            "source_review_id": "dirty_empty_01",
            "sku_code": "SW-JEANS-001",
            "rating": 3,
            "title": "Empty",
            "body": "",
            "recommended": "false",
            "source": "kaggle_womens_reviews",
            "data_origin": "synthetic_demo",
            "reviewed_at": now_iso,
            "spend_usd": "",
        },
        {
            "review_uid": "rev_dirty_empty_02",
            "source_review_id": "dirty_empty_02",
            "sku_code": "SW-INTIM-001",
            "rating": 2,
            "title": "Punct only",
            "body": "!!! ??? ...",
            "recommended": "false",
            "source": "kaggle_womens_reviews",
            "data_origin": "synthetic_demo",
            "reviewed_at": now_iso,
            "spend_usd": "",
        },
        {
            "review_uid": "rev_dirty_empty_03",
            "source_review_id": "dirty_empty_03",
            "sku_code": "SW-SWIM-001",
            "rating": 5,
            "title": "Too short",
            "body": "ok",
            "recommended": "true",
            "source": "kaggle_womens_reviews",
            "data_origin": "synthetic_demo",
            "reviewed_at": now_iso,
            "spend_usd": "",
        },
        # 7-10. INVALID_RATING (4 rows: 0, 6, -1, non-numeric)
        {
            "review_uid": "rev_dirty_rating_01",
            "source_review_id": "dirty_rating_01",
            "sku_code": "SW-SHAPE-001",
            "rating": 0,
            "title": "Zero stars",
            "body": "Rating zero should be rejected into quarantine.",
            "recommended": "false",
            "source": "shopify_reviews",
            "data_origin": "synthetic_demo",
            "reviewed_at": now_iso,
            "spend_usd": "",
        },
        {
            "review_uid": "rev_dirty_rating_02",
            "source_review_id": "dirty_rating_02",
            "sku_code": "SW-SHAPE-001",
            "rating": 6,
            "title": "Six stars",
            "body": "Rating six is out of 1..5 bounds.",
            "recommended": "true",
            "source": "shopify_reviews",
            "data_origin": "synthetic_demo",
            "reviewed_at": now_iso,
            "spend_usd": "",
        },
        {
            "review_uid": "rev_dirty_rating_03",
            "source_review_id": "dirty_rating_03",
            "sku_code": "SW-JEANS-002",
            "rating": -2,
            "title": "Negative rating",
            "body": "Negative star rating is invalid.",
            "recommended": "false",
            "source": "shopify_reviews",
            "data_origin": "synthetic_demo",
            "reviewed_at": now_iso,
            "spend_usd": "",
        },
        {
            "review_uid": "rev_dirty_rating_04",
            "source_review_id": "dirty_rating_04",
            "sku_code": "SW-INTIM-002",
            "rating": "five",
            "title": "Text rating",
            "body": "Non-numeric rating string is invalid.",
            "recommended": "true",
            "source": "shopify_reviews",
            "data_origin": "synthetic_demo",
            "reviewed_at": now_iso,
            "spend_usd": "",
        },
        # 11-13. UNKNOWN_SKU (3 rows)
        {
            "review_uid": "rev_dirty_sku_01",
            "source_review_id": "dirty_sku_01",
            "sku_code": "SW-UNKNOWN-999",
            "rating": 2,
            "title": "Ghost SKU",
            "body": "This SKU does not exist in products master table.",
            "recommended": "false",
            "source": "shopify_reviews",
            "data_origin": "synthetic_demo",
            "reviewed_at": now_iso,
            "spend_usd": "",
        },
        {
            "review_uid": "rev_dirty_sku_02",
            "source_review_id": "dirty_sku_02",
            "sku_code": "SW-DRESS-404",
            "rating": 4,
            "title": "Unregistered SKU",
            "body": "Another unregistered SKU code for quarantine test.",
            "recommended": "true",
            "source": "shopify_reviews",
            "data_origin": "synthetic_demo",
            "reviewed_at": now_iso,
            "spend_usd": "",
        },
        {
            "review_uid": "rev_dirty_sku_03",
            "source_review_id": "dirty_sku_03",
            "sku_code": "NO-SUCH-SKU",
            "rating": 1,
            "title": "Missing product",
            "body": "Should be routed to UNKNOWN_SKU quarantine.",
            "recommended": "false",
            "source": "shopify_reviews",
            "data_origin": "synthetic_demo",
            "reviewed_at": now_iso,
            "spend_usd": "",
        },
        # 14-15. MISSING_REQUIRED_FIELD (2 rows)
        {
            "review_uid": "rev_dirty_missing_01",
            "source_review_id": "dirty_missing_01",
            "sku_code": "",
            "rating": 3,
            "title": "No SKU",
            "body": "Missing sku_code should trigger MISSING_REQUIRED_FIELD.",
            "recommended": "false",
            "source": "shopify_reviews",
            "data_origin": "synthetic_demo",
            "reviewed_at": now_iso,
            "spend_usd": "",
        },
        {
            "review_uid": "rev_dirty_missing_02",
            "source_review_id": "dirty_missing_02",
            "sku_code": "   ",
            "rating": 4,
            "title": "Whitespace SKU",
            "body": "Blank sku_code should also trigger MISSING_REQUIRED_FIELD.",
            "recommended": "true",
            "source": "shopify_reviews",
            "data_origin": "synthetic_demo",
            "reviewed_at": now_iso,
            "spend_usd": "",
        },
        # 16-17. ENCODING_CORRUPTION (2 rows)
        {
            "review_uid": "rev_dirty_enc_01",
            "source_review_id": "dirty_enc_01",
            "sku_code": "SW-SHAPE-001",
            "rating": 2,
            "title": "Garbled text",
            "body": "Fabric felt weird \ufffd\ufffd\ufffd broken utf8 sequence.",
            "recommended": "false",
            "source": "shopify_reviews",
            "data_origin": "synthetic_demo",
            "reviewed_at": now_iso,
            "spend_usd": "",
        },
        {
            "review_uid": "rev_dirty_enc_02",
            "source_review_id": "dirty_enc_02",
            "sku_code": "SW-SWIM-001",
            "rating": 3,
            "title": "Replacement char",
            "body": "Color looked bright \ufffd after washing.",
            "recommended": "false",
            "source": "shopify_reviews",
            "data_origin": "synthetic_demo",
            "reviewed_at": now_iso,
            "spend_usd": "",
        },
        # 18-19. INVALID_DATE (2 rows)
        {
            "review_uid": "rev_dirty_date_01",
            "source_review_id": "dirty_date_01",
            "sku_code": "SW-JEANS-001",
            "rating": 4,
            "title": "Bad date",
            "body": "Nice jeans but timestamp is completely invalid.",
            "recommended": "true",
            "source": "shopify_reviews",
            "data_origin": "synthetic_demo",
            "reviewed_at": "not-a-date",
            "spend_usd": "",
        },
        {
            "review_uid": "rev_dirty_date_02",
            "source_review_id": "dirty_date_02",
            "sku_code": "SW-INTIM-001",
            "rating": 5,
            "title": "Empty date",
            "body": "Great bra but reviewed_at is empty.",
            "recommended": "true",
            "source": "shopify_reviews",
            "data_origin": "synthetic_demo",
            "reviewed_at": "",
            "spend_usd": "",
        },
        # 20. NEGATIVE_METRIC (1 row)
        {
            "review_uid": "rev_dirty_neg_01",
            "source_review_id": "dirty_neg_01",
            "sku_code": "SW-SHAPE-001",
            "rating": 3,
            "title": "Negative spend attached",
            "body": "Record carries negative ad spend metric for quarantine test.",
            "recommended": "false",
            "source": "shopify_reviews",
            "data_origin": "synthetic_demo",
            "reviewed_at": now_iso,
            "spend_usd": "-45.50",
        },
    ]

    with output_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare SheFitOps Stage 1 sample files")
    parser.add_argument("--reviews-csv", type=Path, default=None)
    parser.add_argument("--amazon-shapewear-jsonl", type=Path, default=None)
    parser.add_argument("--fallback-synthetic", action="store_true")
    parser.add_argument("--output-dirty-csv", type=Path, default=DEFAULT_DIRTY_CSV)
    args = parser.parse_args()

    dirty_path = write_dirty_batch_sample(args.output_dirty_csv)
    if args.reviews_csv and args.reviews_csv.exists() and not args.fallback_synthetic:
        reviews = build_reviews_from_csv(
            args.reviews_csv, amazon_shapewear_jsonl=args.amazon_shapewear_jsonl
        )
        mode = f"public_slice ({args.reviews_csv})"
    else:
        reviews = build_reviews_fallback_synthetic()
        mode = "fallback_synthetic"

    signals = build_market_signals()
    sales, ads = build_sales_and_ads_facts()
    print(
        json.dumps(
            {
                "mode": mode,
                "products": len(PRODUCTS_CATALOG),
                "reviews": len(reviews),
                "market_signals": len(signals),
                "sales_daily_facts": len(sales),
                "ads_daily_facts": len(ads),
                "dirty_batch_csv": str(dirty_path),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
