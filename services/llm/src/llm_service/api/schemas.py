"""Pydantic v2 HTTP request and response DTOs matching llm.yaml."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from llm_service.domain.entities import (
    ExecutionMode,
    ExpectedOutputFormat,
    MessageRole,
    ProviderKeyStatus,
    ProviderName,
)


class InputMessageDTO(BaseModel):
    """Single chat message in POST /v1/generate inputs."""

    model_config = ConfigDict(extra="ignore")

    role: MessageRole
    content: str


class GenerateRequest(BaseModel):
    """Request payload for POST /v1/generate."""

    model_config = ConfigDict(extra="ignore")

    task_type: str
    execution_mode: ExecutionMode = ExecutionMode.LIVE
    instructions: str
    inputs: list[InputMessageDTO]
    expected_output_format: ExpectedOutputFormat = ExpectedOutputFormat.PLAIN_TEXT
    output_schema: dict[str, Any] | None = None
    variability: float | None = Field(default=None, ge=0.0, le=1.0)
    max_output_length: int | None = Field(default=None, ge=1)
    custom_time_limit_sec: int | None = Field(default=None, ge=1)
    allow_response_caching: bool = False
    source_tag: str = Field(default="whatsapp", min_length=1)


class GenerateData(BaseModel):
    """Zero-leak data payload inside GenerateEnvelope."""

    model_config = ConfigDict(extra="ignore")

    result_text: str | None
    result_json: dict[str, Any] | list[Any] | None
    from_cache: bool
    input_tokens: int
    output_tokens: int
    estimated_cost_usd_micros: int
    latency_ms: int


class ProviderKeyUpsertRequest(BaseModel):
    """Request payload for PUT /v1/admin/provider-keys."""

    model_config = ConfigDict(extra="ignore")

    provider_name: ProviderName
    api_key: str | None = None
    status: ProviderKeyStatus


class ProviderKeyMetadataResponse(BaseModel):
    """Masked provider key metadata returned to operators (never plaintext)."""

    model_config = ConfigDict(extra="ignore")

    provider_name: ProviderName
    key_fingerprint: str
    status: ProviderKeyStatus
    rotated_at: datetime


class AdminConfigPatchRequest(BaseModel):
    """Partial update payload for PATCH /v1/admin/config."""

    model_config = ConfigDict(extra="ignore")

    global_enabled: bool | None = None
    offline_mode_enabled: bool | None = None
    disabled_providers: list[str] | None = None
    circuit_breaker_failure_threshold: int | None = None
    circuit_breaker_cooldown_sec: int | None = None
    task_profiles: list[dict[str, Any]] | None = None
    budget_policies: list[dict[str, Any]] | None = None
    model_pricing_usd_per_1m_tokens: dict[str, dict[str, int]] | None = None


class AdminConfigResponse(BaseModel):
    """Operator view returned by GET/PATCH /v1/admin/config."""

    model_config = ConfigDict(extra="ignore")

    service_config: dict[str, Any]
    task_profiles: list[dict[str, Any]]
    budget_policies: list[dict[str, Any]]
    provider_keys: list[ProviderKeyMetadataResponse]


class LlmMetricsResponse(BaseModel):
    """PII-safe aggregate metrics returned by GET /v1/admin/metrics."""

    model_config = ConfigDict(extra="ignore")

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
