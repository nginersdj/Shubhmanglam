"""Unit tests for shared.http_client (Case shared#8)."""

from __future__ import annotations

import httpx
from shared.http_client import SharedHttpClient
from shared.logging import bind_log_context


async def test_shared_8_http_client_propagates_headers_without_none_strings() -> None:
    """shared#8: SharedHttpClient propagates trace, turn, auth, and idempotency."""
    captured: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append({k.lower(): v for k, v in request.headers.items()})
        return httpx.Response(200, json={"status": "Success"})

    transport = httpx.MockTransport(handler)
    async with SharedHttpClient(
        caller_service="conversation-brain",
        internal_api_key="internal-secret-123",
        base_url="http://orders-payments:8006",
        transport=transport,
    ) as client:
        with bind_log_context(trace_id="trc_001", turn_id="trn_002"):
            resp1 = await client.post(
                "/v1/holds",
                idempotency_key="hold:trn_002",
                json={"credits": 1},
            )
            assert resp1.status_code == 200

        with bind_log_context(trace_id="trc_003"):
            resp2 = await client.post("/v1/entitlements/check", json={"user_id": "u1"})
            assert resp2.status_code == 200

    assert len(captured) == 2

    h1 = captured[0]
    assert h1["x-trace-id"] == "trc_001"
    assert h1["x-turn-id"] == "trn_002"
    assert h1["x-caller-service"] == "conversation-brain"
    assert h1["x-internal-api-key"] == "internal-secret-123"
    assert h1["x-idempotency-key"] == "hold:trn_002"

    h2 = captured[1]
    assert h2["x-trace-id"] == "trc_003"
    assert h2["x-caller-service"] == "conversation-brain"
    assert h2["x-internal-api-key"] == "internal-secret-123"
    assert "x-turn-id" not in h2
    assert "x-idempotency-key" not in h2
    assert all(val != "None" for val in h2.values())
