"""Contract tests for Task 3.2c-fix1 (3.2c-fix1#01, #07, #09)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from typing import Any

import httpx
import pytest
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
    SentMessageCall,
)
from conversation_brain.adapters.clients.gateway_client import (
    HttpMessagingGatewayClient,
)
from conversation_brain.adapters.clients.orders_client import HttpOrdersClient
from conversation_brain.adapters.providers.fake_scripture_adapter import (
    FakeScriptureAdapter,
)
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.entities import (
    BirthProfile,
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    ProfileConfirmStatus,
    TurnStatus,
)
from conversation_brain.main import create_app
from conversation_brain.ports.clients import EntitlementCheckResult
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG, BrainSettings
from fastapi.testclient import TestClient
from shared.config_store import RuntimeConfigStore
from shared.http_client import SharedHttpClient
from shared.ids import generate_id

FIXED_NOW = datetime(2026, 6, 15, 10, 0, 0, tzinfo=UTC)


def _make_config_store() -> RuntimeConfigStore:
    return RuntimeConfigStore(
        InMemoryConfigRepository(dict(DEFAULT_RUNTIME_CONFIG)),
        defaults=DEFAULT_RUNTIME_CONFIG,
    )


def _assert_interactive_buttons_payload(call: SentMessageCall) -> None:
    assert call.message_type == "interactive"
    assert isinstance(call.interactive, dict)
    payload = call.interactive
    assert "type" not in payload
    assert payload.get("subtype") == "buttons"
    body_text = payload.get("body_text")
    assert isinstance(body_text, str) and body_text.strip()
    buttons = payload.get("buttons")
    assert isinstance(buttons, list) and 1 <= len(buttons) <= 3
    for btn in buttons:
        assert isinstance(btn, dict)
        assert isinstance(btn.get("id"), str) and btn["id"].strip()
        assert isinstance(btn.get("title"), str) and btn["title"].strip()


def _build_use_case(
    store: InMemoryBrainStore,
    gateway: FakeMessagingGatewayClient,
    orders: FakeOrdersClient | None = None,
) -> ProcessTurnUseCase:
    return ProcessTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gateway,
        alert_sink=FakeAlertSink(),
        config_store=_make_config_store(),
        llm_client=FakeLlmClient(),
        voice_client=FakeVoiceSpeechClient(),
        astrology_client=FakeAstrologyClient(),
        orders_client=orders or FakeOrdersClient(),
        media_client=FakeMediaClient(),
        scripture_port=FakeScriptureAdapter(),
        clock=lambda: FIXED_NOW,
    )


def _enqueue(store: InMemoryBrainStore, user_id: str, text: str) -> None:
    tid = generate_id("trn_")
    store.turn_queue[tid] = TurnQueueItem(
        turn_id=tid,
        user_id=user_id,
        channel="whatsapp",
        channel_user_id="919876543210",
        trace_id=generate_id("trc_"),
        payload_json={"items": [{"item_type": "text", "text": text}]},
        status=TurnStatus.QUEUED,
        created_at=FIXED_NOW,
    )


async def test_3_2c_fix1_01_interactive_buttons_conform_to_gateway_contract() -> None:
    """Case 3.2c-fix1#01: read-back, precautionary & language buttons match schema."""
    # (a) Read-back confirmation button message
    store_rb = InMemoryBrainStore()
    uid_rb = generate_id("usr_")
    store_rb.users[uid_rb] = UserAccount(
        user_id=uid_rb,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
    )
    store_rb.states[uid_rb] = ConversationState(
        user_id=uid_rb,
        stage=FlowStage.BIRTH_COLLECTION,
    )
    store_rb.memories[uid_rb] = UserLongTermMemory(user_id=uid_rb)
    _enqueue(store_rb, uid_rb, "15 August 1992, 2:30 PM, Jaipur")
    gw_rb = FakeMessagingGatewayClient()
    await _build_use_case(store_rb, gw_rb).claim_and_process_next()
    rb_buttons = [m for m in gw_rb.sent_messages if m.interactive is not None]
    assert rb_buttons, "Expected read-back interactive buttons message"
    for msg in rb_buttons:
        _assert_interactive_buttons_payload(msg)

    # (b) Precautionary confirmation button message
    store_pr = InMemoryBrainStore()
    uid_pr = generate_id("usr_")
    pid_pr = generate_id("prf_")
    store_pr.users[uid_pr] = UserAccount(
        user_id=uid_pr,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
        active_profile_id=pid_pr,
    )
    store_pr.profiles[pid_pr] = BirthProfile(
        profile_id=pid_pr,
        user_id=uid_pr,
        relationship="self",
        display_name="Aarav Sharma",
        birth_date=date(1992, 8, 15),
        birth_time=time(14, 30),
        time_accuracy="Exact",
        resolved_city="Jaipur",
        resolved_state="Rajasthan",
        latitude=26.9124,
        longitude=75.7873,
        kundli_id="knd_pr_1",
        chart_media_id="med_pr_1",
        confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
    )
    store_pr.states[uid_pr] = ConversationState(
        user_id=uid_pr,
        stage=FlowStage.POST_OVERVIEW,
        has_received_free_overview=True,
    )
    store_pr.memories[uid_pr] = UserLongTermMemory(user_id=uid_pr)
    orders_pr = FakeOrdersClient()
    orders_pr.default_entitlement = EntitlementCheckResult(
        eligible=True,
        credits_required=1,
        available_credits=5,
        held_credits=0,
        shortfall_credits=0,
        resolved_action_type="deep_question",
    )
    _enqueue(store_pr, uid_pr, "Meri naukri aur career ke baare mein vistar se bataiye")
    gw_pr = FakeMessagingGatewayClient()
    await _build_use_case(store_pr, gw_pr, orders=orders_pr).claim_and_process_next()
    pr_buttons = [m for m in gw_pr.sent_messages if m.interactive is not None]
    assert pr_buttons, "Expected precautionary confirm interactive buttons message"
    for msg in pr_buttons:
        _assert_interactive_buttons_payload(msg)

    # (c) 2-turn language auto-switch button message
    store_lg = InMemoryBrainStore()
    uid_lg = generate_id("usr_")
    store_lg.users[uid_lg] = UserAccount(
        user_id=uid_lg,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
        language="hinglish",
        non_hinglish_streak=1,
        last_detected_non_hinglish="english",
    )
    store_lg.states[uid_lg] = ConversationState(
        user_id=uid_lg,
        stage=FlowStage.BIRTH_COLLECTION,
    )
    store_lg.memories[uid_lg] = UserLongTermMemory(user_id=uid_lg)
    _enqueue(store_lg, uid_lg, "Please tell me what details you need for my chart.")
    gw_lg = FakeMessagingGatewayClient()
    await _build_use_case(store_lg, gw_lg).claim_and_process_next()
    lg_buttons = [m for m in gw_lg.sent_messages if m.interactive is not None]
    assert lg_buttons, "Expected language auto-switch interactive buttons message"
    for msg in lg_buttons:
        _assert_interactive_buttons_payload(msg)


async def test_3_2c_fix1_07_orders_direct_spend_and_gateway_error_message() -> None:
    """Case 3.2c-fix1#07: DirectSpendData service_order_id & gateway error.message."""

    # (a) HttpOrdersClient.spend_credits parses service_order_id
    def _orders_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/credits/spend"
        return httpx.Response(
            200,
            json={
                "schema_version": "1.0",
                "status": "Success",
                "data": {
                    "service_order_id": "sor_123",
                    "credits_spent": 1,
                    "available_credits": 4,
                },
                "error": None,
                "trace_id": "trc_1",
            },
        )

    orders_http = SharedHttpClient(
        caller_service="conversation-brain",
        internal_api_key="test-key",
        base_url="http://orders-payments:8006",
        transport=httpx.MockTransport(_orders_handler),
    )
    try:
        orders_client = HttpOrdersClient(orders_http)
        spend = await orders_client.spend_credits(
            user_id="usr_1",
            action_type="profile_edit",
            idempotency_key="idem_spend_1",
        )
        assert spend.status == "Success"
        assert spend.service_order_id == "sor_123"
    finally:
        await orders_http.aclose()

    # (b) HttpMessagingGatewayClient.send_message surfaces error.message
    def _gw_handler_with_error(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/messages"
        return httpx.Response(
            200,
            json={
                "schema_version": "1.0",
                "status": "Failed",
                "data": {
                    "message_id": None,
                    "used_text_fallback": False,
                },
                "error": {"code": "BLOCKED", "message": "Blocked"},
                "trace_id": "trc_2",
            },
        )

    gw_http = SharedHttpClient(
        caller_service="conversation-brain",
        internal_api_key="test-key",
        base_url="http://messaging-gateway:8001",
        transport=httpx.MockTransport(_gw_handler_with_error),
    )
    try:
        gw_client = HttpMessagingGatewayClient(gw_http)
        res = await gw_client.send_message(
            channel="whatsapp",
            channel_user_id="919876543210",
            message_type="text",
            idempotency_key="idem_gw_1",
            text="Namaste",
        )
        assert res.status == "Failed"
        assert res.failure_reason == "Blocked"
    finally:
        await gw_http.aclose()

    # (b2) Null error falls back gracefully with failure_reason=None
    def _gw_handler_null_error(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "schema_version": "1.0",
                "status": "Failed",
                "data": {"message_id": None, "used_text_fallback": False},
                "error": None,
                "trace_id": "trc_3",
            },
        )

    gw_http_null = SharedHttpClient(
        caller_service="conversation-brain",
        internal_api_key="test-key",
        base_url="http://messaging-gateway:8001",
        transport=httpx.MockTransport(_gw_handler_null_error),
    )
    try:
        gw_client_null = HttpMessagingGatewayClient(gw_http_null)
        res_null = await gw_client_null.send_message(
            channel="whatsapp",
            channel_user_id="919876543210",
            message_type="text",
            idempotency_key="idem_gw_2",
            text="Namaste",
        )
        assert res_null.status == "Failed"
        assert res_null.failure_reason is None
    finally:
        await gw_http_null.aclose()


def test_3_2c_fix1_09_delivery_status_callback_enforces_caller_service(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 3.2c-fix1#09: /v1/callbacks/delivery-status allows messaging-gateway."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")
    settings = BrainSettings(
        database_url="postgresql+asyncpg://postgres:postgres@localhost:5433/db_brain",
        internal_api_key="test-internal-key",
        admin_api_key="test-admin-key",
    )
    store = InMemoryBrainStore()
    app = create_app(
        settings=settings,
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=FakeMessagingGatewayClient(),
        alert_sink=FakeAlertSink(),
        config_store=_make_config_store(),
    )
    client = TestClient(app)
    body: dict[str, Any] = {
        "schema_version": "1.0",
        "event_id": generate_id("evt_"),
        "event_type": "message.delivery.updated",
        "occurred_at": FIXED_NOW.isoformat(),
        "trace_id": generate_id("trc_"),
        "payload": {
            "message_id": "msg_1",
            "turn_id": "trn_1",
            "channel": "whatsapp",
            "channel_user_id": "919876543210",
            "status": "Delivered",
            "failure_reason": None,
            "updated_at": FIXED_NOW.isoformat(),
        },
    }

    bad_resp = client.post(
        "/v1/callbacks/delivery-status",
        json=body,
        headers={
            "X-Internal-Api-Key": "test-internal-key",
            "X-Caller-Service": "orders-payments",
        },
    )
    assert bad_resp.status_code == 403

    ok_resp = client.post(
        "/v1/callbacks/delivery-status",
        json=body,
        headers={
            "X-Internal-Api-Key": "test-internal-key",
            "X-Caller-Service": "messaging-gateway",
        },
    )
    assert ok_resp.status_code == 200
