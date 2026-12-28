---
doc: modules/llm-entry
title: LLM Service Entry, HTTP API, Bootstrap & Worker
kind: module
covers:
  - services/llm/*
  - services/llm/src/*/*.py
  - services/llm/src/*/api/**
  - services/llm/src/*/worker/**
verified: true
---

# LLM Service Entry, HTTP API, Bootstrap & Worker

## 1. Purpose
This shard contains the runtime entrypoint, dependency-injection container, environment settings, HTTP routers and Pydantic DTOs, background cache-cleanup worker, and packaging/migration configuration for `llm-service` (port `8003`). [services/llm/pyproject.toml:1-4] [services/llm/Dockerfile:33-35]
Package markers declare the top-level service, controller (HTTP) layer, and worker layer packages. [services/llm/src/llm_service/__init__.py:1-1] [services/llm/src/llm_service/api/__init__.py:1-1] [services/llm/src/llm_service/worker/__init__.py:1-1]

## 2. Responsibilities and behaviour
- `create_app` builds a `FastAPI` app titled `"LLM Service"` version `"1.0.0"`, attaches `app.state.container`, registers shared exception handlers, and mounts `health_router`, `router`, and `admin_router`. [services/llm/src/llm_service/main.py:44-60]
- On startup, the lifespan configures logging for `"llm"`; when `owns_container` is true, it calls `seed_defaults` and starts `cleanup_worker`, and on shutdown it calls `resolved_container.close()`. [services/llm/src/llm_service/main.py:32-42]
- `build_container` creates an async SQLAlchemy engine (`pool_pre_ping=True`, `connect_args={"timeout": 5}`), `FernetCipher`, `PostgresConfigRepository`, `RuntimeConfigStore`, `PostgresKeyValueStore`, `PostgresCircuitBreakerStore`, `AlertSink`, `build_default_provider_registry`, five use cases, and `CacheCleanupWorker`. [services/llm/src/llm_service/bootstrap.py:62-108]
- `check_ready` encrypts and decrypts the literal `"ready"` with `cipher` and runs `SELECT 1` on `engine.connect()`, returning `False` on mismatch or any exception. [services/llm/src/llm_service/bootstrap.py:110-119]
- `seed_defaults` runs `container.config_store.startup_seed()` when `container.engine is None`, otherwise delegates to `run_startup_seed`. [services/llm/src/llm_service/bootstrap.py:145-155]
- The `/v1/generate` route authenticates callers with `verify_internal_api_key`, resolves `X-Trace-Id` via `resolve_trace_id`, binds log context, invokes `generate_use_case.execute`, and returns `ApiResponse[GenerateData]` with `status=LlmStatus.SUCCESS`. [services/llm/src/llm_service/api/router.py:26-76]
- The `/v1/admin` routes (`/config`, `/provider-keys`, `/metrics`) authenticate with `verify_admin_api_key`, bind `trace_id` and `operator_id` log context, delegate to `admin_config_use_case`, `manage_keys_use_case`, or `metrics_use_case`, and return `ApiResponse` envelopes with `status=LlmStatus.SUCCESS`. [services/llm/src/llm_service/api/admin_router.py:26-26] [services/llm/src/llm_service/api/admin_router.py:46-173]
- The `/healthz` route returns `{"status": "ok"}` without auth. [services/llm/src/llm_service/api/health_router.py:13-16]
- The `/readyz` route calls `container.check_ready()` without auth and returns `200` `{"status": "ready"}` or `503` `{"status": "unavailable"}`. [services/llm/src/llm_service/api/health_router.py:19-26]
- `CacheCleanupWorker` schedules an `asyncio` task named `"llm-cache-cleanup"` that sleeps `interval_seconds` (default `900.0`) before each `run_cache_cleanup_once` call. [services/llm/src/llm_service/worker/runner.py:11-45]
- `run_cache_cleanup_once` calls `use_case.execute()`, logs `"cache_cleanup_completed"` with `deleted_count` on success, or catches `Exception`, logs `"cache_cleanup_failed"` with `error_type`, and returns `None`. [services/llm/src/llm_service/worker/tasks.py:10-27]
- The Docker image builds with `uv sync --frozen --package llm-service --no-dev` on `python:3.13-slim`, runs as `appuser`, exposes `8003`, executes `alembic upgrade head`, and starts `uvicorn --factory llm_service.main:app --host 0.0.0.0 --port 8003`. [services/llm/Dockerfile:1-35]
- Alembic config sets `script_location = alembic`, `prepend_sys_path = src`, and `version_path_separator = os`, logging `WARN` for root/`sqlalchemy.engine` and `INFO` for `alembic`. [services/llm/alembic.ini:1-28]

## 3. Public interface
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `create_app` | function | `(container: LlmContainer \| None = None, *, settings: LlmSettings \| None = None) -> FastAPI` | Builds FastAPI app, registers error handlers, attaches container, mounts routers, and wires lifespan | [services/llm/src/llm_service/main.py:21-60] |
| `app` | function | `() -> FastAPI` | Zero-arg ASGI factory calling `create_app()` for `uvicorn --factory llm_service.main:app` | [services/llm/src/llm_service/main.py:63-65] |
| `LlmSettings` | class | `BaseSettings` | Environment settings (`extra="ignore"`) for DB, keys, provider mode, alerts, log level, and port | [services/llm/src/llm_service/settings.py:8-29] |
| `LlmContainer` | dataclass | `@dataclass` | Holds wired settings, use cases, worker, registry, cipher, stores, alert sink, `check_ready`, `close`, and optional `engine` | [services/llm/src/llm_service/bootstrap.py:34-53] |
| `build_container` | function | `(settings: LlmSettings \| None = None, *, provider_registry: ProviderRegistry \| None = None) -> LlmContainer` | Constructs SQLAlchemy engine, adapters, use cases, worker, readiness probe, and close callback | [services/llm/src/llm_service/bootstrap.py:56-142] |
| `seed_defaults` | async function | `(container: LlmContainer) -> None` | Seeds config store only when `engine is None`, otherwise calls `run_startup_seed` | [services/llm/src/llm_service/bootstrap.py:145-155] |
| `resolve_trace_id` | function | `(header_trace_id: str \| None) -> str` | Returns stripped `header_trace_id` when non-blank, else `generate_id("trc_")` | [services/llm/src/llm_service/api/router.py:19-23] |
| `generate` | endpoint | `@router.post("/v1/generate")` | Internal-auth generation endpoint returning `ApiResponse[GenerateData]` | [services/llm/src/llm_service/api/router.py:26-76] |
| `get_admin_config` | endpoint | `@admin_router.get("/config")` | Admin-auth endpoint under `/v1/admin` returning `ApiResponse[AdminConfigResponse]` | [services/llm/src/llm_service/api/admin_router.py:26-26] [services/llm/src/llm_service/api/admin_router.py:46-62] |
| `patch_admin_config` | endpoint | `@admin_router.patch("/config")` | Admin-auth partial config update under `/v1/admin` returning `ApiResponse[AdminConfigResponse]` | [services/llm/src/llm_service/api/admin_router.py:26-26] [services/llm/src/llm_service/api/admin_router.py:65-105] |
| `upsert_provider_key` | endpoint | `@admin_router.put("/provider-keys")` | Admin-auth key add/rotate/disable under `/v1/admin` returning `ApiResponse[ProviderKeyMetadataResponse]` | [services/llm/src/llm_service/api/admin_router.py:26-26] [services/llm/src/llm_service/api/admin_router.py:108-140] |
| `get_admin_metrics` | endpoint | `@admin_router.get("/metrics")` | Admin-auth aggregate metrics under `/v1/admin` (`window_hours`: `1..720`, default `24`) returning `ApiResponse[LlmMetricsResponse]` | [services/llm/src/llm_service/api/admin_router.py:26-26] [services/llm/src/llm_service/api/admin_router.py:143-173] |
| `healthz` | endpoint | `@health_router.get("/healthz")` | Unauthenticated liveness probe returning `{"status": "ok"}` | [services/llm/src/llm_service/api/health_router.py:13-16] |
| `readyz` | endpoint | `@health_router.get("/readyz")` | Unauthenticated readiness probe returning `200` ready or `503` unavailable | [services/llm/src/llm_service/api/health_router.py:19-26] |
| `InputMessageDTO` | class | `BaseModel` | Chat message DTO (`role: MessageRole`, `content: str`, `extra="ignore"`) | [services/llm/src/llm_service/api/schemas.py:19-25] |
| `GenerateRequest` | class | `BaseModel` | Request body for `/v1/generate` (`extra="ignore"`) | [services/llm/src/llm_service/api/schemas.py:28-43] |
| `GenerateData` | class | `BaseModel` | Response `data` payload inside `GenerateEnvelope` (`extra="ignore"`) | [services/llm/src/llm_service/api/schemas.py:46-57] |
| `ProviderKeyUpsertRequest` | class | `BaseModel` | Request body for `PUT /v1/admin/provider-keys` (`extra="ignore"`) | [services/llm/src/llm_service/api/schemas.py:60-67] |
| `ProviderKeyMetadataResponse` | class | `BaseModel` | Masked key metadata (`provider_name`, `key_fingerprint`, `status`, `rotated_at`) | [services/llm/src/llm_service/api/schemas.py:70-78] |
| `AdminConfigPatchRequest` | class | `BaseModel` | Partial update body for `PATCH /v1/admin/config` (`extra="ignore"`) | [services/llm/src/llm_service/api/schemas.py:81-93] |
| `AdminConfigResponse` | class | `BaseModel` | Config, profiles, budgets, and masked provider keys view | [services/llm/src/llm_service/api/schemas.py:96-104] |
| `LlmMetricsResponse` | class | `BaseModel` | Aggregate metrics payload including latency percentiles, breakdowns, and circuit breakers | [services/llm/src/llm_service/api/schemas.py:107-121] |
| `DEFAULT_CLEANUP_INTERVAL_SECONDS` | const | `900.0` | Default interval (15 minutes) between cache cleanup runs | [services/llm/src/llm_service/worker/runner.py:11-11] |
| `CacheCleanupWorker` | class | `(use_case: CacheCleanupUseCase, *, interval_seconds: float = DEFAULT_CLEANUP_INTERVAL_SECONDS)` | Periodic background worker with `start()` and async `stop()` | [services/llm/src/llm_service/worker/runner.py:14-45] |
| `run_cache_cleanup_once` | async function | `(use_case: CacheCleanupUseCase) -> int \| None` | Executes one cleanup cycle and logs sanitized outcome | [services/llm/src/llm_service/worker/tasks.py:10-27] |

Internal helper: `_to_admin_config_response(snapshot: AdminConfigSnapshot) -> AdminConfigResponse` maps snapshot fields and key metadata into `AdminConfigResponse`. [services/llm/src/llm_service/api/admin_router.py:29-43]

## 4. Data and state
All HTTP schema DTOs configure `model_config = ConfigDict(extra="ignore")`. [services/llm/src/llm_service/api/schemas.py:22-110]
- `GenerateRequest` validates `variability` in `[0.0, 1.0]`, `max_output_length >= 1`, `custom_time_limit_sec >= 1`, `source_tag` `min_length=1` (default `"whatsapp"`), `execution_mode` default `ExecutionMode.LIVE`, `expected_output_format` default `ExpectedOutputFormat.PLAIN_TEXT`, and `allow_response_caching` default `False`. [services/llm/src/llm_service/api/schemas.py:33-43]
- `GenerateData` exposes `result_text`, `result_json`, `from_cache`, `input_tokens`, `output_tokens`, `estimated_cost_usd_micros`, and `latency_ms`. [services/llm/src/llm_service/api/schemas.py:51-57]
- `ProviderKeyUpsertRequest` accepts `provider_name: ProviderName`, `api_key: str | None = None`, and `status: ProviderKeyStatus`. [services/llm/src/llm_service/api/schemas.py:65-67]
- `AdminConfigPatchRequest` has all-optional fields: `global_enabled`, `offline_mode_enabled`, `disabled_providers`, `circuit_breaker_failure_threshold`, `circuit_breaker_cooldown_sec`, `task_profiles`, `budget_policies`, and `model_pricing_usd_per_1m_tokens`. [services/llm/src/llm_service/api/schemas.py:86-93]
- `AdminConfigResponse` returns `service_config`, `task_profiles`, `budget_policies`, and `provider_keys: list[ProviderKeyMetadataResponse]`. [services/llm/src/llm_service/api/schemas.py:101-104]
- `LlmMetricsResponse` returns `window_hours`, `total_calls`, `total_spend_usd_micros`, `cache_hit_rate`, `backup_failover_rate`, `latency_p50_ms`, `latency_p95_ms`, `by_task_type`, `by_status`, and `circuit_breakers`. [services/llm/src/llm_service/api/schemas.py:112-121]
- Process state on `app`: `app.state.container` holds the `resolved_container` instance used by all route handlers. [services/llm/src/llm_service/main.py:56-56]
- `CacheCleanupWorker._task` tracks the running `asyncio.Task[None] | None`; `start()` is a no-op if a task is already active, and `stop()` cancels, suppresses `asyncio.CancelledError`, awaits, and clears `_task`. [services/llm/src/llm_service/worker/runner.py:25-40]

## 5. Key flows

### Application startup & shutdown
1. `create_app` resolves the injected `container` or calls `build_container(settings)` and sets `owns_container = container is None`. [services/llm/src/llm_service/main.py:27-30]
2. `lifespan` calls `configure_logging("llm")`. [services/llm/src/llm_service/main.py:34-34]
3. If `owns_container` is true, `lifespan` awaits `seed_defaults(resolved_container)` and calls `resolved_container.cleanup_worker.start()`. [services/llm/src/llm_service/main.py:35-37]
4. On exit, if `owns_container` is true, `finally` awaits `resolved_container.close()`, which stops `cleanup_worker` and disposes `engine`. [services/llm/src/llm_service/main.py:40-42] [services/llm/src/llm_service/bootstrap.py:121-123]

### Generation request (`POST /v1/generate`)
1. FastAPI validates `GenerateRequest`, checks `verify_internal_api_key`, and reads optional `X-Trace-Id` and `X-Turn-Id` headers. [services/llm/src/llm_service/api/router.py:26-33]
2. `trace_id` is resolved via `resolve_trace_id(x_trace_id)` and `turn_id` is stripped or set to `None`. [services/llm/src/llm_service/api/router.py:35-36]
3. `bind_log_context` binds `trace_id`, `turn_id`, and `caller_service` while building `GenerateCommand` and awaiting `container.generate_use_case.execute(command)`. [services/llm/src/llm_service/api/router.py:37-62]
4. Returns `ApiResponse[GenerateData]` with `status=LlmStatus.SUCCESS`, `error=None`, and `trace_id=trace_id`. [services/llm/src/llm_service/api/router.py:63-76]

### Admin key rotation (`PUT /v1/admin/provider-keys`)
1. FastAPI validates `ProviderKeyUpsertRequest` and `verify_admin_api_key`. [services/llm/src/llm_service/api/admin_router.py:108-117]
2. Binds `trace_id` and `operator_id` log context and calls `container.manage_keys_use_case.upsert_key(UpsertProviderKeyCommand(...))`. [services/llm/src/llm_service/api/admin_router.py:119-129]
3. Returns `ApiResponse[ProviderKeyMetadataResponse]` containing `provider_name`, `key_fingerprint`, `status`, and `rotated_at` (never plaintext key). [services/llm/src/llm_service/api/admin_router.py:130-140]

### Background cache cleanup
1. `CacheCleanupWorker._loop` loops forever: sleeps `self._interval_seconds` then awaits `run_cache_cleanup_once(self._use_case)`. [services/llm/src/llm_service/worker/runner.py:42-45]
2. `run_cache_cleanup_once` awaits `use_case.execute()`, returning the deleted count on success or `None` after logging `error_type` on failure. [services/llm/src/llm_service/worker/tasks.py:13-27]

## 6. Dependencies
- Internal (`libs/shared`): `shared.alerts`, `shared.auth`, `shared.config_store`, `shared.envelope`, `shared.errors`, `shared.ids`, `shared.kv_store`, `shared.logging`. [services/llm/src/llm_service/bootstrap.py:8-10] [services/llm/src/llm_service/api/router.py:6-9] [services/llm/src/llm_service/api/admin_router.py:6-8] [services/llm/src/llm_service/main.py:10-11] [services/llm/src/llm_service/worker/tasks.py:5-5]
- Internal (`llm_service`): `adapters.crypto.fernet_cipher`, `adapters.db.circuit_breaker_store`, `adapters.db.seed`, `adapters.db.uow`, `application.*` use cases and DTOs, `domain.entities`, `domain.rules`, and `ports.*`. [services/llm/src/llm_service/bootstrap.py:14-29] [services/llm/src/llm_service/api/router.py:12-14] [services/llm/src/llm_service/api/admin_router.py:18-24] [services/llm/src/llm_service/api/schemas.py:10-16] [services/llm/src/llm_service/worker/tasks.py:7-7]
- External (declared in `pyproject.toml`): `alembic>=1.14`, `cryptography>=44.0`, `jsonschema>=4.23`, `pydantic-settings>=2.7`, `shared` (workspace), `uvicorn>=0.34`, Python `>=3.13,<3.14`. [services/llm/pyproject.toml:5-16]
- External (imported in shard code): `fastapi`, `pydantic`, `pydantic_settings`, `sqlalchemy`, `asyncio`, `contextlib`, `dataclass`, `datetime`, `typing`. [services/llm/src/llm_service/main.py:8-9] [services/llm/src/llm_service/api/schemas.py:5-8] [services/llm/src/llm_service/settings.py:5-5] [services/llm/src/llm_service/bootstrap.py:6-12] [services/llm/src/llm_service/worker/runner.py:5-6]

## 7. Configuration
`LlmSettings` reads environment variables with `SettingsConfigDict(extra="ignore")`: [services/llm/src/llm_service/settings.py:15-29]
- `database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5433/db_llm"` [services/llm/src/llm_service/settings.py:17-17]
- `internal_api_key: str = ""` (docstring notes `INTERNAL_API_KEY` is read directly from `os.environ` by `shared.auth`) [services/llm/src/llm_service/settings.py:11-12] [services/llm/src/llm_service/settings.py:18-18]
- `admin_api_key: str = ""` (docstring notes `ADMIN_API_KEY` is read directly from `os.environ` by `shared.auth`) [services/llm/src/llm_service/settings.py:11-12] [services/llm/src/llm_service/settings.py:19-19]
- `llm_key_encryption_key: str = ""` [services/llm/src/llm_service/settings.py:20-20]
- `anthropic_api_key`, `openai_api_key`, `gemini_api_key`, `groq_api_key`, `cerebras_api_key`: all default `""` [services/llm/src/llm_service/settings.py:21-25]
- `llm_provider_mode: str = "real"` [services/llm/src/llm_service/settings.py:26-26]
- `alert_webhook_url: str = ""` [services/llm/src/llm_service/settings.py:27-27]
- `log_level: str = "INFO"` (docstring notes reserved for future log-level wiring) [services/llm/src/llm_service/settings.py:12-12] [services/llm/src/llm_service/settings.py:28-28]
- `port: int = 8003` (Dockerfile passes `--port 8003` directly to `uvicorn`) [services/llm/src/llm_service/settings.py:29-29] [services/llm/Dockerfile:35-35]
- `services/llm/README.md` also documents `POSTGRES_USER`, `POSTGRES_PASSWORD`, `LLM_PORT`, and `LLM_TEST_DATABASE_URL` for Compose and tests. [services/llm/README.md:41-56]

## 8. Errors and edge cases handled
- `create_app` registers `register_exception_handlers(app)` and maps `RequestValidationError` to `make_validation_error_handler(LlmStatus.INVALID_INPUT)`. [services/llm/src/llm_service/main.py:50-54]
- `check_ready` returns `False` on cipher round-trip mismatch or any exception raised by cipher or `SELECT 1`. [services/llm/src/llm_service/bootstrap.py:110-119]
- `readyz` translates `False` from `check_ready()` into HTTP `503` `{"status": "unavailable"}`. [services/llm/src/llm_service/api/health_router.py:23-25]
- `get_admin_metrics` enforces query bounds `window_hours: int = Query(default=24, ge=1, le=720)`. [services/llm/src/llm_service/api/admin_router.py:148-148]
- `CacheCleanupWorker.stop` suppresses `asyncio.CancelledError` after cancelling the background task. [services/llm/src/llm_service/worker/runner.py:37-40]
- `run_cache_cleanup_once` catches `Exception`, logs only `error_type=type(exc).__name__`, and returns `None` instead of crashing the loop. [services/llm/src/llm_service/worker/tasks.py:21-27]

## 9. Tests
- `services/llm/tests/contract/test_generate_and_health_contract.py`: `test_1_3a_14_generate_success_envelope_zero_leak_and_extra_ignore` [services/llm/tests/contract/test_generate_and_health_contract.py:31-31], `test_1_3a_15_generate_auth_validation_refusal_and_formatting_errors` [services/llm/tests/contract/test_generate_and_health_contract.py:86-86], `test_1_3a_16_unauthenticated_healthz_and_readyz` [services/llm/tests/contract/test_generate_and_health_contract.py:208-208].
- `services/llm/tests/contract/test_admin_and_resilience_contract.py`: `test_1_3b_13_generate_budget_disabled_all_failed_and_cache_contract` [services/llm/tests/contract/test_admin_and_resilience_contract.py:51-51], `test_1_3b_14_admin_endpoints_auth_and_masked_config_envelope` [services/llm/tests/contract/test_admin_and_resilience_contract.py:199-199], `test_1_3b_15_admin_key_rotation_404_disable_and_live_kill_switch_patch` [services/llm/tests/contract/test_admin_and_resilience_contract.py:265-265], `test_1_3b_16_admin_metrics_envelope_and_window_validation` [services/llm/tests/contract/test_admin_and_resilience_contract.py:352-352].
- `services/llm/tests/contract/test_fix1_contract_and_validation.py`: `test_1_4_fix1_4_openapi_and_spec_align_operator_id_and_metrics_breakdowns` [services/llm/tests/contract/test_fix1_contract_and_validation.py:37-37], `test_1_4_fix1_5_generate_rejects_empty_or_whitespace_source_tag` [services/llm/tests/contract/test_fix1_contract_and_validation.py:81-81], `test_1_4_fix1_6_admin_config_patch_rejects_invalid_numeric_bounds_and_types` [services/llm/tests/contract/test_fix1_contract_and_validation.py:113-113].
- `services/llm/tests/unit/test_admin_config_and_cleanup_worker.py`: `test_1_3b_12_cache_cleanup_use_case_and_worker_error_handling` [services/llm/tests/unit/test_admin_config_and_cleanup_worker.py:93-93].
- `services/llm/tests/integration/test_resilience_cache_and_docker_integration.py`: `test_1_3b_19_postgres_24h_cache_restart_cleanup_and_admin_metrics` [services/llm/tests/integration/test_resilience_cache_and_docker_integration.py:250-250], `test_1_3b_20_docker_compose_and_dockerfile_wiring` [services/llm/tests/integration/test_resilience_cache_and_docker_integration.py:402-402].

## 10. Unknowns and gaps
- NOT_IN_CODE: no CORS middleware, rate limiting, throttling, or retry/backoff loops in `main.py`, `api/`, or `worker/`. searched: `grep.py "CORS|cors|rate|throttle|retry|backoff" --path services/llm/src/llm_service/api`, `--path services/llm/src/llm_service/worker`, `--path services/llm/src/llm_service/main.py` (only `cache_hit_rate` / `backup_failover_rate` and `generate` matched).
- UNKNOWN: exact behaviour of `shared.auth` (`verify_internal_api_key`, `verify_admin_api_key`), `shared.errors`, `shared.config_store`, `shared.kv_store`, `shared.alerts`, and downstream `llm_service` use cases — documented in their own shards.
- UNKNOWN: runtime wiring of `LlmSettings.log_level` and `LlmSettings.port` — docstrings/README note `log_level` is reserved and `Dockerfile` hardcodes `--port 8003`. [services/llm/src/llm_service/settings.py:12-12] [services/llm/Dockerfile:35-35]
- UNKNOWN: `services/llm/README.md` lines 101-120 were not read for this shard doc.
