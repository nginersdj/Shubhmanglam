"""Internal frozen dataclasses for llm_service use cases."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from llm_service.domain.entities import (
    ChatMessage,
    ExecutionMode,
    ExpectedOutputFormat,
    ProviderKeyStatus,
    ProviderName,
)


@dataclass(frozen=True, slots=True)
class GenerateCommand:
    """Command passed from controller to GenerateUseCase."""

    task_type: str
    execution_mode: ExecutionMode
    instructions: str
    inputs: tuple[ChatMessage, ...]
    expected_output_format: ExpectedOutputFormat
    output_schema: dict[str, Any] | None
    variability: float | None
    max_output_length: int | None
    custom_time_limit_sec: int | None
    allow_response_caching: bool
    source_tag: str
    caller_service: str
    trace_id: str
    turn_id: str | None = None


@dataclass(frozen=True, slots=True)
class GenerateResult:
    """PII-safe, zero-leak result returned to callers."""

    result_text: str | None
    result_json: dict[str, Any] | list[Any] | None
    from_cache: bool
    input_tokens: int
    output_tokens: int
    estimated_cost_usd_micros: int
    latency_ms: int


@dataclass(frozen=True, slots=True)
class UpsertProviderKeyCommand:
    """Command for adding, rotating, or disabling a provider API key."""

    provider_name: ProviderName
    api_key: str | None
    status: ProviderKeyStatus
    operator_id: str


@dataclass(frozen=True, slots=True)
class ProviderKeyMetadataResult:
    """Safe provider key metadata returned to operators (never plaintext)."""

    provider_name: ProviderName
    key_fingerprint: str
    status: ProviderKeyStatus
    rotated_at: datetime
