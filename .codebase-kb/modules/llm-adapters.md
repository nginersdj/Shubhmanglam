---
doc: modules/llm-adapters
title: LLM Service Adapters and Alembic Migrations
kind: module
covers:
  - services/llm/src/*/adapters/**
  - services/llm/alembic/**
verified: true
---

# LLM Service Adapters and Alembic Migrations

## 1. Purpose
Implements the infrastructure adapters for `llm_service`: symmetric API key encryption via `Fernet`, five non-streaming HTTP LLM provider adapters plus a deterministic test double, async SQLAlchemy 2.1 persistence and startup seeding for `db_llm`, Postgres and KV-backed circuit breaker stores, in-memory test fakes, and Alembic async migrations. [services/llm/src/llm_service/adapters/crypto/fernet_cipher.py:1-19] [services/llm/src/llm_service/adapters/db/models.py:1-26] [services/llm/src/llm_service/adapters/db/seed.py:1-35] [services/llm/alembic/env.py:1-20]

## 2. Responsibilities and behaviour
- The crypto package docstring-only init is empty of symbols and exports `FernetCipher` in its submodule to encrypt and decrypt secrets using UTF-8 encoded `Fernet` keys. [services/llm/src/llm_service/adapters/crypto/__init__.py:1-1] [services/llm/src/llm_service/adapters/crypto/fernet_cipher.py:10-31]
- The providers package docstring-only init is empty of symbols; its submodules implement non-streaming HTTP adapters for Anthropic, Gemini, OpenAI, Groq, and Cerebras with sanitized error mapping. [services/llm/src/llm_service/adapters/providers/__init__.py:1-1] [services/llm/src/llm_service/adapters/providers/_http_common.py:19-107]
- `AnthropicAdapter` enables ephemeral `cache_control` on the system block when `len(request.instructions) >= PROMPT_CACHE_MIN_CHARS` (1024), converts `MessageRole.SYSTEM` inputs to `user`, and maps `thinking_effort` to `budget_tokens` (`1024` for `LOW`, `2048` otherwise). [services/llm/src/llm_service/adapters/providers/anthropic_adapter.py:25-80]
- `AnthropicAdapter` declares `supports_prompt_reuse = True`, `supports_thinking_control = True`, and `supports_structured_output = False`. [services/llm/src/llm_service/adapters/providers/anthropic_adapter.py:34-37]
- `AnthropicAdapter._parse_response` treats `stop_reason == "refusal"` as `ProviderRefusalError`, concatenates `type == "text"` content blocks, and reads `input_tokens`, `cache_read_input_tokens`, and `output_tokens`. [services/llm/src/llm_service/adapters/providers/anthropic_adapter.py:113-141]
- `GeminiAdapter` sends `systemInstruction`, `contents` (mapping `MessageRole.ASSISTANT` to `model`, else `user`), optional `responseMimeType`/`responseSchema`, and `thinkingConfig.thinkingBudget` (`1024` for `LOW`, `2048` otherwise). [services/llm/src/llm_service/adapters/providers/gemini_adapter.py:51-76]
- `GeminiAdapter` declares `supports_prompt_reuse = False`, `supports_thinking_control = True`, and `supports_structured_output = True`. [services/llm/src/llm_service/adapters/providers/gemini_adapter.py:37-40]
- `GeminiAdapter._parse_response` raises `ProviderRefusalError` on `promptFeedback.blockReason` or `finishReason` in `_REFUSAL_FINISH_REASONS`, and subtracts `cachedContentTokenCount` from `promptTokenCount` with a floor of `0`. [services/llm/src/llm_service/adapters/providers/gemini_adapter.py:27-29] [services/llm/src/llm_service/adapters/providers/gemini_adapter.py:109-144]
- `OpenAICompatibleAdapter` sends `stream: False`, optional `response_format` of type `json_schema` named `structured_response`, and optional `reasoning_effort` when `supports_thinking_control` is true and `thinking_effort != ThinkingEffort.OFF`. [services/llm/src/llm_service/adapters/providers/_openai_compat.py:52-78]
- `OpenAICompatibleAdapter._parse_response` raises `ProviderRefusalError` when `finish_reason == "content_filter"` or `message.get("refusal")` is truthy, and subtracts `prompt_tokens_details.cached_tokens` from `prompt_tokens` with a floor of `0`. [services/llm/src/llm_service/adapters/providers/_openai_compat.py:121-139]
- `OpenAIAdapter` sets `endpoint_url = "https://api.openai.com/v1/chat/completions"` with `supports_thinking_control = True`. [services/llm/src/llm_service/adapters/providers/openai_adapter.py:12-16]
- `GroqAdapter` sets `endpoint_url = "https://api.groq.com/openai/v1/chat/completions"` with `supports_thinking_control = False`. [services/llm/src/llm_service/adapters/providers/groq_adapter.py:12-16]
- `CerebrasAdapter` sets `endpoint_url = "https://api.cerebras.ai/v1/chat/completions"` with `supports_thinking_control = False`. [services/llm/src/llm_service/adapters/providers/cerebras_adapter.py:12-16]
- `FakeProviderAdapter` records each call in `self.calls`, replays queued outcomes via `enqueue`, and for `ExpectedOutputFormat.STRUCTURED_JSON` synthesizes deterministic schema-shaped JSON or `{"status": "ok"}`. [services/llm/src/llm_service/adapters/providers/fake_provider.py:82-120]
- The db package docstring-only init is empty of symbols; its submodules provide ORM models, repositories, unit-of-work, startup seeding, circuit breaker stores, and in-memory test fakes. [services/llm/src/llm_service/adapters/db/__init__.py:1-1] [services/llm/src/llm_service/adapters/__init__.py:1-1]
- `SqlAlchemyBudgetRepo._lock_matching_counters` orders matching enabled policies by `policy_id` ascending, ensures counter rows exist with `on_conflict_do_nothing`, and locks each row with `with_for_update()`. [services/llm/src/llm_service/adapters/db/repositories.py:395-462]
- `SqlAlchemyBudgetRepo.check_and_reserve_call` blocks without incrementing any counter if any locked policy exceeds hard stop, records `hard_stop_alerted_at` once per counter, and otherwise increments `call_count` on all matched counters. [services/llm/src/llm_service/adapters/db/repositories.py:464-510]
- `SqlAlchemyBudgetRepo.add_spend_and_collect_warnings` adds positive `spend_usd_micros` and emits `llm_budget_warning_75` (`warning`) and `llm_budget_warning_90` (`critical`) alerts when triggered. [services/llm/src/llm_service/adapters/db/repositories.py:512-558]
- `SqlAlchemyUsageLogRepo.aggregate_metrics` computes `total_calls`, `total_spend`, `cache_hits`, `backup_calls`, `percentile_cont(0.5)` and `percentile_cont(0.95)` latencies, and breakdowns `by_task_type` and `by_status`. [services/llm/src/llm_service/adapters/db/repositories.py:275-353]
- `PostgresCircuitBreakerStore` persists JSONB state in `kv_store` under `llm:cb:<provider>` and atomically acquires or reclaims `HALF_OPEN` leases with a single SQL `UPDATE ... WHERE ... RETURNING key` statement. [services/llm/src/llm_service/adapters/db/circuit_breaker_store.py:20-24] [services/llm/src/llm_service/adapters/db/circuit_breaker_store.py:56-123]
- `KvCircuitBreakerStore` provides the same circuit breaker state API over a `KeyValueStore` for unit and contract tests. [services/llm/src/llm_service/adapters/db/circuit_breaker_store.py:144-196]
- `run_startup_seed` calls `config_store.startup_seed()`, then idempotently inserts default task profiles, budget policies, and non-empty environment API keys encrypted with `cipher.encrypt` using `on_conflict_do_nothing`. [services/llm/src/llm_service/adapters/db/seed.py:28-116]
- `SqlAlchemyLlmUnitOfWork` manages one `AsyncSession` per async context manager, exposing four repositories only while entered, rolling back on exception exit, and closing the session in `finally`. [services/llm/src/llm_service/adapters/db/uow.py:17-87]
- `services/llm/alembic/env.py` configures offline and async online migrations against `Base.metadata` using `DATABASE_URL` with a local default `db_llm` URL. [services/llm/alembic/env.py:20-75]

## 3. Public interface
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `FernetCipher` | class | `(encryption_key: str)` | `encrypt(plaintext: str) -> str` and `decrypt(ciphertext: str) -> str` via `Fernet` | [services/llm/src/llm_service/adapters/crypto/fernet_cipher.py:10-31] |
| `post_provider_json` | async function | `(http_client, *, provider_label, url, payload, headers, timeout_sec) -> httpx.Response` | Sends HTTP POST JSON using provided or temporary `httpx.AsyncClient` with error wrapping | [services/llm/src/llm_service/adapters/providers/_http_common.py:19-47] |
| `detect_unsupported_option` | function | `(response, *, thinking_keywords, structured_keywords) -> str \| None` | Scans HTTP 400 JSON `error` message for unsupported option keywords | [services/llm/src/llm_service/adapters/providers/_http_common.py:50-75] |
| `raise_for_provider_status` | function | `(response, *, provider_label, thinking_keywords, structured_keywords) -> None` | Maps non-2xx HTTP status codes to sanitized provider exceptions | [services/llm/src/llm_service/adapters/providers/_http_common.py:78-107] |
| `OpenAICompatibleAdapter` | class | `(http_client: httpx.AsyncClient \| None = None)` | Base non-streaming chat completions adapter with `generate` and `_parse_response` | [services/llm/src/llm_service/adapters/providers/_openai_compat.py:29-145] |
| `AnthropicAdapter` | class | `(http_client: httpx.AsyncClient \| None = None)` | Anthropic Messages API adapter (`ANTHROPIC_MESSAGES_URL`) | [services/llm/src/llm_service/adapters/providers/anthropic_adapter.py:25-141] |
| `GeminiAdapter` | class | `(http_client: httpx.AsyncClient \| None = None)` | Google Gemini `generateContent` adapter (`GEMINI_API_BASE`) | [services/llm/src/llm_service/adapters/providers/gemini_adapter.py:26-150] |
| `OpenAIAdapter` | class | `OpenAICompatibleAdapter` subclass | Targets `https://api.openai.com/v1/chat/completions` | [services/llm/src/llm_service/adapters/providers/openai_adapter.py:9-16] |
| `GroqAdapter` | class | `OpenAICompatibleAdapter` subclass | Targets `https://api.groq.com/openai/v1/chat/completions` | [services/llm/src/llm_service/adapters/providers/groq_adapter.py:9-16] |
| `CerebrasAdapter` | class | `OpenAICompatibleAdapter` subclass | Targets `https://api.cerebras.ai/v1/chat/completions` | [services/llm/src/llm_service/adapters/providers/cerebras_adapter.py:9-16] |
| `RecordedProviderCall` | dataclass | `(provider_name, request, api_key, timeout_sec)` | Frozen slotted record of a `FakeProviderAdapter` call | [services/llm/src/llm_service/adapters/providers/fake_provider.py:50-57] |
| `FakeProviderAdapter` | class | `(provider_name, *, default_response=None, supports_prompt_reuse=False, supports_thinking_control=True, supports_structured_output=True)` | Test double supporting `enqueue` and deterministic JSON synthesis | [services/llm/src/llm_service/adapters/providers/fake_provider.py:60-120] |
| `Base` | class | `DeclarativeBase` subclass | SQLAlchemy declarative base for llm_service ORM models | [services/llm/src/llm_service/adapters/db/models.py:24-25] |
| `CB_KEY_PREFIX` | const | `'llm:cb:'` | Key prefix for circuit breaker rows in kv_store | [services/llm/src/llm_service/adapters/db/circuit_breaker_store.py:20-20] |
| `serialize_cb_state` | function | `(state: CircuitBreakerState) -> dict[str, Any]` | Delegates to `circuit_state_to_dict` | [services/llm/src/llm_service/adapters/db/circuit_breaker_store.py:38-39] |
| `deserialize_cb_state` | function | `(raw: Any) -> CircuitBreakerState` | Parses JSON string or dict into `CircuitBreakerState` | [services/llm/src/llm_service/adapters/db/circuit_breaker_store.py:42-53] |
| `PostgresCircuitBreakerStore` | class | `(engine: AsyncEngine)` | `get_state`, `save_state`, `try_acquire_half_open_lease`, `list_all_states` over Postgres `kv_store` | [services/llm/src/llm_service/adapters/db/circuit_breaker_store.py:56-141] |
| `KvCircuitBreakerStore` | class | `(kv_store: KeyValueStore)` | In-memory/KV implementation of the circuit breaker store interface | [services/llm/src/llm_service/adapters/db/circuit_breaker_store.py:144-196] |
| `SqlAlchemyTaskProfileRepo` | class | `(session: AsyncSession)` | `get_by_task_type`, `list_all`, `upsert` on `TaskProfileModel` | [services/llm/src/llm_service/adapters/db/repositories.py:112-170] |
| `SqlAlchemyProviderKeyRepo` | class | `(session: AsyncSession)` | `get_by_provider`, `list_all`, `upsert`, `update_status` on `ProviderKeyModel` | [services/llm/src/llm_service/adapters/db/repositories.py:173-235] |
| `SqlAlchemyUsageLogRepo` | class | `(session: AsyncSession)` | `insert` and `aggregate_metrics` on `UsageLogModel` | [services/llm/src/llm_service/adapters/db/repositories.py:238-353] |
| `SqlAlchemyBudgetRepo` | class | `(session: AsyncSession)` | `list_policies`, `upsert_policy`, `check_and_reserve_call`, `add_spend_and_collect_warnings` | [services/llm/src/llm_service/adapters/db/repositories.py:356-394] [services/llm/src/llm_service/adapters/db/repositories.py:464-558] |
| `SqlAlchemyLlmUnitOfWork` | class | `(session_factory: async_sessionmaker[AsyncSession])` | Async context manager providing repos, `commit`, and `rollback` | [services/llm/src/llm_service/adapters/db/uow.py:17-87] |
| `run_startup_seed` | async function | `(*, engine, config_store, cipher, settings) -> None` | Idempotently seeds config, task profiles, budget policies, and env API keys | [services/llm/src/llm_service/adapters/db/seed.py:28-116] |
| `build_test_harness` | function | `(*, profiles=None, api_keys=None, now_utc=None, budget_policies=None, service_config_overrides=None) -> LlmTestHarness` | Builds wired in-memory `LlmTestHarness` with fake DB, providers, cipher, clocks, and `LlmContainer` | [services/llm/src/llm_service/adapters/db/fake_uow.py:503-650] |
| `FakeCipher` | class | `()` | Reversible `enc::` prefix cipher for tests only | [services/llm/src/llm_service/adapters/db/fake_uow.py:72-81] |
| `FakeConfigRepository` | class | `(initial: dict[str, Any] \| None = None)` | In-memory `ConfigRepository` (`get_all`, `seed_missing`, `upsert`) | [services/llm/src/llm_service/adapters/db/fake_uow.py:84-132] |
| `RecordingAlertSink` | class | `()` | Appends emitted `AlertPayload` items to `self.alerts` | [services/llm/src/llm_service/adapters/db/fake_uow.py:135-142] |
| `FakeProviderRegistry` | class | `(adapters: dict[ProviderName, LlmProviderAdapter])` | In-memory `ProviderRegistry` with `get` and `registered_providers` | [services/llm/src/llm_service/adapters/db/fake_uow.py:145-156] |
| `FakeLlmDb` | dataclass | `(task_profiles, provider_keys, usage_logs, budget_policies, budget_counters)` | Shared in-memory state backing `FakeLlmUnitOfWork` | [services/llm/src/llm_service/adapters/db/fake_uow.py:159-167] |
| `FakeTaskProfileRepo` | class | `(db: FakeLlmDb)` | In-memory task profile repository | [services/llm/src/llm_service/adapters/db/fake_uow.py:170-182] |
| `FakeProviderKeyRepo` | class | `(db: FakeLlmDb)` | In-memory provider key repository | [services/llm/src/llm_service/adapters/db/fake_uow.py:185-219] |
| `FakeUsageLogRepo` | class | `(db: FakeLlmDb)` | In-memory usage log repository with `_percentile` latency metrics | [services/llm/src/llm_service/adapters/db/fake_uow.py:222-282] |
| `FakeBudgetRepo` | class | `(db: FakeLlmDb)` | In-memory budget policy/counter repository | [services/llm/src/llm_service/adapters/db/fake_uow.py:285-305] [services/llm/src/llm_service/adapters/db/fake_uow.py:329-390] |
| `FakeLlmUnitOfWork` | class | `(db: FakeLlmDb)` | In-memory async UnitOfWork tracking `committed` and `rolled_back` | [services/llm/src/llm_service/adapters/db/fake_uow.py:443-470] |
| `LlmTestHarness` | dataclass | fields + `advance_time(seconds)` + `now_utc` | Holds wired test doubles and deterministic UTC/monotonic clocks | [services/llm/src/llm_service/adapters/db/fake_uow.py:473-500] |
| `make_chat_profile` | function | `(*, max_input_chars: int = 40000) -> TaskProfile` | Returns default `chat` profile with optional `max_input_chars` override | [services/llm/src/llm_service/adapters/db/fake_uow.py:56-57] |
| `make_evaluation_profile` | function | `() -> TaskProfile` | Returns default `evaluation` profile | [services/llm/src/llm_service/adapters/db/fake_uow.py:60-61] |
| `make_paid_reading_profile` | function | `() -> TaskProfile` | Returns default `paid_reading` profile | [services/llm/src/llm_service/adapters/db/fake_uow.py:64-65] |
| `make_script_rewrite_profile` | function | `() -> TaskProfile` | Returns default `script_rewrite` profile | [services/llm/src/llm_service/adapters/db/fake_uow.py:68-69] |
| `run_migrations_offline` | function | `() -> None` | Runs Alembic migrations in offline mode | [services/llm/alembic/env.py:30-40] |
| `do_run_migrations` | function | `(connection: Connection) -> None` | Configures context and executes migrations inside a transaction | [services/llm/alembic/env.py:43-47] |
| `run_async_migrations` | async function | `() -> None` | Creates `NullPool` async engine and runs `do_run_migrations` via `run_sync` | [services/llm/alembic/env.py:50-64] |
| `run_migrations_online` | function | `() -> None` | Runs `run_async_migrations` via `asyncio.run` | [services/llm/alembic/env.py:67-69] |
| `upgrade` | function | `() -> None` | Creates the 7 initial tables and their indexes | [services/llm/alembic/versions/0001_initial_llm_tables.py:20-35] [services/llm/alembic/versions/0001_initial_llm_tables.py:217-232] |
| `downgrade` | function | `() -> None` | Drops the 7 tables and their indexes in reverse dependency order | [services/llm/alembic/versions/0001_initial_llm_tables.py:235-247] |

## 4. Data and state
| Table / ORM Model | Primary Key | Key Columns / Indexes | Source |
|---|---|---|---|
| `llm_provider_keys` / `ProviderKeyModel` | `provider_name` | `encrypted_api_key`, `key_fingerprint`, `status` (default `'active'`), `rotated_at`, `updated_by`, `updated_at` | [services/llm/src/llm_service/adapters/db/models.py:28-45] |
| `llm_task_profiles` / `TaskProfileModel` | `task_type` | `is_enabled` (default `true`), `live_chain_json` (JSONB), `offline_chain_json` (JSONB), timeouts, `default_max_output_tokens`, `max_input_chars`, `default_variability`, `thinking_effort` (default `'off'`), `cache_enabled` (default `false`), `cache_ttl_sec` (default `86400`), `updated_at`, `updated_by` | [services/llm/src/llm_service/adapters/db/models.py:48-79] |
| `llm_budget_policies` / `BudgetPolicyModel` | `policy_id` | unique index `uq_budget_policy_scope_period` on `(scope_type, scope_value, period_type)`; `max_spend_usd_micros`, `max_call_count`, `warn_threshold_1_pct` (default `75`), `warn_threshold_2_pct` (default `90`), `is_enabled` (default `true`) | [services/llm/src/llm_service/adapters/db/models.py:82-113] |
| `llm_budget_counters` / `BudgetCounterModel` | `(policy_id, period_key)` | FK `llm_budget_policies.policy_id` (`ondelete="CASCADE"`), `spend_usd_micros` (default `0`), `call_count` (default `0`), `warn_1_alerted_at`, `warn_2_alerted_at`, `hard_stop_alerted_at`, `updated_at` | [services/llm/src/llm_service/adapters/db/models.py:116-144] |
| `llm_usage_logs` / `UsageLogModel` | `log_id` | indexes `idx_usage_logs_created_at`, `idx_usage_logs_task_mode_created`, `idx_usage_logs_trace_id`; tokens, `estimated_cost_usd_micros`, `latency_ms`, `status`, `failure_reason`, `from_cache`, `used_backup`, `created_at` | [services/llm/src/llm_service/adapters/db/models.py:147-197] |
| `kv_store` / `KvStoreModel` | `key` | `value_json` (JSONB), `expires_at`, `updated_at`; partial index `idx_kv_store_expires_at` where `expires_at IS NOT NULL` | [services/llm/src/llm_service/adapters/db/models.py:200-219] |
| `service_config` / `ServiceConfigModel` | `key` | `value_json` (JSONB), `updated_at`, `updated_by` | [services/llm/src/llm_service/adapters/db/models.py:222-232] |

- Initial migration 0001_initial_llm_tables (`down_revision = None`) creates the same 7 tables and indexes as the ORM models. [services/llm/alembic/versions/0001_initial_llm_tables.py:1-16] [services/llm/alembic/versions/0001_initial_llm_tables.py:20-24] [services/llm/alembic/versions/0001_initial_llm_tables.py:224-232]
- Circuit breaker state is stored in `kv_store` with `expires_at = NULL` under key `llm:cb:<provider>` containing `state`, `consecutive_failures`, `open_until`, and `probe_expires_at`. [services/llm/src/llm_service/adapters/db/circuit_breaker_store.py:20-53] [services/llm/src/llm_service/adapters/db/circuit_breaker_store.py:71-87]

## 5. Key flows
### Provider HTTP generation flow
1. Adapter builds provider-specific payload and auth headers (`x-api-key` for Anthropic, `x-goog-api-key` for Gemini, `Authorization: Bearer` for OpenAI-compatible). [services/llm/src/llm_service/adapters/providers/anthropic_adapter.py:82-86] [services/llm/src/llm_service/adapters/providers/gemini_adapter.py:77-80] [services/llm/src/llm_service/adapters/providers/_openai_compat.py:80-83]
2. Adapter calls `post_provider_json` with `timeout_sec`. [services/llm/src/llm_service/adapters/providers/_http_common.py:19-47]
3. Adapter calls `raise_for_provider_status` to map 401/403, 429, 400 (including unsupported optional parameters), and other non-2xx statuses to internal exceptions. [services/llm/src/llm_service/adapters/providers/_http_common.py:78-107]
4. Adapter calls `_parse_response` to validate JSON structure, detect provider refusals, extract text, and compute `input_tokens`, `cached_input_tokens`, and `output_tokens`. [services/llm/src/llm_service/adapters/providers/anthropic_adapter.py:105-141] [services/llm/src/llm_service/adapters/providers/gemini_adapter.py:98-150] [services/llm/src/llm_service/adapters/providers/_openai_compat.py:102-145]

### Atomic HALF_OPEN circuit breaker lease (Postgres)
1. `try_acquire_half_open_lease` computes `probe_expires = (now + timedelta(seconds=lease_seconds)).isoformat()` (default `lease_seconds = 90`). [services/llm/src/llm_service/adapters/db/circuit_breaker_store.py:89-96]
2. Executes an atomic `UPDATE kv_store` setting `state` to `"HALF_OPEN"` and `probe_expires_at` only when current state is `OPEN` with `open_until <= :now` or `HALF_OPEN` with `probe_expires_at <= :now`. [services/llm/src/llm_service/adapters/db/circuit_breaker_store.py:97-122]
3. Returns `True` if `RETURNING key` yields a row, else `False`. [services/llm/src/llm_service/adapters/db/circuit_breaker_store.py:114-123]

### Budget reservation and spend recording
1. `_lock_matching_counters` computes IST daily and monthly keys via `compute_ist_period_keys(now)`, queries matching enabled policies ordered by `policy_id` ascending, inserts missing counter rows, and locks them with `with_for_update()`. [services/llm/src/llm_service/adapters/db/repositories.py:395-462]
2. `check_and_reserve_call` evaluates each locked counter; if any hits hard stop, marks `hard_stop_alerted_at` once, flushes, and returns `BudgetReservationResult(allowed=False, ...)`. [services/llm/src/llm_service/adapters/db/repositories.py:464-503]
3. When all policies allow, `check_and_reserve_call` increments `call_count` on every matched counter, flushes, and returns `BudgetReservationResult(allowed=True)`. [services/llm/src/llm_service/adapters/db/repositories.py:505-510]
4. `add_spend_and_collect_warnings` increments `spend_usd_micros` when positive, sets `warn_1_alerted_at` / `warn_2_alerted_at` on newly crossed thresholds, flushes, and returns alert events. [services/llm/src/llm_service/adapters/db/repositories.py:512-558]

## 6. Dependencies
- Internal (`llm_service`): `domain.entities`, `domain.errors`, `domain.rules`, `domain.state_machine`, `ports.crypto`, `ports.providers`, `ports.repositories`, `settings` (and `application.*`, `bootstrap`, `worker.runner` imported by the test harness module). [services/llm/src/llm_service/adapters/crypto/fernet_cipher.py:7-7] [services/llm/src/llm_service/adapters/db/circuit_breaker_store.py:14-18] [services/llm/src/llm_service/adapters/db/seed.py:18-25] [services/llm/src/llm_service/adapters/db/fake_uow.py:17-46]
- Internal (`shared`): `shared.alerts`, `shared.config_store`, `shared.ids`, `shared.kv_store`. [services/llm/src/llm_service/adapters/db/seed.py:7-8] [services/llm/src/llm_service/adapters/db/circuit_breaker_store.py:9-9] [services/llm/src/llm_service/adapters/db/fake_uow.py:11-13]
- External: `cryptography.fernet` (`Fernet`, `InvalidToken`) for symmetric encryption. [services/llm/src/llm_service/adapters/crypto/fernet_cipher.py:5-5]
- External: `httpx` (`AsyncClient`, `Response`, `TimeoutException`, `HTTPError`) for provider HTTP calls. [services/llm/src/llm_service/adapters/providers/_http_common.py:8-47]
- External: `sqlalchemy` (including `dialects.postgresql`, `ext.asyncio`, `orm`) and `alembic` for ORM, async queries, and migrations. [services/llm/src/llm_service/adapters/db/models.py:8-21] [services/llm/alembic/env.py:9-13]

## 7. Configuration
| Key / Constant | Default | Where used | Source |
|---|---|---|---|
| `DATABASE_URL` (env) | `postgresql+asyncpg://postgres:postgres@localhost:5433/db_llm` | Alembic offline and online migrations | [services/llm/alembic/env.py:23-27] |
| `PROMPT_CACHE_MIN_CHARS` | `1024` | Minimum `instructions` length for Anthropic `cache_control` | [services/llm/src/llm_service/adapters/providers/anthropic_adapter.py:26-56] |
| `CB_KEY_PREFIX` | `'llm:cb:'` | Prefix for circuit breaker keys in kv_store | [services/llm/src/llm_service/adapters/db/circuit_breaker_store.py:20-24] |
| `lease_seconds` | `90` | Default `HALF_OPEN` probe lease duration | [services/llm/src/llm_service/adapters/db/circuit_breaker_store.py:89-103] |
| `ANTHROPIC_MESSAGES_URL` | `https://api.anthropic.com/v1/messages` | Anthropic endpoint | [services/llm/src/llm_service/adapters/providers/anthropic_adapter.py:25-25] |
| `GEMINI_API_BASE` | `https://generativelanguage.googleapis.com/v1beta/models` | Gemini endpoint base | [services/llm/src/llm_service/adapters/providers/gemini_adapter.py:26-26] |

## 8. Errors and edge cases handled
- `FernetCipher` raises `CipherError` on empty key, invalid key (`ValueError`/`TypeError`), encryption failure, or decryption failure (`InvalidToken`/`ValueError`/`TypeError`). [services/llm/src/llm_service/adapters/crypto/fernet_cipher.py:14-31]
- `post_provider_json` wraps `httpx.TimeoutException` into `ProviderTimeoutError` and `httpx.HTTPError` into `ProviderUnavailableError` with sanitized messages. [services/llm/src/llm_service/adapters/providers/_http_common.py:44-47]
- `raise_for_provider_status` maps `401`/`403` to `ProviderAuthError`, `429` to `ProviderRateLimitError`, `400` with detected unsupported option to `ProviderUnsupportedOptionError`, and all other non-2xx statuses to `ProviderUnavailableError`. [services/llm/src/llm_service/adapters/providers/_http_common.py:86-107]
- `detect_unsupported_option` returns `"thinking_effort"`, `"structured_output"`, `"unknown"`, or `None` based on lowercase JSON `error` message matching. [services/llm/src/llm_service/adapters/providers/_http_common.py:50-75]
- All three HTTP provider parser implementations raise `ProviderUnavailableError` on invalid JSON or malformed/empty choice or candidate payloads, and `ProviderRefusalError` on provider safety/refusal markers. [services/llm/src/llm_service/adapters/providers/_openai_compat.py:104-124] [services/llm/src/llm_service/adapters/providers/anthropic_adapter.py:107-116] [services/llm/src/llm_service/adapters/providers/gemini_adapter.py:100-122]
- `SqlAlchemyLlmUnitOfWork` raises `RuntimeError` if repositories are accessed before entering the context manager or if `commit`/`rollback` is called when inactive. [services/llm/src/llm_service/adapters/db/uow.py:28-50] [services/llm/src/llm_service/adapters/db/uow.py:79-87]
- `PostgresCircuitBreakerStore.list_all_states` skips `kv_store` keys whose suffix is not a valid `ProviderName`. [services/llm/src/llm_service/adapters/db/circuit_breaker_store.py:125-141]
- `FakeBudgetRepo.upsert_policy` preserves the existing `policy_id` when a matching `(scope_type, scope_value, period_type)` tuple already exists. [services/llm/src/llm_service/adapters/db/fake_uow.py:292-304]

## 9. Tests
- `services/llm/tests/unit/test_fernet_and_keys.py`: `test_1_3a_5_fernet_cipher_and_manage_keys_use_case`. [services/llm/tests/unit/test_fernet_and_keys.py:18-18]
- `services/llm/tests/unit/test_provider_adapters.py`: `test_1_3a_6_default_provider_registry_contains_strictly_five_providers`, `test_1_3a_7_anthropic_adapter_prompt_reuse_and_error_mapping`, `test_1_3a_8_other_four_provider_adapters_payload_and_errors`. [services/llm/tests/unit/test_provider_adapters.py:53-53] [services/llm/tests/unit/test_provider_adapters.py:71-71] [services/llm/tests/unit/test_provider_adapters.py:286-286]
- `services/llm/tests/unit/test_fake_provider_structured_json.py`: `test_e2e_fix1_2_fake_provider_synthesizes_schema_valid_json`, `test_e2e_fix1_2_fake_provider_structured_json_without_schema`, `test_e2e_fix1_2_fake_provider_plain_text_unchanged`. [services/llm/tests/unit/test_fake_provider_structured_json.py:20-20] [services/llm/tests/unit/test_fake_provider_structured_json.py:51-51] [services/llm/tests/unit/test_fake_provider_structured_json.py:67-67]
- `services/llm/tests/unit/test_fix1_cached_tokens_and_empty_retry.py`: `test_1_4_fix1_2_openai_compat_cached_tokens_not_double_billed`, `test_1_4_fix1_3_gemini_cached_tokens_not_double_billed`, `test_1_4_fix1_7_structured_json_empty_retry_skips_json_fix`. [services/llm/tests/unit/test_fix1_cached_tokens_and_empty_retry.py:60-60] [services/llm/tests/unit/test_fix1_cached_tokens_and_empty_retry.py:138-138] [services/llm/tests/unit/test_fix1_cached_tokens_and_empty_retry.py:259-259]
- `services/llm/tests/integration/test_postgres_llm_integration.py`: `test_1_3a_18_alembic_schema_roundtrip_and_idempotent_seed`, `test_1_3a_19_postgres_manage_keys_and_end_to_end_generate`. [services/llm/tests/integration/test_postgres_llm_integration.py:67-67] [services/llm/tests/integration/test_postgres_llm_integration.py:161-161]
- `services/llm/tests/integration/test_resilience_cache_and_docker_integration.py`: `test_1_3b_17_postgres_atomic_half_open_lease_and_expiry_reclaim`, `test_1_3b_18_postgres_concurrent_budget_call_cap_zero_overshoot`, `test_1_3b_19_postgres_24h_cache_restart_cleanup_and_admin_metrics`, `test_1_3b_20_docker_compose_and_dockerfile_wiring`. [services/llm/tests/integration/test_resilience_cache_and_docker_integration.py:91-91] [services/llm/tests/integration/test_resilience_cache_and_docker_integration.py:153-153] [services/llm/tests/integration/test_resilience_cache_and_docker_integration.py:250-250] [services/llm/tests/integration/test_resilience_cache_and_docker_integration.py:402-402]

## 10. Unknowns and gaps
- NOT_IN_CODE: no retry, backoff, or sleep logic exists inside `adapters/`. searched: `grep "retry|retries|backoff|sleep" --path services/llm/src/llm_service/adapters`.
- NOT_IN_CODE: no SSE or streaming response handling exists in provider adapters (all adapters use non-streaming requests). searched: `grep "stream.*True|streaming|sse|event-stream" --path services/llm/src/llm_service/adapters/providers`.
- UNKNOWN: third-party `cryptography.fernet.Fernet` internal cipher semantics and `httpx.AsyncClient` connection pooling/timeout internals are external library behaviour not defined in this repository. [services/llm/src/llm_service/adapters/crypto/fernet_cipher.py:5-31] [services/llm/src/llm_service/adapters/providers/_http_common.py:19-47]
- UNKNOWN: exact contents of `default_task_profiles()` (comment states "11 profiles") and `default_budget_policy_seeds()` (comment states "4 budget policies") are defined in `llm_service.domain.rules`, outside this shard. [services/llm/src/llm_service/adapters/db/seed.py:1-35]
- UNKNOWN: runtime value of `DATABASE_URL` in deployed environments is not defined in this shard. [services/llm/alembic/env.py:23-27]
