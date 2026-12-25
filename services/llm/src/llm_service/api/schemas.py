"""Pydantic v2 HTTP request and response DTOs matching llm.yaml."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from llm_service.domain.entities import (
    ExecutionMode,
    ExpectedOutputFormat,
    MessageRole,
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
    source_tag: str = "whatsapp"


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
