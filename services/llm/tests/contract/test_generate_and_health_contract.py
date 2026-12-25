"""Contract tests for POST /v1/generate, auth, errors, and health (1.3a#14-16)."""

from __future__ import annotations

import httpx
import pytest
from llm_service.adapters.db.fake_uow import build_test_harness, make_chat_profile
from llm_service.domain.entities import ProviderName
from llm_service.main import create_app
from llm_service.ports.providers import ProviderCallResponse, ProviderRefusalError


def _headers(
    *,
    api_key: str | None = "test-internal-key",
    caller: str | None = "conversation-brain",
    trace_id: str = "trc_contract_13a",
    turn_id: str = "trn_contract_13a",
) -> dict[str, str]:
    hdrs: dict[str, str] = {
        "X-Trace-Id": trace_id,
        "X-Turn-Id": turn_id,
    }
    if api_key is not None:
        hdrs["X-Internal-Api-Key"] = api_key
    if caller is not None:
        hdrs["X-Caller-Service"] = caller
    return hdrs


async def test_1_3a_14_generate_success_envelope_zero_leak_and_extra_ignore(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.3a#14: POST /v1/generate ignores extra fields; returns zero-leak data."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_test_harness()
    harness.providers[ProviderName.ANTHROPIC].enqueue(
        ProviderCallResponse(
            text="Namaste! Shubh din.",
            input_tokens=150,
            cached_input_tokens=0,
            output_tokens=25,
        )
    )
    app = create_app(harness.container)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/v1/generate",
            headers=_headers(trace_id="trc_13a_14"),
            json={
                "task_type": "chat",
                "instructions": "Greet the user warmly.",
                "inputs": [{"role": "user", "content": "Namaste"}],
                "future_flag": True,
            },
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["schema_version"] == "1.0"
    assert body["status"] == "Success"
    assert body["error"] is None
    assert body["trace_id"] == "trc_13a_14"

    data = body["data"]
    assert set(data.keys()) == {
        "result_text",
        "result_json",
        "from_cache",
        "input_tokens",
        "output_tokens",
        "estimated_cost_usd_micros",
        "latency_ms",
    }
    assert data["result_text"] == "Namaste! Shubh din."
    assert data["result_json"] is None
    assert data["from_cache"] is False
    assert data["input_tokens"] == 150
    assert data["output_tokens"] == 25
    assert isinstance(data["estimated_cost_usd_micros"], int)
    assert isinstance(data["latency_ms"], int)


async def test_1_3a_15_generate_auth_validation_refusal_and_formatting_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.3a#15: Uniform ApiResponse for 401, 403, 422 validation/refusal, and 502."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    harness = build_test_harness(profiles=[make_chat_profile(max_input_chars=100)])
    app = create_app(harness.container)

    valid_body = {
        "task_type": "chat",
        "instructions": "Greet warmly.",
        "inputs": [{"role": "user", "content": "Hello"}],
    }

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # (a) missing / invalid X-Internal-Api-Key -> 401
        r_no_key = await client.post(
            "/v1/generate",
            headers=_headers(api_key=None),
            json=valid_body,
        )
        assert r_no_key.status_code == 401
        assert r_no_key.json()["data"] is None
        assert r_no_key.json()["error"] is not None

        r_bad_key = await client.post(
            "/v1/generate",
            headers=_headers(api_key="wrong-key"),
            json=valid_body,
        )
        assert r_bad_key.status_code == 401

        # (b) missing X-Caller-Service -> 403
        r_no_caller = await client.post(
            "/v1/generate",
            headers=_headers(caller=None),
            json=valid_body,
        )
        assert r_no_caller.status_code == 403
        assert r_no_caller.json()["error"] is not None

        # (c) empty instructions / unknown task / oversized input -> 422, no echo
        secret_prompt_marker = "SENSITIVE_BIRTH_DETAIL_DO_NOT_ECHO"
        for bad_payload in [
            {
                "task_type": "chat",
                "instructions": "   ",
                "inputs": [{"role": "user", "content": secret_prompt_marker}],
            },
            {
                "task_type": "nonexistent_task",
                "instructions": secret_prompt_marker,
                "inputs": [{"role": "user", "content": "hi"}],
            },
            {
                "task_type": "chat",
                "instructions": secret_prompt_marker,
                "inputs": [{"role": "user", "content": "x" * 120}],
            },
        ]:
            r_val = await client.post(
                "/v1/generate",
                headers=_headers(trace_id="trc_13a_15_val"),
                json=bad_payload,
            )
            assert r_val.status_code == 422
            val_json = r_val.json()
            assert val_json["status"] == "Invalid Input / Limit Exceeded"
            assert val_json["data"] is None
            assert val_json["trace_id"] == "trc_13a_15_val"
            assert secret_prompt_marker not in r_val.text

        # (d) refusal from fake provider -> 422 Refused / Blocked by Provider
        harness.providers[ProviderName.ANTHROPIC].enqueue(
            ProviderRefusalError("Safety refusal")
        )
        r_refused = await client.post(
            "/v1/generate",
            headers=_headers(trace_id="trc_13a_15_ref"),
            json=valid_body,
        )
        assert r_refused.status_code == 422
        assert r_refused.json()["status"] == "Refused / Blocked by Provider"
        assert r_refused.json()["data"] is None

        # (e) persistent invalid structured JSON -> 502 Formatting Error
        for provider_adapter in harness.providers.values():
            provider_adapter.enqueue(
                ProviderCallResponse(
                    text="not json 1",
                    input_tokens=10,
                    cached_input_tokens=0,
                    output_tokens=5,
                ),
                ProviderCallResponse(
                    text="not json 2",
                    input_tokens=10,
                    cached_input_tokens=0,
                    output_tokens=5,
                ),
            )
        r_fmt = await client.post(
            "/v1/generate",
            headers=_headers(trace_id="trc_13a_15_fmt"),
            json={
                "task_type": "chat",
                "instructions": "Return JSON.",
                "inputs": [{"role": "user", "content": "Hi"}],
                "expected_output_format": "structured_json",
                "output_schema": {
                    "type": "object",
                    "required": ["ok"],
                    "properties": {"ok": {"type": "boolean"}},
                },
            },
        )
        assert r_fmt.status_code == 502
        assert r_fmt.json()["status"] == "Formatting Error"
        assert r_fmt.json()["data"] is None


async def test_1_3a_16_unauthenticated_healthz_and_readyz() -> None:
    """1.3a#16: GET /healthz -> 200; GET /readyz -> 200 healthy, 503 degraded."""
    harness = build_test_harness()
    app = create_app(harness.container)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_health = await client.get("/healthz")
        assert r_health.status_code == 200

        r_ready_ok = await client.get("/readyz")
        assert r_ready_ok.status_code == 200

        harness.ready_flag[0] = False
        r_ready_fail = await client.get("/readyz")
        assert r_ready_fail.status_code == 503
