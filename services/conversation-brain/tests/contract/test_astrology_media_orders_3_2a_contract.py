"""Contract tests for Astrology, Media info & Orders clients (3.2a#13-#15)."""

from __future__ import annotations

import json

import httpx
import pytest
from conversation_brain.adapters.clients.astrology_client import HttpAstrologyClient
from conversation_brain.adapters.clients.media_client import HttpMediaClient
from conversation_brain.adapters.clients.orders_client import HttpOrdersClient
from conversation_brain.domain.errors import (
    AstrologyError,
    AstrologyLocationError,
    BrainError,
    OrdersConflictError,
    OrdersPermanentError,
    OrdersTransientError,
)
from shared.http_client import SharedHttpClient
from shared.ids import generate_id


async def test_3_2a_13_http_astrology_client_contract_and_zero_pii() -> None:
    """Case 3.2a#13: Astrology client headers, zero PII, 200/422/429/502/503."""
    captured: list[httpx.Request] = []
    responses: list[httpx.Response] = [
        # 1. resolve_location -> 200 ambiguous
        httpx.Response(
            200,
            json={
                "schema_version": "1.0",
                "status": "Success",
                "data": {
                    "match_type": "ambiguous",
                    "resolved": None,
                    "candidates": [
                        {
                            "city": "Aurangabad",
                            "district": "Aurangabad",
                            "state": "Maharashtra",
                            "latitude": 19.8762,
                            "longitude": 75.3433,
                            "timezone": "Asia/Kolkata",
                        }
                    ],
                },
                "error": None,
                "trace_id": "trc_1",
            },
        ),
        # 2. resolve_location -> 422 state_only
        httpx.Response(
            422,
            json={
                "schema_version": "1.0",
                "status": "Needs Location / Boundary Review",
                "data": None,
                "error": {"code": "state_only", "message": "Provide a city"},
                "trace_id": "trc_1",
            },
        ),
        # 3. get_or_create_chart -> 200 KundliData
        httpx.Response(
            200,
            json={
                "schema_version": "1.0",
                "status": "Success",
                "data": {
                    "kundli_id": "knd_contract_1",
                    "cache_hit": False,
                    "approximate_time": False,
                    "boundary_caution": True,
                    "chart_image_media_id": None,
                },
                "error": None,
                "trace_id": "trc_1",
            },
        ),
        # 4. get_or_create_chart -> 429 Quota / Budget Exceeded
        httpx.Response(
            429,
            json={
                "schema_version": "1.0",
                "status": "Quota / Budget Exceeded",
                "data": None,
                "error": {"code": "QUOTA_EXCEEDED", "message": "Daily cap reached"},
                "trace_id": "trc_1",
            },
        ),
        # 5. get_or_create_chart -> 503 All Providers Failed
        httpx.Response(
            503,
            json={
                "schema_version": "1.0",
                "status": "All Providers Failed",
                "data": None,
                "error": {"code": "PROVIDERS_FAILED", "message": "Down"},
                "trace_id": "trc_1",
            },
        ),
        # 6. generate_or_get_chart_image -> 200 ChartImageData
        httpx.Response(
            200,
            json={
                "schema_version": "1.0",
                "status": "Success",
                "data": {
                    "kundli_id": "knd_contract_1",
                    "media_id": "med_chart_99",
                    "reused": False,
                },
                "error": None,
                "trace_id": "trc_1",
            },
        ),
        # 7. generate_or_get_chart_image -> 502 Image Storage Failed
        httpx.Response(
            502,
            json={
                "schema_version": "1.0",
                "status": "Image Storage Failed",
                "data": None,
                "error": {"code": "IMAGE_STORAGE_FAILED", "message": "Media down"},
                "trace_id": "trc_1",
            },
        ),
    ]

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return responses.pop(0)

    http_client = SharedHttpClient(
        caller_service="conversation-brain",
        internal_api_key="astro-secret-key",
        base_url="http://astrology-kundli:8005",
        transport=httpx.MockTransport(_handler),
    )
    client = HttpAstrologyClient(http_client)
    trace_id = generate_id("trc_")
    turn_id = "trn_astro_1"

    try:
        loc = await client.resolve_location(
            query="Aurangabad", trace_id=trace_id, turn_id=turn_id
        )
        assert loc.match_type == "ambiguous"
        assert len(loc.candidates) == 1
        assert loc.candidates[0].state == "Maharashtra"

        with pytest.raises(AstrologyLocationError) as exc_422:
            await client.resolve_location(
                query="Rajasthan", trace_id=trace_id, turn_id=turn_id
            )
        assert exc_422.value.code == "state_only"

        kundli = await client.get_or_create_chart(
            birth_date="1992-08-15",
            birth_time="14:30:00",
            time_accuracy="Exact",
            latitude=26.9124,
            longitude=75.7873,
            trace_id=trace_id,
            turn_id=turn_id,
        )
        assert kundli.kundli_id == "knd_contract_1"
        assert kundli.boundary_caution is True

        with pytest.raises(AstrologyError) as exc_429:
            await client.get_or_create_chart(
                birth_date="1992-08-15",
                birth_time="14:30:00",
                time_accuracy="Exact",
                latitude=26.9124,
                longitude=75.7873,
                trace_id=trace_id,
                turn_id=turn_id,
            )
        assert exc_429.value.http_status == 429

        with pytest.raises(AstrologyError) as exc_503:
            await client.get_or_create_chart(
                birth_date="1992-08-15",
                birth_time="14:30:00",
                time_accuracy="Exact",
                latitude=26.9124,
                longitude=75.7873,
                trace_id=trace_id,
                turn_id=turn_id,
            )
        assert exc_503.value.http_status == 503

        img = await client.generate_or_get_chart_image(
            kundli_id="knd_contract_1",
            force_regenerate=True,
            trace_id=trace_id,
            turn_id=turn_id,
        )
        assert img.media_id == "med_chart_99"
        assert img.reused is False

        with pytest.raises(AstrologyError) as exc_502:
            await client.generate_or_get_chart_image(
                kundli_id="knd_contract_1",
                force_regenerate=True,
                trace_id=trace_id,
                turn_id=turn_id,
            )
        assert exc_502.value.http_status == 502

        # Verify headers & zero PII across all captured requests
        for req in captured:
            assert req.headers["X-Internal-Api-Key"] == "astro-secret-key"
            assert req.headers["X-Caller-Service"] == "conversation-brain"
            assert req.headers["X-Trace-Id"] == trace_id
            assert req.headers["X-Turn-Id"] == turn_id
            body = json.loads(req.content)
            for forbidden_key in ("user_id", "display_name", "channel_user_id"):
                assert forbidden_key not in body
    finally:
        await http_client.aclose()


async def test_3_2a_14_http_media_client_check_media_info_contract() -> None:
    """Case 3.2a#14: GET /v1/media/{media_id} maps 200/404/410 and raises 503."""
    captured: list[httpx.Request] = []
    responses: list[httpx.Response] = [
        httpx.Response(
            200,
            json={
                "schema_version": "1.0",
                "status": "Success",
                "data": {
                    "media_id": "med_123",
                    "file_type": "image/png",
                    "size_bytes": 42000,
                },
                "error": None,
                "trace_id": "trc_m1",
            },
        ),
        httpx.Response(
            404,
            json={
                "schema_version": "1.0",
                "status": "Not Found",
                "data": None,
                "error": {"code": "NOT_FOUND", "message": "Missing"},
                "trace_id": "trc_m1",
            },
        ),
        httpx.Response(
            410,
            json={
                "schema_version": "1.0",
                "status": "Expired / Deleted",
                "data": None,
                "error": {"code": "EXPIRED", "message": "Expired"},
                "trace_id": "trc_m1",
            },
        ),
        httpx.Response(
            503,
            json={
                "schema_version": "1.0",
                "status": "Service Disabled",
                "data": None,
                "error": {"code": "DISABLED", "message": "Disabled"},
                "trace_id": "trc_m1",
            },
        ),
    ]

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return responses.pop(0)

    http_client = SharedHttpClient(
        caller_service="conversation-brain",
        internal_api_key="media-secret-key",
        base_url="http://media-storage:8007",
        transport=httpx.MockTransport(_handler),
    )
    client = HttpMediaClient(http_client)
    trace_id = generate_id("trc_")

    try:
        r200 = await client.check_media_info("med_123", trace_id=trace_id)
        assert r200.status == "active"
        assert r200.media_id == "med_123"
        assert r200.file_type == "image/png"
        assert r200.size_bytes == 42000

        r404 = await client.check_media_info("med_123", trace_id=trace_id)
        assert r404.status == "not_found"

        r410 = await client.check_media_info("med_123", trace_id=trace_id)
        assert r410.status == "expired"

        with pytest.raises(BrainError) as exc_503:
            await client.check_media_info("med_123", trace_id=trace_id)
        assert exc_503.value.http_status == 503

        req = captured[0]
        assert req.method == "GET"
        assert req.url.path == "/v1/media/med_123"
        assert req.headers["X-Internal-Api-Key"] == "media-secret-key"
        assert req.headers["X-Caller-Service"] == "conversation-brain"
        assert req.headers["X-Trace-Id"] == trace_id
    finally:
        await http_client.aclose()


async def test_3_2a_15_http_orders_client_entitlement_spend_and_holds_contract() -> (
    None
):
    """Case 3.2a#15: Entitlement, spend & hold headers and 200/400/409/503."""
    captured: list[httpx.Request] = []
    responses: list[httpx.Response] = [
        # 1. check_entitlement -> 200
        httpx.Response(
            200,
            json={
                "schema_version": "1.0",
                "status": "Success",
                "data": {
                    "eligible": True,
                    "credits_required": 2,
                    "available_credits": 5,
                    "held_credits": 0,
                    "shortfall_credits": 0,
                    "resolved_action_type": "profile_unlock_and_reading",
                    "is_free_allowance": False,
                    "welcome_just_granted": False,
                    "profile_already_unlocked": False,
                },
                "error": None,
                "trace_id": "trc_o1",
            },
        ),
        # 2. spend_credits -> 200
        httpx.Response(
            200,
            json={
                "schema_version": "1.0",
                "status": "Success",
                "data": {
                    "credits_spent": 1,
                    "available_credits": 4,
                    "ledger_entry_id": "led_1",
                },
                "error": None,
                "trace_id": "trc_o1",
            },
        ),
        # 3. reserve_hold -> 200
        httpx.Response(
            200,
            json={
                "schema_version": "1.0",
                "status": "Success",
                "data": {
                    "hold_id": "hld_contract_9",
                    "credits_held": 2,
                },
                "error": None,
                "trace_id": "trc_o1",
            },
        ),
        # 4. spend_credits -> 400 Invalid Input
        httpx.Response(
            400,
            json={
                "schema_version": "1.0",
                "status": "Invalid Input",
                "data": None,
                "error": {"code": "INVALID_INPUT", "message": "Bad request"},
                "trace_id": "trc_o1",
            },
        ),
        # 5. reserve_hold -> 409 Insufficient Credits
        httpx.Response(
            409,
            json={
                "schema_version": "1.0",
                "status": "Insufficient Credits",
                "data": None,
                "error": {"code": "INSUFFICIENT_CREDITS", "message": "Need more"},
                "trace_id": "trc_o1",
            },
        ),
        # 6. check_entitlement -> 503 Service Disabled
        httpx.Response(
            503,
            json={
                "schema_version": "1.0",
                "status": "Service Disabled",
                "data": None,
                "error": {"code": "DISABLED", "message": "Maintenance"},
                "trace_id": "trc_o1",
            },
        ),
    ]

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return responses.pop(0)

    http_client = SharedHttpClient(
        caller_service="conversation-brain",
        internal_api_key="orders-secret-key",
        base_url="http://orders-payments:8006",
        transport=httpx.MockTransport(_handler),
    )
    client = HttpOrdersClient(http_client)
    trace_id = generate_id("trc_")

    try:
        ent = await client.check_entitlement(
            user_id="usr_1",
            action_type="profile_unlock_and_reading",
            profile_id="prf_daughter",
            trace_id=trace_id,
            turn_id="trn_1",
        )
        assert ent.eligible is True
        assert ent.credits_required == 2
        assert ent.shortfall_credits == 0
        assert ent.resolved_action_type == "profile_unlock_and_reading"
        assert ent.profile_already_unlocked is False

        spend = await client.spend_credits(
            user_id="usr_1",
            action_type="post_confirm_edit",
            idempotency_key="spend:edit:trn_1",
            trace_id=trace_id,
            turn_id="trn_1",
        )
        assert spend.credits_spent == 1

        hold = await client.reserve_hold(
            user_id="usr_1",
            action_type="profile_unlock_and_reading",
            profile_id="prf_daughter",
            idempotency_key="hold:trn_2",
            trace_id=trace_id,
            turn_id="trn_2",
        )
        assert hold.hold_id == "hld_contract_9"

        assert captured[1].headers["X-Idempotency-Key"] == "spend:edit:trn_1"
        assert captured[2].headers["X-Idempotency-Key"] == "hold:trn_2"
        for req in captured[:3]:
            assert req.headers["X-Internal-Api-Key"] == "orders-secret-key"
            assert req.headers["X-Caller-Service"] == "conversation-brain"
            assert req.headers["X-Trace-Id"] == trace_id

        with pytest.raises(OrdersPermanentError) as exc_400:
            await client.spend_credits(
                user_id="usr_1",
                action_type="post_confirm_edit",
                idempotency_key="spend:edit:trn_bad",
                trace_id=trace_id,
                turn_id="trn_bad",
            )
        assert exc_400.value.http_status == 400

        with pytest.raises(OrdersConflictError) as exc_409:
            await client.reserve_hold(
                user_id="usr_1",
                action_type="deep_question",
                idempotency_key="hold:trn_409",
                trace_id=trace_id,
                turn_id="trn_409",
            )
        assert exc_409.value.http_status == 409

        with pytest.raises(OrdersTransientError) as exc_503:
            await client.check_entitlement(
                user_id="usr_1",
                action_type="deep_question",
                trace_id=trace_id,
                turn_id="trn_503",
            )
        assert exc_503.value.http_status == 503
    finally:
        await http_client.aclose()
