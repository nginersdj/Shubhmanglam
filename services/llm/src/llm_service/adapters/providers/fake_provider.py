"""Deterministic fake provider adapter for unit, contract, and integration tests."""

from __future__ import annotations

import json
from collections import deque
from dataclasses import dataclass
from typing import Any

from llm_service.domain.entities import ExpectedOutputFormat, ProviderName
from llm_service.ports.providers import ProviderCallRequest, ProviderCallResponse


def _synthesize_fake_json_value(schema: dict[str, Any]) -> Any:
    """Build a minimal deterministic value satisfying a JSON Schema snippet."""
    if "const" in schema:
        return schema["const"]
    if "enum" in schema and isinstance(schema["enum"], list) and schema["enum"]:
        return schema["enum"][0]

    schema_type = schema.get("type")
    if isinstance(schema_type, list):
        non_null = [t for t in schema_type if t != "null"]
        schema_type = non_null[0] if non_null else "null"

    if schema_type == "boolean":
        return False
    if schema_type == "integer":
        minimum = schema.get("minimum", 0)
        return int(minimum) if isinstance(minimum, (int, float)) else 0
    if schema_type == "number":
        minimum = schema.get("minimum", 0.0)
        return float(minimum) if isinstance(minimum, (int, float)) else 0.0
    if schema_type == "array":
        return []
    if schema_type == "null":
        return None
    if schema_type == "object" or "properties" in schema:
        props = schema.get("properties", {})
        if not isinstance(props, dict):
            return {}
        return {
            key: _synthesize_fake_json_value(sub)
            for key, sub in props.items()
            if isinstance(sub, dict)
        }
    return "ok"


@dataclass(frozen=True, slots=True)
class RecordedProviderCall:
    """Recorded invocation against FakeProviderAdapter."""

    provider_name: ProviderName
    request: ProviderCallRequest
    api_key: str
    timeout_sec: float


class FakeProviderAdapter:
    """Deterministic programmable test double implementing LlmProviderAdapter."""

    def __init__(
        self,
        provider_name: ProviderName,
        *,
        default_response: ProviderCallResponse | None = None,
        supports_prompt_reuse: bool = False,
        supports_thinking_control: bool = True,
        supports_structured_output: bool = True,
    ) -> None:
        self.provider_name = provider_name
        self.supports_prompt_reuse = supports_prompt_reuse
        self.supports_thinking_control = supports_thinking_control
        self.supports_structured_output = supports_structured_output
        self._default_response = default_response or ProviderCallResponse(
            text="Namaste! Aapka din shubh ho.",
            input_tokens=120,
            cached_input_tokens=0,
            output_tokens=40,
        )
        self._queue: deque[ProviderCallResponse | Exception] = deque()
        self.calls: list[RecordedProviderCall] = []

    def enqueue(self, *outcomes: ProviderCallResponse | Exception) -> None:
        """Queue deterministic responses or exceptions for subsequent calls."""
        self._queue.extend(outcomes)

    async def generate(
        self,
        request: ProviderCallRequest,
        api_key: str,
        timeout_sec: float,
    ) -> ProviderCallResponse:
        self.calls.append(
            RecordedProviderCall(
                provider_name=self.provider_name,
                request=request,
                api_key=api_key,
                timeout_sec=timeout_sec,
            )
        )
        if self._queue:
            outcome = self._queue.popleft()
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        if request.expected_output_format == ExpectedOutputFormat.STRUCTURED_JSON:
            payload = (
                _synthesize_fake_json_value(request.output_schema)
                if request.output_schema
                else {"status": "ok"}
            )
            return ProviderCallResponse(
                text=json.dumps(payload),
                input_tokens=self._default_response.input_tokens,
                cached_input_tokens=self._default_response.cached_input_tokens,
                output_tokens=self._default_response.output_tokens,
            )
        return self._default_response
