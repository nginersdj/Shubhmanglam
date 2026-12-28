---
doc: modules/llm-domain
title: LLM Service Domain and Ports
kind: module
covers:
  - services/llm/src/*/domain/**
  - services/llm/src/*/ports/**
verified: true
---

# LLM Service Domain and Ports

## 1. Purpose
Pure domain layer and protocol ports for `llm_service`. [services/llm/src/llm_service/domain/__init__.py:1-1] [services/llm/src/llm_service/ports/__init__.py:1-1]

The domain modules define v1 entities, value objects, status/error mappings, the per-provider circuit breaker state machine, and pure validation, JSON cleanup, cost, timeout, cache-key, budget, and seed-default rules. [services/llm/src/llm_service/domain/entities.py:1-1] [services/llm/src/llm_service/domain/errors.py:1-1] [services/llm/src/llm_service/domain/state_machine.py:1-1] [services/llm/src/llm_service/domain/rules.py:1-1]

The ports modules define `Protocol` interfaces, DTOs, and sanitized exceptions for encryption, external LLM providers (plus registry and dynamic adapter loading), repositories, circuit breaker storage, and unit-of-work transactions. [services/llm/src/llm_service/ports/crypto.py:1-13] [services/llm/src/llm_service/ports/providers.py:1-1] [services/llm/src/llm_service/ports/repositories.py:1-1]

## 2. Responsibilities and behaviour
- Defines the 5 v1 providers in `ProviderName`: `anthropic`, `openai`, `gemini`, `groq`, and `cerebras`. [services/llm/src/llm_service/domain/entities.py:10-17]
- Defines the 7-value `LlmStatus` vocabulary (`Success`, `Invalid Input / Limit Exceeded`, `Budget Exceeded`, `Service Disabled`, `Refused / Blocked by Provider`, `Formatting Error`, `All Providers Failed`). [services/llm/src/llm_service/domain/entities.py:57-66]
- Maps domain exceptions to HTTP statuses, `domain_status`, and machine `code` values by subclassing `DomainError`, plus `CipherError(Exception)` for encryption/decryption failures. [services/llm/src/llm_service/domain/errors.py:12-132]
- Implements a pure per-provider circuit breaker (`CLOSED`, `OPEN`, `HALF_OPEN`): any success resets to `CLOSED` with `consecutive_failures=0`; failures increment `consecutive_failures` unless `ignore_failure` is true and transition to `OPEN` with `open_until=now + timedelta(seconds=cooldown_sec)` when `immediate_open`, `HALF_OPEN`, or `new_failures >= failure_threshold`. [services/llm/src/llm_service/domain/state_machine.py:11-102]
- Validates generation requests against a `TaskProfile` before provider calls, rejecting unknown `task_type`, blank `instructions`/`source_tag`/message `content`, empty `inputs`, missing `output_schema` for `STRUCTURED_JSON`, and total char count exceeding `max_input_chars`. [services/llm/src/llm_service/domain/rules.py:82-112]
- Strips markdown code fences or surrounding prose to extract JSON, enforces object/array root type, and calls `jsonschema.validate` against `output_schema`. [services/llm/src/llm_service/domain/rules.py:115-168]
- Calculates billable attempt cost in integer USD micros using floor division by `1_000_000` and records unpriced `model_key` values without duplicating them. [services/llm/src/llm_service/domain/rules.py:171-196]
- Clamps request ceiling to `[5, profile.request_ceiling_sec]` and attempt timeout to `min(default_timeout_sec, remaining_deadline_sec)`, returning `None` when `remaining_deadline_sec < 2.0`. [services/llm/src/llm_service/domain/rules.py:199-216]
- Formats key fingerprints as `...<last4>` (or full trimmed value if shorter than 4 chars). [services/llm/src/llm_service/domain/rules.py:219-223]
- Builds deterministic SHA-256 cache keys prefixed with `llm:cache:` from canonical JSON of `task_type`, `execution_mode`, `instructions`, `inputs`, `expected_output_format`, `output_schema`, `variability`, and `max_output_tokens`. [services/llm/src/llm_service/domain/rules.py:592-626]
- Computes Asia/Kolkata (`_IST_TZ`) period keys formatted as `(YYYY-MM-DD, YYYY-MM)` and evaluates budget hard stops and `warn_threshold_1_pct`/`warn_threshold_2_pct` crossings via integer cross-multiplication (`* 100`). [services/llm/src/llm_service/domain/rules.py:589-589] [services/llm/src/llm_service/domain/rules.py:629-683]
- Matches enabled `BudgetPolicy` objects by `GLOBAL` (`"*"`), `EXECUTION_MODE`, or `SOURCE_TAG` scope. [services/llm/src/llm_service/domain/rules.py:703-722]
- Provides default startup seeds for 7 model pricing entries, `service_config`, 11 `TaskProfile` definitions, and 4 `BudgetPolicySeed` rows. [services/llm/src/llm_service/domain/rules.py:245-295] [services/llm/src/llm_service/domain/rules.py:298-301] [services/llm/src/llm_service/domain/rules.py:546-548]
- Strictly validates admin patches for provider names, failover chains, integers (rejecting `bool`), finite floats, budget thresholds (`warn_threshold_1_pct < warn_threshold_2_pct`), `TaskProfile` merges, `BudgetPolicy` fields, and pricing keys containing provider and model separated by slash. [services/llm/src/llm_service/domain/rules.py:686-693] [services/llm/src/llm_service/domain/rules.py:725-786] [services/llm/src/llm_service/domain/rules.py:789-825] [services/llm/src/llm_service/domain/rules.py:900-943] [services/llm/src/llm_service/domain/rules.py:1025-1037]
- Restricts `ProviderRegistry` to `SUPPORTED_PROVIDERS` and raises `ValueError` for unsupported providers or `KeyError` for unregistered ones; `build_default_provider_registry` dynamically imports either `FakeProviderAdapter` (`mode == "fake"`) or the 5 real adapter classes (`mode == "real"`). [services/llm/src/llm_service/ports/providers.py:17-25] [services/llm/src/llm_service/ports/providers.py:105-191]

## 3. Public interface

### Domain entities & errors
| Symbol | Kind | Signature / Values | Behaviour | Source |
|---|---|---|---|---|
| `ProviderName` | StrEnum | `ANTHROPIC`, `OPENAI`, `GEMINI`, `GROQ`, `CEREBRAS` | Supported v1 external providers | [services/llm/src/llm_service/domain/entities.py:10-17] |
| `ExecutionMode` | StrEnum | `LIVE="Live"`, `OFFLINE="Offline"` | Routing mode | [services/llm/src/llm_service/domain/entities.py:20-24] |
| `ExpectedOutputFormat` | StrEnum | `PLAIN_TEXT`, `STRUCTURED_JSON` | Expected response format | [services/llm/src/llm_service/domain/entities.py:27-31] |
| `ThinkingEffort` | StrEnum | `OFF`, `LOW`, `MEDIUM` | Reasoning effort level | [services/llm/src/llm_service/domain/entities.py:34-39] |
| `ProviderKeyStatus` | StrEnum | `ACTIVE`, `DISABLED` | Lifecycle status of an API key | [services/llm/src/llm_service/domain/entities.py:42-46] |
| `MessageRole` | StrEnum | `USER`, `ASSISTANT`, `SYSTEM` | Generation input message role | [services/llm/src/llm_service/domain/entities.py:49-54] |
| `LlmStatus` | StrEnum | 7 values | Authoritative status vocabulary | [services/llm/src/llm_service/domain/entities.py:57-66] |
| `BudgetScopeType` | StrEnum | `GLOBAL`, `EXECUTION_MODE`, `SOURCE_TAG` | Budget policy scope type | [services/llm/src/llm_service/domain/entities.py:161-166] |
| `BudgetPeriodType` | StrEnum | `DAILY`, `MONTHLY` | Budget policy IST reset period | [services/llm/src/llm_service/domain/entities.py:169-173] |
| `InvalidInputError` | class | `(message, details=None)` | `422`, `INVALID_INPUT`, `LlmStatus.INVALID_INPUT` | [services/llm/src/llm_service/domain/errors.py:12-26] |
| `ProviderRefusedError` | class | `(message, details=None)` | `422`, `PROVIDER_REFUSED`, `LlmStatus.REFUSED` | [services/llm/src/llm_service/domain/errors.py:29-43] |
| `BudgetExceededError` | class | `(message, details=None)` | `429`, `BUDGET_EXCEEDED`, `LlmStatus.BUDGET_EXCEEDED` | [services/llm/src/llm_service/domain/errors.py:46-60] |
| `FormattingError` | class | `(message, details=None)` | `502`, `FORMATTING_ERROR`, `LlmStatus.FORMATTING_ERROR` | [services/llm/src/llm_service/domain/errors.py:63-77] |
| `ServiceDisabledError` | class | `(message, details=None)` | `503`, `SERVICE_DISABLED`, `LlmStatus.SERVICE_DISABLED` | [services/llm/src/llm_service/domain/errors.py:80-94] |
| `AllProvidersFailedError` | class | `(message, details=None)` | `503`, `ALL_PROVIDERS_FAILED`, `LlmStatus.ALL_PROVIDERS_FAILED` | [services/llm/src/llm_service/domain/errors.py:97-111] |
| `NotFoundError` | class | `(message, details=None)` | `404`, `NOT_FOUND`, `"Not Found"` | [services/llm/src/llm_service/domain/errors.py:114-128] |
| `CipherError` | class | `(Exception)` | Encryption/decryption failure | [services/llm/src/llm_service/domain/errors.py:131-132] |

### Circuit breaker state machine
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `CircuitState` | StrEnum | `CLOSED`, `OPEN`, `HALF_OPEN` | Breaker states | [services/llm/src/llm_service/domain/state_machine.py:11-16] |
| `CircuitBreakerState` | dataclass | `(state, consecutive_failures, open_until, probe_expires_at)` | Frozen breaker snapshot | [services/llm/src/llm_service/domain/state_machine.py:19-26] |
| `CircuitTransitionResult` | dataclass | `(next_state, opened)` | Transition outcome | [services/llm/src/llm_service/domain/state_machine.py:41-46] |
| `circuit_state_to_dict` | function | `(state: CircuitBreakerState) -> dict[str, Any]` | Serializes state with ISO timestamps | [services/llm/src/llm_service/domain/state_machine.py:29-38] |
| `record_circuit_success` | function | `(current: CircuitBreakerState) -> CircuitTransitionResult` | Resets to `CLOSED` with `0` failures | [services/llm/src/llm_service/domain/state_machine.py:49-60] |
| `record_circuit_failure` | function | `(current, *, now, failure_threshold, cooldown_sec, immediate_open=False, ignore_failure=False) -> CircuitTransitionResult` | Increments failures; opens on threshold, `HALF_OPEN`, or `immediate_open` | [services/llm/src/llm_service/domain/state_machine.py:63-102] |

### Domain rules
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `validate_generate_request` | function | `(payload: GenerateValidationInput, profile: TaskProfile | None) -> None` | Validates generate request limits and required fields | [services/llm/src/llm_service/domain/rules.py:82-112] |
| `clean_and_validate_structured_json` | function | `(raw_text: str, output_schema: dict[str, Any]) -> StructuredJsonResult` | Strips fences/prose, parses JSON, validates schema | [services/llm/src/llm_service/domain/rules.py:147-168] |
| `calculate_attempts_cost_micros` | function | `(attempts, pricing_map) -> CostCalculationResult` | Sums integer USD micros across attempts | [services/llm/src/llm_service/domain/rules.py:171-196] |
| `compute_effective_ceiling_sec` | function | `(profile, custom_time_limit_sec) -> int` | Clamps ceiling to `[5, profile.request_ceiling_sec]` | [services/llm/src/llm_service/domain/rules.py:199-206] |
| `compute_attempt_timeout_sec` | function | `(profile, remaining_deadline_sec) -> float | None` | Returns timeout or `None` if `< 2.0`s remain | [services/llm/src/llm_service/domain/rules.py:209-216] |
| `compute_key_fingerprint` | function | `(plaintext_key: str) -> str` | Returns `...<last4>` masked suffix | [services/llm/src/llm_service/domain/rules.py:219-223] |
| `parse_pricing_map` | function | `(raw: Any) -> dict[str, ModelPricing]` | Parses raw pricing JSON; skips invalid entries | [services/llm/src/llm_service/domain/rules.py:226-242] |
| `default_pricing_config` | function | `() -> dict[str, dict[str, int]]` | Default pricing for 7 models | [services/llm/src/llm_service/domain/rules.py:245-283] |
| `default_service_config` | function | `() -> dict[str, Any]` | Default `service_config` dict | [services/llm/src/llm_service/domain/rules.py:286-295] |
| `default_task_profiles` | function | `() -> tuple[TaskProfile, ...]` | All 11 seeded v1 task profiles | [services/llm/src/llm_service/domain/rules.py:298-303] |
| `default_budget_policy_seeds` | function | `() -> tuple[BudgetPolicySeed, ...]` | 4 default budget policy seeds | [services/llm/src/llm_service/domain/rules.py:546-577] |
| `build_response_cache_key` | function | `(*, task_type, execution_mode, instructions, inputs, expected_output_format, output_schema, variability, max_output_tokens) -> str` | Returns `llm:cache:<sha256>` | [services/llm/src/llm_service/domain/rules.py:592-626] |
| `compute_ist_period_keys` | function | `(utc_now: datetime) -> tuple[str, str]` | Returns `(YYYY-MM-DD, YYYY-MM)` in IST (`_IST_TZ`) | [services/llm/src/llm_service/domain/rules.py:629-633] |
| `evaluate_budget_state` | function | `(policy: BudgetPolicy, counter: BudgetCounter) -> BudgetEvaluationResult` | Evaluates hard stop and warn thresholds | [services/llm/src/llm_service/domain/rules.py:636-683] |
| `validate_provider_name` | function | `(raw: Any) -> ProviderName` | Validates string is in `ProviderName` | [services/llm/src/llm_service/domain/rules.py:686-693] |
| `serialize_chain` | function | `(chain: Sequence[ChainTarget]) -> list[dict[str, str]]` | Serializes chain targets to dicts | [services/llm/src/llm_service/domain/rules.py:696-700] |
| `policy_matches_request` | function | `(policy, *, execution_mode, source_tag) -> bool` | Checks if enabled policy applies | [services/llm/src/llm_service/domain/rules.py:703-722] |
| `validate_chain` | function | `(raw_chain: Any, *, field_name: str) -> tuple[ChainTarget, ...]` | Validates non-empty provider/model list | [services/llm/src/llm_service/domain/rules.py:725-738] |
| `parse_strict_int` | function | `(value, *, field_name, minimum=None, maximum=None) -> int` | Validates non-bool `int` in bounds | [services/llm/src/llm_service/domain/rules.py:741-755] |
| `parse_strict_float` | function | `(value, *, field_name, minimum=None, maximum=None) -> float` | Validates finite non-bool number in bounds | [services/llm/src/llm_service/domain/rules.py:758-775] |
| `validate_budget_thresholds` | function | `(warn_threshold_1_pct, warn_threshold_2_pct) -> None` | Enforces `warn_threshold_1_pct < warn_threshold_2_pct` | [services/llm/src/llm_service/domain/rules.py:778-786] |
| `resolve_task_profile` | function | `(existing: TaskProfile | None, patch: Mapping[str, Any]) -> TaskProfile` | Validates and merges task profile patch | [services/llm/src/llm_service/domain/rules.py:789-897] |
| `resolve_budget_policy_fields` | function | `(item, *, existing=None) -> tuple[int | None, int | None, int, int]` | Validates and resolves budget numeric fields | [services/llm/src/llm_service/domain/rules.py:900-943] |
| `validate_admin_config_patch_values` | function | `(*, disabled_providers, circuit_breaker_failure_threshold, circuit_breaker_cooldown_sec, budget_policies, model_pricing) -> None` | Validates top-level admin config patch values | [services/llm/src/llm_service/domain/rules.py:946-1037] |

### Ports (protocols, exceptions, DTOs, registry)
| Symbol | Kind | Signature / Methods | Behaviour | Source |
|---|---|---|---|---|
| `SecretCipher` | Protocol | `encrypt(plaintext) -> str`, `decrypt(ciphertext) -> str` | Symmetric cipher for API keys at rest | [services/llm/src/llm_service/ports/crypto.py:8-13] |
| `SUPPORTED_PROVIDERS` | constant | `frozenset[ProviderName]` | The 5 v1 providers | [services/llm/src/llm_service/ports/providers.py:17-25] |
| `ProviderError` | class | `(Exception)` | Base sanitized provider error | [services/llm/src/llm_service/ports/providers.py:28-29] |
| `ProviderAuthError` | class | `(ProviderError)` | HTTP 401/403 | [services/llm/src/llm_service/ports/providers.py:32-33] |
| `ProviderRateLimitError` | class | `(ProviderError)` | HTTP 429 | [services/llm/src/llm_service/ports/providers.py:36-37] |
| `ProviderUnavailableError` | class | `(ProviderError)` | HTTP 5xx or network error | [services/llm/src/llm_service/ports/providers.py:40-41] |
| `ProviderTimeoutError` | class | `(ProviderError)` | Request timeout | [services/llm/src/llm_service/ports/providers.py:44-45] |
| `ProviderRefusalError` | class | `(ProviderError)` | Safety filter refusal | [services/llm/src/llm_service/ports/providers.py:48-49] |
| `ProviderUnsupportedOptionError` | class | `(message, *, unsupported_option=None)` | Rejected optional parameter | [services/llm/src/llm_service/ports/providers.py:52-62] |
| `ProviderCallRequest` | dataclass | `(model, instructions, inputs, expected_output_format, output_schema, variability, max_output_tokens, thinking_effort)` | Normalized adapter input | [services/llm/src/llm_service/ports/providers.py:65-76] |
| `ProviderCallResponse` | dataclass | `(text, input_tokens, cached_input_tokens, output_tokens)` | Normalized adapter output | [services/llm/src/llm_service/ports/providers.py:79-86] |
| `LlmProviderAdapter` | Protocol | `provider_name`, capability flags, `async generate(request, api_key, timeout_sec)` | Provider adapter contract | [services/llm/src/llm_service/ports/providers.py:89-102] |
| `ProviderRegistry` | class | `get(provider)`, `registered_providers()` | Holds only `SUPPORTED_PROVIDERS` | [services/llm/src/llm_service/ports/providers.py:105-121] |
| `build_default_provider_registry` | function | `(*, mode: str = "real") -> ProviderRegistry` | Builds fake or real 5-provider registry | [services/llm/src/llm_service/ports/providers.py:124-191] |
| `BudgetAlertEvent` | dataclass | `from_counter(...)` classmethod + 9 fields | Alert queued for post-commit emit | [services/llm/src/llm_service/ports/repositories.py:23-59] |
| `BudgetReservationResult` | dataclass | `(allowed, blocked_policy_id, hard_stop_alerts)` | Pre-call reservation outcome | [services/llm/src/llm_service/ports/repositories.py:62-68] |
| `TaskProfileRepo` | Protocol | `get_by_task_type`, `list_all`, `upsert` | Task profile persistence | [services/llm/src/llm_service/ports/repositories.py:71-76] |
| `ProviderKeyRepo` | Protocol | `get_by_provider`, `list_all`, `upsert`, `update_status` | Encrypted key persistence | [services/llm/src/llm_service/ports/repositories.py:79-95] |
| `UsageLogRepo` | Protocol | `insert`, `aggregate_metrics` | Usage log persistence & metrics | [services/llm/src/llm_service/ports/repositories.py:98-106] |
| `BudgetRepo` | Protocol | `list_policies`, `upsert_policy`, `check_and_reserve_call`, `add_spend_and_collect_warnings` | Budget policies & atomic counters | [services/llm/src/llm_service/ports/repositories.py:109-129] |
| `CircuitBreakerStore` | Protocol | `get_state`, `save_state`, `try_acquire_half_open_lease`, `list_all_states` | Shared circuit breaker store (`lease_seconds=90`) | [services/llm/src/llm_service/ports/repositories.py:132-147] |
| `LlmUnitOfWork` | Protocol | `task_profiles`, `provider_keys`, `usage_logs`, `budgets`, `__aenter__`, `__aexit__`, `commit`, `rollback` | Async transactional UoW | [services/llm/src/llm_service/ports/repositories.py:150-174] |

## 4. Data and state
All domain records are immutable `@dataclass(frozen=True, slots=True)` value objects: [services/llm/src/llm_service/domain/entities.py:69-74] [services/llm/src/llm_service/domain/entities.py:214-226]
- `ChainTarget(provider: ProviderName, model: str)` and `ModelPricing(input_micros, cached_input_micros, output_micros)`. [services/llm/src/llm_service/domain/entities.py:69-83]
- `ChatMessage(role: MessageRole, content: str)` and `TokenUsage(input_tokens, cached_input_tokens, output_tokens)`. [services/llm/src/llm_service/domain/entities.py:86-100]
- `TaskProfile`: routing chains (`live_chain`, `offline_chain`), timeouts (`default_timeout_sec`, `max_timeout_sec`, `request_ceiling_sec`), limits (`default_max_output_tokens`, `max_input_chars`, `default_variability`), `thinking_effort` default `OFF`, `cache_enabled` default `False`, `cache_ttl_sec` default `86400`. [services/llm/src/llm_service/domain/entities.py:103-119]
- `ProviderKeyRecord`: `provider_name`, `encrypted_api_key`, `key_fingerprint`, `status`, `rotated_at`, `updated_by`, `updated_at`. [services/llm/src/llm_service/domain/entities.py:122-132]
- `LlmUsageLogRecord`: 20 PII-safe telemetry fields (`log_id`, `trace_id`, `turn_id`, `caller_service`, `task_type`, `execution_mode`, `source_tag`, `provider_used`, `model_used`, `used_backup`, `attempts_count`, `from_cache`, `status`, `failure_reason`, token counts, `estimated_cost_usd_micros`, `latency_ms`, `created_at`). [services/llm/src/llm_service/domain/entities.py:135-158]
- `BudgetPolicy`: `policy_id`, `scope_type`, `scope_value`, `period_type`, nullable `max_spend_usd_micros`/`max_call_count`, `warn_threshold_1_pct=75`, `warn_threshold_2_pct=90`, `is_enabled=True`, `updated_at=None`. [services/llm/src/llm_service/domain/entities.py:176-189]
- `BudgetCounter`: `policy_id`, `period_key`, `spend_usd_micros=0`, `call_count=0`, `warn_1_alerted_at`, `warn_2_alerted_at`, `hard_stop_alerted_at`, `updated_at`. [services/llm/src/llm_service/domain/entities.py:192-203]
- `TaskTypeMetrics(calls, spend_usd_micros)` and `UsageMetricsAggregate` (windowed rates, p50/p95 latencies, `by_task_type`, `by_status`). [services/llm/src/llm_service/domain/entities.py:206-226]
- Rule helper dataclasses: `GenerateValidationInput` (`source_tag="whatsapp"`), `StructuredJsonResult`, `CostCalculationResult`, `BudgetPolicySeed` (`warn_threshold_1_pct=75`, `warn_threshold_2_pct=90`, `is_enabled=True`), `BudgetEvaluationResult`. [services/llm/src/llm_service/domain/rules.py:40-79] [services/llm/src/llm_service/domain/rules.py:580-586]

## 5. Key flows

### Structured JSON cleanup and validation
1. Choose `prefer_array = output_schema.get("type") == "array"`. [services/llm/src/llm_service/domain/rules.py:152-152]
2. `_extract_json_value` strips whitespace, rejects empty strings, unwraps a single markdown code fence matching `_CODE_FENCE_RE`, and parses JSON. [services/llm/src/llm_service/domain/rules.py:115-130]
3. If that fails, scans for the outermost `[` or `{` (ordered by `prefer_array`) using `json.JSONDecoder().raw_decode`. [services/llm/src/llm_service/domain/rules.py:133-144]
4. Rejects non-`dict`/`list` roots, then calls `jsonschema.validate(instance=parsed, schema=output_schema)`, returning `StructuredJsonResult(parsed=None, error=...)` on `ValidationError` or `SchemaError`. [services/llm/src/llm_service/domain/rules.py:157-168]

### Circuit breaker failure transition
1. If `ignore_failure` is `True`, return `current` unchanged with `opened=False`. [services/llm/src/llm_service/domain/state_machine.py:73-74]
2. Increment `consecutive_failures` and check `immediate_open`, `current.state == CircuitState.HALF_OPEN`, or `new_failures >= failure_threshold`. [services/llm/src/llm_service/domain/state_machine.py:76-81]
3. If any condition holds, return `OPEN` with `open_until = now + timedelta(seconds=cooldown_sec)`, `probe_expires_at=None`, and `opened = (current.state != CircuitState.OPEN)`. [services/llm/src/llm_service/domain/state_machine.py:82-92]
4. Otherwise remain `CLOSED` with incremented `consecutive_failures` and `opened=False`. [services/llm/src/llm_service/domain/state_machine.py:94-102]

### Budget state evaluation
1. If `not policy.is_enabled`, return all flags `False`. [services/llm/src/llm_service/domain/rules.py:641-646]
2. Compute `hard_stop_exceeded` when either non-`None` cap (`max_spend_usd_micros` or `max_call_count`) is met or exceeded (`>=`). [services/llm/src/llm_service/domain/rules.py:648-656]
3. Trigger `trigger_warn_1` or `trigger_warn_2` only if `warn_1_alerted_at` or `warn_2_alerted_at` is `None` and either positive cap crosses `pct` via `* 100 >= ... * pct`. [services/llm/src/llm_service/domain/rules.py:658-683]

## 6. Dependencies
- Internal: `shared.errors.DomainError` imported by domain errors. [services/llm/src/llm_service/domain/errors.py:7-7]
- Internal: `llm_service.domain.entities` imported by domain errors, rules, provider ports, and repository ports. [services/llm/src/llm_service/domain/errors.py:9-9] [services/llm/src/llm_service/domain/rules.py:17-31] [services/llm/src/llm_service/ports/providers.py:10-15] [services/llm/src/llm_service/ports/repositories.py:10-19]
- Internal: `llm_service.domain.errors.InvalidInputError` imported by domain rules. [services/llm/src/llm_service/domain/rules.py:32-32]
- Internal: `llm_service.domain.state_machine.CircuitBreakerState` imported by repository ports. [services/llm/src/llm_service/ports/repositories.py:20-20]
- Internal (dynamic): `import_module` in `build_default_provider_registry` loads `llm_service.adapters.providers.fake_provider` (fake mode) or `anthropic_adapter`, `openai_adapter`, `gemini_adapter`, `groq_adapter`, and `cerebras_adapter` (real mode). [services/llm/src/llm_service/ports/providers.py:129-190]
- External: `jsonschema` (`validate`, `ValidationError`, `SchemaError`) for output schema validation. [services/llm/src/llm_service/domain/rules.py:15-15] [services/llm/src/llm_service/domain/rules.py:163-166]
- External (stdlib): `dataclasses`, `datetime`, `hashlib`, `importlib`, `json`, `math`, `re`, `types`, `typing`, `collections.abc`, `zoneinfo`, plus `enum`. [services/llm/src/llm_service/domain/entities.py:7-7] [services/llm/src/llm_service/domain/rules.py:5-15] [services/llm/src/llm_service/ports/providers.py:5-8] [services/llm/src/llm_service/ports/repositories.py:5-8]

## 7. Configuration
NOT_IN_CODE: neither `domain/` nor `ports/` reads environment variables directly. searched: `grep "os\.getenv|os\.environ|environ\[|settings\." --path services/llm/src/llm_service/domain` and `--path services/llm/src/llm_service/ports` (0 matches).

- `build_default_provider_registry` accepts `mode: str = "real"` and raises `ValueError(f"Unsupported LLM_PROVIDER_MODE: {mode!r}")` if `mode` is neither `"fake"` nor `"real"`. [services/llm/src/llm_service/ports/providers.py:124-157]
- Default `service_config` values: `global_enabled=True`, `offline_mode_enabled=True`, `disabled_providers=[]`, `circuit_breaker_failure_threshold=3`, `circuit_breaker_cooldown_sec=60`, `model_pricing_usd_per_1m_tokens=default_pricing_config()`. [services/llm/src/llm_service/domain/rules.py:286-295]
- Default budget seeds: global daily (`25_000_000` micros, `5000` calls), global monthly (`300_000_000` micros, `100000` calls), `Offline` daily (`5_000_000` micros, `1000` calls), `voice-speech` daily (`5_000_000` micros, `2000` calls). [services/llm/src/llm_service/domain/rules.py:546-577]
- Default 11 `TaskProfile` names: `chat`, `short_notice`, `context_empathy`, `live_agent`, `free_reading`, `paid_probe`, `paid_reading`, `quality_judge`, `script_rewrite`, `scripture_remedy_enrichment`, `evaluation`. [services/llm/src/llm_service/domain/rules.py:302-302] [services/llm/src/llm_service/domain/rules.py:324-324] [services/llm/src/llm_service/domain/rules.py:346-346] [services/llm/src/llm_service/domain/rules.py:368-368] [services/llm/src/llm_service/domain/rules.py:390-390] [services/llm/src/llm_service/domain/rules.py:412-412] [services/llm/src/llm_service/domain/rules.py:434-434] [services/llm/src/llm_service/domain/rules.py:456-456] [services/llm/src/llm_service/domain/rules.py:478-478] [services/llm/src/llm_service/domain/rules.py:500-500] [services/llm/src/llm_service/domain/rules.py:522-522]

## 8. Errors and edge cases handled
- `validate_generate_request` raises `InvalidInputError` with PII-free messages for unknown profile, blank text, empty `inputs`, missing `output_schema`, and input length overflow. [services/llm/src/llm_service/domain/rules.py:82-112]
- `parse_pricing_map` skips non-mapping entries or entries whose values fail `int(...)` conversion rather than raising. [services/llm/src/llm_service/domain/rules.py:226-242]
- `parse_strict_int` and `parse_strict_float` explicitly reject `bool` instances (since `bool` subclasses `int` in Python), and `parse_strict_float` rejects non-finite numbers via `math.isfinite`. [services/llm/src/llm_service/domain/rules.py:741-775]
- `resolve_task_profile` requires both `live_chain` and `offline_chain` when `existing` is `None`. [services/llm/src/llm_service/domain/rules.py:799-812]
- `validate_admin_config_patch_values` checks `warn_1 < warn_2` only when both thresholds are supplied in the patch; cross-field check against an existing policy happens in `resolve_budget_policy_fields`. [services/llm/src/llm_service/domain/rules.py:924-942] [services/llm/src/llm_service/domain/rules.py:1000-1023]
- `compute_ist_period_keys` attaches `UTC` if `utc_now` is naive before converting to `_IST_TZ`. [services/llm/src/llm_service/domain/rules.py:629-633]
- `calculate_attempts_cost_micros` silently omits unpriced models from `total_numerator` and reports each unique missing `model_key` in `unpriced_models`. [services/llm/src/llm_service/domain/rules.py:180-196]

## 9. Tests
- `services/llm/tests/unit/test_domain_rules.py`: `test_1_3a_1_validate_generate_request_limits_and_required_fields`, `test_1_3a_2_clean_and_validate_structured_json`, `test_1_3a_3_cost_calculator_multi_attempt_and_unpriced_model`, `test_1_3a_4_ceiling_and_attempt_timeout_clamping`. [services/llm/tests/unit/test_domain_rules.py:29-29] [services/llm/tests/unit/test_domain_rules.py:138-138] [services/llm/tests/unit/test_domain_rules.py:190-190] [services/llm/tests/unit/test_domain_rules.py:249-249]
- `services/llm/tests/unit/test_circuit_breaker_and_budget_rules.py`: `test_1_3b_1_circuit_breaker_pure_state_transitions`, `test_1_3b_2_cache_key_determinism_and_ist_period_rollover`, `test_1_3b_3_budget_evaluation_thresholds_and_unlimited_caps`. [services/llm/tests/unit/test_circuit_breaker_and_budget_rules.py:30-30] [services/llm/tests/unit/test_circuit_breaker_and_budget_rules.py:107-107] [services/llm/tests/unit/test_circuit_breaker_and_budget_rules.py:195-195]
- `services/llm/tests/unit/test_fernet_and_keys.py`: `test_1_3a_5_fernet_cipher_and_manage_keys_use_case`. [services/llm/tests/unit/test_fernet_and_keys.py:18-18]
- `services/llm/tests/contract/test_import_linter_contract.py`: `test_1_3a_17_import_linter_enforces_llm_service_layer_boundaries`. [services/llm/tests/contract/test_import_linter_contract.py:12-12]

## 10. Unknowns and gaps
- UNKNOWN: `build_default_provider_registry` loads `llm_service.adapters.providers.*` dynamically; adapter runtime behaviour and error sanitization live outside this shard. [services/llm/src/llm_service/ports/providers.py:124-191]
- UNKNOWN: `shared.errors.DomainError` constructor semantics and serialization live outside this shard. [services/llm/src/llm_service/domain/errors.py:7-7]
- UNKNOWN: `jsonschema.validate` Draft dialect default behaviour is external library behaviour. [services/llm/src/llm_service/domain/rules.py:163-166]
- UNKNOWN: `resolve_task_profile` does not validate `default_timeout_sec <= max_timeout_sec <= request_ceiling_sec`; whether callers enforce this ordering is not visible in this shard. [services/llm/src/llm_service/domain/rules.py:833-856]
- UNKNOWN: `evaluate_budget_state` marks `hard_stop_exceeded` when a configured limit is `0` and the counter is `0` (`>=`); whether `0` is intended as an immediate hard stop or disabled cap is not stated in comments. [services/llm/src/llm_service/domain/rules.py:648-656]
