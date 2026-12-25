"""Domain entities and value objects for llm_service."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class ProviderName(StrEnum):
    """Supported external LLM API providers (v1)."""

    ANTHROPIC = "anthropic"
    OPENAI = "openai"
    GEMINI = "gemini"
    GROQ = "groq"
    CEREBRAS = "cerebras"


class ExecutionMode(StrEnum):
    """Execution routing mode."""

    LIVE = "Live"
    OFFLINE = "Offline"


class ExpectedOutputFormat(StrEnum):
    """Expected response format."""

    PLAIN_TEXT = "plain_text"
    STRUCTURED_JSON = "structured_json"


class ThinkingEffort(StrEnum):
    """Reasoning / thinking effort level."""

    OFF = "off"
    LOW = "low"
    MEDIUM = "medium"


class ProviderKeyStatus(StrEnum):
    """Lifecycle status of an encrypted provider API key."""

    ACTIVE = "active"
    DISABLED = "disabled"


class MessageRole(StrEnum):
    """Message role in generation inputs."""

    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"


class LlmStatus(StrEnum):
    """Authoritative 7-status vocabulary from docs/tech/contracts/api/llm.yaml."""

    SUCCESS = "Success"
    INVALID_INPUT = "Invalid Input / Limit Exceeded"
    BUDGET_EXCEEDED = "Budget Exceeded"
    SERVICE_DISABLED = "Service Disabled"
    REFUSED = "Refused / Blocked by Provider"
    FORMATTING_ERROR = "Formatting Error"
    ALL_PROVIDERS_FAILED = "All Providers Failed"


@dataclass(frozen=True, slots=True)
class ChainTarget:
    """Single provider/model step in an ordered failover chain."""

    provider: ProviderName
    model: str


@dataclass(frozen=True, slots=True)
class ModelPricing:
    """Per-1M-token pricing in integer USD micros."""

    input_micros: int
    cached_input_micros: int
    output_micros: int


@dataclass(frozen=True, slots=True)
class ChatMessage:
    """Single message in a generation request."""

    role: MessageRole
    content: str


@dataclass(frozen=True, slots=True)
class TokenUsage:
    """Token counts returned by a single billable provider attempt."""

    input_tokens: int
    cached_input_tokens: int
    output_tokens: int


@dataclass(frozen=True, slots=True)
class TaskProfile:
    """Routing and execution defaults for a task_type."""

    task_type: str
    is_enabled: bool
    live_chain: tuple[ChainTarget, ...]
    offline_chain: tuple[ChainTarget, ...]
    default_timeout_sec: int
    max_timeout_sec: int
    request_ceiling_sec: int
    default_max_output_tokens: int
    max_input_chars: int
    default_variability: float
    thinking_effort: ThinkingEffort = ThinkingEffort.OFF
    cache_enabled: bool = False
    cache_ttl_sec: int = 86400


@dataclass(frozen=True, slots=True)
class ProviderKeyRecord:
    """Stored Fernet-encrypted provider API key record."""

    provider_name: ProviderName
    encrypted_api_key: str
    key_fingerprint: str
    status: ProviderKeyStatus
    rotated_at: datetime
    updated_by: str
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class LlmUsageLogRecord:
    """PII-safe usage log record persisted to llm_usage_logs."""

    log_id: str
    trace_id: str
    turn_id: str | None
    caller_service: str
    task_type: str
    execution_mode: ExecutionMode
    source_tag: str
    provider_used: ProviderName | None
    model_used: str | None
    used_backup: bool
    attempts_count: int
    from_cache: bool
    status: LlmStatus
    failure_reason: str | None
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int
    estimated_cost_usd_micros: int
    latency_ms: int
    created_at: datetime
