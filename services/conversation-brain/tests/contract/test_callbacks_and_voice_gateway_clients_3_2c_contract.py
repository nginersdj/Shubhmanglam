"""Contract tests for Task 3.2c: callbacks & Voice/Gateway clients (3.2c#11, #17)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest
from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeMessagingGatewayClient,
    InMemoryBrainStore,
    InMemoryBrainUnitOfWork,
    InMemoryConfigRepository,
)
from conversation_brain.adapters.clients.gateway_client import (
    HttpMessagingGatewayClient,
)
from conversation_brain.adapters.clients.voice_client import HttpVoiceSpeechClient
from conversation_brain.domain.entities import (
    ConversationState,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.state_machine import ConsentStatus, FlowStage
from conversation_brain.main import create_app
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG, BrainSettings
from fastapi.testclient import TestClient
from shared.config_store import RuntimeConfigStore
from shared.http_client import SharedHttpClient
from shared.ids import generate_id

FIXED_NOW = datetime(2026, 6, 15, 10, 0, 0, tzinfo=UTC)


def _make_test_client(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[TestClient, InMemoryBrainStore]:
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")
    settings = BrainSettings(
        database_url="postgresql+asyncpg://postgres:postgres@localhost:5433/db_brain",
        internal_api_key="test-internal-key",
        admin_api_key="test-admin-key",
    )
    store = InMemoryBrainStore()
    uid = generate_id("usr_")
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
    )
    store.states[uid] = ConversationState(
        user_id=uid,
        stage=FlowStage.POST_OVERVIEW,
        has_received_free_overview=True,
    )
    store.memories[uid] = UserLongTermMemory(user_id=uid)

    app = create_app(
        settings=settings,
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=FakeMessagingGatewayClient(),
        alert_sink=FakeAlertSink(),
        config_store=RuntimeConfigStore(
            InMemoryConfigRepository(dict(DEFAULT_RUNTIME_CONFIG)),
            defaults=DEFAULT_RUNTIME_CONFIG,
        ),
    )
    return TestClient(app), store


def _payment_payload(
    user_id: str, verification_source: str = "automatic_gateway"
) -> dict[str, object]:
    return {
        "schema_version": "1.0",
        "event_id": generate_id("evt_"),
        "event_type": "payment.confirmed",
        "occurred_at": FIXED_NOW.isoformat(),
        "trace_id": generate_id("trc_"),
        "payload": {
            "order_id": "ord_1",
            "user_id": user_id,
            "pack_id": "pack_3_questions",
            "credits_granted": 3,
            "new_available_balance": 3,
            "verification_source": verification_source,
            "amount": {"amount_minor": 9900, "currency": "INR"},
        },
    }


def _credits_payload(
    user_id: str, release_reason: str = "timeout_auto_release"
) -> dict[str, object]:
    return {
        "schema_version": "1.0",
        "event_id": generate_id("evt_"),
        "event_type": "credits.released",
        "occurred_at": FIXED_NOW.isoformat(),
        "trace_id": generate_id("trc_"),
        "payload": {
            "hold_id": "hld_1",
            "user_id": user_id,
            "credits_released": 1,
            "new_available_balance": 4,
            "release_reason": release_reason,
            "note": None,
        },
    }


def _delivery_payload(status: str = "Delivered") -> dict[str, object]:
    return {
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
            "status": status,
            "failure_reason": None,
            "updated_at": FIXED_NOW.isoformat(),
        },
    }


def test_3_2c_11_callback_endpoints_auth_roles_validation_and_404_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 3.2c#11: /v1/callbacks/* return 401/403/422/404 with uniform envelope."""
    client, store = _make_test_client(monkeypatch)
    uid = next(iter(store.users))

    # (a) Missing/wrong X-Internal-Api-Key -> 401 on all 3 callbacks
    for path, body in (
        ("/v1/callbacks/payment-confirmed", _payment_payload(uid)),
        ("/v1/callbacks/credits-released", _credits_payload(uid)),
        ("/v1/callbacks/delivery-status", _delivery_payload()),
    ):
        resp = client.post(
            path,
            json=body,
            headers={
                "X-Internal-Api-Key": "wrong",
                "X-Caller-Service": "orders-payments",
            },
        )
        assert resp.status_code == 401
        data = resp.json()
        assert {"schema_version", "status", "data", "error", "trace_id"} <= set(data)

    # (b) Non-orders-payments caller on payment/credit callbacks -> 403
    for path, body in (
        ("/v1/callbacks/payment-confirmed", _payment_payload(uid)),
        ("/v1/callbacks/credits-released", _credits_payload(uid)),
    ):
        resp = client.post(
            path,
            json=body,
            headers={
                "X-Internal-Api-Key": "test-internal-key",
                "X-Caller-Service": "messaging-gateway",
            },
        )
        assert resp.status_code == 403
        data = resp.json()
        assert {"schema_version", "status", "data", "error", "trace_id"} <= set(data)

    # (c) Invalid enum value -> 422
    r_pay_enum = client.post(
        "/v1/callbacks/payment-confirmed",
        json=_payment_payload(uid, verification_source="invalid_source"),
        headers={
            "X-Internal-Api-Key": "test-internal-key",
            "X-Caller-Service": "orders-payments",
        },
    )
    assert r_pay_enum.status_code == 422
    r_cr_enum = client.post(
        "/v1/callbacks/credits-released",
        json=_credits_payload(uid, release_reason="unknown_reason"),
        headers={
            "X-Internal-Api-Key": "test-internal-key",
            "X-Caller-Service": "orders-payments",
        },
    )
    assert r_cr_enum.status_code == 422
    r_del_enum = client.post(
        "/v1/callbacks/delivery-status",
        json=_delivery_payload(status="Bounced"),
        headers={
            "X-Internal-Api-Key": "test-internal-key",
            "X-Caller-Service": "messaging-gateway",
        },
    )
    assert r_del_enum.status_code == 422

    # (d) Unknown user_id on payment/credit callbacks -> 404
    for path, body in (
        ("/v1/callbacks/payment-confirmed", _payment_payload("usr_does_not_exist")),
        ("/v1/callbacks/credits-released", _credits_payload("usr_does_not_exist")),
    ):
        resp = client.post(
            path,
            json=body,
            headers={
                "X-Internal-Api-Key": "test-internal-key",
                "X-Caller-Service": "orders-payments",
            },
        )
        assert resp.status_code == 404
        data = resp.json()
        assert {"schema_version", "status", "data", "error", "trace_id"} <= set(data)


async def test_3_2c_17_http_voice_and_gateway_clients_headers_and_extra_ignore() -> (
    None
):
    """Case 3.2c#17: HttpVoiceSpeechClient & HttpMessagingGatewayClient contract."""
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if request.url.path == "/v1/tts":
            return httpx.Response(
                200,
                json={
                    "schema_version": "1.0",
                    "status": "Success",
                    "data": {
                        "audio_media_id": "med_tts_1",
                        "audio_duration_sec": 12.5,
                        "unknown_future_field": "ignored",
                    },
                    "error": None,
                    "trace_id": "trc_v1",
                },
            )
        if request.url.path == "/v1/messages":
            return httpx.Response(
                200,
                json={
                    "schema_version": "1.0",
                    "status": "Accepted",
                    "data": {
                        "message_id": "msg_out_1",
                        "used_text_fallback": False,
                        "extra_field": 123,
                    },
                    "error": None,
                    "trace_id": "trc_g1",
                },
            )
        return httpx.Response(
            200,
            json={
                "schema_version": "1.0",
                "status": "Success",
                "data": {
                    "reachable": True,
                    "reason": "Window Open",
                    "window_expires_at": "2026-06-16T10:00:00Z",
                    "extra_meta": "ok",
                },
                "error": None,
                "trace_id": "trc_r1",
            },
        )

    transport = httpx.MockTransport(handler)
    voice_http = SharedHttpClient(
        base_url="http://voice-speech:8002",
        caller_service="conversation-brain",
        internal_api_key="test-internal-key",
        transport=transport,
    )
    gw_http = SharedHttpClient(
        base_url="http://messaging-gateway:8001",
        caller_service="conversation-brain",
        internal_api_key="test-internal-key",
        transport=transport,
    )

    try:
        voice_client = HttpVoiceSpeechClient(voice_http)
        tts_res = await voice_client.generate_tts(
            text="Shubh samay aa raha hai.",
            language="hinglish",
            priority="paid",
            turn_id="trn_1",
            part_index=1,
            protected_terms=["Ananya Verma"],
        )
        assert tts_res["status"] == "Success"

        gw_client = HttpMessagingGatewayClient(gw_http)
        send_res = await gw_client.send_message(
            channel="whatsapp",
            channel_user_id="919876543210",
            message_type="text",
            idempotency_key="msg:trn_1:p1:a1",
            text="Namaste",
            turn_id="trn_1",
        )
        assert send_res.status == "Accepted"
        assert send_res.message_id == "msg_out_1"

        reach_res = await gw_client.check_reachability(
            channel="whatsapp",
            channel_user_id="919876543210",
        )
        assert reach_res.reachable is True
        assert reach_res.reason == "Window Open"
    finally:
        await voice_http.aclose()
        await gw_http.aclose()

    tts_req, send_req, reach_req = captured
    assert tts_req.headers["X-Internal-Api-Key"] == "test-internal-key"
    assert tts_req.headers["X-Caller-Service"] == "conversation-brain"
    tts_body = json.loads(tts_req.content.decode())
    assert tts_body["priority"] == "paid"
    assert tts_body["protected_terms"] == ["Ananya Verma"]
    assert tts_body["turn_id"] == "trn_1"
    assert tts_body["part_index"] == 1

    assert send_req.headers["X-Internal-Api-Key"] == "test-internal-key"
    assert send_req.headers["X-Caller-Service"] == "conversation-brain"
    assert send_req.headers["X-Idempotency-Key"] == "msg:trn_1:p1:a1"
    assert reach_req.headers["X-Internal-Api-Key"] == "test-internal-key"
    assert reach_req.headers["X-Caller-Service"] == "conversation-brain"
