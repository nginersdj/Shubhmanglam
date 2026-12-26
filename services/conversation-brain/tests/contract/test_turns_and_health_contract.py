"""Contract tests for POST /v1/turns (3.1a#11) and /healthz, /readyz (3.1a#12)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeLlmClient,
    FakeMessagingGatewayClient,
    FakeOrdersClient,
    FakeVoiceSpeechClient,
    InMemoryBrainStore,
    InMemoryBrainUnitOfWork,
    InMemoryConfigRepository,
)
from conversation_brain.main import create_app
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG, BrainSettings
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id

INTERNAL_KEY = "test-internal-key-brain"
ADMIN_KEY = "test-admin-key-brain"


def _build_test_app(
    *,
    db_healthy: bool = True,
) -> tuple[httpx.ASGITransport, InMemoryBrainStore]:
    store = InMemoryBrainStore()
    config_store = RuntimeConfigStore(
        InMemoryConfigRepository(DEFAULT_RUNTIME_CONFIG),
        defaults=DEFAULT_RUNTIME_CONFIG,
    )
    settings = BrainSettings(
        internal_api_key=INTERNAL_KEY,
        admin_api_key=ADMIN_KEY,
        enable_workers=False,
    )

    async def _db_healthcheck() -> bool:
        return db_healthy

    app = create_app(
        settings=settings,
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=FakeMessagingGatewayClient(),
        orders_client=FakeOrdersClient(),
        llm_client=FakeLlmClient(),
        voice_client=FakeVoiceSpeechClient(),
        alert_sink=FakeAlertSink(),
        config_store=config_store,
        db_healthcheck=_db_healthcheck,
    )
    return httpx.ASGITransport(app=app), store


def _valid_turn_signal(
    *,
    turn_id: str | None = None,
    trace_id: str | None = None,
    extra_fields: bool = False,
) -> dict[str, Any]:
    now_iso = datetime(2026, 12, 26, 12, 0, tzinfo=UTC).isoformat()
    tid = turn_id or generate_id("trn_")
    trc = trace_id or generate_id("trc_")
    body: dict[str, Any] = {
        "schema_version": "1.0",
        "event_id": generate_id("evt_"),
        "event_type": "user.turn.received",
        "occurred_at": now_iso,
        "trace_id": trc,
        "turn_id": tid,
        "payload": {
            "turn_id": tid,
            "channel": "whatsapp",
            "channel_user_id": "919876543210",
            "is_burst_combined": False,
            "received_at": now_iso,
            "items": [
                {
                    "item_index": 0,
                    "original_modality": "text",
                    "text": "Namaste Pandit ji",
                    "arrived_at": now_iso,
                }
            ],
        },
    }
    if extra_fields:
        body["unknown_top_field"] = "ignored_additive_field"
        body["payload"]["unknown_payload_field"] = 123
        body["payload"]["items"][0]["unknown_item_field"] = True
    return body


async def test_3_1a_11_post_v1_turns_contract_auth_dedup_and_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 3.1a#11: POST /v1/turns valid+extra, duplicate, 401, 403, and 422 no-PII."""
    monkeypatch.setenv("INTERNAL_API_KEY", INTERNAL_KEY)
    transport, _ = _build_test_app()
    headers = {
        "X-Internal-Api-Key": INTERNAL_KEY,
        "X-Caller-Service": "messaging-gateway",
    }

    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
    ) as client:
        # (a) Valid TurnReceivedSignal + extra unknown fields -> 200 Success queued
        turn_id = generate_id("trn_")
        trace_id = generate_id("trc_")
        payload = _valid_turn_signal(
            turn_id=turn_id,
            trace_id=trace_id,
            extra_fields=True,
        )
        resp_a = await client.post(
            "/v1/turns",
            json=payload,
            headers={**headers, "X-Trace-Id": trace_id},
        )
        assert resp_a.status_code == 200
        body_a = resp_a.json()
        assert body_a["schema_version"] == "1.0"
        assert body_a["status"] == "Success"
        assert body_a["data"]["turn_id"] == turn_id
        assert body_a["data"]["disposition"] == "queued"
        assert body_a["error"] is None
        assert body_a["trace_id"] == trace_id

        # (b) Duplicate turn_id -> 200 Duplicate Turn deduplicated
        resp_b = await client.post("/v1/turns", json=payload, headers=headers)
        assert resp_b.status_code == 200
        body_b = resp_b.json()
        assert body_b["status"] == "Duplicate Turn"
        assert body_b["data"]["turn_id"] == turn_id
        assert body_b["data"]["disposition"] == "deduplicated"

        # (c) Missing / wrong X-Internal-Api-Key -> 401 uniform ApiResponse envelope
        for bad_headers in (
            {"X-Caller-Service": "messaging-gateway"},
            {
                "X-Internal-Api-Key": "wrong-key",
                "X-Caller-Service": "messaging-gateway",
            },
        ):
            resp_c = await client.post("/v1/turns", json=payload, headers=bad_headers)
            assert resp_c.status_code == 401
            body_c = resp_c.json()
            assert body_c["schema_version"] == "1.0"
            assert body_c["status"] == "Unauthorized"
            assert body_c["error"] is not None
            assert body_c["trace_id"]

        # (d) Missing / blank X-Caller-Service -> 403 uniform ApiResponse envelope
        for bad_caller in (
            {"X-Internal-Api-Key": INTERNAL_KEY},
            {"X-Internal-Api-Key": INTERNAL_KEY, "X-Caller-Service": "   "},
        ):
            resp_d = await client.post("/v1/turns", json=payload, headers=bad_caller)
            assert resp_d.status_code == 403
            body_d = resp_d.json()
            assert body_d["schema_version"] == "1.0"
            assert body_d["status"] == "Forbidden"
            assert body_d["error"] is not None
            assert body_d["trace_id"]

        # (e) Empty items: [] and invalid original_modality -> 422 without raw input PII
        empty_items = _valid_turn_signal()
        empty_items["payload"]["items"] = []
        resp_e1 = await client.post("/v1/turns", json=empty_items, headers=headers)
        assert resp_e1.status_code == 422
        body_e1 = resp_e1.json()
        assert body_e1["schema_version"] == "1.0"
        assert body_e1["error"] is not None
        assert body_e1["trace_id"]
        assert "919876543210" not in resp_e1.text

        bad_modality = _valid_turn_signal()
        bad_modality["payload"]["items"][0]["original_modality"] = "video_invalid"
        bad_modality["payload"]["items"][0]["text"] = "SENSITIVE_PII_SECRET_TEXT"
        resp_e2 = await client.post("/v1/turns", json=bad_modality, headers=headers)
        assert resp_e2.status_code == 422
        body_e2 = resp_e2.json()
        assert body_e2["schema_version"] == "1.0"
        assert body_e2["error"] is not None
        assert "SENSITIVE_PII_SECRET_TEXT" not in resp_e2.text
        assert "video_invalid" not in resp_e2.text


async def test_3_1a_12_healthz_and_readyz_contract() -> None:
    """Case 3.1a#12: /healthz 200 ok; /readyz 200 ready when DB healthy, 503 down."""
    transport_ok, _ = _build_test_app(db_healthy=True)
    async with httpx.AsyncClient(
        transport=transport_ok,
        base_url="http://testserver",
    ) as client:
        hz = await client.get("/healthz")
        assert hz.status_code == 200
        assert hz.json() == {"status": "ok"}

        rz = await client.get("/readyz")
        assert rz.status_code == 200
        assert rz.json() == {"status": "ready"}

    transport_down, _ = _build_test_app(db_healthy=False)
    async with httpx.AsyncClient(
        transport=transport_down,
        base_url="http://testserver",
    ) as client:
        hz_down = await client.get("/healthz")
        assert hz_down.status_code == 200
        assert hz_down.json() == {"status": "ok"}

        rz_down = await client.get("/readyz")
        assert rz_down.status_code == 503
