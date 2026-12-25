"""Pydantic v2 DTOs and validation models for tools/eval-cli."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ChatMessage(BaseModel):
    """Single prompt message sent to POST /v1/generate."""

    model_config = ConfigDict(extra="ignore")

    role: Literal["user", "assistant", "system"]
    content: str

    @field_validator("content")
    @classmethod
    def _validate_non_blank_content(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message content must not be empty or whitespace")
        return value


class EvalCaseInput(BaseModel):
    """Validated offline evaluation case loaded from CLI flags or JSONL."""

    model_config = ConfigDict(extra="ignore")

    case_id: str | None = None
    instructions: str
    inputs: list[ChatMessage] = Field(min_length=1)
    expected_output_format: Literal["plain_text", "structured_json"] = "plain_text"
    output_schema: dict[str, Any] | None = None
    variability: float | None = Field(default=None, ge=0.0, le=1.0)
    max_output_length: int | None = Field(default=None, ge=1)
    custom_time_limit_sec: int | None = Field(default=None, ge=1)
    allow_response_caching: bool = False

    @field_validator("instructions")
    @classmethod
    def _validate_non_blank_instructions(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("instructions must not be empty or whitespace")
        return value

    @model_validator(mode="after")
    def _validate_schema_requirement(self) -> EvalCaseInput:
        if (
            self.expected_output_format == "structured_json"
            and self.output_schema is None
        ):
            raise ValueError(
                "output_schema is required when expected_output_format "
                "is 'structured_json'"
            )
        return self


class GenerateRequestPayload(BaseModel):
    """POST /v1/generate request body fixed to Offline evaluation mode."""

    model_config = ConfigDict(extra="ignore")

    task_type: Literal["evaluation"] = "evaluation"
    execution_mode: Literal["Offline"] = "Offline"
    source_tag: Literal["eval-cli"] = "eval-cli"
    instructions: str
    inputs: list[ChatMessage]
    expected_output_format: Literal["plain_text", "structured_json"] = "plain_text"
    output_schema: dict[str, Any] | None = None
    variability: float | None = None
    max_output_length: int | None = None
    custom_time_limit_sec: int | None = None
    allow_response_caching: bool = False

    @classmethod
    def from_case(cls, case: EvalCaseInput) -> GenerateRequestPayload:
        return cls(
            instructions=case.instructions,
            inputs=case.inputs,
            expected_output_format=case.expected_output_format,
            output_schema=case.output_schema,
            variability=case.variability,
            max_output_length=case.max_output_length,
            custom_time_limit_sec=case.custom_time_limit_sec,
            allow_response_caching=case.allow_response_caching,
        )


class GenerateDataResponse(BaseModel):
    """Data payload inside llm.yaml GenerateEnvelope."""

    model_config = ConfigDict(extra="ignore")

    result_text: str | None = None
    result_json: dict[str, Any] | list[Any] | None = None
    from_cache: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd_micros: int = 0
    latency_ms: int = 0


class GenerateErrorDetail(BaseModel):
    """Error detail inside llm.yaml GenerateEnvelope / ErrorEnvelope."""

    model_config = ConfigDict(extra="ignore")

    code: str = "UNKNOWN_ERROR"
    message: str = ""
    details: dict[str, Any] | None = None


class GenerateEnvelopeResponse(BaseModel):
    """Response envelope returned by POST /v1/generate (extra fields ignored)."""

    model_config = ConfigDict(extra="ignore")

    schema_version: str = "1.0"
    status: str
    data: GenerateDataResponse | None = None
    error: GenerateErrorDetail | None = None
    trace_id: str | None = None


class EvalCaseResult(BaseModel):
    """Provider-agnostic CLI output record for one evaluation case."""

    model_config = ConfigDict(extra="ignore")

    case_id: str | None = None
    status: str
    http_status: int | None = None
    result_text: str | None = None
    result_json: dict[str, Any] | list[Any] | None = None
    from_cache: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd_micros: int = 0
    latency_ms: int = 0
    trace_id: str
    error: GenerateErrorDetail | None = None
