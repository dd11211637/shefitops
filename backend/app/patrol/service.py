import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import desc, select, text
from sqlalchemy.orm import Session

from app.agents.orchestrator import create_and_run_plan
from app.core.config import get_settings
from app.core.enums import (
    EtlDataDomain,
    PatrolAlertStatus,
    PatrolAlertType,
    PlanMode,
    TriggerSource,
)
from app.data.connectors.base import ConnectorBatch
from app.data.connectors.public_intel import sync_public_market_signals
from app.data.etl import run_etl_batch
from app.data.metrics_service import get_sku_pain_points, resolve_product
from app.db.models import PatrolAlert, Product
from app.db.session import get_session_factory
from app.harness.llm_client import LLMClient

logger = logging.getLogger(__name__)
_scheduler: BackgroundScheduler | None = None


def _in_cooldown(db: Session, sku_id: int, trigger_key: str, cooldown_hours: int) -> bool:
    cutoff = datetime.now(UTC) - timedelta(hours=cooldown_hours)
    recent = db.scalar(
        select(PatrolAlert)
        .where(
            PatrolAlert.sku_id == sku_id,
            PatrolAlert.trigger_key == trigger_key,
            PatrolAlert.status.in_(
                [PatrolAlertStatus.OPEN.value, PatrolAlertStatus.HANDLED.value]
            ),
            PatrolAlert.created_at >= cutoff,
        )
        .order_by(desc(PatrolAlert.created_at))
        .limit(1)
    )
    return recent is not None


def run_patrol_scan(
    db: Session,
    *,
    trigger_partial_agent: bool = False,
    actor_id: int | None = None,
    llm_clients: dict[str, LLMClient] | None = None,
) -> dict[str, Any]:
    """Scan all active SKUs against patrol thresholds with 24h cooldown deduplication."""
    settings = get_settings()
    rows = db.execute(
        text(
            """
            SELECT
                v.sku_id,
                v.sku_code,
                v.store_id,
                v.category,
                v.reviews_7d,
                v.bad_reviews_7d,
                v.bad_review_rate_7d_pct,
                v.return_rate_7d_pct,
                v.days_of_supply,
                v.spend_7d,
                v.roas_7d
            FROM v_sku_metrics_summary v
            JOIN products p ON p.id = v.sku_id
            WHERE p.is_active = TRUE
            ORDER BY v.sku_id ASC
            """
        )
    ).mappings().all()

    alerts_created: list[dict[str, Any]] = []
    cooldown_skipped: list[dict[str, Any]] = []

    for row in rows:
        sku_id = int(row["sku_id"])
        sku_code = str(row["sku_code"])
        store_id = int(row["store_id"])
        reviews_7d = int(row["reviews_7d"] or 0)
        bad_rate_pct = (
            float(row["bad_review_rate_7d_pct"])
            if row["bad_review_rate_7d_pct"] is not None
            else None
        )
        spend_7d = float(row["spend_7d"] or 0.0)
        roas_7d = float(row["roas_7d"]) if row["roas_7d"] is not None else None
        dos = float(row["days_of_supply"]) if row["days_of_supply"] is not None else None

        candidates: list[tuple[PatrolAlertType, str, dict[str, Any], list[str]]] = []

        # 1. Bad review rate spike
        if (
            reviews_7d >= settings.patrol_min_recent_reviews
            and bad_rate_pct is not None
            and (bad_rate_pct / 100.0) >= settings.patrol_bad_review_rate_threshold
        ):
            candidates.append(
                (
                    PatrolAlertType.BAD_REVIEW_SPIKE,
                    f"{sku_code}:bad_review_spike",
                    {
                        "reviews_7d": reviews_7d,
                        "bad_review_rate_7d_pct": bad_rate_pct,
                        "threshold_pct": round(settings.patrol_bad_review_rate_threshold * 100, 1),
                    },
                    ["listing_optimize", "ads_diagnosis"],
                )
            )

        # 2. Single pain point spike vs 30d baseline
        if reviews_7d >= settings.patrol_min_recent_reviews:
            p7 = get_sku_pain_points(db, sku_id=sku_id, window_days=7)
            p30 = get_sku_pain_points(db, sku_id=sku_id, window_days=30)
            base_map = {
                item["pain_point"]: float(item["share_pct"] or 0.0)
                for item in p30["top_pain_points"]
            }
            for item in p7["top_pain_points"]:
                share_7d = float(item["share_pct"] or 0.0)
                base_30d = base_map.get(item["pain_point"], 0.0)
                rise_pp = round(share_7d - base_30d, 1)
                if (
                    (share_7d / 100.0) >= settings.patrol_pain_share_threshold
                    and rise_pp >= settings.patrol_pain_rise_pp_threshold
                ):
                    candidates.append(
                        (
                            PatrolAlertType.PAIN_POINT_SPIKE,
                            f"{sku_code}:pain:{item['pain_point']}",
                            {
                                "pain_point": item["pain_point"],
                                "share_7d_pct": share_7d,
                                "baseline_30d_pct": base_30d,
                                "rise_pp": rise_pp,
                            },
                            ["listing_optimize", "creative_pack"],
                        )
                    )
                    break

        # 3. Low ROAS with significant spend
        if spend_7d >= 200.0 and roas_7d is not None and roas_7d < 1.2:
            candidates.append(
                (
                    PatrolAlertType.LOW_ROAS,
                    f"{sku_code}:low_roas",
                    {"spend_7d": spend_7d, "roas_7d": roas_7d, "days_of_supply": dos},
                    ["ads_diagnosis"],
                )
            )

        for alert_type, trigger_key, snapshot, target_steps in candidates:
            if _in_cooldown(db, sku_id, trigger_key, settings.patrol_cooldown_hours):
                skipped = PatrolAlert(
                    store_id=store_id,
                    sku_id=sku_id,
                    alert_type=alert_type.value,
                    trigger_key=trigger_key,
                    metrics_snapshot_json=snapshot,
                    status=PatrolAlertStatus.COOLDOWN_SKIPPED.value,
                )
                db.add(skipped)
                db.flush()
                cooldown_skipped.append(
                    {
                        "id": skipped.id,
                        "sku_code": sku_code,
                        "alert_type": alert_type.value,
                        "trigger_key": trigger_key,
                        "status": skipped.status,
                    }
                )
                continue

            plan_id: int | None = None
            if trigger_partial_agent:
                try:
                    plan_detail = create_and_run_plan(
                        db,
                        sku_identifier=sku_id,
                        plan_mode=PlanMode.PATROL_PARTIAL,
                        trigger_source=TriggerSource.PATROL,
                        goal_text=(
                            f"Patrol alert ({alert_type.value}): diagnose and remediate {sku_code}"
                        ),
                        window_days=7,
                        target_steps=target_steps,
                        created_by=actor_id,
                        llm_clients=llm_clients,
                    )
                    plan_id = int(plan_detail["id"])
                except Exception as exc:
                    logger.warning("Patrol auto-plan failed for %s: %s", sku_code, exc)

            alert = PatrolAlert(
                store_id=store_id,
                sku_id=sku_id,
                alert_type=alert_type.value,
                trigger_key=trigger_key,
                metrics_snapshot_json=snapshot,
                plan_id=plan_id,
                status=(
                    PatrolAlertStatus.HANDLED.value
                    if plan_id is not None
                    else PatrolAlertStatus.OPEN.value
                ),
            )
            db.add(alert)
            db.flush()
            alerts_created.append(
                {
                    "id": alert.id,
                    "sku_code": sku_code,
                    "alert_type": alert_type.value,
                    "trigger_key": trigger_key,
                    "plan_id": plan_id,
                    "status": alert.status,
                    "metrics_snapshot_json": snapshot,
                }
            )

    db.commit()
    return {
        "scanned_skus": len(rows),
        "alerts_created_count": len(alerts_created),
        "cooldown_skipped_count": len(cooldown_skipped),
        "alerts_created": alerts_created,
        "cooldown_skipped": cooldown_skipped,
    }


def simulate_review_spike(
    db: Session,
    *,
    sku_code: str = "SW-SHAPE-001",
    trigger_partial_agent: bool = False,
    actor_id: int | None = None,
    llm_clients: dict[str, LLMClient] | None = None,
) -> dict[str, Any]:
    """Inject 6 synthetic_alert 'roll down' reviews for SW-SHAPE-001 and immediately run patrol."""
    product = resolve_product(db, sku_code)
    if product is None:
        raise ValueError(f"Product '{sku_code}' not found")

    run_tag = uuid.uuid4().hex[:8]
    now = datetime.now(UTC)
    spike_bodies = [
        "Waistband rolls down every single time I sit and pinches my ribs.",
        "Severe roll down at the top edge and way too tight in my normal size.",
        "Won't stay up at the waist—slides down within 15 minutes of walking.",
        "Runs small and rolls down constantly under fitted dresses, leaves marks.",
        "Silicone hem does not grip; top edge keeps rolling and digs in.",
        "Too tight around the waist and rolls down whenever bending over.",
    ]
    records = [
        {
            "review_uid": f"rev_spike_{run_tag}_{idx}",
            "source_review_id": f"spike_{run_tag}_{idx}",
            "sku_code": product.sku_code,
            "rating": 1 if idx % 2 == 0 else 2,
            "title": "Simulated roll down spike",
            "body": body,
            "recommended": False,
            "source": "shopify_reviews",
            "data_origin": "synthetic_demo",
            "is_synthetic_alert": True,
            "reviewed_at": (now - timedelta(hours=idx + 1)).isoformat(),
        }
        for idx, body in enumerate(spike_bodies)
    ]

    etl_res = run_etl_batch(
        db,
        ConnectorBatch(
            connector_name="patrol_simulate_spike",
            data_domain=EtlDataDomain.REVIEWS,
            source_file=f"simulate_spike:{run_tag}",
            records=records,
        ),
    )
    patrol_res = run_patrol_scan(
        db,
        trigger_partial_agent=trigger_partial_agent,
        actor_id=actor_id,
        llm_clients=llm_clients,
    )
    return {
        "sku_code": product.sku_code,
        "injected_reviews": etl_res.inserted_rows,
        "etl_batch_id": etl_res.batch_id,
        "patrol": patrol_res,
    }


def _scheduled_patrol_job() -> None:
    try:
        with get_session_factory()() as db:
            res = run_patrol_scan(db, trigger_partial_agent=False)
            logger.info(
                "Scheduled patrol completed: scanned=%d created=%d skipped=%d",
                res["scanned_skus"],
                res["alerts_created_count"],
                res["cooldown_skipped_count"],
            )
    except Exception as exc:
        logger.warning("Scheduled patrol job failed: %s", exc)


def _scheduled_public_intel_sync_job() -> None:
    try:
        with get_session_factory()() as db:
            res = sync_public_market_signals(db)
            db.commit()
            logger.info(
                "Scheduled public intel sync completed: fetched=%d inserted=%d duplicates=%d",
                res["fetched"],
                res["inserted"],
                res["duplicates"],
            )
    except Exception as exc:
        logger.warning("Scheduled public intel sync failed: %s", exc)


def start_patrol_scheduler() -> None:
    global _scheduler
    settings = get_settings()
    if not settings.patrol_enabled or _scheduler is not None:
        return
    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.add_job(
        _scheduled_patrol_job,
        trigger="interval",
        hours=max(1, settings.patrol_interval_hours),
        id="shefitops_sku_patrol",
        replace_existing=True,
    )
    if settings.public_intel_sync_enabled:
        scheduler.add_job(
            _scheduled_public_intel_sync_job,
            trigger="interval",
            hours=max(1, settings.public_intel_sync_interval_hours),
            id="shefitops_public_intel_sync",
            replace_existing=True,
        )
    scheduler.start()
    _scheduler = scheduler
    logger.info(
        "APScheduler started (patrol every %dh, public intel sync every %dh)",
        settings.patrol_interval_hours,
        settings.public_intel_sync_interval_hours,
    )


def stop_patrol_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def list_active_product_count(db: Session) -> int:
    return len(db.scalars(select(Product.id).where(Product.is_active.is_(True))).all())
