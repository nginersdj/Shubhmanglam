"""Unit tests for ProviderRegistry and 5 external provider adapters (1.3a#6-1.3a#8)."""

from __future__ import annotations

import json

import httpx
import pytest
from llm_service.adapters.providers.anthropic_adapter import AnthropicAdapter
from llm_service.adapters.providers.cerebras_adapter import CerebrasAdapter
from llm_service.adapters.providers.gemini_adapter import GeminiAdapter
from llm_service.adapters.providers.groq_adapter import GroqAdapter
from llm_service.adapters.providers.openai_adapter import OpenAIAdapter
from llm_service.domain.entities import (
    ChatMessage,
    ExpectedOutputFormat,
    MessageRole,
    ProviderName,
    ThinkingEffort,
)
from llm_service.ports.providers import (
    ProviderAuthError,
    ProviderCallRequest,
    ProviderRateLimitError,
    ProviderRefusalError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    ProviderUnsupportedOptionError,
    build_default_provider_registry,
)


def _sample_request(
    *,
    model: str = "test-model",
    instructions: str = "You are a helpful assistant.",
    fmt: ExpectedOutputFormat = ExpectedOutputFormat.PLAIN_TEXT,
    output_schema: dict[str, object] | None = None,
    thinking_effort: ThinkingEffort = ThinkingEffort.OFF,
) -> ProviderCallRequest:
    return ProviderCallRequest(
        model=model,
        instructions=instructions,
        inputs=(ChatMessage(role=MessageRole.USER, content="Namaste"),),
        expected_output_format=fmt,
        output_schema=output_schema,
        variability=0.3,
        max_output_tokens=256,
        thinking_effort=thinking_effort,
    )


def test_1_3a_6_default_provider_registry_contains_strictly_five_providers() -> None:
    """1.3a#6: Registry holds strictly the 5 approved providers and rejects 'grok'."""
    registry = build_default_provider_registry(mode="real")
    expected = frozenset(
        {
            ProviderName.ANTHROPIC,
            ProviderName.OPENAI,
            ProviderName.GEMINI,
            ProviderName.GROQ,
            ProviderName.CEREBRAS,
        }
    )
    assert registry.registered_providers() == expected

    with pytest.raises((KeyError, ValueError)):
        registry.get("grok")


async def test_1_3a_7_anthropic_adapter_prompt_reuse_and_error_mapping() -> None:
    """1.3a#7: Anthropic cache_control >=1024 chars, cached tokens, sanitized errors."""
    captured_payloads: list[dict[str, object]] = []
    responses: list[httpx.Response | Exception] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_payloads.append(json.loads(request.content.decode("utf-8")))
        outcome = responses.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = AnthropicAdapter(http_client=client)
    secret_key = "sk-ant-secret-do-not-leak-9999"

    try:
        # (a1) instructions len == 1024 -> cache_control ephemeral attached
        responses.append(
            httpx.Response(
                200,
                json={
                    "content": [{"type": "text", "text": "Namaste!"}],
                    "stop_reason": "end_turn",
                    "usage": {
                        "input_tokens": 300,
                        "cache_read_input_tokens": 250,
                        "output_tokens": 20,
                    },
                },
            )
        )
        res_long = await adapter.generate(
            _sample_request(model="claude-sonnet-4-5", instructions="x" * 1024),
            api_key=secret_key,
            timeout_sec=10.0,
        )
        assert res_long.text == "Namaste!"
        assert res_long.input_tokens == 300
        assert res_long.cached_input_tokens == 250
        assert res_long.output_tokens == 20
        long_system = captured_payloads[-1]["system"]
        assert isinstance(long_system, list)
        assert long_system[0]["cache_control"] == {"type": "ephemeral"}

        # (a2) instructions len == 500 -> no cache_control
        responses.append(
            httpx.Response(
                200,
                json={
                    "content": [{"type": "text", "text": "Short reply"}],
                    "stop_reason": "end_turn",
                    "usage": {"input_tokens": 50, "output_tokens": 10},
                },
            )
        )
        await adapter.generate(
            _sample_request(model="claude-sonnet-4-5", instructions="y" * 500),
            api_key=secret_key,
            timeout_sec=10.0,
        )
        short_system = captured_payloads[-1]["system"]
        if isinstance(short_system, list):
            assert "cache_control" not in short_system[0]
        else:
            assert isinstance(short_system, str)

        # (b) error mappings without leaking vendor body or API key
        vendor_leak_marker = "RAW_VENDOR_SECRET_STACK_TRACE"
        error_cases: list[tuple[httpx.Response | Exception, type[Exception]]] = [
            (
                httpx.Response(
                    401,
                    json={"error": {"message": f"{vendor_leak_marker} {secret_key}"}},
                ),
                ProviderAuthError,
            ),
            (
                httpx.Response(403, json={"error": {"message": vendor_leak_marker}}),
                ProviderAuthError,
            ),
            (
                httpx.Response(429, json={"error": {"message": vendor_leak_marker}}),
                ProviderRateLimitError,
            ),
            (
                httpx.Response(503, json={"error": {"message": vendor_leak_marker}}),
                ProviderUnavailableError,
            ),
            (httpx.ReadTimeout("timed out"), ProviderTimeoutError),
            (
                httpx.Response(
                    200,
                    json={
                        "content": [],
                        "stop_reason": "refusal",
                        "usage": {"input_tokens": 10, "output_tokens": 0},
                    },
                ),
                ProviderRefusalError,
            ),
            (
                httpx.Response(
                    400,
                    json={
                        "error": {
                            "type": "invalid_request_error",
                            "message": (
                                "thinking parameter is not supported for this model"
                            ),
                        }
                    },
                ),
                ProviderUnsupportedOptionError,
            ),
        ]
        for mock_outcome, expected_exc in error_cases:
            responses.append(mock_outcome)
            with pytest.raises(expected_exc) as exc_info:
                await adapter.generate(
                    _sample_request(
                        model="claude-sonnet-4-5",
                        thinking_effort=ThinkingEffort.LOW,
                    ),
                    api_key=secret_key,
                    timeout_sec=10.0,
                )
            msg = str(exc_info.value)
            assert secret_key not in msg
            assert vendor_leak_marker not in msg
    finally:
        await client.aclose()


@pytest.mark.parametrize(
    ("adapter_cls", "model_name", "ok_payload", "refusal_payload"),
    [
        (
            OpenAIAdapter,
            "gpt-4o-mini",
            {
                "choices": [
                    {"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}
                ],
                "usage": {
                    "prompt_tokens": 100,
                    "prompt_tokens_details": {"cached_tokens": 20},
                    "completion_tokens": 15,
                },
            },
            {
                "choices": [
                    {
                        "message": {"content": None, "refusal": "Policy block"},
                        "finish_reason": "content_filter",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 0},
            },
        ),
        (
            GeminiAdapter,
            "gemini-2.5-flash",
            {
                "candidates": [
                    {
                        "content": {"parts": [{"text": '{"ok": true}'}]},
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 90,
                    "cachedContentTokenCount": 10,
                    "candidatesTokenCount": 12,
                },
            },
            {
                "candidates": [{"finishReason": "SAFETY"}],
                "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 0},
            },
        ),
        (
            GroqAdapter,
            "llama-3.3-70b-versatile",
            {
                "choices": [
                    {"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}
                ],
                "usage": {"prompt_tokens": 80, "completion_tokens": 11},
            },
            {
                "choices": [
                    {"message": {"content": ""}, "finish_reason": "content_filter"}
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 0},
            },
        ),
        (
            CerebrasAdapter,
            "llama3.3-70b",
            {
                "choices": [
                    {"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}
                ],
                "usage": {"prompt_tokens": 70, "completion_tokens": 9},
            },
            {
                "choices": [
                    {"message": {"content": ""}, "finish_reason": "content_filter"}
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 0},
            },
        ),
    ],
)
async def test_1_3a_8_other_four_provider_adapters_payload_and_errors(
    adapter_cls: type[OpenAIAdapter | GeminiAdapter | GroqAdapter | CerebrasAdapter],
    model_name: str,
    ok_payload: dict[str, object],
    refusal_payload: dict[str, object],
) -> None:
    """1.3a#8: OpenAI, Gemini, Groq, Cerebras non-streaming payloads & error mapping."""
    captured_payloads: list[dict[str, object]] = []
    outcomes: list[httpx.Response | Exception] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_payloads.append(json.loads(request.content.decode("utf-8")))
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = adapter_cls(http_client=client)
    secret_key = "sk-provider-secret-do-not-leak"
    schema: dict[str, object] = {
        "type": "object",
        "properties": {"ok": {"type": "boolean"}},
    }

    try:
        # 200 success with structured_json + thinking_effort
        outcomes.append(httpx.Response(200, json=ok_payload))
        req = _sample_request(
            model=model_name,
            fmt=ExpectedOutputFormat.STRUCTURED_JSON,
            output_schema=schema,
            thinking_effort=ThinkingEffort.LOW,
        )
        res = await adapter.generate(req, api_key=secret_key, timeout_sec=10.0)
        assert res.text == '{"ok": true}'
        assert res.input_tokens > 0
        assert res.output_tokens > 0
        # OpenAI-compatible payloads must be non-streaming (stream=False)
        sent = captured_payloads[-1]
        if adapter_cls is not GeminiAdapter:
            assert sent.get("stream") is False

        # Error mappings: 401, 429, 500, refusal, timeout
        error_cases: list[tuple[httpx.Response | Exception, type[Exception]]] = [
            (
                httpx.Response(401, json={"error": {"message": secret_key}}),
                ProviderAuthError,
            ),
            (
                httpx.Response(429, json={"error": {"message": "rate limit"}}),
                ProviderRateLimitError,
            ),
            (
                httpx.Response(500, json={"error": {"message": "internal"}}),
                ProviderUnavailableError,
            ),
            (httpx.Response(200, json=refusal_payload), ProviderRefusalError),
            (httpx.ReadTimeout("timeout"), ProviderTimeoutError),
        ]
        for mock_outcome, expected_exc in error_cases:
            outcomes.append(mock_outcome)
            with pytest.raises(expected_exc) as exc_info:
                await adapter.generate(req, api_key=secret_key, timeout_sec=10.0)
            assert secret_key not in str(exc_info.value)
    finally:
        await client.aclose()
