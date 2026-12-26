"""Contract test for HttpOrdersClient against orders-payments.yaml (3.1a#13)."""

from __future__ import annotations

import json

import httpx
import pytest
from conversation_brain.adapters.clients.orders_client import HttpOrdersClient
from conversation_brain.domain.errors import OrdersPermanentError, OrdersTransientError
from shared.http_client import SharedHttpClient
from shared.ids import generate_id


async def test_3_1a_13_http_orders_client_release_hold_contract() -> None:
    """Case 3.1a#13: release_hold sends headers/body & maps 200 vs 404/400 vs 503."""
    captured_requests: list[httpx.Request] = []
    status_sequence = [200, 404, 400, 503]

    def _handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        code = status_sequence.pop(0)
        if code == 200:
            return httpx.Response(
                200,
                json={
                    "schema_version": "1.0",
                    "status": "Success",
                    "data": {
                        "hold_id": "hld_contract_1",
                        "credits_released": 1,
                    },
                    "error": None,
                    "trace_id": request.headers.get("X-Trace-Id", "trc_test"),
                },
            )
        if code == 404:
            return httpx.Response(
                404,
                json={
                    "schema_version": "1.0",
                    "status": "Hold Expired / Not Found",
                    "data": None,
                    "error": {"code": "NOT_FOUND", "message": "Hold not found"},
                    "trace_id": request.headers.get("X-Trace-Id", "trc_test"),
                },
            )
        if code == 400:
            return httpx.Response(
                400,
                json={
                    "schema_version": "1.0",
                    "status": "Invalid Input",
                    "data": None,
                    "error": {"code": "INVALID_INPUT", "message": "Bad hold id"},
                    "trace_id": request.headers.get("X-Trace-Id", "trc_test"),
                },
            )
        return httpx.Response(
            503,
            json={
                "schema_version": "1.0",
                "status": "Service Unavailable",
                "data": None,
                "error": {"code": "UNAVAILABLE", "message": "Try again"},
                "trace_id": request.headers.get("X-Trace-Id", "trc_test"),
            },
        )

    transport = httpx.MockTransport(_handler)
    http_client = SharedHttpClient(
        caller_service="conversation-brain",
        internal_api_key="orders-secret-key",
        base_url="http://orders-payments:8006",
        transport=transport,
    )
    orders_client = HttpOrdersClient(http_client)

    trace_id = generate_id("trc_")
    turn_id = "trn_1"

    try:
        # 200 Success
        res = await orders_client.release_hold(
            hold_id="hld_contract_1",
            idempotency_key="release:crisis:trn_1",
            reason="safety_turn",
            trace_id=trace_id,
            turn_id=turn_id,
        )
        assert res.status == "Success"
        assert res.hold_id == "hld_contract_1"

        req = captured_requests[0]
        assert req.method == "POST"
        assert req.url.path == "/v1/holds/hld_contract_1/release"
        assert json.loads(req.content) == {"reason": "safety_turn"}
        assert req.headers["X-Internal-Api-Key"] == "orders-secret-key"
        assert req.headers["X-Caller-Service"] == "conversation-brain"
        assert req.headers["X-Idempotency-Key"] == "release:crisis:trn_1"
        assert req.headers["X-Trace-Id"] == trace_id
        assert req.headers["X-Turn-Id"] == turn_id

        # 404 -> OrdersPermanentError (dead-letter)
        with pytest.raises(OrdersPermanentError) as exc_404:
            await orders_client.release_hold(
                hold_id="hld_missing",
                idempotency_key="release:crisis:trn_2",
                reason="safety_turn",
                trace_id=trace_id,
                turn_id=turn_id,
            )
        assert exc_404.value.http_status == 404

        # 400 -> OrdersPermanentError (dead-letter)
        with pytest.raises(OrdersPermanentError) as exc_400:
            await orders_client.release_hold(
                hold_id="hld_bad",
                idempotency_key="release:crisis:trn_3",
                reason="safety_turn",
                trace_id=trace_id,
                turn_id=turn_id,
            )
        assert exc_400.value.http_status == 400

        # 503 -> OrdersTransientError (retryable)
        with pytest.raises(OrdersTransientError) as exc_503:
            await orders_client.release_hold(
                hold_id="hld_503",
                idempotency_key="release:crisis:trn_4",
                reason="safety_turn",
                trace_id=trace_id,
                turn_id=turn_id,
            )
        assert exc_503.value.http_status == 503
    finally:
        await http_client.aclose()
