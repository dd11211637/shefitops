from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.core.config import get_settings
from app.core.security import seed_default_users
from app.db.models import PatrolAlert, Review
from app.db.session import get_session_factory
from app.evals.run_eval import run_evaluation
from app.main import create_app
from app.patrol.service import run_patrol_scan, simulate_review_spike


def _admin_headers(client: TestClient) -> dict[str, str]:
    settings = get_settings()
    r = client.post(
        "/api/auth/login",
        json={
            "username": settings.seed_admin_username,
            "password": settings.seed_admin_password,
        },
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_patrol_cooldown_dedup_and_simulate_spike() -> None:
    with get_session_factory()() as db:
        seed_default_users(db)
        # Clear existing patrol alerts so run 1 creates fresh alerts
        db.execute(delete(PatrolAlert))
        db.commit()

        try:
            r1 = run_patrol_scan(db, trigger_partial_agent=False)
            assert r1["scanned_skus"] >= 1
            assert r1["alerts_created_count"] >= 1

            # Immediate 2nd scan MUST hit 24h cooldown -> 0 newly created, >=1 cooldown_skipped
            r2 = run_patrol_scan(db, trigger_partial_agent=False)
            assert r2["alerts_created_count"] == 0
            assert r2["cooldown_skipped_count"] >= 1

            # Simulate spike injects 6 synthetic_alert reviews for SW-SHAPE-001
            spike = simulate_review_spike(db, sku_code="SW-SHAPE-001", trigger_partial_agent=False)
            assert spike["injected_reviews"] == 6
            assert spike["patrol"]["scanned_skus"] >= 1
        finally:
            db.execute(
                delete(Review).where(
                    Review.is_synthetic_alert.is_(True),
                    Review.review_uid.like("rev_spike_%"),
                )
            )
            db.execute(delete(PatrolAlert))
            db.commit()


def test_golden_set_evaluation_and_monitor_endpoints() -> None:
    with get_session_factory()() as db:
        seed_default_users(db)
        report = run_evaluation(db)
        assert report["total_cases"] >= 25
        assert report["harness"]["schema_pass_rate_pct"] >= 96.0
        assert report["harness"]["compliance_block_leak_rate_pct"] <= 3.0
        assert (
            report["harness"]["compliance_block_leak_rate_pct"]
            < report["baseline"]["compliance_block_leak_rate_pct"]
        )
        assert report["harness"]["conflict_detection_rate_pct"] == 100.0

    app = create_app()
    client = TestClient(app)
    headers = _admin_headers(client)

    r_eval = client.get("/api/evals/latest", headers=headers)
    assert r_eval.status_code == 200
    assert r_eval.json()["total_cases"] >= 25

    r_ov = client.get("/api/analytics/overview", headers=headers)
    assert r_ov.status_code == 200
    assert "kpis" in r_ov.json()
