import json
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.core.enums import ApprovalStatus, ErrorCode
from app.core.errors import AppError
from app.core.security import (
    CurrentUser,
    get_current_user,
    get_effective_store_ids,
    require_admin,
    write_audit_log,
)
from app.db.models import AgentRun, MarketSignal, PatrolAlert, Product, PublishTask, TaskPlan
from app.db.session import get_db
from app.evals.run_eval import DEFAULT_RESULTS_FILE, run_evaluation
from app.patrol.service import run_patrol_scan, simulate_review_spike

router = APIRouter(prefix="/api", tags=["patrol-monitor-evals"])


class PatrolTriggerRequest(BaseModel):
    trigger_partial_agent: bool = False
    auto_generate_approval: bool = False


class SimulateSpikeRequest(BaseModel):
    sku_code: str = "SW-SHAPE-001"
    trigger_partial_agent: bool = False


@router.post("/patrol/run")
def trigger_patrol_run(
    payload: PatrolTriggerRequest,
    request: Request,
    admin: CurrentUser = Depends(require_admin),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    res = run_patrol_scan(
        db,
        trigger_partial_agent=payload.trigger_partial_agent,
        auto_generate_approval=payload.auto_generate_approval,
        actor_id=admin.id,
    )
    write_audit_log(
        db,
        action="patrol.run",
        resource_type="patrol_alert",
        detail={
            "scanned_skus": res["scanned_skus"],
            "alerts_created_count": res["alerts_created_count"],
            "cooldown_skipped_count": res["cooldown_skipped_count"],
        },
        actor=admin,
        request=request,
    )
    db.commit()
    return res


@router.post("/patrol/simulate-spike")
def trigger_simulate_spike(
    payload: SimulateSpikeRequest,
    request: Request,
    admin: CurrentUser = Depends(require_admin),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    try:
        res = simulate_review_spike(
            db,
            sku_code=payload.sku_code,
            trigger_partial_agent=payload.trigger_partial_agent,
            actor_id=admin.id,
        )
    except ValueError as exc:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=str(exc),
            status_code=404,
        ) from exc

    write_audit_log(
        db,
        action="patrol.simulate_spike",
        resource_type="patrol_alert",
        resource_id=payload.sku_code,
        detail={"injected_reviews": res["injected_reviews"]},
        actor=admin,
        request=request,
    )
    db.commit()
    return res


@router.get("/patrol/alerts")
def list_patrol_alerts(
    limit: int = Query(default=50, ge=1, le=200),
    current_user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    allowed_stores = get_effective_store_ids(db, current_user)
    if not allowed_stores:
        return {"total": 0, "items": []}

    rows = db.execute(
        select(PatrolAlert, Product.sku_code)
        .join(Product, Product.id == PatrolAlert.sku_id)
        .where(PatrolAlert.store_id.in_(allowed_stores))
        .order_by(desc(PatrolAlert.created_at))
        .limit(limit)
    ).all()
    return {
        "total": len(rows),
        "items": [
            {
                "id": a.id,
                "store_id": a.store_id,
                "sku_id": a.sku_id,
                "sku_code": sku_code,
                "alert_type": a.alert_type,
                "trigger_key": a.trigger_key,
                "metrics_snapshot_json": a.metrics_snapshot_json,
                "plan_id": a.plan_id,
                "status": a.status,
                "created_at": a.created_at.isoformat(),
            }
            for a, sku_code in rows
        ],
    }


@router.get("/analytics/overview")
def analytics_overview(
    current_user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    allowed_stores = get_effective_store_ids(db, current_user)
    total_plans = int(
        db.scalar(
            select(func.count(TaskPlan.id)).where(TaskPlan.store_id.in_(allowed_stores))
        )
        or 0
    )
    pending_approvals = int(
        db.scalar(
            select(func.count(PublishTask.id)).where(
                PublishTask.store_id.in_(allowed_stores),
                PublishTask.status == ApprovalStatus.PENDING_CONFIRM.value,
            )
        )
        or 0
    )
    open_alerts = int(
        db.scalar(
            select(func.count(PatrolAlert.id)).where(
                PatrolAlert.store_id.in_(allowed_stores),
                PatrolAlert.status == "OPEN",
            )
        )
        or 0
    )
    run_stats = db.execute(
        select(
            func.count(AgentRun.id),
            func.coalesce(func.sum(AgentRun.cost_usd), 0),
            func.coalesce(func.avg(AgentRun.latency_ms), 0),
            func.coalesce(func.sum(AgentRun.prompt_tokens), 0),
            func.coalesce(func.sum(AgentRun.completion_tokens), 0),
        )
    ).one()

    by_scope = db.execute(
        select(
            AgentRun.run_scope,
            func.count(AgentRun.id),
            func.coalesce(func.sum(AgentRun.cost_usd), 0),
            func.coalesce(func.avg(AgentRun.latency_ms), 0),
        )
        .group_by(AgentRun.run_scope)
        .order_by(AgentRun.run_scope)
    ).all()

    live_public_signals = int(
        db.scalar(
            select(func.count(MarketSignal.id)).where(MarketSignal.data_origin == "live_api")
        )
        or 0
    )

    return {
        "kpis": {
            "total_plans": total_plans,
            "pending_approvals": pending_approvals,
            "open_patrol_alerts": open_alerts,
            "live_public_signals": live_public_signals,
            "total_agent_runs": int(run_stats[0] or 0),
            "total_cost_usd": round(float(run_stats[1] or 0.0), 6),
            "avg_latency_ms": int(round(float(run_stats[2] or 0.0))),
            "total_prompt_tokens": int(run_stats[3] or 0),
            "total_completion_tokens": int(run_stats[4] or 0),
        },
        "cost_by_scope": [
            {
                "scope": scope,
                "runs": int(cnt),
                "cost_usd": round(float(cost), 6),
                "avg_latency_ms": int(round(float(lat))),
            }
            for scope, cnt, cost, lat in by_scope
        ],
    }


@router.get("/evals/latest")
def get_latest_eval(
    _user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    if not DEFAULT_RESULTS_FILE.exists():
        return run_evaluation(db)
    return json.loads(DEFAULT_RESULTS_FILE.read_text(encoding="utf-8"))


@router.post("/evals/run")
def trigger_eval_run(
    request: Request,
    admin: CurrentUser = Depends(require_admin),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    report = run_evaluation(db)
    write_audit_log(
        db,
        action="eval.run",
        resource_type="golden_set",
        detail={"total_cases": report["total_cases"]},
        actor=admin,
        request=request,
    )
    db.commit()
    return report
