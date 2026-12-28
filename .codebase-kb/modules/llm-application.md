---
doc: modules/llm-application
title: LLM Service Application Layer
kind: module
covers:
  - services/llm/src/*/application/**
verified: true
---

# LLM Service Application Layer

## 1. Purpose
This layer implements the use cases and frozen internal DTOs for `llm_service`. [services/llm/src/llm_service/application/__init__.py:1-1]
It coordinates generation (validation, kill switches, response cache, budget reservation, ordered provider failover, circuit breakers, cost accounting, alerts, and usage logging), admin configuration patching, encrypted provider key management, aggregate metrics retrieval, and expired cache cleanup. [services/llm/src/llm_service/application/generate_use_case.py:119-120] [services/llm/src/llm_service/application/admin_config_use_case.py:64-65] [services/llm/src/llm_service/application/manage_keys_use_case.py:19-20] [services/llm/src/llm_service/application/metrics_use_case.py:14-15] [services/llm/src/llm_service/application/cache_cleanup_use_case.py:8-9]

## 2. Responsibilities and behaviour
- `GenerateUseCase` reads runtime config, parses the pricing map, loads the task profile for `command.task_type`, and validates the request via `validate_generate_request` before checking kill switches. [services/llm/src/llm_service/application/generate_use_case.py:153-189]
- `GenerateUseCase` enforces three kill switches in order: `global_enabled`, `offline_mode_enabled` (for `ExecutionMode.OFFLINE`), and `profile.is_enabled`. [services/llm/src/llm_service/application/generate_use_case.py:440-462]
- When `self._kv_store` is set, `command.allow_response_caching` is truthy, and `profile.cache_enabled` is truthy, `GenerateUseCase` looks up a cached JSON payload and on hit logs a zero-cost `from_cache=True` record without reconciling budgets. [services/llm/src/llm_service/application/generate_use_case.py:476-531]
- Before calling providers on a cache miss, `GenerateUseCase` reserves one call via `uow.budgets.check_and_reserve_call`; if disallowed, it emits `reservation.hard_stop_alerts` and fails with `BudgetExceededError`. [services/llm/src/llm_service/application/generate_use_case.py:219-243]
- `GenerateUseCase` selects `profile.live_chain` for `ExecutionMode.LIVE` and `profile.offline_chain` otherwise, skips providers in `disabled_providers` or without an `ACTIVE` key, stops when remaining time yields `None` from `compute_attempt_timeout_sec`, and skips providers whose circuit slot cannot be acquired. [services/llm/src/llm_service/application/generate_use_case.py:248-294]
- On provider execution, `GenerateUseCase` performs at most one retry for `ProviderUnsupportedOptionError` (stripping the option), at most one retry for an empty/whitespace response (bumping `max_output_tokens` by 1.5x up to `MAX_EMPTY_RETRY_TOKENS`), and at most one retry for invalid `STRUCTURED_JSON` output. [services/llm/src/llm_service/application/generate_use_case.py:76-76] [services/llm/src/llm_service/application/generate_use_case.py:660-700] [services/llm/src/llm_service/application/generate_use_case.py:730-758]
- `GenerateUseCase` writes a successful response to `self._kv_store` with `ttl_seconds=profile.cache_ttl_sec` when `cache_key` and `self._kv_store` are present. [services/llm/src/llm_service/application/generate_use_case.py:533-554]
- On failure across the chain, `GenerateUseCase` raises `FormattingError` if any target produced a formatting error; otherwise it emits a `llm_all_providers_failed` alert and raises `AllProvidersFailedError`. [services/llm/src/llm_service/application/generate_use_case.py:395-438]
- `GenerateUseCase` records usage logs and emits a structured log event `llm_generate_completed` containing metadata, token counts, cost, and latency, without prompt text or response text. [services/llm/src/llm_service/application/generate_use_case.py:848-924]
- `AdminConfigUseCase` reads service config, task profiles, budget policies, and provider key metadata (excluding plaintext keys) into `AdminConfigSnapshot`. [services/llm/src/llm_service/application/admin_config_use_case.py:81-101]
- `AdminConfigUseCase.patch_config` validates patch values via `validate_admin_config_patch_values`, prepares and commits `task_profiles` and `budget_policies` in one unit of work, merges `model_pricing_usd_per_1m_tokens` into existing pricing, patches `self._config_store` if updates exist, and returns `self.get_config()`. [services/llm/src/llm_service/application/admin_config_use_case.py:103-216]
- `ManageKeysUseCase.upsert_key` updates only status to `DISABLED` when `command.status == ProviderKeyStatus.DISABLED and command.api_key is None` (raising `NotFoundError` if missing); otherwise it rejects blank keys with `InvalidInputError`, encrypts via `self._cipher.encrypt`, computes `key_fingerprint`, upserts, and returns `ProviderKeyMetadataResult`. [services/llm/src/llm_service/application/manage_keys_use_case.py:33-85]
- `MetricsUseCase.get_metrics` queries `uow.usage_logs.aggregate_metrics` for `window_hours` (default `24`) and combines it with `self._circuit_store.list_all_states()` formatted by `circuit_state_to_dict`. [services/llm/src/llm_service/application/metrics_use_case.py:28-60]
- `CacheCleanupUseCase.execute` delegates directly to `self._kv_store.cleanup_expired()` and returns the deleted row count. [services/llm/src/llm_service/application/cache_cleanup_use_case.py:14-16]

## 3. Public interface
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `GenerateCommand` | dataclass | frozen, slots | Input command for `GenerateUseCase` carrying task, mode, prompt, schema, limits, caching flag, tags, and IDs. | [services/llm/src/llm_service/application/dto.py:18-35] |
| `GenerateResult` | dataclass | frozen, slots | Output result with `result_text`, `result_json`, `from_cache`, token counts, cost micros, and `latency_ms`. | [services/llm/src/llm_service/application/dto.py:38-48] |
| `UpsertProviderKeyCommand` | dataclass | frozen, slots | Input command for adding, rotating, or disabling a provider API key. | [services/llm/src/llm_service/application/dto.py:51-58] |
| `ProviderKeyMetadataResult` | dataclass | frozen, slots | Provider key metadata (`provider_name`, `key_fingerprint`, `status`, `rotated_at`). | [services/llm/src/llm_service/application/dto.py:61-68] |
| `AdminConfigPatchCommand` | dataclass | frozen, slots | Partial update command for kill switches, disabled providers, circuit breaker settings, profiles, budgets, and pricing. | [services/llm/src/llm_service/application/dto.py:71-83] |
| `AdminConfigSnapshot` | dataclass | frozen, slots | Operator snapshot of `service_config`, `task_profiles`, `budget_policies`, and `provider_keys`. | [services/llm/src/llm_service/application/dto.py:86-93] |
| `MetricsResult` | dataclass | frozen, slots | Aggregate usage metrics plus `circuit_breakers` state map for a given `window_hours`. | [services/llm/src/llm_service/application/dto.py:96-109] |
| `GenerateUseCase` | class | `(*, uow_factory, provider_registry, cipher, config_store, alert_sink, kv_store=None, circuit_store=None, now_fn=None, monotonic_fn=None)` | Orchestrates LLM generation, retries, failover, circuit breakers, caching, budgets, alerts, and logging. | [services/llm/src/llm_service/application/generate_use_case.py:119-143] |
| `GenerateUseCase.execute` | async method | `(self, command: GenerateCommand) -> GenerateResult` | Executes one generation request end-to-end and returns `GenerateResult` or raises domain errors. | [services/llm/src/llm_service/application/generate_use_case.py:153-438] |
| `AdminConfigUseCase` | class | `(*, uow_factory, config_store, now_fn=None)` | Reads and atomically patches runtime config, task profiles, budget policies, and model pricing. | [services/llm/src/llm_service/application/admin_config_use_case.py:64-76] |
| `AdminConfigUseCase.get_config` | async method | `(self) -> AdminConfigSnapshot` | Fetches current config, profiles, budget policies, and provider key metadata. | [services/llm/src/llm_service/application/admin_config_use_case.py:81-101] |
| `AdminConfigUseCase.patch_config` | async method | `(self, command: AdminConfigPatchCommand) -> AdminConfigSnapshot` | Validates and applies partial config/profile/budget/pricing updates and returns refreshed snapshot. | [services/llm/src/llm_service/application/admin_config_use_case.py:103-216] |
| `ManageKeysUseCase` | class | `(*, uow_factory, cipher, now_fn=None)` | Encrypts, upserts, rotates, and disables provider API keys. | [services/llm/src/llm_service/application/manage_keys_use_case.py:19-31] |
| `ManageKeysUseCase.upsert_key` | async method | `(self, command: UpsertProviderKeyCommand) -> ProviderKeyMetadataResult` | Disables an existing key (when `api_key is None`) or encrypts and upserts a key, returning metadata only. | [services/llm/src/llm_service/application/manage_keys_use_case.py:33-85] |
| `MetricsUseCase` | class | `(*, uow_factory, circuit_store, now_fn=None)` | Queries aggregate usage metrics and live circuit breaker states. | [services/llm/src/llm_service/application/metrics_use_case.py:14-26] |
| `MetricsUseCase.get_metrics` | async method | `(self, *, window_hours: int = 24) -> MetricsResult` | Returns `MetricsResult` for the requested window. | [services/llm/src/llm_service/application/metrics_use_case.py:28-60] |
| `CacheCleanupUseCase` | class | `(self, kv_store: KeyValueStore) -> None` | Prunes expired response cache entries from `KeyValueStore`. | [services/llm/src/llm_service/application/cache_cleanup_use_case.py:8-12] |
| `CacheCleanupUseCase.execute` | async method | `(self) -> int` | Calls `self._kv_store.cleanup_expired()` and returns deleted count. | [services/llm/src/llm_service/application/cache_cleanup_use_case.py:14-16] |

Internal helpers skipped from public interface table: `_profile_to_dict`, `_policy_to_dict` ([services/llm/src/llm_service/application/admin_config_use_case.py:32-61]), `_AttemptAccumulator`, `_ProviderOutcome`, `_strip_unsupported_option` ([services/llm/src/llm_service/application/generate_use_case.py:80-116] [services/llm/src/llm_service/application/generate_use_case.py:927-943]).

## 4. Data and state
- All DTOs in dto.py are `@dataclass(frozen=True, slots=True)`. [services/llm/src/llm_service/application/dto.py:18-109]
- `GenerateCommand` fields: `task_type: str`, `execution_mode: ExecutionMode`, `instructions: str`, `inputs: tuple[ChatMessage, ...]`, `expected_output_format: ExpectedOutputFormat`, `output_schema: dict[str, Any] | None`, `variability: float | None`, `max_output_length: int | None`, `custom_time_limit_sec: int | None`, `allow_response_caching: bool`, `source_tag: str`, `caller_service: str`, `trace_id: str`, `turn_id: str | None = None`. [services/llm/src/llm_service/application/dto.py:19-35]
- `GenerateResult` fields: `result_text: str | None`, `result_json: dict[str, Any] | list[Any] | None`, `from_cache: bool`, `input_tokens: int`, `output_tokens: int`, `estimated_cost_usd_micros: int`, `latency_ms: int`. [services/llm/src/llm_service/application/dto.py:39-48]
- `UpsertProviderKeyCommand` fields: `provider_name: ProviderName`, `api_key: str | None`, `status: ProviderKeyStatus`, `operator_id: str`. [services/llm/src/llm_service/application/dto.py:52-58]
- `ProviderKeyMetadataResult` fields: `provider_name: ProviderName`, `key_fingerprint: str`, `status: ProviderKeyStatus`, `rotated_at: datetime`. [services/llm/src/llm_service/application/dto.py:62-68]
- `AdminConfigPatchCommand` fields: `operator_id: str`, `global_enabled: bool | None = None`, `offline_mode_enabled: bool | None = None`, `disabled_providers: tuple[str, ...] | None = None`, `circuit_breaker_failure_threshold: int | None = None`, `circuit_breaker_cooldown_sec: int | None = None`, `task_profiles: tuple[dict[str, Any], ...] | None = None`, `budget_policies: tuple[dict[str, Any], ...] | None = None`, `model_pricing_usd_per_1m_tokens: dict[str, dict[str, int]] | None = None`. [services/llm/src/llm_service/application/dto.py:72-83]
- `AdminConfigSnapshot` fields: `service_config: dict[str, Any]`, `task_profiles: list[dict[str, Any]]`, `budget_policies: list[dict[str, Any]]`, `provider_keys: list[ProviderKeyMetadataResult]`. [services/llm/src/llm_service/application/dto.py:87-93]
- `MetricsResult` fields: `window_hours: int`, `total_calls: int`, `total_spend_usd_micros: int`, `cache_hit_rate: float`, `backup_failover_rate: float`, `latency_p50_ms: int`, `latency_p95_ms: int`, `by_task_type: dict[str, dict[str, int]]`, `by_status: dict[str, int]`, `circuit_breakers: dict[str, dict[str, Any]]`. [services/llm/src/llm_service/application/dto.py:97-109]
- Module constants in generate_use_case.py: `MAX_EMPTY_RETRY_TOKENS = 16384` and `HALF_OPEN_LEASE_SECONDS = 90`. [services/llm/src/llm_service/application/generate_use_case.py:76-77]
- `_AttemptAccumulator` tracks `billable_attempts`, `total_input`, `total_cached`, `total_output`, and `attempts_count` across retries and provider failovers. [services/llm/src/llm_service/application/generate_use_case.py:80-103]
- Response cache JSON payload stores `result_text`, `result_json`, `input_tokens`, and `output_tokens` under `cache_key` with `ttl_seconds=profile.cache_ttl_sec`. [services/llm/src/llm_service/application/generate_use_case.py:540-554]

## 5. Key flows

### 5.1 `GenerateUseCase.execute`
1. Record `started`, load runtime config, parse `pricing_map`, and fetch the task profile for `command.task_type`. [services/llm/src/llm_service/application/generate_use_case.py:153-160]
2. Validate request via `validate_generate_request`; on `InvalidInputError`, persist `LlmStatus.INVALID_INPUT` without reconciling budgets and re-raise. [services/llm/src/llm_service/application/generate_use_case.py:162-186]
3. Run `_check_kill_switches`; if disabled, persist `LlmStatus.SERVICE_DISABLED` without reconciling budgets and raise `ServiceDisabledError`. [services/llm/src/llm_service/application/generate_use_case.py:190-197] [services/llm/src/llm_service/application/generate_use_case.py:440-474]
4. Resolve `variability` and `max_output_tokens` from command or profile defaults, then call `_lookup_cache`; on hit, log `from_cache=True` with `cost_usd_micros=0` and return immediately. [services/llm/src/llm_service/application/generate_use_case.py:199-217] [services/llm/src/llm_service/application/generate_use_case.py:501-531]
5. Call `uow.budgets.check_and_reserve_call` and commit; if disallowed, emit `reservation.hard_stop_alerts`, log `LlmStatus.BUDGET_EXCEEDED`, and raise `BudgetExceededError`. [services/llm/src/llm_service/application/generate_use_case.py:219-243]
6. Compute `deadline` from `compute_effective_ceiling_sec`, load active encrypted provider keys, and iterate through `live_chain` or `offline_chain`. [services/llm/src/llm_service/application/generate_use_case.py:248-275]
7. For each target, skip if disabled or keyless, break if `compute_attempt_timeout_sec` returns `None`, skip if `_acquire_circuit_slot` returns `None`, decrypt key, and call `_try_provider`. [services/llm/src/llm_service/application/generate_use_case.py:275-322]
8. If `outcome.refused`, log `LlmStatus.REFUSED` with `reconcile_budgets=True` and raise `ProviderRefusedError` without failing over. [services/llm/src/llm_service/application/generate_use_case.py:322-334]
9. If `outcome.succeeded`, mark circuit success, finalize cost and unpriced-model alerts, persist log and reconcile budgets, write response cache, and return `GenerateResult`. [services/llm/src/llm_service/application/generate_use_case.py:336-376]
10. If `outcome.formatting_error`, record `saw_formatting_error = True` and continue to the next provider without tripping the circuit breaker. [services/llm/src/llm_service/application/generate_use_case.py:381-384]
11. Otherwise call `_handle_provider_failure`, updating circuit state and emitting `llm_provider_auth_error` (critical, immediate open) or `llm_circuit_open` (warning) if opened. [services/llm/src/llm_service/application/generate_use_case.py:386-393] [services/llm/src/llm_service/application/generate_use_case.py:581-636]
12. After loop exhaustion, raise `FormattingError` if `saw_formatting_error` is `True`; otherwise emit `llm_all_providers_failed` alert and raise `AllProvidersFailedError`. [services/llm/src/llm_service/application/generate_use_case.py:396-438]

### 5.2 `AdminConfigUseCase.patch_config`
1. Validate patch fields via `validate_admin_config_patch_values`. [services/llm/src/llm_service/application/admin_config_use_case.py:106-112]
2. Load existing profiles and budget policies, build updated `TaskProfile` and `BudgetPolicy` records (generating `pol_` IDs for new policies), upsert all, and commit in one UoW. [services/llm/src/llm_service/application/admin_config_use_case.py:117-186]
3. Collect changed service config keys, merging `model_pricing_usd_per_1m_tokens` into the current dict if provided, and call `self._config_store.patch` when non-empty. [services/llm/src/llm_service/application/admin_config_use_case.py:188-214]
4. Return `await self.get_config()`. [services/llm/src/llm_service/application/admin_config_use_case.py:216-216]

## 6. Dependencies
- Internal dependencies: [services/llm/src/llm_service/application/generate_use_case.py:12-74]
  - `shared.alerts` (`AlertPayload`, `AlertSink`) [services/llm/src/llm_service/application/generate_use_case.py:12-12]
  - `shared.config_store` (`RuntimeConfigStore`) [services/llm/src/llm_service/application/admin_config_use_case.py:9-9] [services/llm/src/llm_service/application/generate_use_case.py:13-13]
  - `shared.ids` (`generate_id`) [services/llm/src/llm_service/application/admin_config_use_case.py:10-10] [services/llm/src/llm_service/application/generate_use_case.py:14-14]
  - `shared.kv_store` (`KeyValueStore`) [services/llm/src/llm_service/application/cache_cleanup_use_case.py:5-5] [services/llm/src/llm_service/application/generate_use_case.py:15-15]
  - `shared.logging` (`get_logger`) [services/llm/src/llm_service/application/generate_use_case.py:16-16]
  - `llm_service.domain.entities`, `errors`, `rules`, `state_machine` [services/llm/src/llm_service/application/generate_use_case.py:19-57] [services/llm/src/llm_service/application/admin_config_use_case.py:17-29] [services/llm/src/llm_service/application/manage_keys_use_case.py:12-14] [services/llm/src/llm_service/application/metrics_use_case.py:10-10]
  - `llm_service.ports.crypto` (`SecretCipher`), `providers`, `repositories` [services/llm/src/llm_service/application/generate_use_case.py:58-74] [services/llm/src/llm_service/application/manage_keys_use_case.py:15-16] [services/llm/src/llm_service/application/metrics_use_case.py:11-11]
- External: Python standard library only (`__future__`, `collections.abc`, `dataclasses`, `datetime`, `json`, `time`, `typing`). [services/llm/src/llm_service/application/generate_use_case.py:3-10]

## 7. Configuration
- NOT_IN_CODE: no direct environment variable or settings object reads in this layer. searched: `grep.py "os\.environ|getenv|settings|env\b" --path services/llm/src/llm_service/application`
- Runtime config keys read from `RuntimeConfigStore` in `GenerateUseCase`: [services/llm/src/llm_service/application/generate_use_case.py:128-128]
  - `model_pricing_usd_per_1m_tokens` [services/llm/src/llm_service/application/generate_use_case.py:156-156]
  - `global_enabled` (default `True`) [services/llm/src/llm_service/application/generate_use_case.py:450-450]
  - `offline_mode_enabled` (default `True`) [services/llm/src/llm_service/application/generate_use_case.py:452-454]
  - `disabled_providers` (default `[]`) [services/llm/src/llm_service/application/generate_use_case.py:253-253]
  - `circuit_breaker_failure_threshold` (default `3`) [services/llm/src/llm_service/application/generate_use_case.py:254-254]
  - `circuit_breaker_cooldown_sec` (default `60`) [services/llm/src/llm_service/application/generate_use_case.py:255-255]
- Runtime config keys written by `AdminConfigUseCase.patch_config`: `global_enabled`, `offline_mode_enabled`, `disabled_providers`, `circuit_breaker_failure_threshold`, `circuit_breaker_cooldown_sec`, and merged `model_pricing_usd_per_1m_tokens`. [services/llm/src/llm_service/application/admin_config_use_case.py:188-214]

## 8. Errors and edge cases handled
- `InvalidInputError` on generation validation logs `LlmStatus.INVALID_INPUT` without reconciling budgets and re-raises. [services/llm/src/llm_service/application/generate_use_case.py:173-186]
- `ServiceDisabledError` on kill switch logs `LlmStatus.SERVICE_DISABLED` without reconciling budgets and raises. [services/llm/src/llm_service/application/generate_use_case.py:459-474]
- `BudgetExceededError` on reservation rejection emits `hard_stop_alerts`, logs `LlmStatus.BUDGET_EXCEEDED` without reconciling budgets, and raises. [services/llm/src/llm_service/application/generate_use_case.py:228-243]
- `ProviderRefusalError` returns `refused=True`, stops failover immediately, logs `LlmStatus.REFUSED` with `reconcile_budgets=True`, and raises `ProviderRefusedError`. [services/llm/src/llm_service/application/generate_use_case.py:322-334] [services/llm/src/llm_service/application/generate_use_case.py:712-717]
- `ProviderAuthError` sets `auth_error=True`, opens the circuit breaker immediately (`immediate_open=is_auth`), and emits critical alert `llm_provider_auth_error`. [services/llm/src/llm_service/application/generate_use_case.py:591-621] [services/llm/src/llm_service/application/generate_use_case.py:718-723]
- `ProviderUnsupportedOptionError` strips `"structured_output"`, `"thinking_effort"`, or both via `_strip_unsupported_option` and retries once. [services/llm/src/llm_service/application/generate_use_case.py:666-670] [services/llm/src/llm_service/application/generate_use_case.py:927-943]
- Empty or whitespace-only provider text retries once with `min(int(active_request.max_output_tokens * 1.5), MAX_EMPTY_RETRY_TOKENS)`; a second empty response fails with `failure_reason="empty_response"`. [services/llm/src/llm_service/application/generate_use_case.py:672-684]
- Remaining deadline below the 2s minimum causes `call_once` to raise `ProviderTimeoutError("Remaining deadline below 2s minimum")`. [services/llm/src/llm_service/application/generate_use_case.py:652-656]
- `ManageKeysUseCase.upsert_key` raises `NotFoundError` when disabling a nonexistent provider key, and `InvalidInputError` when `api_key` is missing or blank on activation/rotation. [services/llm/src/llm_service/application/manage_keys_use_case.py:45-61]
- Half-open circuit probe slots use `try_acquire_half_open_lease` with `lease_seconds=HALF_OPEN_LEASE_SECONDS` (`90`); failed lease acquisition skips the provider. [services/llm/src/llm_service/application/generate_use_case.py:77-77] [services/llm/src/llm_service/application/generate_use_case.py:568-579]

## 9. Tests
- `services/llm/tests/unit/test_generate_use_case.py`: `test_1_3a_9_live_vs_offline_routing_and_profile_defaults`, `test_1_3a_10_targeted_single_retries_unsupported_option_and_empty_text`, `test_1_3a_11_structured_json_cleanup_retry_and_formatting_error`, `test_1_3a_12_provider_refusal_no_retry_logs_and_raises_422`, `test_1_3a_13_zero_leak_dto_and_pii_zero_logs`. [services/llm/tests/unit/test_generate_use_case.py:59-255]
- `services/llm/tests/unit/test_failover_circuit_budgets_cache.py`: `test_1_3b_4_ordered_3_provider_failover_and_all_failed_exhaustion`, `test_1_3b_5_auth_trip_formatting_precedence_deadline_and_skip_disabled`, `test_1_3b_6_circuit_breaker_open_cooldown_and_half_open_recovery`, `test_1_3b_7_three_level_kill_switches`, `test_1_3b_8_budget_warnings_hard_stop_scope_isolation_and_call_cap`, `test_1_3b_9_response_cache_24h_ttl_and_bypass_rules`, `test_1_3b_10_pii_zero_usage_log_and_structlog_on_paid_reading`. [services/llm/tests/unit/test_failover_circuit_budgets_cache.py:78-606]
- `services/llm/tests/unit/test_fernet_and_keys.py`: `test_1_3a_5_fernet_cipher_and_manage_keys_use_case`. [services/llm/tests/unit/test_fernet_and_keys.py:18-18]
- `services/llm/tests/unit/test_admin_config_and_cleanup_worker.py`: `test_1_3b_11_admin_config_patch_validation_and_cache_invalidation`, `test_1_3b_12_cache_cleanup_use_case_and_worker_error_handling`. [services/llm/tests/unit/test_admin_config_and_cleanup_worker.py:17-93]
- `services/llm/tests/unit/test_fix1_cached_tokens_and_empty_retry.py`: `test_1_4_fix1_7_structured_json_empty_retry_skips_json_fix`. [services/llm/tests/unit/test_fix1_cached_tokens_and_empty_retry.py:259-259]

## 10. Unknowns and gaps
- UNKNOWN: `AdminConfigUseCase.patch_config` commits DB changes (`task_profiles`, `budgets`) in a separate call before `self._config_store.patch`; behavior if `self._config_store.patch` fails after DB commit is not handled inside this module. [services/llm/src/llm_service/application/admin_config_use_case.py:179-214]
- UNKNOWN: Exact validation rules, cost calculation formulas, circuit breaker transition thresholds, and JSON cleaning logic live in `llm_service.domain` and are not documented here. [services/llm/src/llm_service/application/generate_use_case.py:42-57]
- UNKNOWN: `self._uow_factory`, `self._config_store`, `self._kv_store`, `self._circuit_store`, `self._cipher`, and `self._provider_registry` concrete adapter implementations and runtime defaults are wired outside this shard. [services/llm/src/llm_service/application/generate_use_case.py:122-143]
