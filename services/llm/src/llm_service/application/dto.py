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


@dataclass(frozen=True, slots=True)
class AdminConfigPatchCommand:
    """Partial runtime config / routing / budget update command."""

    operator_id: str
    global_enabled: bool | None = None
    offline_mode_enabled: bool | None = None
    disabled_providers: tuple[str, ...] | None = None
    circuit_breaker_failure_threshold: int | None = None
    circuit_breaker_cooldown_sec: int | None = None
    task_profiles: tuple[dict[str, Any], ...] | None = None
    budget_policies: tuple[dict[str, Any], ...] | None = None
    model_pricing_usd_per_1m_tokens: dict[str, dict[str, int]] | None = None


@dataclass(frozen=True, slots=True)
class AdminConfigSnapshot:
    """Complete operator view of LLM config, profiles, budgets, and key metadata."""

    service_config: dict[str, Any]
    task_profiles: list[dict[str, Any]]
    budget_policies: list[dict[str, Any]]
    provider_keys: list[ProviderKeyMetadataResult]


@dataclass(frozen=True, slots=True)
class MetricsResult:
    """PII-safe aggregate metrics and live circuit breaker states."""

    window_hours: int
    total_calls: int
    total_spend_usd_micros: int
    cache_hit_rate: float
    backup_failover_rate: float
    latency_p50_ms: int
    latency_p95_ms: int
    by_task_type: dict[str, dict[str, int]]
    by_status: dict[str, int]
    circuit_breakers: dict[str, dict[str, Any]]
