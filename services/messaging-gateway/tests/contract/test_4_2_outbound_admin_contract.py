"""Contract tests for Task 4.2: outbound APIs, auth, envelopes, metrics, signals.

Covers: 4.2#17, 4.2#18.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import TracebackType
from typing import Any

import httpx
import pytest
from messaging_gateway.adapters.providers.registry import ChannelAdapterRegistry
from messaging_gateway.adapters.providers.whatsapp.fake import (
    FakeWhatsAppAdapter,
)
from messaging_gateway.application.admin_use_cases import GetMetricsUseCase
from messaging_gateway.main import create_app
from messaging_gateway.settings import GatewaySettings

INTERNAL_HEADERS = {
    "X-Internal-Api-Key": "internal-secret",
    "X-Caller-Service": "conversation-brain",
    "X-Idempotency-Key": "idem-contract-1",
    "X-Trace-Id": "trc_contract_01",
    "X-Turn-Id": "trn_contract_01",
}

ADMIN_HEADERS = {
    "X-Admin-Api-Key": "admin-secret",
    "X-Operator-Id": "op_tester",
    "X-Trace-Id": "trc_admin_01",
}

EXPECTED_METRIC_KEYS = frozenset(
    {
        "inbound_received",
        "inbound_deduped",
        "inbound_blocked",
        "inbound_paused",
        "bursts_flushed",
        "stt_succeeded",
        "stt_failed",
        "outbound_accepted",
        "outbound_window_closed",
        "outbound_failed",
        "outbound_uncertain",
        "outbox_pending",
        "outbox_dead_letter",
    }
)


def _build_settings(database_url: str | None = None) -> GatewaySettings:
    return GatewaySettings(
        database_url=(
            database_url
            or "postgresql+asyncpg://postgres:postgres@localhost:5433/db_gateway"
        ),
        internal_api_key="internal-secret",
        admin_api_key="admin-secret",
    )


def _assert_error_envelope(payload: dict[str, Any]) -> None:
    assert payload.get("schema_version") == "1.0"
    assert isinstance(payload.get("status"), str)
    assert isinstance(payload.get("trace_id"), str) and payload["trace_id"]
    err = payload.get("error")
    assert isinstance(err, dict)
    assert isinstance(err.get("code"), str)
    assert isinstance(err.get("message"), str)


@pytest.fixture(autouse=True)
def _set_shared_auth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERNAL_API_KEY", "internal-secret")
    monkeypatch.setenv("ADMIN_API_KEY", "admin-secret")


@pytest.mark.asyncio
async def test_4_2_17_internal_and_admin_auth_and_header_validation() -> None:
    """4.2#17: Missing/invalid keys return 401; missing caller/operator return 403."""
    app = create_app(
        _build_settings(),
        adapter_registry=ChannelAdapterRegistry(
            [FakeWhatsAppAdapter(app_secret="app-secret")]
        ),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # POST /v1/messages: missing internal key -> 401
        r = await client.post(
            "/v1/messages",
            headers={
                "X-Caller-Service": "conversation-brain",
                "X-Idempotency-Key": "k-1",
            },
            json={
                "channel": "whatsapp",
                "channel_user_id": "919876543210",
                "message_type": "text",
                "text": "hello",
            },
        )
        assert r.status_code == 401
        _assert_error_envelope(r.json())

        # POST /v1/messages: invalid internal key -> 401
        r = await client.post(
            "/v1/messages",
            headers={**INTERNAL_HEADERS, "X-Internal-Api-Key": "wrong-key"},
            json={
                "channel": "whatsapp",
                "channel_user_id": "919876543210",
                "message_type": "text",
                "text": "hello",
            },
        )
        assert r.status_code == 401
        _assert_error_envelope(r.json())

        # POST /v1/messages: missing X-Caller-Service -> 403 (shared.auth)
        r = await client.post(
            "/v1/messages",
            headers={
                "X-Internal-Api-Key": "internal-secret",
                "X-Idempotency-Key": "k-2",
            },
            json={
                "channel": "whatsapp",
                "channel_user_id": "919876543210",
                "message_type": "text",
                "text": "hello",
            },
        )
        assert r.status_code == 403
        _assert_error_envelope(r.json())

        # POST /v1/messages: missing X-Idempotency-Key -> 422
        r = await client.post(
            "/v1/messages",
            headers={
                "X-Internal-Api-Key": "internal-secret",
                "X-Caller-Service": "conversation-brain",
            },
            json={
                "channel": "whatsapp",
                "channel_user_id": "919876543210",
                "message_type": "text",
                "text": "hello",
            },
        )
        assert r.status_code == 422
        _assert_error_envelope(r.json())

        # POST /v1/activity/typing: missing internal key -> 401
        r = await client.post(
            "/v1/activity/typing",
            headers={"X-Caller-Service": "conversation-brain"},
            json={"channel": "whatsapp", "channel_user_id": "919876543210"},
        )
        assert r.status_code == 401
        _assert_error_envelope(r.json())

        # POST /v1/activity/typing: missing X-Caller-Service -> 403 (shared.auth)
        r = await client.post(
            "/v1/activity/typing",
            headers={"X-Internal-Api-Key": "internal-secret"},
            json={"channel": "whatsapp", "channel_user_id": "919876543210"},
        )
        assert r.status_code == 403
        _assert_error_envelope(r.json())

        # GET /v1/users/whatsapp/{id}/reachability: missing key -> 401
        r = await client.get(
            "/v1/users/whatsapp/919876543210/reachability",
            headers={"X-Caller-Service": "conversation-brain"},
        )
        assert r.status_code == 401
        _assert_error_envelope(r.json())

        # GET /v1/users/whatsapp/{id}/reachability: missing X-Caller-Service -> 403
        r = await client.get(
            "/v1/users/whatsapp/919876543210/reachability",
            headers={"X-Internal-Api-Key": "internal-secret"},
        )
        assert r.status_code == 403
        _assert_error_envelope(r.json())

        # GET /v1/admin/metrics: missing/invalid admin key -> 401
        r = await client.get(
            "/v1/admin/metrics",
            headers={"X-Operator-Id": "op_tester"},
        )
        assert r.status_code == 401
        _assert_error_envelope(r.json())

        r = await client.get(
            "/v1/admin/metrics",
            headers={"X-Admin-Api-Key": "wrong-key", "X-Operator-Id": "op_tester"},
        )
        assert r.status_code == 401
        _assert_error_envelope(r.json())

        # GET /v1/admin/metrics: missing X-Operator-Id -> 403 (shared.auth)
        r = await client.get(
            "/v1/admin/metrics",
            headers={"X-Admin-Api-Key": "admin-secret"},
        )
        assert r.status_code == 403
        _assert_error_envelope(r.json())


class _FakeOutboxRepoForMetrics:
    async def count_by_status(self) -> dict[str, int]:
        return {"pending": 2, "dead_letter": 1}


class _FakeMetricsUoW:
    def __init__(self) -> None:
        self.outbox = _FakeOutboxRepoForMetrics()

    async def __aenter__(self) -> _FakeMetricsUoW:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        return None


@pytest.mark.asyncio
async def test_4_2_17_admin_metrics_envelope_contract() -> None:
    """4.2#17: GET /v1/admin/metrics returns 13-field AdminMetricsEnvelope."""
    app = create_app(
        _build_settings(),
        adapter_registry=ChannelAdapterRegistry(
            [FakeWhatsAppAdapter(app_secret="app-secret")]
        ),
    )
    app.state.container.get_metrics = GetMetricsUseCase(
        lambda: _FakeMetricsUoW(),  # type: ignore[arg-type,return-value]
        app.state.container.metrics,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r = await client.get("/v1/admin/metrics", headers=ADMIN_HEADERS)

    assert r.status_code == 200
    body = r.json()
    assert body["schema_version"] == "1.0"
    assert body["status"] == "Success"
    assert body["error"] is None
    assert isinstance(body["trace_id"], str) and body["trace_id"]
    data = body["data"]
    assert isinstance(data, dict)
    assert set(data.keys()) == EXPECTED_METRIC_KEYS
    for key in EXPECTED_METRIC_KEYS:
        assert isinstance(data[key], int) and not isinstance(data[key], bool)


def test_4_2_18_delivery_status_signal_envelope_contract() -> None:
    """4.2#18: message.delivery.updated SignalEnvelope matches events.md §2."""
    from messaging_gateway.domain import rules

    builder = getattr(rules, "build_delivery_updated_envelope", None)
    assert builder is not None, (
        "Expected build_delivery_updated_envelope helper in domain/rules.py "
        "matching events.md §2 SignalEnvelope schema"
    )

    updated_at = datetime(2026, 12, 24, 10, 1, 5, tzinfo=UTC)
    envelope: dict[str, Any] = builder(
        event_id="evt_019abcdef",
        message_id="msg_019abcdef",
        turn_id="trn_019abcdef",
        trace_id="trc_019abcdef",
        channel="whatsapp",
        channel_user_id="919876543210",
        status="Delivered",
        failure_reason=None,
        updated_at=updated_at,
    )

    assert envelope["schema_version"] == "1.0"
    assert envelope["event_id"] == "evt_019abcdef"
    assert envelope["event_type"] == "message.delivery.updated"
    assert envelope["occurred_at"] == "2026-12-24T10:01:05Z"
    assert envelope["trace_id"] == "trc_019abcdef"
    assert envelope["turn_id"] == "trn_019abcdef"
    assert envelope["payload"] == {
        "message_id": "msg_019abcdef",
        "turn_id": "trn_019abcdef",
        "channel": "whatsapp",
        "channel_user_id": "919876543210",
        "status": "Delivered",
        "failure_reason": None,
        "updated_at": "2026-12-24T10:01:05Z",
    }
