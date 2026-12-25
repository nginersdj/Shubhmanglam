"""Unit tests for llm_service pure domain rules (1.3a#1-1.3a#4)."""

from __future__ import annotations

import pytest
from llm_service.adapters.db.fake_uow import (
    make_chat_profile,
    make_paid_reading_profile,
)
from llm_service.domain.entities import (
    ChatMessage,
    ExpectedOutputFormat,
    LlmStatus,
    MessageRole,
    ModelPricing,
    TokenUsage,
)
from llm_service.domain.errors import InvalidInputError
from llm_service.domain.rules import (
    GenerateValidationInput,
    calculate_attempts_cost_micros,
    clean_and_validate_structured_json,
    compute_attempt_timeout_sec,
    compute_effective_ceiling_sec,
    validate_generate_request,
)


def test_1_3a_1_validate_generate_request_limits_and_required_fields() -> None:
    """1.3a#1: Rejects empty/malformed/unknown/oversized inputs; allows exact limit."""
    profile = make_chat_profile(max_input_chars=100)
    valid_msg = (ChatMessage(role=MessageRole.USER, content="Hello"),)

    # (a) empty / whitespace instructions
    for bad_instr in ("", "   \n\t  "):
        with pytest.raises(InvalidInputError) as exc_info:
            validate_generate_request(
                GenerateValidationInput(
                    task_type="chat",
                    instructions=bad_instr,
                    inputs=valid_msg,
                    expected_output_format=ExpectedOutputFormat.PLAIN_TEXT,
                    output_schema=None,
                ),
                profile,
            )
        assert exc_info.value.http_status == 422
        assert exc_info.value.domain_status == LlmStatus.INVALID_INPUT

    # (b) empty inputs
    with pytest.raises(InvalidInputError) as exc_info:
        validate_generate_request(
            GenerateValidationInput(
                task_type="chat",
                instructions="Respond politely.",
                inputs=(),
                expected_output_format=ExpectedOutputFormat.PLAIN_TEXT,
                output_schema=None,
            ),
            profile,
        )
    assert exc_info.value.http_status == 422
    assert exc_info.value.domain_status == LlmStatus.INVALID_INPUT

    # (c) empty message content
    with pytest.raises(InvalidInputError) as exc_info:
        validate_generate_request(
            GenerateValidationInput(
                task_type="chat",
                instructions="Respond politely.",
                inputs=(ChatMessage(role=MessageRole.USER, content="   "),),
                expected_output_format=ExpectedOutputFormat.PLAIN_TEXT,
                output_schema=None,
            ),
            profile,
        )
    assert exc_info.value.http_status == 422
    assert exc_info.value.domain_status == LlmStatus.INVALID_INPUT

    # (d) structured_json with output_schema=None
    with pytest.raises(InvalidInputError) as exc_info:
        validate_generate_request(
            GenerateValidationInput(
                task_type="chat",
                instructions="Return JSON.",
                inputs=valid_msg,
                expected_output_format=ExpectedOutputFormat.STRUCTURED_JSON,
                output_schema=None,
            ),
            profile,
        )
    assert exc_info.value.http_status == 422
    assert exc_info.value.domain_status == LlmStatus.INVALID_INPUT

    # (e) unknown task_type (profile is None)
    with pytest.raises(InvalidInputError) as exc_info:
        validate_generate_request(
            GenerateValidationInput(
                task_type="unknown_task",
                instructions="Respond politely.",
                inputs=valid_msg,
                expected_output_format=ExpectedOutputFormat.PLAIN_TEXT,
                output_schema=None,
            ),
            None,
        )
    assert exc_info.value.http_status == 422
    assert exc_info.value.domain_status == LlmStatus.INVALID_INPUT

    # (f) total chars 101 > max_input_chars (100)
    with pytest.raises(InvalidInputError) as exc_info:
        validate_generate_request(
            GenerateValidationInput(
                task_type="chat",
                instructions="a" * 50,
                inputs=(ChatMessage(role=MessageRole.USER, content="b" * 51),),
                expected_output_format=ExpectedOutputFormat.PLAIN_TEXT,
                output_schema=None,
            ),
            profile,
        )
    assert exc_info.value.http_status == 422
    assert exc_info.value.domain_status == LlmStatus.INVALID_INPUT

    # (g) valid input of exactly 100 chars succeeds
    validate_generate_request(
        GenerateValidationInput(
            task_type="chat",
            instructions="a" * 50,
            inputs=(ChatMessage(role=MessageRole.USER, content="b" * 50),),
            expected_output_format=ExpectedOutputFormat.PLAIN_TEXT,
            output_schema=None,
        ),
        profile,
    )


def test_1_3a_2_clean_and_validate_structured_json() -> None:
    """1.3a#2: Strips fences/prose for object & array schemas; rejects invalid JSON."""
    obj_schema = {
        "type": "object",
        "required": ["ok"],
        "properties": {"ok": {"type": "boolean"}},
        "additionalProperties": False,
    }
    arr_schema = {
        "type": "array",
        "items": {
            "type": "object",
            "required": ["id"],
            "properties": {"id": {"type": "integer"}},
        },
    }

    # (a) fenced JSON object
    res_a = clean_and_validate_structured_json(
        '```json\n{"ok": true}\n```',
        obj_schema,
    )
    assert res_a.error is None
    assert res_a.parsed == {"ok": True}

    # (b) prose wrapping JSON object
    res_b = clean_and_validate_structured_json(
        'Here is result: {"ok": true} thanks',
        obj_schema,
    )
    assert res_b.error is None
    assert res_b.parsed == {"ok": True}

    # (c) prose wrapping JSON array against array schema
    res_c = clean_and_validate_structured_json(
        'Items below:\n[{"id": 1}]\nDone.',
        arr_schema,
    )
    assert res_c.error is None
    assert res_c.parsed == [{"id": 1}]

    # (d) valid JSON failing output_schema constraints
    res_d = clean_and_validate_structured_json('{"ok": "not-a-bool"}', obj_schema)
    assert res_d.parsed is None
    assert res_d.error is not None and len(res_d.error) > 0

    # (e) unparseable text
    res_e = clean_and_validate_structured_json("not json at all", obj_schema)
    assert res_e.parsed is None
    assert res_e.error is not None and len(res_e.error) > 0


def test_1_3a_3_cost_calculator_multi_attempt_and_unpriced_model() -> None:
    """1.3a#3: Exact integer USD micros summed across attempts; 0 + warning unpriced."""
    pricing_map = {
        "anthropic/claude-sonnet-4-5": ModelPricing(
            input_micros=3_000_000,
            cached_input_micros=300_000,
            output_micros=15_000_000,
        ),
        "openai/gpt-4o-mini": ModelPricing(
            input_micros=150_000,
            cached_input_micros=75_000,
            output_micros=600_000,
        ),
    }

    # Attempt 1: 1_000_000 input ($3 = 3_000_000) + 500_000 cached ($0.15 = 150_000)
    #            + 200_000 output ($3 = 3_000_000) => 6_150_000 micros
    # Attempt 2: 200_000 input (30_000) + 0 cached + 100_000 output (60_000)
    #            => 90_000 micros
    # Total = 6_240_000 micros
    priced = calculate_attempts_cost_micros(
        [
            (
                "anthropic/claude-sonnet-4-5",
                TokenUsage(
                    input_tokens=1_000_000,
                    cached_input_tokens=500_000,
                    output_tokens=200_000,
                ),
            ),
            (
                "openai/gpt-4o-mini",
                TokenUsage(
                    input_tokens=200_000,
                    cached_input_tokens=0,
                    output_tokens=100_000,
                ),
            ),
        ],
        pricing_map,
    )
    assert isinstance(priced.cost_usd_micros, int)
    assert priced.cost_usd_micros == 6_240_000
    assert priced.unpriced_models == ()

    # Unpriced model returns 0 micros and flags the unpriced provider/model
    unpriced = calculate_attempts_cost_micros(
        [
            (
                "openai/gpt-99-unlisted",
                TokenUsage(input_tokens=5000, cached_input_tokens=0, output_tokens=500),
            )
        ],
        pricing_map,
    )
    assert unpriced.cost_usd_micros == 0
    assert unpriced.unpriced_models == ("openai/gpt-99-unlisted",)


def test_1_3a_4_ceiling_and_attempt_timeout_clamping() -> None:
    """1.3a#4: Clamps ceiling to [5, request_ceiling_sec]; stops when remaining < 2s."""
    interactive = make_chat_profile()  # default_timeout=20, request_ceiling=45
    long_form = make_paid_reading_profile()  # default_timeout=80, request_ceiling=120

    assert compute_effective_ceiling_sec(interactive, None) == 45
    assert compute_effective_ceiling_sec(interactive, 3) == 5
    assert compute_effective_ceiling_sec(interactive, 30) == 30
    assert compute_effective_ceiling_sec(interactive, 200) == 45

    assert compute_effective_ceiling_sec(long_form, None) == 120
    assert compute_effective_ceiling_sec(long_form, 3) == 5
    assert compute_effective_ceiling_sec(long_form, 30) == 30
    assert compute_effective_ceiling_sec(long_form, 200) == 120

    assert compute_attempt_timeout_sec(interactive, 30.0) == 20.0
    assert compute_attempt_timeout_sec(interactive, 10.0) == 10.0
    assert compute_attempt_timeout_sec(interactive, 1.5) is None
    assert compute_attempt_timeout_sec(long_form, 10.0) == 10.0
    assert compute_attempt_timeout_sec(long_form, 1.5) is None
