"""Pure domain validation, structured JSON, cost, timeout, and seed rules."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import jsonschema

from llm_service.domain.entities import (
    BudgetCounter,
    BudgetPeriodType,
    BudgetPolicy,
    BudgetScopeType,
    ChainTarget,
    ChatMessage,
    ExecutionMode,
    ExpectedOutputFormat,
    ModelPricing,
    ProviderName,
    TaskProfile,
    ThinkingEffort,
    TokenUsage,
)
from llm_service.domain.errors import InvalidInputError

_CODE_FENCE_RE = re.compile(
    r"^\s*```(?:json)?\s*\n?(.*?)\n?\s*```\s*$",
    re.DOTALL | re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class GenerateValidationInput:
    """Inputs validated before any provider call."""

    task_type: str
    instructions: str
    inputs: tuple[ChatMessage, ...]
    expected_output_format: ExpectedOutputFormat
    output_schema: dict[str, Any] | None


@dataclass(frozen=True, slots=True)
class StructuredJsonResult:
    """Outcome of wrapper cleanup + JSON Schema validation."""

    parsed: dict[str, Any] | list[Any] | None
    error: str | None


@dataclass(frozen=True, slots=True)
class CostCalculationResult:
    """Total integer USD micros across billable attempts + any unpriced models."""

    cost_usd_micros: int
    unpriced_models: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class BudgetPolicySeed:
    """Seed definition for a default llm_budget_policies row."""

    scope_type: str
    scope_value: str
    period_type: str
    max_spend_usd_micros: int | None
    max_call_count: int | None
    warn_threshold_1_pct: int = 75
    warn_threshold_2_pct: int = 90
    is_enabled: bool = True


def validate_generate_request(
    payload: GenerateValidationInput,
    profile: TaskProfile | None,
) -> None:
    """Validate generate request against task profile limits (zero PII in errors)."""
    if profile is None:
        raise InvalidInputError("Unknown task_type")
    if not payload.instructions or not payload.instructions.strip():
        raise InvalidInputError("instructions must not be empty")
    if not payload.inputs:
        raise InvalidInputError("inputs must not be empty")
    for message in payload.inputs:
        if not message.content or not message.content.strip():
            raise InvalidInputError("input message content must not be empty")
    if (
        payload.expected_output_format == ExpectedOutputFormat.STRUCTURED_JSON
        and payload.output_schema is None
    ):
        raise InvalidInputError(
            "output_schema is required when expected_output_format is structured_json"
        )
    total_chars = len(payload.instructions) + sum(
        len(message.content) for message in payload.inputs
    )
    if total_chars > profile.max_input_chars:
        raise InvalidInputError(
            f"Input length {total_chars} exceeds max_input_chars "
            f"({profile.max_input_chars})"
        )


def _extract_json_value(
    raw_text: str,
    *,
    prefer_array: bool,
) -> tuple[Any | None, str | None]:
    stripped = raw_text.strip()
    if not stripped:
        return None, "Empty output cannot be parsed as JSON"

    fence_match = _CODE_FENCE_RE.match(stripped)
    candidate = fence_match.group(1).strip() if fence_match else stripped

    try:
        return json.loads(candidate), None
    except json.JSONDecodeError:
        pass

    # Fallback: scan for outermost JSON object or array wrapped in prose.
    delimiters = ("[", "{") if prefer_array else ("{", "[")
    decoder = json.JSONDecoder()
    for opener in delimiters:
        start = candidate.find(opener)
        while start != -1:
            try:
                parsed, _ = decoder.raw_decode(candidate, start)
                return parsed, None
            except json.JSONDecodeError:
                start = candidate.find(opener, start + 1)

    return None, "Output does not contain valid JSON"


def clean_and_validate_structured_json(
    raw_text: str,
    output_schema: dict[str, Any],
) -> StructuredJsonResult:
    """Strip markdown fences/prose, parse JSON, and validate against output_schema."""
    prefer_array = output_schema.get("type") == "array"
    parsed, parse_error = _extract_json_value(raw_text, prefer_array=prefer_array)
    if parse_error is not None:
        return StructuredJsonResult(parsed=None, error=parse_error)

    if not isinstance(parsed, (dict, list)):
        return StructuredJsonResult(
            parsed=None,
            error="Structured JSON output must be a JSON object or array",
        )

    try:
        jsonschema.validate(instance=parsed, schema=output_schema)
    except (jsonschema.ValidationError, jsonschema.SchemaError) as exc:
        return StructuredJsonResult(parsed=None, error=str(exc.message))

    return StructuredJsonResult(parsed=parsed, error=None)


def calculate_attempts_cost_micros(
    attempts: Sequence[tuple[str, TokenUsage]],
    pricing_map: Mapping[str, ModelPricing],
) -> CostCalculationResult:
    """Calculate exact integer USD micros summed across billable attempts."""
    total_numerator = 0
    unpriced: list[str] = []
    seen_unpriced: set[str] = set()

    for model_key, usage in attempts:
        pricing = pricing_map.get(model_key)
        if pricing is None:
            if model_key not in seen_unpriced:
                seen_unpriced.add(model_key)
                unpriced.append(model_key)
            continue
        total_numerator += (
            usage.input_tokens * pricing.input_micros
            + usage.cached_input_tokens * pricing.cached_input_micros
            + usage.output_tokens * pricing.output_micros
        )

    return CostCalculationResult(
        cost_usd_micros=total_numerator // 1_000_000,
        unpriced_models=tuple(unpriced),
    )


def compute_effective_ceiling_sec(
    profile: TaskProfile,
    custom_time_limit_sec: int | None,
) -> int:
    """Clamp request ceiling to [5, profile.request_ceiling_sec]."""
    if custom_time_limit_sec is None:
        return profile.request_ceiling_sec
    return min(profile.request_ceiling_sec, max(5, custom_time_limit_sec))


def compute_attempt_timeout_sec(
    profile: TaskProfile,
    remaining_deadline_sec: float,
) -> float | None:
    """Return min(default_timeout_sec, remaining_deadline_sec) or None if < 2s."""
    if remaining_deadline_sec < 2.0:
        return None
    return float(min(float(profile.default_timeout_sec), remaining_deadline_sec))


def compute_key_fingerprint(plaintext_key: str) -> str:
    """Return standardized masked suffix '...<last4>'."""
    cleaned = plaintext_key.strip()
    suffix = cleaned[-4:] if len(cleaned) >= 4 else cleaned
    return f"...{suffix}"


def parse_pricing_map(raw: Any) -> dict[str, ModelPricing]:
    """Convert raw service_config pricing JSON into typed ModelPricing entries."""
    if not isinstance(raw, Mapping):
        return {}
    result: dict[str, ModelPricing] = {}
    for key, entry in raw.items():
        if not isinstance(key, str) or not isinstance(entry, Mapping):
            continue
        try:
            result[key] = ModelPricing(
                input_micros=int(entry.get("input_micros", 0)),
                cached_input_micros=int(entry.get("cached_input_micros", 0)),
                output_micros=int(entry.get("output_micros", 0)),
            )
        except (TypeError, ValueError):
            continue
    return result


def default_pricing_config() -> dict[str, dict[str, int]]:
    """Default model pricing table in USD micros per 1M tokens (llm.md §12)."""
    return {
        "anthropic/claude-sonnet-4-5": {
            "input_micros": 3_000_000,
            "cached_input_micros": 300_000,
            "output_micros": 15_000_000,
        },
        "openai/gpt-4o": {
            "input_micros": 2_500_000,
            "cached_input_micros": 1_250_000,
            "output_micros": 10_000_000,
        },
        "openai/gpt-4o-mini": {
            "input_micros": 150_000,
            "cached_input_micros": 75_000,
            "output_micros": 600_000,
        },
        "gemini/gemini-2.5-pro": {
            "input_micros": 1_250_000,
            "cached_input_micros": 312_500,
            "output_micros": 10_000_000,
        },
        "gemini/gemini-2.5-flash": {
            "input_micros": 150_000,
            "cached_input_micros": 37_500,
            "output_micros": 600_000,
        },
        "groq/llama-3.3-70b-versatile": {
            "input_micros": 590_000,
            "cached_input_micros": 590_000,
            "output_micros": 790_000,
        },
        "cerebras/llama3.3-70b": {
            "input_micros": 600_000,
            "cached_input_micros": 600_000,
            "output_micros": 600_000,
        },
    }


def default_service_config() -> dict[str, Any]:
    """Default service_config keys seeded at startup (llm.md §4.7, §12)."""
    return {
        "global_enabled": True,
        "offline_mode_enabled": True,
        "disabled_providers": [],
        "circuit_breaker_failure_threshold": 3,
        "circuit_breaker_cooldown_sec": 60,
        "model_pricing_usd_per_1m_tokens": default_pricing_config(),
    }


def default_task_profiles() -> tuple[TaskProfile, ...]:
    """All 11 v1 seeded task profiles from docs/tech/services/llm.md §12."""
    return (
        TaskProfile(
            task_type="chat",
            is_enabled=True,
            live_chain=(
                ChainTarget(ProviderName.ANTHROPIC, "claude-sonnet-4-5"),
                ChainTarget(ProviderName.OPENAI, "gpt-4o-mini"),
                ChainTarget(ProviderName.GEMINI, "gemini-2.5-flash"),
            ),
            offline_chain=(
                ChainTarget(ProviderName.GROQ, "llama-3.3-70b-versatile"),
                ChainTarget(ProviderName.CEREBRAS, "llama3.3-70b"),
            ),
            default_timeout_sec=20,
            max_timeout_sec=35,
            request_ceiling_sec=45,
            default_max_output_tokens=600,
            max_input_chars=40000,
            default_variability=0.7,
            thinking_effort=ThinkingEffort.OFF,
            cache_enabled=False,
            cache_ttl_sec=86400,
        ),
        TaskProfile(
            task_type="short_notice",
            is_enabled=True,
            live_chain=(
                ChainTarget(ProviderName.OPENAI, "gpt-4o-mini"),
                ChainTarget(ProviderName.GEMINI, "gemini-2.5-flash"),
                ChainTarget(ProviderName.GROQ, "llama-3.3-70b-versatile"),
            ),
            offline_chain=(
                ChainTarget(ProviderName.GROQ, "llama-3.3-70b-versatile"),
                ChainTarget(ProviderName.CEREBRAS, "llama3.3-70b"),
            ),
            default_timeout_sec=15,
            max_timeout_sec=25,
            request_ceiling_sec=45,
            default_max_output_tokens=300,
            max_input_chars=16000,
            default_variability=0.3,
            thinking_effort=ThinkingEffort.OFF,
            cache_enabled=True,
            cache_ttl_sec=86400,
        ),
        TaskProfile(
            task_type="context_empathy",
            is_enabled=True,
            live_chain=(
                ChainTarget(ProviderName.OPENAI, "gpt-4o-mini"),
                ChainTarget(ProviderName.ANTHROPIC, "claude-sonnet-4-5"),
                ChainTarget(ProviderName.GEMINI, "gemini-2.5-flash"),
            ),
            offline_chain=(
                ChainTarget(ProviderName.GROQ, "llama-3.3-70b-versatile"),
                ChainTarget(ProviderName.OPENAI, "gpt-4o-mini"),
            ),
            default_timeout_sec=25,
            max_timeout_sec=45,
            request_ceiling_sec=45,
            default_max_output_tokens=800,
            max_input_chars=60000,
            default_variability=0.2,
            thinking_effort=ThinkingEffort.OFF,
            cache_enabled=False,
            cache_ttl_sec=86400,
        ),
        TaskProfile(
            task_type="live_agent",
            is_enabled=True,
            live_chain=(
                ChainTarget(ProviderName.ANTHROPIC, "claude-sonnet-4-5"),
                ChainTarget(ProviderName.OPENAI, "gpt-4o"),
                ChainTarget(ProviderName.GEMINI, "gemini-2.5-flash"),
            ),
            offline_chain=(
                ChainTarget(ProviderName.GROQ, "llama-3.3-70b-versatile"),
                ChainTarget(ProviderName.OPENAI, "gpt-4o-mini"),
            ),
            default_timeout_sec=16,
            max_timeout_sec=30,
            request_ceiling_sec=45,
            default_max_output_tokens=700,
            max_input_chars=60000,
            default_variability=0.3,
            thinking_effort=ThinkingEffort.OFF,
            cache_enabled=False,
            cache_ttl_sec=86400,
        ),
        TaskProfile(
            task_type="free_reading",
            is_enabled=True,
            live_chain=(
                ChainTarget(ProviderName.ANTHROPIC, "claude-sonnet-4-5"),
                ChainTarget(ProviderName.OPENAI, "gpt-4o"),
                ChainTarget(ProviderName.GEMINI, "gemini-2.5-pro"),
            ),
            offline_chain=(
                ChainTarget(ProviderName.OPENAI, "gpt-4o-mini"),
                ChainTarget(ProviderName.GEMINI, "gemini-2.5-flash"),
            ),
            default_timeout_sec=50,
            max_timeout_sec=90,
            request_ceiling_sec=120,
            default_max_output_tokens=1800,
            max_input_chars=80000,
            default_variability=0.6,
            thinking_effort=ThinkingEffort.OFF,
            cache_enabled=False,
            cache_ttl_sec=86400,
        ),
        TaskProfile(
            task_type="paid_probe",
            is_enabled=True,
            live_chain=(
                ChainTarget(ProviderName.ANTHROPIC, "claude-sonnet-4-5"),
                ChainTarget(ProviderName.OPENAI, "gpt-4o-mini"),
                ChainTarget(ProviderName.GEMINI, "gemini-2.5-flash"),
            ),
            offline_chain=(
                ChainTarget(ProviderName.GROQ, "llama-3.3-70b-versatile"),
                ChainTarget(ProviderName.CEREBRAS, "llama3.3-70b"),
            ),
            default_timeout_sec=20,
            max_timeout_sec=35,
            request_ceiling_sec=45,
            default_max_output_tokens=400,
            max_input_chars=40000,
            default_variability=0.5,
            thinking_effort=ThinkingEffort.OFF,
            cache_enabled=False,
            cache_ttl_sec=86400,
        ),
        TaskProfile(
            task_type="paid_reading",
            is_enabled=True,
            live_chain=(
                ChainTarget(ProviderName.ANTHROPIC, "claude-sonnet-4-5"),
                ChainTarget(ProviderName.OPENAI, "gpt-4o"),
                ChainTarget(ProviderName.GEMINI, "gemini-2.5-pro"),
            ),
            offline_chain=(
                ChainTarget(ProviderName.OPENAI, "gpt-4o"),
                ChainTarget(ProviderName.GEMINI, "gemini-2.5-pro"),
            ),
            default_timeout_sec=80,
            max_timeout_sec=120,
            request_ceiling_sec=120,
            default_max_output_tokens=3500,
            max_input_chars=120000,
            default_variability=0.6,
            thinking_effort=ThinkingEffort.LOW,
            cache_enabled=False,
            cache_ttl_sec=86400,
        ),
        TaskProfile(
            task_type="quality_judge",
            is_enabled=True,
            live_chain=(
                ChainTarget(ProviderName.OPENAI, "gpt-4o-mini"),
                ChainTarget(ProviderName.ANTHROPIC, "claude-sonnet-4-5"),
                ChainTarget(ProviderName.GEMINI, "gemini-2.5-flash"),
            ),
            offline_chain=(
                ChainTarget(ProviderName.GROQ, "llama-3.3-70b-versatile"),
                ChainTarget(ProviderName.OPENAI, "gpt-4o-mini"),
            ),
            default_timeout_sec=20,
            max_timeout_sec=35,
            request_ceiling_sec=45,
            default_max_output_tokens=500,
            max_input_chars=60000,
            default_variability=0.1,
            thinking_effort=ThinkingEffort.OFF,
            cache_enabled=False,
            cache_ttl_sec=86400,
        ),
        TaskProfile(
            task_type="script_rewrite",
            is_enabled=True,
            live_chain=(
                ChainTarget(ProviderName.OPENAI, "gpt-4o-mini"),
                ChainTarget(ProviderName.GEMINI, "gemini-2.5-flash"),
                ChainTarget(ProviderName.ANTHROPIC, "claude-sonnet-4-5"),
            ),
            offline_chain=(
                ChainTarget(ProviderName.GROQ, "llama-3.3-70b-versatile"),
                ChainTarget(ProviderName.OPENAI, "gpt-4o-mini"),
            ),
            default_timeout_sec=20,
            max_timeout_sec=45,
            request_ceiling_sec=45,
            default_max_output_tokens=2500,
            max_input_chars=16000,
            default_variability=0.1,
            thinking_effort=ThinkingEffort.OFF,
            cache_enabled=True,
            cache_ttl_sec=86400,
        ),
        TaskProfile(
            task_type="scripture_remedy_enrichment",
            is_enabled=True,
            live_chain=(
                ChainTarget(ProviderName.ANTHROPIC, "claude-sonnet-4-5"),
                ChainTarget(ProviderName.OPENAI, "gpt-4o"),
                ChainTarget(ProviderName.GEMINI, "gemini-2.5-flash"),
            ),
            offline_chain=(
                ChainTarget(ProviderName.OPENAI, "gpt-4o-mini"),
                ChainTarget(ProviderName.GEMINI, "gemini-2.5-flash"),
            ),
            default_timeout_sec=45,
            max_timeout_sec=80,
            request_ceiling_sec=120,
            default_max_output_tokens=1500,
            max_input_chars=60000,
            default_variability=0.4,
            thinking_effort=ThinkingEffort.OFF,
            cache_enabled=False,
            cache_ttl_sec=86400,
        ),
        TaskProfile(
            task_type="evaluation",
            is_enabled=True,
            live_chain=(
                ChainTarget(ProviderName.ANTHROPIC, "claude-sonnet-4-5"),
                ChainTarget(ProviderName.OPENAI, "gpt-4o"),
                ChainTarget(ProviderName.GEMINI, "gemini-2.5-pro"),
            ),
            offline_chain=(
                ChainTarget(ProviderName.GROQ, "llama-3.3-70b-versatile"),
                ChainTarget(ProviderName.OPENAI, "gpt-4o-mini"),
            ),
            default_timeout_sec=60,
            max_timeout_sec=120,
            request_ceiling_sec=120,
            default_max_output_tokens=2000,
            max_input_chars=120000,
            default_variability=0.1,
            thinking_effort=ThinkingEffort.OFF,
            cache_enabled=False,
            cache_ttl_sec=86400,
        ),
    )


def default_budget_policy_seeds() -> tuple[BudgetPolicySeed, ...]:
    """All 4 default budget policies from docs/tech/services/llm.md §12."""
    return (
        BudgetPolicySeed(
            scope_type="global",
            scope_value="*",
            period_type="daily",
            max_spend_usd_micros=25_000_000,
            max_call_count=5000,
        ),
        BudgetPolicySeed(
            scope_type="global",
            scope_value="*",
            period_type="monthly",
            max_spend_usd_micros=300_000_000,
            max_call_count=100000,
        ),
        BudgetPolicySeed(
            scope_type="execution_mode",
            scope_value="Offline",
            period_type="daily",
            max_spend_usd_micros=5_000_000,
            max_call_count=1000,
        ),
        BudgetPolicySeed(
            scope_type="source_tag",
            scope_value="voice-speech",
            period_type="daily",
            max_spend_usd_micros=5_000_000,
            max_call_count=2000,
        ),
    )


@dataclass(frozen=True, slots=True)
class BudgetEvaluationResult:
    """Outcome of evaluating a budget policy against its current counter."""

    hard_stop_exceeded: bool
    trigger_warn_1: bool
    trigger_warn_2: bool


_IST_TZ = ZoneInfo("Asia/Kolkata")


def build_response_cache_key(
    *,
    task_type: str,
    execution_mode: ExecutionMode | str,
    instructions: str,
    inputs: Sequence[ChatMessage],
    expected_output_format: ExpectedOutputFormat,
    output_schema: dict[str, Any] | None,
    variability: float,
    max_output_tokens: int,
) -> str:
    """Build deterministic SHA-256 response cache key (llm:cache:<sha256>)."""
    mode_value = (
        execution_mode.value
        if isinstance(execution_mode, ExecutionMode)
        else str(execution_mode)
    )
    payload = {
        "task_type": task_type,
        "execution_mode": mode_value,
        "instructions": instructions,
        "inputs": [{"role": msg.role.value, "content": msg.content} for msg in inputs],
        "expected_output_format": expected_output_format.value,
        "output_schema": output_schema,
        "variability": variability,
        "max_output_tokens": max_output_tokens,
    }
    canonical = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"llm:cache:{digest}"


def compute_ist_period_keys(utc_now: datetime) -> tuple[str, str]:
    """Return (daily_key, monthly_key) in Asia/Kolkata (YYYY-MM-DD, YYYY-MM)."""
    aware_utc = utc_now if utc_now.tzinfo is not None else utc_now.replace(tzinfo=UTC)
    ist_now = aware_utc.astimezone(_IST_TZ)
    return ist_now.strftime("%Y-%m-%d"), ist_now.strftime("%Y-%m")


def evaluate_budget_state(
    policy: BudgetPolicy,
    counter: BudgetCounter,
) -> BudgetEvaluationResult:
    """Evaluate hard stop and 75%/90% warning thresholds for a policy counter."""
    if not policy.is_enabled:
        return BudgetEvaluationResult(
            hard_stop_exceeded=False,
            trigger_warn_1=False,
            trigger_warn_2=False,
        )

    spend_exceeded = (
        policy.max_spend_usd_micros is not None
        and counter.spend_usd_micros >= policy.max_spend_usd_micros
    )
    calls_exceeded = (
        policy.max_call_count is not None
        and counter.call_count >= policy.max_call_count
    )
    hard_stop_exceeded = spend_exceeded or calls_exceeded

    def _threshold_crossed(pct: int) -> bool:
        if pct <= 0:
            return False
        spend_hit = (
            policy.max_spend_usd_micros is not None
            and policy.max_spend_usd_micros > 0
            and counter.spend_usd_micros * 100 >= policy.max_spend_usd_micros * pct
        )
        calls_hit = (
            policy.max_call_count is not None
            and policy.max_call_count > 0
            and counter.call_count * 100 >= policy.max_call_count * pct
        )
        return spend_hit or calls_hit

    trigger_warn_1 = counter.warn_1_alerted_at is None and _threshold_crossed(
        policy.warn_threshold_1_pct
    )
    trigger_warn_2 = counter.warn_2_alerted_at is None and _threshold_crossed(
        policy.warn_threshold_2_pct
    )
    return BudgetEvaluationResult(
        hard_stop_exceeded=hard_stop_exceeded,
        trigger_warn_1=trigger_warn_1,
        trigger_warn_2=trigger_warn_2,
    )


def validate_provider_name(raw: Any) -> ProviderName:
    """Validate that a provider name belongs to the 5 supported v1 providers."""
    if not isinstance(raw, str):
        raise InvalidInputError("Provider name must be a string")
    try:
        return ProviderName(raw)
    except ValueError as exc:
        raise InvalidInputError(f"Unsupported provider: {raw}") from exc


def serialize_chain(chain: Sequence[ChainTarget]) -> list[dict[str, str]]:
    """Serialize an ordered failover chain into JSON-safe provider/model dicts."""
    return [
        {"provider": target.provider.value, "model": target.model} for target in chain
    ]


def policy_matches_request(
    policy: BudgetPolicy,
    *,
    execution_mode: ExecutionMode,
    source_tag: str,
) -> bool:
    """Return True if an enabled budget policy applies to this request."""
    if not policy.is_enabled:
        return False
    return (
        (policy.scope_type == BudgetScopeType.GLOBAL and policy.scope_value == "*")
        or (
            policy.scope_type == BudgetScopeType.EXECUTION_MODE
            and policy.scope_value == execution_mode.value
        )
        or (
            policy.scope_type == BudgetScopeType.SOURCE_TAG
            and policy.scope_value == source_tag
        )
    )


def validate_chain(raw_chain: Any, *, field_name: str) -> tuple[ChainTarget, ...]:
    """Validate a non-empty ordered provider/model failover chain."""
    if not isinstance(raw_chain, list) or not raw_chain:
        raise InvalidInputError(f"{field_name} must be a non-empty list")
    targets: list[ChainTarget] = []
    for item in raw_chain:
        if not isinstance(item, Mapping):
            raise InvalidInputError(f"Each entry in {field_name} must be an object")
        provider = validate_provider_name(item.get("provider"))
        model = item.get("model")
        if not isinstance(model, str) or not model.strip():
            raise InvalidInputError(f"Each entry in {field_name} must specify model")
        targets.append(ChainTarget(provider=provider, model=model.strip()))
    return tuple(targets)


def validate_admin_config_patch_values(
    *,
    disabled_providers: Sequence[str] | None = None,
    circuit_breaker_failure_threshold: int | None = None,
    circuit_breaker_cooldown_sec: int | None = None,
    budget_policies: Sequence[Mapping[str, Any]] | None = None,
    model_pricing: Mapping[str, Mapping[str, Any]] | None = None,
) -> None:
    """Validate top-level admin config patch constraints before mutating state."""
    if disabled_providers is not None:
        for provider in disabled_providers:
            validate_provider_name(provider)

    if (
        circuit_breaker_failure_threshold is not None
        and circuit_breaker_failure_threshold < 1
    ):
        raise InvalidInputError("circuit_breaker_failure_threshold must be >= 1")

    if circuit_breaker_cooldown_sec is not None and circuit_breaker_cooldown_sec < 5:
        raise InvalidInputError("circuit_breaker_cooldown_sec must be >= 5")

    if budget_policies is not None:
        for item in budget_policies:
            scope_raw = item.get("scope_type")
            period_raw = item.get("period_type")
            scope_val = item.get("scope_value")
            if not isinstance(scope_raw, str):
                raise InvalidInputError("budget policy scope_type is required")
            try:
                BudgetScopeType(scope_raw)
            except ValueError as exc:
                raise InvalidInputError(f"Invalid scope_type: {scope_raw}") from exc
            if not isinstance(period_raw, str):
                raise InvalidInputError("budget policy period_type is required")
            try:
                BudgetPeriodType(period_raw)
            except ValueError as exc:
                raise InvalidInputError(f"Invalid period_type: {period_raw}") from exc
            if not isinstance(scope_val, str) or not scope_val.strip():
                raise InvalidInputError("budget policy scope_value is required")
            max_spend = item.get("max_spend_usd_micros")
            if max_spend is not None and int(max_spend) < 0:
                raise InvalidInputError("max_spend_usd_micros must be >= 0")
            max_calls = item.get("max_call_count")
            if max_calls is not None and int(max_calls) < 0:
                raise InvalidInputError("max_call_count must be >= 0")

    if model_pricing is not None:
        for model_key, entry in model_pricing.items():
            if not isinstance(model_key, str) or "/" not in model_key:
                raise InvalidInputError(
                    f"Pricing key must be 'provider/model', got: {model_key}"
                )
            provider_prefix = model_key.split("/", 1)[0]
            validate_provider_name(provider_prefix)
            for field_name in ("input_micros", "cached_input_micros", "output_micros"):
                val = entry.get(field_name, 0)
                if not isinstance(val, int) or val < 0:
                    raise InvalidInputError(
                        f"Pricing {field_name} for {model_key} "
                        "must be a non-negative int"
                    )
