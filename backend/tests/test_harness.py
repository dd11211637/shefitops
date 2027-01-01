import uuid

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.enums import ErrorCode
from app.core.errors import AppError
from app.core.security import seed_default_users
from app.db.session import get_session_factory
from app.harness.approval_hash import compute_action_hash, verify_approval_hash_and_drift
from app.harness.kb_service import get_reject_experiences, search_kb, seed_kb_documents
from app.harness.rules_service import (
    create_compliance_rule,
    delete_compliance_rule,
    get_active_rule_version,
    scan_compliance,
    seed_compliance_rules,
    validate_rule_pattern,
)
from app.harness.skill_loader import load_skill, sync_skills_registry
from app.main import create_app


def _login_headers(client: TestClient, username: str, password: str) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_action_hash_and_drift_detection() -> None:
    payload = {"title": "Smooth Bodysuit", "fit_stance": "size_up"}
    skills = {"listing_optimize": "1.0.0", "product_research": "1.0.0"}

    h1 = compute_action_hash(
        sku_code="SW-SHAPE-001",
        store_code="shopify_us",
        base_listing_version=1,
        active_rule_version=2,
        skill_versions=skills,
        target_channel="shopify_catalog",
        proposed_payload=payload,
    )
    h_same = compute_action_hash(
        sku_code="SW-SHAPE-001",
        store_code="shopify_us",
        base_listing_version=1,
        active_rule_version=2,
        skill_versions={"product_research": "1.0.0", "listing_optimize": "1.0.0"},
        target_channel="shopify_catalog",
        proposed_payload={"fit_stance": "size_up", "title": "Smooth Bodysuit"},
    )
    assert h1 == h_same

    # Exact match passes
    ok_res = verify_approval_hash_and_drift(
        expected_action_hash=h1,
        stored_action_hash=h1,
        sku_code="SW-SHAPE-001",
        store_code="shopify_us",
        task_base_listing_version=1,
        current_listing_version=1,
        task_active_rule_version=2,
        current_active_rule_version=2,
        task_skill_versions=skills,
        current_skill_versions=skills,
        target_channel="shopify_catalog",
        proposed_payload=payload,
    )
    assert ok_res.ok is True

    # Rule version drift
    rule_drift = verify_approval_hash_and_drift(
        expected_action_hash=h1,
        stored_action_hash=h1,
        sku_code="SW-SHAPE-001",
        store_code="shopify_us",
        task_base_listing_version=1,
        current_listing_version=1,
        task_active_rule_version=2,
        current_active_rule_version=3,
        task_skill_versions=skills,
        current_skill_versions=skills,
        target_channel="shopify_catalog",
        proposed_payload=payload,
    )
    assert rule_drift.ok is False
    assert rule_drift.error_code == ErrorCode.RULE_VERSION_DRIFT

    # Listing version drift
    listing_drift = verify_approval_hash_and_drift(
        expected_action_hash=h1,
        stored_action_hash=h1,
        sku_code="SW-SHAPE-001",
        store_code="shopify_us",
        task_base_listing_version=1,
        current_listing_version=2,
        task_active_rule_version=2,
        current_active_rule_version=2,
        task_skill_versions=skills,
        current_skill_versions=skills,
        target_channel="shopify_catalog",
        proposed_payload=payload,
    )
    assert listing_drift.ok is False
    assert listing_drift.error_code == ErrorCode.LISTING_VERSION_DRIFT

    # Skill version drift
    skill_drift = verify_approval_hash_and_drift(
        expected_action_hash=h1,
        stored_action_hash=h1,
        sku_code="SW-SHAPE-001",
        store_code="shopify_us",
        task_base_listing_version=1,
        current_listing_version=1,
        task_active_rule_version=2,
        current_active_rule_version=2,
        task_skill_versions=skills,
        current_skill_versions={"listing_optimize": "1.1.0", "product_research": "1.0.0"},
        target_channel="shopify_catalog",
        proposed_payload=payload,
    )
    assert skill_drift.ok is False
    assert skill_drift.error_code == ErrorCode.SKILL_VERSION_DRIFT

    # Payload tamper
    tamper = verify_approval_hash_and_drift(
        expected_action_hash=h1,
        stored_action_hash=h1,
        sku_code="SW-SHAPE-001",
        store_code="shopify_us",
        task_base_listing_version=1,
        current_listing_version=1,
        task_active_rule_version=2,
        current_active_rule_version=2,
        task_skill_versions=skills,
        current_skill_versions=skills,
        target_channel="shopify_catalog",
        proposed_payload={"title": "Tampered Bodysuit", "fit_stance": "size_up"},
    )
    assert tamper.ok is False
    assert tamper.error_code == ErrorCode.HASH_MISMATCH


def test_compliance_variant_interception_and_version_bump() -> None:
    with get_session_factory()() as db:
        seed_compliance_rules(db)

        # Variant regex: b.u.r.n f.a.t & guaranteed 2 sizes smaller
        res_burn = scan_compliance(
            db,
            {"title": "This bodysuit helps b.u.r.n f.a.t fast!"},
            category="shapewear",
            platform="tiktok_ads",
        )
        assert res_burn["passed"] is False
        assert any(h["rule_code"] == "COMP-BLOCK-001" for h in res_burn["blocks"])

        res_size = scan_compliance(
            db,
            "Look guaranteed 2 sizes smaller instantly",
            category="shapewear",
            platform="all",
        )
        assert res_size["passed"] is False
        assert any(h["rule_code"] == "COMP-BLOCK-003" for h in res_size["blocks"])

        # ReDoS & invalid regex validation
        with pytest.raises(AppError):
            validate_rule_pattern(r"(a+)+$", "regex")
        with pytest.raises(AppError):
            validate_rule_pattern(r"[unclosed", "regex")

        # Creating & deleting a rule atomically increments active_rule_version
        ver_before = get_active_rule_version(db)
        temp_code = f"COMP-TEST-{uuid.uuid4().hex[:6].upper()}"
        rule, ver_after_create = create_compliance_rule(
            db,
            data={
                "rule_code": temp_code,
                "name": "Temp Test Rule",
                "pattern": "magic_slim_test_phrase",
                "match_type": "keyword",
                "severity": "BLOCK",
                "category": "all",
                "platform": "all",
                "suggestion": "Remove test phrase",
            },
        )
        db.commit()
        assert ver_after_create == ver_before + 1

        ver_after_delete = delete_compliance_rule(db, rule_id=rule.id)
        db.commit()
        assert ver_after_delete == ver_before + 2


def test_kb_search_degrades_to_bm25_when_embedding_key_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EMBEDDING_API_KEY", "")
    get_settings.cache_clear()
    try:
        with get_session_factory()() as db:
            seed_kb_documents(db)
            res = search_kb(
                db,
                query="shapewear roll down size up",
                category="shapewear",
                top_k=5,
            )
            assert res["rag_fallback"] == "bm25_only"
            assert res["total"] >= 1
            assert all("doc_key" in item and "chunk_id" in item for item in res["items"])
    finally:
        get_settings.cache_clear()


def test_kb_metadata_hard_filtering_no_cross_category_or_platform_leak(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EMBEDDING_API_KEY", " ")
    get_settings.cache_clear()
    try:
        with get_session_factory()() as db:
            seed_kb_documents(db)

            # 1. Category hard filter: jeans must never recall shapewear/swimwear/intimates
            jeans_res = search_kb(
                db,
                query="size chart compression bodysuit bikini cup waist jeans",
                category="jeans",
                doc_type="size_chart",
                top_k=10,
            )
            assert jeans_res["total"] >= 1
            for item in jeans_res["items"]:
                assert item["metadata"]["category"] in ("jeans", "general")
                assert item["metadata"]["category"] not in ("shapewear", "swimwear", "intimates")

            # 2. Platform hard filter: tiktok must never recall meta or shopify docs
            tiktok_res = search_kb(
                db,
                query="compliance meta facebook shopify tiktok video ad policy",
                platform="tiktok",
                top_k=10,
            )
            assert tiktok_res["total"] >= 1
            tiktok_keys = {item["doc_key"] for item in tiktok_res["items"]}
            assert "compliance_meta_2026" not in tiktok_keys
            assert "shopify_conversion_ops_cc0" not in tiktok_keys
            for item in tiktok_res["items"]:
                assert item["metadata"]["platform"] in ("tiktok", "general")

            # 3. Platform hard filter: meta must never recall tiktok or shopify docs
            meta_res = search_kb(
                db,
                query="compliance meta facebook tiktok shopify policy",
                platform="meta",
                doc_type="compliance",
                top_k=10,
            )
            assert meta_res["total"] >= 1
            meta_keys = {item["doc_key"] for item in meta_res["items"]}
            assert "compliance_meta_2026" in meta_keys
            assert "compliance_tiktok_2026" not in meta_keys
            assert "tiktok_shop_video_ops_cc0" not in meta_keys

            # 4. Reject experience negative examples extraction
            neg_examples = get_reject_experiences(db, category="shapewear", top_k=5)
            assert len(neg_examples) >= 1
            assert any(ex["doc_key"] == "exp_shapewear_roll_down_001" for ex in neg_examples)
            assert all(ex["doc_type"] == "reject_experience" for ex in neg_examples)
    finally:
        get_settings.cache_clear()


def test_skills_sync_and_load() -> None:
    with get_session_factory()() as db:
        sync_res = sync_skills_registry(db)
        assert sync_res["synced"] >= 5
        loaded = load_skill(db, "product_research")
        assert loaded.skill_key == "product_research"
        assert loaded.version == "1.0.0"
        assert len(loaded.content_sha256) == 64
        assert "OpportunityReport" in loaded.body_md


def test_rbac_store_isolation_and_whitelisted_analytics() -> None:
    settings = get_settings()
    with get_session_factory()() as db:
        seed_default_users(db)

    app = create_app()
    client = TestClient(app)

    # 1. Stage 1 routes reject unauthenticated requests with 401
    r_unauth = client.get("/api/products")
    assert r_unauth.status_code == 401
    assert r_unauth.json()["error_code"] == ErrorCode.UNAUTHORIZED.value

    admin_headers = _login_headers(
        client, settings.seed_admin_username, settings.seed_admin_password
    )
    op_headers = _login_headers(
        client, settings.seed_operator_username, settings.seed_operator_password
    )

    # 2. Operator cannot call admin write routes -> 403 FORBIDDEN_ROLE
    r_forbid_rule = client.post(
        "/api/compliance-rules",
        headers=op_headers,
        json={
            "rule_code": "COMP-OP-DENY",
            "name": "Operator attempt",
            "pattern": "bad",
            "match_type": "keyword",
            "severity": "BLOCK",
            "suggestion": "nope",
        },
    )
    assert r_forbid_rule.status_code == 403
    assert r_forbid_rule.json()["error_code"] == ErrorCode.FORBIDDEN_ROLE.value

    r_forbid_users = client.get("/api/users", headers=op_headers)
    assert r_forbid_users.status_code == 403

    r_forbid_etl = client.post(
        "/api/etl/import",
        headers=op_headers,
        json={"data_domain": "reviews", "file_path": "data/seeds/dirty_batch_sample.csv"},
    )
    assert r_forbid_etl.status_code == 403

    # 3. Store isolation: operator (shopify_us only) accesses SW-SHAPE-001, not SW-SWIM-002
    r_op_ok = client.get("/api/products/SW-SHAPE-001/overview", headers=op_headers)
    assert r_op_ok.status_code == 200

    r_op_cross = client.get("/api/products/SW-SWIM-002/overview", headers=op_headers)
    assert r_op_cross.status_code == 403
    assert r_op_cross.json()["error_code"] == ErrorCode.FORBIDDEN_STORE_SCOPE.value

    # Admin can access both stores
    r_admin_ok = client.get("/api/products/SW-SWIM-002/overview", headers=admin_headers)
    assert r_admin_ok.status_code == 200

    # 4. Whitelisted analytics: valid template succeeds, invalid template/params rejected
    r_ask_ok = client.post(
        "/api/analytics/ask",
        headers=op_headers,
        json={"template_key": "top_pain_categories", "params": {"window_days": 30, "limit": 5}},
    )
    assert r_ask_ok.status_code == 200
    assert r_ask_ok.json()["template_key"] == "top_pain_categories"

    r_ask_cross = client.post(
        "/api/analytics/ask",
        headers=op_headers,
        json={
            "template_key": "sku_daily_trend",
            "params": {"sku_code": "SW-SWIM-002", "window_days": 14},
        },
    )
    assert r_ask_cross.status_code == 403
    assert r_ask_cross.json()["error_code"] == ErrorCode.FORBIDDEN_STORE_SCOPE.value

    r_ask_bad_tpl = client.post(
        "/api/analytics/ask",
        headers=admin_headers,
        json={"template_key": "SELECT * FROM users", "params": {}},
    )
    assert r_ask_bad_tpl.status_code == 400
    assert r_ask_bad_tpl.json()["error_code"] == ErrorCode.UNSUPPORTED_QUERY_TEMPLATE.value

    r_ask_bad_param = client.post(
        "/api/analytics/ask",
        headers=admin_headers,
        json={"template_key": "top_pain_categories", "params": {"window_days": 999, "limit": 5}},
    )
    assert r_ask_bad_param.status_code == 400
    assert r_ask_bad_param.json()["error_code"] == ErrorCode.INVALID_REQUEST.value
