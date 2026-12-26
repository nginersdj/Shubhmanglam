"""Contract tests for Task 3.3 (P8): routing endpoint & PII-safe structlog.

Covers cases 3.3#17 and 3.3#18.
"""

from __future__ import annotations

import httpx
import pytest
import structlog.testing
from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeAstrologyClient,
    FakeLlmClient,
    FakeMediaClient,
    FakeMessagingGatewayClient,
    FakeOrdersClient,
    FakeVoiceSpeechClient,
    InMemoryBrainStore,
    InMemoryBrainUnitOfWork,
    InMemoryConfigRepository,
)
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.entities import (
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.state_machine import ConsentStatus, FlowStage, TurnStatus
from conversation_brain.main import create_app
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG, BrainSettings
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id

INTERNAL_KEY = "test-internal-key-3-3"
ADMIN_KEY = "test-admin-key-3-3"


async def test_3_3_17_admin_routing_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    """Case 3.3#17: PATCH /v1/admin/users/{user_id}/routing 200, 422, 404, 401/403."""
    monkeypatch.setenv("ADMIN_API_KEY", ADMIN_KEY)
    store = InMemoryBrainStore()
    uid = generate_id("usr_")
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
    )
    store.states[uid] = ConversationState(user_id=uid)
    store.memories[uid] = UserLongTermMemory(user_id=uid)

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
        media_client=FakeMediaClient(),
        llm_client=FakeLlmClient(),
        voice_client=FakeVoiceSpeechClient(),
        alert_sink=FakeAlertSink(),
        config_store=config_store,
        db_healthcheck=_db_ok,
    )
    transport = httpx.ASGITransport(app=app)
    headers = {
        "X-Admin-Api-Key": ADMIN_KEY,
        "X-Operator-Id": "op_3_3",
        "X-Trace-Id": "trc_3_3_17",
    }

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        ok = await client.patch(
            f"/v1/admin/users/{uid}/routing",
            json={"tester_group": "alpha", "flow_override": "agent_trial"},
            headers=headers,
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["schema_version"] == "1.0"
        assert body["status"] == "Success"
        assert body["data"] == {
            "user_id": uid,
            "tester_group": "alpha",
            "flow_override": "agent_trial",
        }
        assert body["trace_id"] == "trc_3_3_17"

        bad = await client.patch(
            f"/v1/admin/users/{uid}/routing",
            json={"flow_override": "not_a_flow"},
            headers=headers,
        )
        assert bad.status_code == 422
        assert bad.json()["error"] is not None

        missing = await client.patch(
            "/v1/admin/users/usr_unknown_3_3/routing",
            json={"flow_override": "conv_v2"},
            headers=headers,
        )
        assert missing.status_code == 404
        assert missing.json()["error"] is not None

        no_key = await client.patch(
            f"/v1/admin/users/{uid}/routing",
            json={"flow_override": "legacy"},
            headers={"X-Operator-Id": "op_3_3"},
        )
        assert no_key.status_code == 401

        no_op = await client.patch(
            f"/v1/admin/users/{uid}/routing",
            json={"flow_override": "legacy"},
            headers={"X-Admin-Api-Key": ADMIN_KEY},
        )
        assert no_op.status_code == 403


async def test_3_3_18_structlog_contains_context_and_no_pii() -> None:
    """Case 3.3#18: INFO logs include context keys and never phone or transcript."""
    store = InMemoryBrainStore()
    uid = generate_id("usr_")
    phone = "919876543210"
    secret_text = "Mera private sawal yeh hai ki meri naukri kab lagegi"
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id=phone,
        consent_status=ConsentStatus.ACCEPTED,
        flow_override="conv_v2",
        reply_mode="text",
    )
    store.states[uid] = ConversationState(
        user_id=uid,
        active_flow="conv_v2",
        stage=FlowStage.BIRTH_COLLECTION,
        has_received_free_overview=False,
    )
    store.memories[uid] = UserLongTermMemory(user_id=uid)

    tid = generate_id("trn_")
    trc = generate_id("trc_")
    store.turn_queue[tid] = TurnQueueItem(
        turn_id=tid,
        user_id=uid,
        channel="whatsapp",
        channel_user_id=phone,
        payload_json={
            "turn_id": tid,
            "channel": "whatsapp",
            "channel_user_id": phone,
            "items": [{"type": "text", "text": secret_text}],
        },
        trace_id=trc,
        status=TurnStatus.QUEUED,
    )

    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [RuntimeError("boom")]
    cfg = dict(DEFAULT_RUNTIME_CONFIG)
    cfg["agent_trial_mode"] = "shadow"
    uc = ProcessTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=FakeMessagingGatewayClient(),
        alert_sink=FakeAlertSink(),
        config_store=RuntimeConfigStore(
            InMemoryConfigRepository(cfg),
            defaults=DEFAULT_RUNTIME_CONFIG,
        ),
        llm_client=llm,
        voice_client=FakeVoiceSpeechClient(),
        astrology_client=FakeAstrologyClient(),
        orders_client=FakeOrdersClient(),
        media_client=FakeMediaClient(),
    )

    with structlog.testing.capture_logs() as logs:
        await uc.claim_and_process_next()

    rendered = str(logs)
    assert phone not in rendered
    assert secret_text not in rendered
    assert any(
        entry.get("turn_id") == tid
        and entry.get("user_id") == uid
        and "trace_id" in entry
        and "flow" in entry
        and "stage" in entry
        and "status" in entry
        for entry in logs
    )
