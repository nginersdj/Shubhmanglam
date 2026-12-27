"""Unit tests for FakeProviderAdapter structured_json synthesis (Task 5.1-fix1)."""

from __future__ import annotations

import json

import pytest
from llm_service.adapters.providers.fake_provider import FakeProviderAdapter
from llm_service.domain.entities import (
    ChatMessage,
    ExpectedOutputFormat,
    MessageRole,
    ProviderName,
)
from llm_service.ports.providers import ProviderCallRequest

pytestmark = pytest.mark.asyncio


async def test_e2e_fix1_2_fake_provider_synthesizes_schema_valid_json() -> None:
    """e2e#fix1-2: structured_json returns valid JSON matching output_schema."""
    adapter = FakeProviderAdapter(ProviderName.ANTHROPIC)
    schema = {
        "type": "object",
        "properties": {
            "is_in_context_followup": {"type": "boolean"},
            "detected_topic": {"type": "string", "enum": ["career", "marriage"]},
            "confidence": {"type": "number", "minimum": 0.5},
            "notes": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["is_in_context_followup", "detected_topic"],
    }
    req = ProviderCallRequest(
        model="fake-model",
        instructions="Classify intent.",
        inputs=(ChatMessage(role=MessageRole.USER, content="test"),),
        expected_output_format=ExpectedOutputFormat.STRUCTURED_JSON,
        output_schema=schema,
        variability=0.0,
        max_output_tokens=200,
    )
    resp = await adapter.generate(req, api_key="fake-key", timeout_sec=10.0)
    parsed = json.loads(resp.text)
    assert isinstance(parsed, dict)
    assert parsed["is_in_context_followup"] is False
    assert parsed["detected_topic"] == "career"
    assert parsed["confidence"] == 0.5
    assert parsed["notes"] == []


async def test_e2e_fix1_2_fake_provider_structured_json_without_schema() -> None:
    """e2e#fix1-2: structured_json with no schema still returns valid JSON object."""
    adapter = FakeProviderAdapter(ProviderName.OPENAI)
    req = ProviderCallRequest(
        model="fake-model",
        instructions="Return json.",
        inputs=(ChatMessage(role=MessageRole.USER, content="test"),),
        expected_output_format=ExpectedOutputFormat.STRUCTURED_JSON,
        output_schema=None,
        variability=0.0,
        max_output_tokens=100,
    )
    resp = await adapter.generate(req, api_key="fake-key", timeout_sec=10.0)
    assert isinstance(json.loads(resp.text), dict)


async def test_e2e_fix1_2_fake_provider_plain_text_unchanged() -> None:
    """e2e#fix1-2: plain text requests keep the default greeting."""
    adapter = FakeProviderAdapter(ProviderName.GEMINI)
    req = ProviderCallRequest(
        model="fake-model",
        instructions="Greet.",
        inputs=(ChatMessage(role=MessageRole.USER, content="hi"),),
        expected_output_format=ExpectedOutputFormat.PLAIN_TEXT,
        output_schema=None,
        variability=0.5,
        max_output_tokens=100,
    )
    resp = await adapter.generate(req, api_key="fake-key", timeout_sec=10.0)
    assert resp.text == "Namaste! Aapka din shubh ho."
