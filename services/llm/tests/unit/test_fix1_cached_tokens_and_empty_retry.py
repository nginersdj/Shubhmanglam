"""Unit tests for Task 1.4-fix1: cached-token cost math & empty-output retry."""

from __future__ import annotations

from dataclasses import replace

import httpx
import pytest
from llm_service.adapters.db.fake_uow import build_test_harness, make_chat_profile
from llm_service.adapters.providers.anthropic_adapter import AnthropicAdapter
from llm_service.adapters.providers.cerebras_adapter import CerebrasAdapter
from llm_service.adapters.providers.gemini_adapter import GeminiAdapter
from llm_service.adapters.providers.groq_adapter import GroqAdapter
from llm_service.adapters.providers.openai_adapter import OpenAIAdapter
from llm_service.application.dto import GenerateCommand
from llm_service.domain.entities import (
    ChainTarget,
    ChatMessage,
    ExecutionMode,
    ExpectedOutputFormat,
    LlmStatus,
    MessageRole,
    ModelPricing,
    ProviderName,
    ThinkingEffort,
    TokenUsage,
)
from llm_service.domain.errors import AllProvidersFailedError
from llm_service.domain.rules import calculate_attempts_cost_micros
from llm_service.ports.providers import ProviderCallRequest, ProviderCallResponse

_PRICING = ModelPricing(
    input_micros=1_000_000,
    cached_input_micros=250_000,
    output_micros=4_000_000,
)


def _sample_provider_request(model: str = "test-model") -> ProviderCallRequest:
    return ProviderCallRequest(
        model=model,
        instructions="You are a helpful assistant.",
        inputs=(ChatMessage(role=MessageRole.USER, content="Namaste"),),
        expected_output_format=ExpectedOutputFormat.PLAIN_TEXT,
        output_schema=None,
        variability=0.3,
        max_output_tokens=256,
        thinking_effort=ThinkingEffort.OFF,
    )


@pytest.mark.parametrize(
    ("adapter_cls", "model_key"),
    [
        (OpenAIAdapter, "openai/gpt-4o-mini"),
        (GroqAdapter, "groq/llama-3.3-70b-versatile"),
        (CerebrasAdapter, "cerebras/llama-3.3-70b"),
    ],
)
async def test_1_4_fix1_2_openai_compat_cached_tokens_not_double_billed(
    adapter_cls: type[OpenAIAdapter] | type[GroqAdapter] | type[CerebrasAdapter],
    model_key: str,
) -> None:
    """1.4-fix1#2: OpenAI-compat adapters subtract cached_tokens from prompt_tokens."""
    responses = [
        httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": "Namaste"}, "finish_reason": "stop"}
                ],
                "usage": {
                    "prompt_tokens": 1000,
                    "prompt_tokens_details": {"cached_tokens": 400},
                    "completion_tokens": 100,
                },
            },
        ),
        httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": "Clamped"}, "finish_reason": "stop"}
                ],
                "usage": {
                    "prompt_tokens": 1000,
                    "prompt_tokens_details": {"cached_tokens": 1200},
                    "completion_tokens": 100,
                },
            },
        ),
    ]

    def handler(_request: httpx.Request) -> httpx.Response:
        return responses.pop(0)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = adapter_cls(http_client=client)
    try:
        res = await adapter.generate(
            _sample_provider_request(model=model_key.split("/", 1)[1]),
            api_key="sk-test-14fix1",
            timeout_sec=10.0,
        )
        assert res.input_tokens == 600
        assert res.cached_input_tokens == 400
        assert res.output_tokens == 100

        priced = calculate_attempts_cost_micros(
            [
                (
                    model_key,
                    TokenUsage(
                        input_tokens=res.input_tokens,
                        cached_input_tokens=res.cached_input_tokens,
                        output_tokens=res.output_tokens,
                    ),
                )
            ],
            {model_key: _PRICING},
        )
        # (600 * 1_000_000 + 400 * 250_000 + 100 * 4_000_000) // 1_000_000 == 1100
        assert priced.cost_usd_micros == 1_100

        # Clamp edge case: cached_tokens > prompt_tokens -> input_tokens == 0
        clamped = await adapter.generate(
            _sample_provider_request(model=model_key.split("/", 1)[1]),
            api_key="sk-test-14fix1",
            timeout_sec=10.0,
        )
        assert clamped.input_tokens == 0
        assert clamped.cached_input_tokens == 1200
        assert clamped.output_tokens == 100
    finally:
        await client.aclose()


async def test_1_4_fix1_3_gemini_cached_tokens_not_double_billed() -> None:
    """1.4-fix1#3: Gemini subtracts cachedContentTokenCount & matches Anthropic."""
    gemini_responses = [
        httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {"parts": [{"text": "Namaste"}]},
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 1000,
                    "cachedContentTokenCount": 400,
                    "candidatesTokenCount": 100,
                },
            },
        ),
        httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {"parts": [{"text": "Clamped"}]},
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 1000,
                    "cachedContentTokenCount": 1200,
                    "candidatesTokenCount": 100,
                },
            },
        ),
    ]
    anthropic_responses = [
        httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": "Namaste"}],
                "stop_reason": "end_turn",
                "usage": {
                    "input_tokens": 600,
                    "cache_read_input_tokens": 400,
                    "output_tokens": 100,
                },
            },
        )
    ]

    gemini_client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _req: gemini_responses.pop(0))
    )
    anthropic_client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _req: anthropic_responses.pop(0))
    )
    gemini_adapter = GeminiAdapter(http_client=gemini_client)
    anthropic_adapter = AnthropicAdapter(http_client=anthropic_client)
    try:
        gem_res = await gemini_adapter.generate(
            _sample_provider_request(model="gemini-2.5-flash"),
            api_key="gem-test-14fix1",
            timeout_sec=10.0,
        )
        ant_res = await anthropic_adapter.generate(
            _sample_provider_request(model="claude-sonnet-4-5"),
            api_key="ant-test-14fix1",
            timeout_sec=10.0,
        )
        assert gem_res.input_tokens == 600
        assert gem_res.cached_input_tokens == 400
        assert gem_res.output_tokens == 100

        pricing_map = {
            "gemini/gemini-2.5-flash": _PRICING,
            "anthropic/claude-sonnet-4-5": _PRICING,
        }
        gem_cost = calculate_attempts_cost_micros(
            [
                (
                    "gemini/gemini-2.5-flash",
                    TokenUsage(
                        input_tokens=gem_res.input_tokens,
                        cached_input_tokens=gem_res.cached_input_tokens,
                        output_tokens=gem_res.output_tokens,
                    ),
                )
            ],
            pricing_map,
        )
        ant_cost = calculate_attempts_cost_micros(
            [
                (
                    "anthropic/claude-sonnet-4-5",
                    TokenUsage(
                        input_tokens=ant_res.input_tokens,
                        cached_input_tokens=ant_res.cached_input_tokens,
                        output_tokens=ant_res.output_tokens,
                    ),
                )
            ],
            pricing_map,
        )
        assert gem_cost.cost_usd_micros == 1_100
        assert gem_cost.cost_usd_micros == ant_cost.cost_usd_micros

        # Clamp edge case: cachedContentTokenCount > promptTokenCount -> input_tokens=0
        clamped = await gemini_adapter.generate(
            _sample_provider_request(model="gemini-2.5-flash"),
            api_key="gem-test-14fix1",
            timeout_sec=10.0,
        )
        assert clamped.input_tokens == 0
        assert clamped.cached_input_tokens == 1200
        assert clamped.output_tokens == 100
    finally:
        await gemini_client.aclose()
        await anthropic_client.aclose()


async def test_1_4_fix1_7_structured_json_empty_retry_skips_json_fix() -> None:
    """1.4-fix1#7: Empty text after 1x bumped retry skips 3rd JSON-fix -> backup/503."""
    schema: dict[str, object] = {
        "type": "object",
        "required": ["ok"],
        "properties": {"ok": {"type": "boolean"}},
        "additionalProperties": False,
    }
    cmd = GenerateCommand(
        task_type="chat",
        execution_mode=ExecutionMode.LIVE,
        instructions="Return JSON.",
        inputs=(ChatMessage(role=MessageRole.USER, content="Namaste"),),
        expected_output_format=ExpectedOutputFormat.STRUCTURED_JSON,
        output_schema=schema,
        variability=None,
        max_output_length=256,
        custom_time_limit_sec=None,
        allow_response_caching=False,
        source_tag="whatsapp",
        caller_service="conversation-brain",
        trace_id="trc_14fix1_7",
        turn_id="trn_14fix1_7",
    )

    # (a) Primary returns "" twice -> fails over after 2 calls (no 3rd JSON-fix)
    harness_failover = build_test_harness(
        profiles=[
            replace(
                make_chat_profile(),
                live_chain=(
                    ChainTarget(
                        provider=ProviderName.ANTHROPIC, model="claude-sonnet-4-5"
                    ),
                    ChainTarget(provider=ProviderName.OPENAI, model="gpt-4o-mini"),
                ),
            )
        ]
    )
    ant_a = harness_failover.providers[ProviderName.ANTHROPIC]
    oai_a = harness_failover.providers[ProviderName.OPENAI]
    ant_a.enqueue(
        ProviderCallResponse(
            text="", input_tokens=100, cached_input_tokens=0, output_tokens=10
        ),
        ProviderCallResponse(
            text="", input_tokens=100, cached_input_tokens=0, output_tokens=10
        ),
        # Guard: if a 3rd JSON-fix retry were mistakenly issued, it would consume this
        ProviderCallResponse(
            text='{"ok": false}',
            input_tokens=100,
            cached_input_tokens=0,
            output_tokens=10,
        ),
    )
    oai_a.enqueue(
        ProviderCallResponse(
            text='{"ok": true}',
            input_tokens=100,
            cached_input_tokens=0,
            output_tokens=15,
        )
    )

    res = await harness_failover.generate_use_case.execute(cmd)
    assert len(ant_a.calls) == 2
    assert len(oai_a.calls) == 1
    assert res.result_json == {"ok": True}

    # (b) Single-provider chain returning "" twice -> AllProvidersFailedError (503)
    harness_exhausted = build_test_harness(
        profiles=[
            replace(
                make_chat_profile(),
                live_chain=(
                    ChainTarget(
                        provider=ProviderName.ANTHROPIC, model="claude-sonnet-4-5"
                    ),
                ),
            )
        ]
    )
    ant_b = harness_exhausted.providers[ProviderName.ANTHROPIC]
    ant_b.enqueue(
        ProviderCallResponse(
            text="", input_tokens=100, cached_input_tokens=0, output_tokens=10
        ),
        ProviderCallResponse(
            text="", input_tokens=100, cached_input_tokens=0, output_tokens=10
        ),
        ProviderCallResponse(
            text='{"ok": true}',
            input_tokens=100,
            cached_input_tokens=0,
            output_tokens=10,
        ),
    )

    with pytest.raises(AllProvidersFailedError) as exc_info:
        await harness_exhausted.generate_use_case.execute(cmd)
    assert exc_info.value.http_status == 503
    assert exc_info.value.domain_status == LlmStatus.ALL_PROVIDERS_FAILED
    assert len(ant_b.calls) == 2
