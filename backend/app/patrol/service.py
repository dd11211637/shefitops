import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import desc, select, text
from sqlalchemy.orm import Session

from app.agents.conflict_checker import arbitrate_conflicts, detect_cross_artifact_conflicts
from app.agents.orchestrator import create_and_run_plan
from app.agents.subagents import run_ads_diagnosis_agent, run_inventory_alert_agent
from app.core.config import get_settings
from app.core.enums import (
    EtlDataDomain,
    PatrolAlertStatus,
    PatrolAlertType,
    PlanMode,
    PlanStatus,
    StepStatus,
    TriggerSource,
)
from app.data.connectors.base import ConnectorBatch
from app.data.connectors.public_intel import sync_public_market_signals
from app.data.etl import run_etl_batch
from app.data.metrics_service import (
    assess_inventory_risk,
    get_sku_pain_points,
    resolve_product,
)
from app.db.models import PatrolAlert, Product, Store, TaskPlan
from app.db.session import get_session_factory
from app.harness.approval_service import create_idempotent_publish_task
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


def _diagnose_and_create_patrol_approval(
    db: Session,
    *,
    product: Product,
    store: Store,
    alert_type: PatrolAlertType,
    trigger_key: str,
    snapshot: dict[str, Any],
    actor_id: int | None = None,
    llm_clients: dict[str, LLMClient] | None = None,
) -> dict[str, Any] | None:
    """Run inventory_alert + ads_diagnosis + conflict_checker and create idempotent approval."""
    inv_client = (llm_clients or {}).get("inventory_alert")
    ads_client = (llm_clients or {}).get("ads_diagnosis")

    inv_res = run_inventory_alert_agent(
        db,
        sku_identifier=product.id,
        llm_client=inv_client,
        deterministic_only=(inv_client is None),
        created_by=actor_id,
    )
    inv_out = inv_res.output_json or {}

    spend_7d = float(snapshot.get("spend_7d") or 0.0)
    roas_7d = snapshot.get("roas_7d")
    dos = inv_out.get("days_of_supply")
    current_daily_spend = round(spend_7d / 7.0, 2) if spend_7d > 0 else 50.0
    current_price = float(product.price_usd)

    ads_out: dict[str, Any] | None = None
    if ads_client is not None:
        ads_res = run_ads_diagnosis_agent(
            db,
            sku_identifier=product.id,
            research_brief={
                "sku_code": product.sku_code,
                "inventory_risk_level": inv_out.get("risk_level", "low"),
                "bad_review_rate_pct": snapshot.get("bad_review_rate_7d_pct"),
            },
            inventory_alert=inv_out,
            window_days=7,
            goal_text=f"Patrol auto-diagnosis ({alert_type.value}) for {product.sku_code}",
            llm_client=ads_client,
            created_by=actor_id,
        )
        if ads_res.status == StepStatus.SUCCEEDED.value and ads_res.output_json:
            ads_out = dict(ads_res.output_json)

    if ads_out is None:
        # Deterministic remediation plan when no LLM client is injected
        if inv_out.get("risk_level") == "stockout" or (roas_7d is not None and roas_7d < 0.8):
            rec = "pause"
            proposed_budget = 0.0
        elif inv_out.get("block_ads_scale_up") or (roas_7d is not None and roas_7d < 1.2):
            rec = "hold"
            proposed_budget = round(max(10.0, current_daily_spend * 0.6), 2)
        else:
            rec = "test_cautious"
            proposed_budget = round(max(15.0, current_daily_spend * 0.8), 2)
        ads_out = {
            "recommendation": rec,
            "daily_budget_usd": proposed_budget,
            "channel_allocations": (
                []
                if rec == "pause"
                else [
                    {
                        "ad_platform": "meta_ads",
                        "share_pct": 60.0,
                        "objective": "High-intent retargeting",
                    },
                    {
                        "ad_platform": "tiktok_ads",
                        "share_pct": 40.0,
                        "objective": "Controlled fit-education test",
                    },
                ]
            ),
            "stop_loss_rules": [
                "Pause campaign if 3-day ROAS < 1.2 or ACOS > 83%",
                "Block scale-up until days_of_supply >= 14 days",
            ],
            "cited_metrics": {
                "roas": roas_7d,
                "return_rate_pct": inv_out.get("evidence", {}).get("return_rate_7d_pct"),
                "days_of_supply": dos,
            },
            "rationale_zh": (
                f"巡检触发 {alert_type.value}，结合库存风险({inv_out.get('risk_level')})"
                "与投放表现自动生成止损/控流速方案。"
            ),
        }

    conflicts = detect_cross_artifact_conflicts(
        db,
        category=product.category,
        research_output={
            "sku_code": product.sku_code,
            "inventory_risk_level": inv_out.get("risk_level", "low"),
            "bad_review_rate_pct": snapshot.get("bad_review_rate_7d_pct"),
        },
        listing_output=None,
        creative_output=None,
        ads_output=ads_out,
        inventory_output=inv_out,
        price_usd=current_price,
        cost_usd=float(product.cost_usd),
    )
    arbitration = arbitrate_conflicts(conflicts)

    # Enforce conflict arbitration compromise if ads scale-up conflicted with inventory/margin
    if arbitration["has_conflicts"] and ads_out.get("recommendation") == "scale":
        ads_out["recommendation"] = (
            "pause" if inv_out.get("risk_level") == "stockout" else "hold"
        )
        ads_out["daily_budget_usd"] = (
            0.0
            if ads_out["recommendation"] == "pause"
            else round(max(10.0, current_daily_spend * 0.5), 2)
        )

    write_actions: list[str] = []
    proposed_price = current_price
    if ads_out["recommendation"] in ("pause", "hold"):
        write_actions.append(
            f"ads_recommendation:{ads_out['recommendation']}:"
            f"budget_{current_daily_spend}->{ads_out['daily_budget_usd']}"
        )
    if inv_out.get("block_ads_scale_up"):
        proposed_price = round(current_price * 1.05, 2)
        write_actions.append(f"price_velocity_control:{current_price}->{proposed_price}")
        write_actions.append("restock_alert:urgent_core_sizes")

    if not write_actions:
        return None

    change_diff = {
        "alert_type": alert_type.value,
        "trigger_key": trigger_key,
        "sku_code": product.sku_code,
        "before": {
            "daily_spend_avg_7d_usd": current_daily_spend,
            "price_usd": current_price,
            "roas_7d": roas_7d,
            "days_of_supply": dos,
            "inventory_risk_level": inv_out.get("risk_level"),
        },
        "after": {
            "recommendation": ads_out["recommendation"],
            "daily_budget_usd": ads_out["daily_budget_usd"],
            "proposed_price_usd": proposed_price,
            "block_ads_scale_up": bool(inv_out.get("block_ads_scale_up", False)),
            "write_actions": write_actions,
        },
        "conflict_arbitration": arbitration,
    }

    plan = TaskPlan(
        task_uid=f"patrol_{uuid.uuid4().hex[:14]}",
        thread_id=f"pthr_{uuid.uuid4().hex[:14]}",
        store_id=store.id,
        sku_id=product.id,
        plan_mode=PlanMode.PATROL_PARTIAL.value,
        trigger_source=TriggerSource.PATROL.value,
        goal_text=f"Patrol auto-remediation ({alert_type.value}) for {product.sku_code}",
        status=PlanStatus.AWAITING_APPROVAL.value,
        conflict_report_json=arbitration["conflicts"],
        final_summary_json={
            "patrol_trigger_key": trigger_key,
            "change_diff": change_diff,
            "arbitration": arbitration,
        },
        created_by=actor_id,
    )
    db.add(plan)
    db.flush()

    proposed_payload = {
        "patrol_trigger_key": trigger_key,
        "alert_type": alert_type.value,
        "inventory_alert": inv_out,
        "ads_plan": ads_out,
        "change_diff": change_diff,
        "conflict_arbitration": arbitration,
    }
    publish_task, created = create_idempotent_publish_task(
        db,
        plan=plan,
        product=product,
        store=store,
        proposed_payload=proposed_payload,
        target_channel="patrol_remediation",
        dedup_key=trigger_key,
    )
    if not created:
        # Remove unused duplicate plan and reuse existing pending task's plan
        db.delete(plan)
        db.flush()

    return {
        "plan_id": publish_task.plan_id,
        "publish_task_id": publish_task.id,
        "action_hash": publish_task.action_hash,
        "approval_created": created,
        "change_diff": change_diff,
        "arbitration": arbitration,
    }


def run_patrol_scan(
    db: Session,
    *,
    trigger_partial_agent: bool = False,
    auto_generate_approval: bool = False,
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
                v.orders_7d,
                v.spend_7d,
                v.roas_7d,
                p.stock_qty,
                p.size_stock_json
            FROM v_sku_metrics_summary v
            JOIN products p ON p.id = v.sku_id
            WHERE p.is_active = TRUE
            ORDER BY v.sku_id ASC
            """
        )
    ).mappings().all()

    alerts_created: list[dict[str, Any]] = []
    cooldown_skipped: list[dict[str, Any]] = []
    approvals_created: list[dict[str, Any]] = []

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

        # 3. Low ROAS / High ACOS with significant spend
        if spend_7d >= 200.0 and roas_7d is not None and roas_7d < 1.2:
            acos_pct = round(100.0 / roas_7d, 1) if roas_7d > 0 else 999.0
            candidates.append(
                (
                    PatrolAlertType.LOW_ROAS,
                    f"{sku_code}:low_roas",
                    {
                        "spend_7d": spend_7d,
                        "roas_7d": roas_7d,
                        "acos_7d_pct": acos_pct,
                        "days_of_supply": dos,
                    },
                    ["inventory_alert", "ads_diagnosis"],
                )
            )

        # 4. Inventory stockout / below safety stock days risk
        inv_assess = assess_inventory_risk(
            sku_code=sku_code,
            stock_qty=int(row["stock_qty"] or 0),
            size_stock_json=dict(row["size_stock_json"] or {}),
            days_of_supply=dos,
            orders_7d=int(row["orders_7d"] or 0),
            return_rate_7d_pct=(
                float(row["return_rate_7d_pct"])
                if row["return_rate_7d_pct"] is not None
                else None
            ),
        )
        if inv_assess["block_ads_scale_up"]:
            candidates.append(
                (
                    PatrolAlertType.STOCKOUT_RISK,
                    f"{sku_code}:stockout_risk",
                    {
                        "stock_qty": int(row["stock_qty"] or 0),
                        "days_of_supply": dos,
                        "safety_stock_days": inv_assess["safety_stock_days"],
                        "risk_level": inv_assess["risk_level"],
                        "stockout_sizes": inv_assess["stockout_sizes"],
                        "spend_7d": spend_7d,
                        "roas_7d": roas_7d,
                    },
                    ["inventory_alert", "ads_diagnosis"],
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
            approval_info: dict[str, Any] | None = None
            if auto_generate_approval and alert_type in (
                PatrolAlertType.LOW_ROAS,
                PatrolAlertType.STOCKOUT_RISK,
                PatrolAlertType.BAD_REVIEW_SPIKE,
            ):
                product = db.get(Product, sku_id)
                store = db.get(Store, store_id)
                if product is not None and store is not None:
                    try:
                        approval_info = _diagnose_and_create_patrol_approval(
                            db,
                            product=product,
                            store=store,
                            alert_type=alert_type,
                            trigger_key=trigger_key,
                            snapshot=snapshot,
                            actor_id=actor_id,
                            llm_clients=llm_clients,
                        )
                        if approval_info is not None:
                            plan_id = int(approval_info["plan_id"])
                            if approval_info["approval_created"]:
                                approvals_created.append(
                                    {
                                        "publish_task_id": approval_info["publish_task_id"],
                                        "plan_id": plan_id,
                                        "action_hash": approval_info["action_hash"],
                                        "sku_code": sku_code,
                                        "alert_type": alert_type.value,
                                        "trigger_key": trigger_key,
                                        "change_diff": approval_info["change_diff"],
                                    }
                                )
                    except Exception as exc:
                        logger.warning(
                            "Patrol auto-approval failed for %s (%s): %s",
                            sku_code,
                            alert_type.value,
                            exc,
                        )
            elif trigger_partial_agent:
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
                    "publish_task_id": (
                        approval_info["publish_task_id"] if approval_info else None
                    ),
                    "action_hash": (
                        approval_info["action_hash"] if approval_info else None
                    ),
                    "status": alert.status,
                    "metrics_snapshot_json": snapshot,
                }
            )

    db.commit()
    return {
        "scanned_skus": len(rows),
        "alerts_created_count": len(alerts_created),
        "cooldown_skipped_count": len(cooldown_skipped),
        "approvals_created_count": len(approvals_created),
        "alerts_created": alerts_created,
        "cooldown_skipped": cooldown_skipped,
        "approvals_created": approvals_created,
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
