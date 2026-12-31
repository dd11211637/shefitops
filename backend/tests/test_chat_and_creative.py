from decimal import Decimal
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.harness.llm_client import LLMResponse
from app.main import create_app


def _login_admin(client: TestClient) -> dict[str, str]:
    settings = get_settings()
    resp = client.post(
        "/api/auth/login",
        json={
            "username": settings.seed_admin_username,
            "password": settings.seed_admin_password,
        },
    )
    assert resp.status_code == 200
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_agent_chat_grounded_in_sku_data():
    app = create_app()
    client = TestClient(app)
    headers = _login_admin(client)

    fake_resp = LLMResponse(
        content=(
            "基于 SW-SHAPE-001 近期卷边差评，建议在英文五点卖点中强调"
            "双层防滑硅胶腰边与选码建议。"
        ),
        model="deepseek-chat",
        prompt_tokens=300,
        completion_tokens=80,
        cost_usd=Decimal("0.000120"),
        latency_ms=420,
        retry_count=0,
        trace_id="llm_test_chat_01",
    )

    with patch("app.api.agents.LLMClient.chat_completion", return_value=fake_resp) as mock_llm:
        resp = client.post(
            "/api/agent/chat",
            headers=headers,
            json={
                "sku_id": "SW-SHAPE-001",
                "messages": [{"role": "user", "content": "帮我分析这款塑身衣的核心差评"}],
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["sku_context"]["sku_code"] == "SW-SHAPE-001"
    assert "卷边" in body["reply"]
    # Verify real DB data was injected into the system prompt sent to LLM
    sent_messages = mock_llm.call_args.args[0]
    assert sent_messages[0]["role"] == "system"
    assert "SW-SHAPE-001" in sent_messages[0]["content"]


def test_creative_generate_image_blocks_forbidden_claim():
    app = create_app()
    client = TestClient(app)
    headers = _login_admin(client)

    resp = client.post(
        "/api/creative/generate-image",
        headers=headers,
        json={
            "prompt": (
                "FDA approved shapewear that cures back pain and guarantees instant weight loss"
            ),
            "sku_code": "SW-SHAPE-001",
        },
    )
    assert resp.status_code == 422
    assert resp.json()["error_code"] == "INVALID_REQUEST"
    assert "合规拦截" in resp.json()["message"]
