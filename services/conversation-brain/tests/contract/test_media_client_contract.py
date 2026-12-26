"""Contract test for HttpMediaClient against media-storage.yaml (3.1b#17)."""

from __future__ import annotations

import json

import httpx
import pytest
from conversation_brain.adapters.clients.media_client import HttpMediaClient
from conversation_brain.domain.errors import BrainError
from shared.http_client import SharedHttpClient
from shared.ids import generate_id


async def test_3_1b_17_http_media_client_batch_delete_contract() -> None:
    """Case 3.1b#17: POST /v1/media/batch-delete headers/body & error mapping."""
    captured: list[httpx.Request] = []
    status_seq = [200, 503]

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        code = status_seq.pop(0)
        if code == 200:
            return httpx.Response(
                200,
                json={
                    "schema_version": "1.0",
                    "status": "Success",
                    "data": {
                        "deleted_count": 2,
                        "results": {"med_1": "deleted", "med_2": "deleted"},
                    },
                    "error": None,
                    "trace_id": request.headers.get("X-Trace-Id", "trc_test"),
                },
            )
        return httpx.Response(
            503,
            json={
                "schema_version": "1.0",
                "status": "Storage Unavailable",
                "data": None,
                "error": {"code": "STORAGE_DOWN", "message": "Unavailable"},
                "trace_id": request.headers.get("X-Trace-Id", "trc_test"),
            },
        )

    http_client = SharedHttpClient(
        caller_service="conversation-brain",
        internal_api_key="media-secret-key",
        base_url="http://media-storage:8007",
        transport=httpx.MockTransport(_handler),
    )
    client = HttpMediaClient(http_client)
    trace_id = generate_id("trc_")

    try:
        res = await client.batch_delete(
            ["med_1", "med_2"],
            idempotency_key="del-user:usr_1",
            trace_id=trace_id,
        )
        assert res.deleted_count == 2

        req = captured[0]
        assert req.method == "POST"
        assert req.url.path == "/v1/media/batch-delete"
        assert json.loads(req.content) == {"media_ids": ["med_1", "med_2"]}
        assert req.headers["X-Internal-Api-Key"] == "media-secret-key"
        assert req.headers["X-Caller-Service"] == "conversation-brain"
        assert req.headers["X-Idempotency-Key"] == "del-user:usr_1"
        assert req.headers["X-Trace-Id"] == trace_id

        with pytest.raises(BrainError):
            await client.batch_delete(
                ["med_3"],
                idempotency_key="del-user:usr_2",
                trace_id=trace_id,
            )
    finally:
        await http_client.aclose()
