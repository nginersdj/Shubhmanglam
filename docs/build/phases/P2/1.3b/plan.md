# Task 1.3b — Implementation Plan (`llm` Failover, Circuit Breaker, Budgets, 24h Cache, Admin & 15m Worker)

## 1. Files to Create or Change (by Architecture Layer)

### Domain Layer (`services/llm/src/llm_service/domain/` — pure Python, zero I/O)
- **Create** `services/llm/src/llm_service/domain/state_machine.py`
  - `CircuitState` (`CLOSED`, `OPEN`, `HALF_OPEN`), `CircuitBreakerSnapshot` (`state`, `consecutive_failures`, `open_until`, `probe_expires_at`), `CircuitTransitionResult` (`snapshot`, `opened_now`).
  - Pure transitions: `record_success`, `record_retryable_failure`, `record_auth_failure` (trips to `OPEN` on 1st failure), `can_skip_as_open`, `needs_half_open_probe`.
- **Edit** `services/llm/src/llm_service/domain/entities.py`
  - Add `BudgetScopeType` (`global`, `execution_mode`, `source_tag`), `BudgetPeriodType` (`daily`, `monthly`), `BudgetPolicy`, `BudgetCounter`, `CircuitBreakerStatusSummary`, `MetricsSnapshot`.
- **Edit** `services/llm/src/llm_service/domain/rules.py`
  - Add `build_response_cache_key(...) -> str` (`llm:cache:<sha256>` over canonical JSON of `(task_type, execution_mode, instructions, inputs, expected_output_format, output_schema, effective_variability, effective_max_output_tokens)`).
  - Add `ist_period_keys(now: datetime) -> tuple[str, str]` (`YYYY-MM-DD`, `YYYY-MM` in `Asia/Kolkata`).
  - Add `evaluate_budget_hard_stop(policy, counter) -> bool` and `evaluate_budget_warnings(policy, counter) -> list[str]` (`llm_budget_warning_75`, `llm_budget_warning_90` with `warn_*_alerted_at` deduplication).
  - Add `validate_admin_config_patch(...)` (validates providers ∈ 5 supported, non-empty chains, `circuit_breaker_failure_threshold >= 1`, `circuit_breaker_cooldown_sec >= 5`, budget thresholds/caps).

### Ports Layer (`services/llm/src/llm_service/ports/` — Protocols)
- **Edit** `services/llm/src/llm_service/ports/repositories.py`
  - Add `BudgetRepo` (`list_all_policies`, `upsert_policy`, `reserve_call_or_check_hard_stop` using `INSERT ... ON CONFLICT DO NOTHING` + `SELECT ... FOR UPDATE` ordered by `policy_id ASC`, `add_spend_and_stamp_warnings`).
  - Extend `UsageLogRepo` with `aggregate_metrics(window_hours: int, now: datetime) -> MetricsSnapshot`.
  - Add `CircuitBreakerStore` (`get`, `save`, `try_acquire_half_open_probe`, `list_all`) operating on `kv_store` `llm:cb:<provider>` JSONB rows.
  - Extend `LlmUnitOfWork` with `budgets: BudgetRepo` property.

### Application Layer (`services/llm/src/llm_service/application/` — Use Cases & DTOs)
- **Edit** `services/llm/src/llm_service/application/dto.py`
  - Add DTOs for `AdminConfigSnapshot`, `AdminConfigPatchCommand`, `BudgetPolicyPatch`, `TaskProfilePatch`, `MetricsQueryResult`, `CacheCleanupResult`.
- **Edit** `services/llm/src/llm_service/application/generate_use_case.py`
  - Wire optional `kv_store: KeyValueStore` (24h response cache) and `circuit_store: CircuitBreakerStore` (with defaults preserving backward compatibility for 1.3a unit tests).
  - Implement full 7-step flow per `llm.md` §6.1:
    1. Load config & task profile.
    2. Validate input.
    3. Enforce 3-level kill switches (`global_enabled` → `offline_mode_enabled` → `task_profile.is_enabled`) → log & raise `ServiceDisabledError` (`503`).
    4. Response cache lookup (`allow_response_caching` AND `task_profile.cache_enabled`) → on hit, log `from_cache=True`, `estimated_cost_usd_micros=0`, skip budgets, return `200 Success`.
    5. Pre-call budget hard-stop check & atomic upfront `call_count += 1` reservation; on hard stop emit deduplicated `llm_budget_exceeded` (`critical`), log `Budget Exceeded`, raise `BudgetExceededError` (`429`).
    6. Full ordered failover loop: skip `disabled_providers`, missing/disabled keys, and `OPEN` circuits; use atomic `OPEN → HALF_OPEN` single-probe lease (`90s`); handle `ProviderAuthError` (trip circuit immediately + emit `llm_provider_auth_error` once per `OPEN` transition + continue), retryable errors (increment failures, open circuit at threshold + emit `llm_circuit_open` once per `OPEN` transition + continue), `ProviderRefusalError` (no circuit trip, no failover), `saw_formatting_error` (`502 Formatting Error` precedence over `503 All Providers Failed`); stop when remaining deadline `< 2s`; on exhaustion persist spend, emit `llm_all_providers_failed` (if not formatting error), log & raise.
    7. Post-call single UoW transaction: insert PII-safe `llm_usage_logs`, reconcile `spend_usd_micros` on matching budget counters & stamp `warn_1`/`warn_2` timestamps, write 24h response cache if enabled, emit queued 75%/90% alerts after commit, log PII-zero `structlog` telemetry.
- **Create** `services/llm/src/llm_service/application/admin_config_use_case.py`
  - `get_config()` (returns `service_config`, `task_profiles`, `budget_policies`, masked `provider_keys`).
  - `patch_config(command, operator_id)` (validates via `domain/rules.py`, applies updates atomically in one `uow`, immediately invalidates `RuntimeConfigStore` 30s cache).
- **Create** `services/llm/src/llm_service/application/metrics_use_case.py`
  - `get_metrics(window_hours)` (queries PII-safe aggregates from `UsageLogRepo` + live circuit states from `CircuitBreakerStore`).
- **Create** `services/llm/src/llm_service/application/cache_cleanup_use_case.py`
  - `run()` calls `kv_store.cleanup_expired()` and returns deleted count.

### Adapters Layer (`services/llm/src/llm_service/adapters/`)
- **Edit** `services/llm/src/llm_service/adapters/db/repositories.py`
  - Implement `SqlAlchemyBudgetRepo` (atomic `INSERT ... ON CONFLICT DO NOTHING` + `SELECT ... FOR UPDATE ORDER BY policy_id ASC` reservation, spend reconciliation, warning timestamp stamping, policy list/upsert).
  - Implement `SqlAlchemyUsageLogRepo.aggregate_metrics` (windowed SQL aggregates, p50/p95 `percentile_cont`, grouped by `task_type` and `status`, zero raw text).
  - Implement `SqlAlchemyCircuitBreakerStore` on `kv_store` (`expires_at = NULL`, JSONB object value) with the exact atomic `OPEN → HALF_OPEN` (`90s` `probe_expires_at`) SQL `UPDATE ... RETURNING` from `llm.md` §6.1 step 6.
- **Edit** `services/llm/src/llm_service/adapters/db/uow.py`
  - Expose `budgets` repository on `SqlAlchemyLlmUnitOfWork`.
- **Edit** `services/llm/src/llm_service/adapters/db/fake_uow.py`
  - Add `FakeBudgetRepo`, `FakeUsageLogRepo.aggregate_metrics`, and `InMemoryCircuitBreakerStore` for deterministic unit tests.

### API Layer (`services/llm/src/llm_service/api/`)
- **Edit** `services/llm/src/llm_service/api/schemas.py`
  - Add Pydantic v2 schemas (`ConfigDict(extra="ignore")`): `ProviderKeyUpsertRequest`, `ProviderKeyMetadataResponse`, `AdminConfigPatchRequest`, `AdminConfigResponse`, `LlmMetricsResponse`.
- **Create** `services/llm/src/llm_service/api/admin_router.py`
  - `GET /v1/admin/config`, `PATCH /v1/admin/config`, `PUT /v1/admin/provider-keys`, `GET /v1/admin/metrics` (all protected by `verify_admin_api_key` from `shared.auth`, returning uniform `ApiResponse` envelopes matching `llm.yaml`).

### Worker Layer (`services/llm/src/llm_service/worker/`)
- **Create** `services/llm/src/llm_service/worker/tasks.py`
  - `run_cache_cleanup_once(use_case)` invoking `CacheCleanupUseCase.run()` with sanitized error logging (`type(exc).__name__`).
- **Create** `services/llm/src/llm_service/worker/runner.py`
  - `CacheCleanupWorker` async background loop running every 15 minutes (`900s`, configurable for tests) with clean `start()` / `stop()` cancellation.

### Composition Root, App & Container Wiring
- **Edit** `services/llm/src/llm_service/bootstrap.py`
  - Wire `PostgresKeyValueStore`, `SqlAlchemyCircuitBreakerStore`, `AdminConfigUseCase`, `MetricsUseCase`, `CacheCleanupUseCase`, and `CacheCleanupWorker` into `LlmContainer`.
- **Edit** `services/llm/src/llm_service/main.py`
  - Include `admin_router`; start/stop `CacheCleanupWorker` inside FastAPI `lifespan` when `owns_container` is `True`.
- **Create** `services/llm/Dockerfile`
  - Multi-stage `python:3.13-slim` + `uv sync --frozen --package llm-service --no-dev`, non-root `appuser`, `EXPOSE 8003`, `CMD` running `alembic upgrade head && exec uvicorn --factory llm_service.main:create_app --host 0.0.0.0 --port 8003`.
- **Edit** `docker-compose.yml`
  - Add `llm` service on `127.0.0.1:${LLM_PORT:-8003}:8003`, `depends_on: postgres (service_healthy)`, `/readyz` healthcheck, and env vars from `llm.md` §12.
- **Edit** `services/llm/README.md`
  - Document admin endpoints, kill switches, 15m cleanup worker, and Docker Compose run commands.

---

## 2. Contracts, Tables & Migrations Involved

- **Contract:** `docs/tech/contracts/api/llm.yaml` (`POST /v1/generate` full 7-status vocabulary, `GET/PATCH /v1/admin/config`, `PUT /v1/admin/provider-keys`, `GET /v1/admin/metrics`, `/healthz`, `/readyz`).
- **Tables (`db_llm`):** All 7 tables (`llm_provider_keys`, `llm_task_profiles`, `llm_budget_policies`, `llm_budget_counters`, `llm_usage_logs`, `kv_store`, `service_config`) and unique index `uq_budget_policy_scope_period` were already created in `0001_initial_llm_tables.py` (Task `1.3a`). **No new Alembic migration is required.**

---

## 3. Order of Work

1. Domain layer (`state_machine.py`, `entities.py`, `rules.py`).
2. Ports (`repositories.py`) & Application DTOs (`dto.py`).
3. Adapters (`db/repositories.py`, `db/uow.py`, `db/fake_uow.py`).
4. Application use cases (`generate_use_case.py`, `admin_config_use_case.py`, `metrics_use_case.py`, `cache_cleanup_use_case.py`).
5. Worker (`worker/tasks.py`, `worker/runner.py`).
6. API layer (`api/schemas.py`, `api/admin_router.py`), `bootstrap.py`, and `main.py`.
7. `services/llm/Dockerfile`, `docker-compose.yml`, and `services/llm/README.md`.
8. Run locked unit, contract, integration tests, `ruff`, `mypy --strict`, `import-linter`, and `>=80%` coverage gate via `test-runner`.

---

## 4. Open Questions

None — all requirements, schemas, concurrency rules (`D-025`), auth headers (`D-007`), and `kv_store` semantics (`D-004`, `D-030`) are settled in the specs and `DECISIONS.md`.

---

## 5. Deliberately Not Being Done

- `tools/eval-cli` (deferred to Task `1.4`).
- Streaming, tool calling, multimodal inputs, embeddings, or admin single-model / skip-backup testing overrides (explicitly out of scope in `llm.md` §1).
- Modifying any locked `1.3a` tests or changing `libs/shared/` (outside `1.3b`'s listed folders).
