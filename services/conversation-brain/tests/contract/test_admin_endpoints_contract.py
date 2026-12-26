"""Contract tests for Task 3.1b admin endpoints (3.1b#14, 3.1b#15, 3.1b#16)."""

from __future__ import annotations

import httpx
import pytest
from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeLlmClient,
    FakeMediaClient,
    FakeMessagingGatewayClient,
    FakeOrdersClient,
    FakeVoiceSpeechClient,
    InMemoryBrainStore,
    InMemoryBrainUnitOfWork,
    InMemoryConfigRepository,
)
from conversation_brain.domain.entities import (
    ChatMessage,
    ConversationState,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.main import create_app
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG, BrainSettings
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id

INTERNAL_KEY = "test-internal-key-brain"
ADMIN_KEY = "test-admin-key-brain"


def _build_admin_test_app() -> tuple[
    httpx.ASGITransport, InMemoryBrainStore, FakeMediaClient, RuntimeConfigStore
]:
    store = InMemoryBrainStore()
    media = FakeMediaClient()
    config_store = RuntimeConfigStore(
        InMemoryConfigRepository(DEFAULT_RUNTIME_CONFIG),
        defaults=DEFAULT_RUNTIME_CONFIG,
    )
    settings = BrainSettings(
        internal_api_key=INTERNAL_KEY,
        admin_api_key=ADMIN_KEY,
        enable_workers=False,
    )

    async def _db_ok() -> bool:
        return True

    app = create_app(
        settings=settings,
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=FakeMessagingGatewayClient(),
        orders_client=FakeOrdersClient(),
        media_client=media,
        llm_client=FakeLlmClient(),
        voice_client=FakeVoiceSpeechClient(),
        alert_sink=FakeAlertSink(),
        config_store=config_store,
        db_healthcheck=_db_ok,
    )
    return httpx.ASGITransport(app=app), store, media, config_store


async def test_3_1b_14_admin_resume_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    """Case 3.1b#14: POST /v1/admin/users/{id}/resume 200, 404, 401, 403."""
    monkeypatch.setenv("ADMIN_API_KEY", ADMIN_KEY)
    transport, store, _, _ = _build_admin_test_app()
    uid = generate_id("usr_")
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        abuse_paused=True,
        abuse_strike_count=2,
        is_underage_blocked=True,
    )
    store.states[uid] = ConversationState(user_id=uid)
    store.memories[uid] = UserLongTermMemory(user_id=uid)

    admin_headers = {
        "X-Admin-Api-Key": ADMIN_KEY,
        "X-Operator-Id": "op_test",
        "X-Trace-Id": "trc_resume_1",
    }

    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        ok = await client.post(f"/v1/admin/users/{uid}/resume", headers=admin_headers)
        assert ok.status_code == 200
        body = ok.json()
        assert body["schema_version"] == "1.0"
        assert body["status"] == "Success"
        assert body["data"] == {
            "user_id": uid,
            "abuse_paused": False,
            "is_underage_blocked": False,
        }
        assert body["trace_id"] == "trc_resume_1"

        missing = await client.post(
            "/v1/admin/users/usr_missing/resume", headers=admin_headers
        )
        assert missing.status_code == 404
        assert missing.json()["error"] is not None

        unauth = await client.post(
            f"/v1/admin/users/{uid}/resume",
            headers={"X-Admin-Api-Key": "wrong", "X-Operator-Id": "op_test"},
        )
        assert unauth.status_code == 401
        assert unauth.json()["error"] is not None

        no_op = await client.post(
            f"/v1/admin/users/{uid}/resume",
            headers={"X-Admin-Api-Key": ADMIN_KEY, "X-Operator-Id": "   "},
        )
        assert no_op.status_code == 403
        assert no_op.json()["error"] is not None


async def test_3_1b_15_admin_routing_and_delete_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 3.1b#15: PATCH routing & DELETE user 200, 422, 404, 401/403."""
    monkeypatch.setenv("ADMIN_API_KEY", ADMIN_KEY)
    transport, store, media, _ = _build_admin_test_app()
    uid = generate_id("usr_")
    store.users[uid] = UserAccount(
        user_id=uid, channel="whatsapp", channel_user_id="919876543211"
    )
    store.states[uid] = ConversationState(user_id=uid)
    store.memories[uid] = UserLongTermMemory(user_id=uid)
    store.chat_messages.append(
        ChatMessage(
            id=generate_id("cmsg_"),
            user_id=uid,
            direction="inbound",
            content_text="voice",
            audio_media_id="med_u1",
        )
    )

    headers = {"X-Admin-Api-Key": ADMIN_KEY, "X-Operator-Id": "op_test"}

    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        r_ok = await client.patch(
            f"/v1/admin/users/{uid}/routing",
            json={"tester_group": "beta", "flow_override": "conv_v2"},
            headers=headers,
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["data"] == {
            "user_id": uid,
            "tester_group": "beta",
            "flow_override": "conv_v2",
        }

        r_bad = await client.patch(
            f"/v1/admin/users/{uid}/routing",
            json={"flow_override": "invalid"},
            headers=headers,
        )
        assert r_bad.status_code == 422
        assert r_bad.json()["error"] is not None

        r_unauth = await client.patch(
            f"/v1/admin/users/{uid}/routing",
            json={"tester_group": "beta"},
            headers={"X-Operator-Id": "op_test"},
        )
        assert r_unauth.status_code == 401

        d_ok = await client.delete(f"/v1/admin/users/{uid}", headers=headers)
        assert d_ok.status_code == 200
        assert d_ok.json()["data"] == {"user_id": uid, "media_deleted_count": 1}
        assert len(media.batch_delete_calls) == 1

        d_missing = await client.delete(f"/v1/admin/users/{uid}", headers=headers)
        assert d_missing.status_code == 404
        assert d_missing.json()["error"] is not None


async def test_3_1b_16_admin_config_and_metrics_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 3.1b#16: GET/PATCH /v1/admin/config & GET /v1/admin/metrics."""
    monkeypatch.setenv("ADMIN_API_KEY", ADMIN_KEY)
    transport, _, _, config_store = _build_admin_test_app()
    headers = {"X-Admin-Api-Key": ADMIN_KEY, "X-Operator-Id": "op_cfg"}

    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        g_ok = await client.get("/v1/admin/config", headers=headers)
        assert g_ok.status_code == 200
        assert g_ok.json()["status"] == "Success"
        assert g_ok.json()["data"]["default_flow"] == "legacy"

        p_ok = await client.patch(
            "/v1/admin/config",
            json={"abuse_handover_strikes": 3, "default_flow": "conv_v2"},
            headers=headers,
        )
        assert p_ok.status_code == 200
        assert await config_store.get("abuse_handover_strikes") == 3
        assert await config_store.get("default_flow") == "conv_v2"

        p_bad = await client.patch(
            "/v1/admin/config",
            json={"abuse_handover_strikes": "not_an_int"},
            headers=headers,
        )
        assert p_bad.status_code == 422
        assert p_bad.json()["error"] is not None

        m_ok = await client.get("/v1/admin/metrics", headers=headers)
        assert m_ok.status_code == 200
        assert isinstance(m_ok.json()["data"], dict)

        g_unauth = await client.get("/v1/admin/config")
        assert g_unauth.status_code == 401

        p_no_op = await client.patch(
            "/v1/admin/config",
            json={"default_flow": "legacy"},
            headers={"X-Admin-Api-Key": ADMIN_KEY},
        )
        assert p_no_op.status_code == 403
