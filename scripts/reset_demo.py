"""One-click demo state reset script (`python scripts/reset_demo.py`)."""

from __future__ import annotations

import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy import delete, update  # noqa: E402

from app.db.models import (  # noqa: E402
    AgentRun,
    ComplianceRule,
    ExperienceDraft,
    PatrolAlert,
    Product,
    PublishTask,
    Review,
    SystemMeta,
    TaskPlan,
    TaskStep,
)
from app.db.session import get_session_factory  # noqa: E402
from app.harness.rules_service import seed_compliance_rules  # noqa: E402


def main() -> None:
    with get_session_factory()() as db:
        # 1. Remove simulated spike reviews (keep seeded Scenario A alerts rev_alert_shape001_*)
        del_spikes = db.execute(
            delete(Review).where(
                Review.is_synthetic_alert.is_(True),
                Review.review_uid.like("rev_spike_%"),
            )
        ).rowcount

        # 2. Clean patrol alerts, publish tasks, agent runs, task steps, task plans, experience drafts
        del_alerts = db.execute(delete(PatrolAlert)).rowcount
        del_pub = db.execute(delete(PublishTask)).rowcount
        del_runs = db.execute(delete(AgentRun)).rowcount
        del_steps = db.execute(delete(TaskStep)).rowcount
        del_plans = db.execute(delete(TaskPlan)).rowcount
        del_exp = db.execute(delete(ExperienceDraft)).rowcount

        # 3. Clean temporary test compliance rules & reset active_rule_version to 1
        del_tmp_rules = db.execute(
            delete(ComplianceRule).where(
                ComplianceRule.rule_code.like("COMP-TEST-%")
                | ComplianceRule.rule_code.like("COMP-DRIFT-%")
                | ComplianceRule.rule_code.like("COMP-EXP-%")
            )
        ).rowcount
        db.execute(
            update(SystemMeta)
            .where(SystemMeta.key == "active_rule_version")
            .values(value_text="1")
        )

        # 4. Reset SW-SHAPE-001 listing_version to 1
        db.execute(
            update(Product)
            .where(Product.sku_code == "SW-SHAPE-001")
            .values(listing_version=1)
        )
        db.commit()
        seed_compliance_rules(db)

    print(
        json.dumps(
            {
                "status": "reset_complete",
                "deleted_spike_reviews": del_spikes,
                "deleted_patrol_alerts": del_alerts,
                "deleted_publish_tasks": del_pub,
                "deleted_agent_runs": del_runs,
                "deleted_task_steps": del_steps,
                "deleted_task_plans": del_plans,
                "deleted_experience_drafts": del_exp,
                "deleted_temp_rules": del_tmp_rules,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
