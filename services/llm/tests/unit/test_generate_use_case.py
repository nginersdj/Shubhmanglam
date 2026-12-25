"""Unit tests for GenerateUseCase core generation & retries (1.3a#9-1.3a#13)."""

from __future__ import annotations

import json

import pytest
import structlog.testing
from llm_service.adapters.db.fake_uow import build_test_harness
from llm_service.application.dto import GenerateCommand
from llm_service.domain.entities import (
    ChatMessage,
    ExecutionMode,
    ExpectedOutputFormat,
    LlmStatus,
    MessageRole,
    ProviderName,
    ThinkingEffort,
)
from llm_service.domain.errors import FormattingError, ProviderRefusedError
from llm_service.ports.providers import (
    ProviderCallResponse,
    ProviderRefusalError,
    ProviderUnsupportedOptionError,
)


def _make_command(
    *,
    task_type: str = "chat",
    execution_mode: ExecutionMode = ExecutionMode.LIVE,
    instructions: str = "Reply warmly as Pandit-ji.",
    user_text: str = "Namaste",
    expected_output_format: ExpectedOutputFormat = ExpectedOutputFormat.PLAIN_TEXT,
    output_schema: dict[str, object] | None = None,
    variability: float | None = None,
    max_output_length: int | None = None,
    trace_id: str = "trc_unit_13a",
    turn_id: str | None = "trn_unit_13a",
) -> GenerateCommand:
    return GenerateCommand(
        task_type=task_type,
        execution_mode=execution_mode,
        instructions=instructions,
        inputs=(ChatMessage(role=MessageRole.USER, content=user_text),),
        expected_output_format=expected_output_format,
        output_schema=output_schema,
        variability=variability,
        max_output_length=max_output_length,
        custom_time_limit_sec=None,
        allow_response_caching=False,
        source_tag="whatsapp",
        caller_service="conversation-brain",
        trace_id=trace_id,
        turn_id=turn_id,
    )


async def test_1_3a_9_live_vs_offline_routing_and_profile_defaults() -> None:
    """1.3a#9: evaluation Live -> anthropic, Offline -> groq, profile defaults."""
    harness = build_test_harness()

    # Live mode
    live_res = await harness.generate_use_case.execute(
        _make_command(task_type="evaluation", execution_mode=ExecutionMode.LIVE)
    )
    assert live_res.result_text is not None
    assert len(harness.providers[ProviderName.ANTHROPIC].calls) == 1
    assert len(harness.providers[ProviderName.GROQ].calls) == 0
    ant_req = harness.providers[ProviderName.ANTHROPIC].calls[0].request
    assert ant_req.variability == 0.1
    assert ant_req.max_output_tokens == 2000
    live_log = harness.db.usage_logs[-1]
    assert live_log.execution_mode == ExecutionMode.LIVE

    # Offline mode
    offline_res = await harness.generate_use_case.execute(
        _make_command(task_type="evaluation", execution_mode=ExecutionMode.OFFLINE)
    )
    assert offline_res.result_text is not None
    assert len(harness.providers[ProviderName.GROQ].calls) == 1
    groq_req = harness.providers[ProviderName.GROQ].calls[0].request
    assert groq_req.variability == 0.1
    assert groq_req.max_output_tokens == 2000
    offline_log = harness.db.usage_logs[-1]
    assert offline_log.execution_mode == ExecutionMode.OFFLINE


async def test_1_3a_10_targeted_single_retries_unsupported_option_and_empty_text() -> (
    None
):
    """1.3a#10: Single retry stripping option; single retry with 1.5x cap on empty."""
    # (a) ProviderUnsupportedOptionError -> retry once on same provider stripped
    harness_a = build_test_harness()
    ant_a = harness_a.providers[ProviderName.ANTHROPIC]
    ant_a.enqueue(
        ProviderUnsupportedOptionError(
            "thinking unsupported", unsupported_option="thinking_effort"
        ),
        ProviderCallResponse(
            text="Recovered after stripping thinking.",
            input_tokens=100,
            cached_input_tokens=0,
            output_tokens=30,
        ),
    )
    res_a = await harness_a.generate_use_case.execute(
        _make_command(task_type="paid_reading")
    )
    assert res_a.result_text == "Recovered after stripping thinking."
    assert len(ant_a.calls) == 2
    assert ant_a.calls[0].request.thinking_effort == ThinkingEffort.LOW
    assert ant_a.calls[1].request.thinking_effort == ThinkingEffort.OFF

    # (b) Empty string "" with billable tokens -> retry once with 1.5x max_output_tokens
    harness_b = build_test_harness()
    ant_b = harness_b.providers[ProviderName.ANTHROPIC]
    ant_b.enqueue(
        ProviderCallResponse(
            text="",
            input_tokens=1000,
            cached_input_tokens=0,
            output_tokens=50,
        ),
        ProviderCallResponse(
            text="Non-empty final text.",
            input_tokens=1000,
            cached_input_tokens=0,
            output_tokens=150,
        ),
    )
    res_b = await harness_b.generate_use_case.execute(
        _make_command(task_type="chat", max_output_length=600)
    )
    assert res_b.result_text == "Non-empty final text."
    assert len(ant_b.calls) == 2
    assert ant_b.calls[0].request.max_output_tokens == 600
    assert ant_b.calls[1].request.max_output_tokens == min(int(600 * 1.5), 16384)
    # Summed tokens & cost across both billable attempts
    assert res_b.input_tokens == 2000
    assert res_b.output_tokens == 200
    assert res_b.estimated_cost_usd_micros > 0
    assert harness_b.db.usage_logs[-1].input_tokens == 2000
    assert harness_b.db.usage_logs[-1].output_tokens == 200


async def test_1_3a_11_structured_json_cleanup_retry_and_formatting_error() -> None:
    """1.3a#11: Fenced JSON succeeds in 1 call; invalid retries once; fail -> 502."""
    schema = {
        "type": "object",
        "required": ["ok"],
        "properties": {"ok": {"type": "boolean"}},
        "additionalProperties": False,
    }

    # (a) Fenced JSON succeeds in 1 attempt
    harness_a = build_test_harness()
    ant_a = harness_a.providers[ProviderName.ANTHROPIC]
    ant_a.enqueue(
        ProviderCallResponse(
            text='```json\n{"ok": true}\n```',
            input_tokens=100,
            cached_input_tokens=0,
            output_tokens=10,
        )
    )
    res_a = await harness_a.generate_use_case.execute(
        _make_command(
            expected_output_format=ExpectedOutputFormat.STRUCTURED_JSON,
            output_schema=schema,
        )
    )
    assert len(ant_a.calls) == 1
    assert res_a.result_json == {"ok": True}

    # (b) Attempt 1 invalid JSON -> 1 same-provider JSON-fix retry with error appended
    harness_b = build_test_harness()
    ant_b = harness_b.providers[ProviderName.ANTHROPIC]
    ant_b.enqueue(
        ProviderCallResponse(
            text='{"ok": "wrong-type"}',
            input_tokens=100,
            cached_input_tokens=0,
            output_tokens=12,
        ),
        ProviderCallResponse(
            text='{"ok": true}',
            input_tokens=150,
            cached_input_tokens=0,
            output_tokens=10,
        ),
    )
    res_b = await harness_b.generate_use_case.execute(
        _make_command(
            expected_output_format=ExpectedOutputFormat.STRUCTURED_JSON,
            output_schema=schema,
        )
    )
    assert len(ant_b.calls) == 2
    assert res_b.result_json == {"ok": True}
    assert res_b.input_tokens == 250
    assert res_b.output_tokens == 22
    # Retry prompt should include the validation error context
    retry_contents = " ".join(m.content for m in ant_b.calls[1].request.inputs)
    assert len(ant_b.calls[1].request.inputs) > len(ant_b.calls[0].request.inputs) or (
        retry_contents != ant_b.calls[0].request.inputs[0].content
    )

    # (c) Both attempt 1 and JSON-fix retry fail -> FormattingError (502) & log
    harness_c = build_test_harness()
    for provider_adapter in harness_c.providers.values():
        provider_adapter.enqueue(
            ProviderCallResponse(
                text="still not json",
                input_tokens=50,
                cached_input_tokens=0,
                output_tokens=5,
            ),
            ProviderCallResponse(
                text="also not json",
                input_tokens=60,
                cached_input_tokens=0,
                output_tokens=5,
            ),
        )
    with pytest.raises(FormattingError) as exc_info:
        await harness_c.generate_use_case.execute(
            _make_command(
                expected_output_format=ExpectedOutputFormat.STRUCTURED_JSON,
                output_schema=schema,
            )
        )
    assert exc_info.value.http_status == 502
    assert exc_info.value.domain_status == LlmStatus.FORMATTING_ERROR
    assert harness_c.db.usage_logs[-1].status == LlmStatus.FORMATTING_ERROR


async def test_1_3a_12_provider_refusal_no_retry_logs_and_raises_422() -> None:
    """1.3a#12: ProviderRefusalError does not retry, logs Refused, raises 422."""
    harness = build_test_harness()
    harness.providers[ProviderName.ANTHROPIC].enqueue(
        ProviderRefusalError("Safety policy refusal")
    )

    with pytest.raises(ProviderRefusedError) as exc_info:
        await harness.generate_use_case.execute(_make_command())

    assert exc_info.value.http_status == 422
    assert exc_info.value.domain_status == LlmStatus.REFUSED
    assert len(harness.providers[ProviderName.ANTHROPIC].calls) == 1
    assert len(harness.providers[ProviderName.OPENAI].calls) == 0
    assert harness.db.usage_logs[-1].status == LlmStatus.REFUSED


async def test_1_3a_13_zero_leak_dto_and_pii_zero_logs() -> None:
    """1.3a#13: DTO hides provider/model/key; logs & structlog have zero PII/key."""
    secret_key = "sk-secret-9999"
    sensitive_dob = "DOB 1995-08-14 04:22 AM Jaipur Ravi Sharma"
    sensitive_output = "Ravi Sharma aapki kundli mein Mangal ucch ka hai"

    harness = build_test_harness(
        api_keys={
            ProviderName.ANTHROPIC: secret_key,
            ProviderName.OPENAI: "sk-oai-test-2222",
            ProviderName.GEMINI: "sk-gem-test-3333",
            ProviderName.GROQ: "sk-grq-test-4444",
            ProviderName.CEREBRAS: "sk-cbr-test-5555",
        }
    )
    harness.providers[ProviderName.ANTHROPIC].enqueue(
        ProviderCallResponse(
            text=sensitive_output,
            input_tokens=400,
            cached_input_tokens=100,
            output_tokens=60,
        )
    )

    with structlog.testing.capture_logs() as captured_logs:
        result = await harness.generate_use_case.execute(
            _make_command(
                instructions=f"Analyze chart for {sensitive_dob}",
                user_text=f"My details: {sensitive_dob}",
                trace_id="trc_pii_13a",
                turn_id="trn_pii_13a",
            )
        )

    # Zero-leak DTO check
    for forbidden_attr in (
        "provider",
        "provider_used",
        "model",
        "model_used",
        "api_key",
    ):
        assert not hasattr(result, forbidden_attr)

    # Usage log check
    assert len(harness.db.usage_logs) == 1
    log_row = harness.db.usage_logs[0]
    assert log_row.trace_id == "trc_pii_13a"
    assert log_row.turn_id == "trn_pii_13a"
    assert log_row.caller_service == "conversation-brain"
    assert log_row.task_type == "chat"
    assert log_row.status == LlmStatus.SUCCESS
    assert log_row.cached_input_tokens == 100
    assert log_row.estimated_cost_usd_micros > 0
    assert log_row.latency_ms >= 0

    log_row_str = repr(log_row)
    assert sensitive_dob not in log_row_str
    assert sensitive_output not in log_row_str
    assert secret_key not in log_row_str

    # Structlog check
    assert len(captured_logs) >= 1
    serialized_logs = json.dumps(captured_logs, default=str)
    assert "trc_pii_13a" in serialized_logs
    assert "trn_pii_13a" in serialized_logs
    assert "conversation-brain" in serialized_logs
    assert sensitive_dob not in serialized_logs
    assert sensitive_output not in serialized_logs
    assert secret_key not in serialized_logs
