"""Contract tests for 3.2b: Orders heartbeat/settlement, Astrology, LLM & Scripture."""

from __future__ import annotations

import json

import httpx
import pytest
from conversation_brain.adapters.clients.astrology_client import HttpAstrologyClient
from conversation_brain.adapters.clients.fakes import FakeLlmClient
from conversation_brain.adapters.clients.llm_client import HttpLlmClient
from conversation_brain.adapters.clients.orders_client import HttpOrdersClient
from conversation_brain.adapters.providers.llm_scripture_adapter import (
    LlmScriptureAdapter,
)
from conversation_brain.domain.errors import (
    AstrologyError,
    LlmError,
    OrdersPermanentError,
    OrdersTransientError,
)
from shared.http_client import SharedHttpClient
from shared.ids import generate_id


async def test_3_2b_13_http_orders_client_heartbeat_commit_release_contract() -> None:
    """Case 3.2b#13: heartbeat/commit/release headers and 200/400/404/503."""
    captured: list[httpx.Request] = []
    responses: list[httpx.Response] = [
        # 1. heartbeat_hold -> 200
        httpx.Response(
            200,
            json={
                "schema_version": "1.0",
                "status": "Success",
                "data": {"hold_id": "hld_1", "expires_at": "2026-06-15T10:15:00Z"},
                "error": None,
                "trace_id": "trc_o1",
            },
        ),
        # 2. heartbeat_hold -> 404 Hold Expired / Not Found
        httpx.Response(
            404,
            json={
                "schema_version": "1.0",
                "status": "Hold Expired / Not Found",
                "data": None,
                "error": {"code": "HOLD_NOT_FOUND", "message": "Expired"},
                "trace_id": "trc_o1",
            },
        ),
        # 3. heartbeat_hold -> 503 Service Disabled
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
        # 4. commit_hold -> 200
        httpx.Response(
            200,
            json={
                "schema_version": "1.0",
                "status": "Success",
                "data": {"hold_id": "hld_1", "credits_committed": 1},
                "error": None,
                "trace_id": "trc_o1",
            },
        ),
        # 5. commit_hold -> 400 Invalid Input
        httpx.Response(
            400,
            json={
                "schema_version": "1.0",
                "status": "Invalid Input",
                "data": None,
                "error": {"code": "INVALID_INPUT", "message": "Bad hold"},
                "trace_id": "trc_o1",
            },
        ),
        # 6. release_hold -> 200
        httpx.Response(
            200,
            json={
                "schema_version": "1.0",
                "status": "Success",
                "data": {"hold_id": "hld_1", "credits_released": 1},
                "error": None,
                "trace_id": "trc_o1",
            },
        ),
        # 7. release_hold -> 404 Hold Expired / Not Found
        httpx.Response(
            404,
            json={
                "schema_version": "1.0",
                "status": "Hold Expired / Not Found",
                "data": None,
                "error": {"code": "HOLD_NOT_FOUND", "message": "Gone"},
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
    turn_id = "trn_1"

    try:
        hb = await client.heartbeat_hold(
            hold_id="hld_1", trace_id=trace_id, turn_id=turn_id
        )
        assert hb.status == "Success"
        assert hb.hold_id == "hld_1"

        with pytest.raises(OrdersPermanentError) as exc_404:
            await client.heartbeat_hold(
                hold_id="hld_1", trace_id=trace_id, turn_id=turn_id
            )
        assert exc_404.value.http_status == 404
        assert exc_404.value.domain_status == "Hold Expired / Not Found"

        with pytest.raises(OrdersTransientError) as exc_503:
            await client.heartbeat_hold(
                hold_id="hld_1", trace_id=trace_id, turn_id=turn_id
            )
        assert exc_503.value.http_status == 503
        assert exc_503.value.domain_status == "Service Disabled"

        committed = await client.commit_hold(
            hold_id="hld_1",
            idempotency_key="commit:trn_1",
            trace_id=trace_id,
            turn_id=turn_id,
        )
        assert committed.credits_affected == 1

        with pytest.raises(OrdersPermanentError) as exc_400:
            await client.commit_hold(
                hold_id="hld_1",
                idempotency_key="commit:trn_1",
                trace_id=trace_id,
                turn_id=turn_id,
            )
        assert exc_400.value.http_status == 400

        released = await client.release_hold(
            hold_id="hld_1",
            idempotency_key="release:trn_1",
            reason="caller_release",
            trace_id=trace_id,
            turn_id=turn_id,
        )
        assert released.credits_affected == 1

        with pytest.raises(OrdersPermanentError) as exc_rel_404:
            await client.release_hold(
                hold_id="hld_1",
                idempotency_key="release:trn_1",
                reason="caller_release",
                trace_id=trace_id,
                turn_id=turn_id,
            )
        assert exc_rel_404.value.http_status == 404

        # Verify paths and headers
        assert captured[0].url.path == "/v1/holds/hld_1/heartbeat"
        assert captured[3].url.path == "/v1/holds/hld_1/commit"
        assert captured[3].headers["X-Idempotency-Key"] == "commit:trn_1"
        assert captured[5].url.path == "/v1/holds/hld_1/release"
        assert captured[5].headers["X-Idempotency-Key"] == "release:trn_1"
        assert json.loads(captured[5].content) == {"reason": "caller_release"}
        for req in captured:
            assert req.headers["X-Internal-Api-Key"] == "orders-secret-key"
            assert req.headers["X-Caller-Service"] == "conversation-brain"
            assert req.headers["X-Trace-Id"] == trace_id
            assert req.headers["X-Turn-Id"] == turn_id
    finally:
        await http_client.aclose()


async def test_3_2b_14_http_astrology_llm_and_scripture_adapter_contract() -> None:
    """Case 3.2b#14: Astrology get_chart/transits, LLM 7 statuses, Scripture."""
    trace_id = generate_id("trc_")
    turn_id = "trn_contract_14"

    # (a) HttpAstrologyClient.get_chart & get_transits across 200/404/429/503
    astro_captured: list[httpx.Request] = []
    astro_responses: list[httpx.Response] = [
        httpx.Response(
            200,
            json={
                "schema_version": "1.0",
                "status": "Success",
                "data": {"kundli_id": "knd_1", "lagna": "Mesh", "cache_hit": True},
                "error": None,
                "trace_id": trace_id,
            },
        ),
        httpx.Response(
            404,
            json={
                "schema_version": "1.0",
                "status": "Not Found",
                "data": None,
                "error": {"code": "NOT_FOUND", "message": "Missing kundli"},
                "trace_id": trace_id,
            },
        ),
        httpx.Response(
            200,
            json={
                "schema_version": "1.0",
                "status": "Success",
                "data": {"kundli_id": "knd_1", "marriage_windows": []},
                "error": None,
                "trace_id": trace_id,
            },
        ),
        httpx.Response(
            429,
            json={
                "schema_version": "1.0",
                "status": "Quota / Budget Exceeded",
                "data": None,
                "error": {"code": "QUOTA", "message": "Quota hit"},
                "trace_id": trace_id,
            },
        ),
        httpx.Response(
            503,
            json={
                "schema_version": "1.0",
                "status": "All Providers Failed",
                "data": None,
                "error": {"code": "DOWN", "message": "Providers down"},
                "trace_id": trace_id,
            },
        ),
    ]

    def _astro_handler(req: httpx.Request) -> httpx.Response:
        astro_captured.append(req)
        return astro_responses.pop(0)

    astro_http = SharedHttpClient(
        caller_service="conversation-brain",
        internal_api_key="astro-key",
        base_url="http://astrology-kundli:8005",
        transport=httpx.MockTransport(_astro_handler),
    )
    astro_client = HttpAstrologyClient(astro_http)
    try:
        chart = await astro_client.get_chart(
            kundli_id="knd_1", trace_id=trace_id, turn_id=turn_id
        )
        assert chart.kundli_id == "knd_1"

        with pytest.raises(AstrologyError) as exc_a404:
            await astro_client.get_chart(
                kundli_id="knd_missing", trace_id=trace_id, turn_id=turn_id
            )
        assert exc_a404.value.http_status == 404

        transits = await astro_client.get_transits(
            kundli_id="knd_1",
            include_marriage_windows=False,
            trace_id=trace_id,
            turn_id=turn_id,
        )
        assert transits.kundli_id == "knd_1"
        assert astro_captured[2].url.params["include_marriage_windows"] == "false"

        with pytest.raises(AstrologyError) as exc_a429:
            await astro_client.get_transits(
                kundli_id="knd_1", trace_id=trace_id, turn_id=turn_id
            )
        assert exc_a429.value.http_status == 429

        with pytest.raises(AstrologyError) as exc_a503:
            await astro_client.get_transits(
                kundli_id="knd_1", trace_id=trace_id, turn_id=turn_id
            )
        assert exc_a503.value.http_status == 503

        for req in astro_captured:
            assert req.headers["X-Internal-Api-Key"] == "astro-key"
            assert req.headers["X-Caller-Service"] == "conversation-brain"
            assert req.headers["X-Trace-Id"] == trace_id
            assert req.headers["X-Turn-Id"] == turn_id
    finally:
        await astro_http.aclose()

    # (b) HttpLlmClient.generate across all 7 LlmStatus responses
    llm_captured: list[httpx.Request] = []
    llm_responses: list[httpx.Response] = [
        # 1. 200 plain_text
        httpx.Response(
            200,
            json={
                "schema_version": "1.0",
                "status": "Success",
                "data": {
                    "result_text": "Namaste beta",
                    "result_json": None,
                    "from_cache": False,
                },
                "error": None,
                "trace_id": trace_id,
            },
        ),
        # 2. 200 structured_json
        httpx.Response(
            200,
            json={
                "schema_version": "1.0",
                "status": "Success",
                "data": {
                    "result_text": None,
                    "result_json": {
                        "is_in_context_followup": True,
                        "detected_topic": "career",
                    },
                    "from_cache": False,
                },
                "error": None,
                "trace_id": trace_id,
            },
        ),
        # 3. 422 Invalid Input / Limit Exceeded
        httpx.Response(
            422,
            json={
                "schema_version": "1.0",
                "status": "Invalid Input / Limit Exceeded",
                "data": None,
                "error": {"code": "LIMIT_EXCEEDED", "message": "Too many tokens"},
                "trace_id": trace_id,
            },
        ),
        # 4. 422 Refused / Blocked by Provider
        httpx.Response(
            422,
            json={
                "schema_version": "1.0",
                "status": "Refused / Blocked by Provider",
                "data": None,
                "error": {"code": "REFUSED", "message": "Safety filter"},
                "trace_id": trace_id,
            },
        ),
        # 5. 429 Budget Exceeded
        httpx.Response(
            429,
            json={
                "schema_version": "1.0",
                "status": "Budget Exceeded",
                "data": None,
                "error": {"code": "BUDGET", "message": "Cap hit"},
                "trace_id": trace_id,
            },
        ),
        # 6. 502 Formatting Error
        httpx.Response(
            502,
            json={
                "schema_version": "1.0",
                "status": "Formatting Error",
                "data": None,
                "error": {"code": "BAD_JSON", "message": "Invalid schema"},
                "trace_id": trace_id,
            },
        ),
        # 7. 503 Service Disabled
        httpx.Response(
            503,
            json={
                "schema_version": "1.0",
                "status": "Service Disabled",
                "data": None,
                "error": {"code": "DISABLED", "message": "Kill switch"},
                "trace_id": trace_id,
            },
        ),
        # 8. 503 All Providers Failed
        httpx.Response(
            503,
            json={
                "schema_version": "1.0",
                "status": "All Providers Failed",
                "data": None,
                "error": {"code": "ALL_FAILED", "message": "All 5 failed"},
                "trace_id": trace_id,
            },
        ),
    ]

    def _llm_handler(req: httpx.Request) -> httpx.Response:
        llm_captured.append(req)
        return llm_responses.pop(0)

    llm_http = SharedHttpClient(
        caller_service="conversation-brain",
        internal_api_key="llm-key",
        base_url="http://llm:8003",
        transport=httpx.MockTransport(_llm_handler),
    )
    llm_client = HttpLlmClient(llm_http)
    try:
        res_plain = await llm_client.generate(
            task_type="chat",
            instructions="Reply warmly.",
            inputs=[{"role": "user", "content": "Namaste"}],
            expected_output_format="plain_text",
            trace_id=trace_id,
            turn_id=turn_id,
        )
        assert res_plain["status"] == "Success"
        assert res_plain["result_text"] == "Namaste beta"

        schema = {
            "type": "object",
            "properties": {"is_in_context_followup": {"type": "boolean"}},
        }
        res_json = await llm_client.generate(
            task_type="context_empathy",
            instructions="Classify followup.",
            inputs=[{"role": "user", "content": "Tell me more"}],
            expected_output_format="structured_json",
            output_schema=schema,
            trace_id=trace_id,
            turn_id=turn_id,
        )
        assert res_json["result_json"] == {
            "is_in_context_followup": True,
            "detected_topic": "career",
        }
        sent_body = json.loads(llm_captured[1].content)
        assert sent_body["task_type"] == "context_empathy"
        assert sent_body["inputs"] == [{"role": "user", "content": "Tell me more"}]
        assert sent_body["expected_output_format"] == "structured_json"
        assert sent_body["output_schema"] == schema

        expected_errors = [
            (422, "Invalid Input / Limit Exceeded"),
            (422, "Refused / Blocked by Provider"),
            (429, "Budget Exceeded"),
            (502, "Formatting Error"),
            (503, "Service Disabled"),
            (503, "All Providers Failed"),
        ]
        for exp_http, exp_status in expected_errors:
            with pytest.raises(LlmError) as exc_llm:
                await llm_client.generate(
                    task_type="paid_reading",
                    instructions="Generate reading.",
                    inputs=[{"role": "user", "content": "Career"}],
                    trace_id=trace_id,
                    turn_id=turn_id,
                )
            assert exc_llm.value.http_status == exp_http
            assert exc_llm.value.domain_status == exp_status
    finally:
        await llm_http.aclose()

    # (c) LlmScriptureAdapter: scripture_remedy_enrichment, None on error
    fake_llm = FakeLlmClient()
    fake_llm.responses_by_task_type["scripture_remedy_enrichment"] = [
        {
            "status": "Success",
            "result_json": {
                "remedies": ["Offer water to Surya"],
                "scripture_notes": ["BPHS Ch. 12"],
            },
        }
    ]
    adapter = LlmScriptureAdapter(fake_llm)
    enriched = await adapter.enrich_remedies(
        topic="career",
        chart_summary="Mesh lagna",
        language="hinglish",
        constraints=["gentle"],
        trace_id=trace_id,
        turn_id=turn_id,
    )
    assert enriched is not None
    assert "Offer water to Surya" in enriched.remedies
    assert fake_llm.calls[0]["task_type"] == "scripture_remedy_enrichment"
    assert fake_llm.calls[0]["expected_output_format"] == "structured_json"

    failing_llm = FakeLlmClient(fail_with=LlmError("Down", status_code=503))
    failing_adapter = LlmScriptureAdapter(failing_llm)
    fallback = await failing_adapter.enrich_remedies(
        topic="career",
        chart_summary="Mesh lagna",
        language="hinglish",
        trace_id=trace_id,
        turn_id=turn_id,
    )
    assert fallback is None
