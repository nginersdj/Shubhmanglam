---
doc: modules/voice-speech-entry
title: Voice & Speech Service — Entry, API, and Cleanup Worker
kind: module
covers:
  - services/voice-speech/*
  - services/voice-speech/src/*/*.py
  - services/voice-speech/src/*/api/**
  - services/voice-speech/src/*/worker/**
verified: true
---

# Voice & Speech Service — Entry, API, and Cleanup Worker

## 1. Purpose
This shard implements the FastAPI application factory, dependency composition root, typed environment settings, HTTP API layer (health, STT/TTS, and admin routes), daily retention cleanup background worker, and packaging/deployment files for `voice-speech` (`Voice & Speech Service (STT & TTS) for Shubhmanglam v1`). [services/voice-speech/pyproject.toml:1-4]

Package marker modules exist for the root package, API layer, and worker layer with module docstrings only. [services/voice-speech/src/voice_speech/__init__.py:1-1]

## 2. Responsibilities and behaviour
- The module defines the `voice-speech` package (`0.1.0`, `requires-python = ">=3.13,<3.14"`) depending on `alembic>=1.14`, `pydantic-settings>=2.7`, `shared` (workspace), and `uvicorn>=0.34`. [services/voice-speech/pyproject.toml:1-14]
- The container build uses a multi-stage `python:3.13-slim` image, runs `uv sync --frozen --package voice-speech --no-dev`, installs `ffmpeg`, runs as `appuser`, exposes port `8002`, and starts via `alembic upgrade head` followed by `exec uvicorn --factory voice_speech.main:create_app --host 0.0.0.0 --port 8002`. [services/voice-speech/Dockerfile:1-38]
- Alembic is configured with `script_location = alembic`, `prepend_sys_path = src`, `version_path_separator = os`, `root`/`sqlalchemy` loggers at `WARN`, and `alembic` logger at `INFO`. [services/voice-speech/alembic.ini:1-27]
- `create_app` builds or accepts a `VoiceSpeechContainer`, wires use cases via `build_use_cases`, registers exception handlers, attaches `container` and the five use cases to `app.state`, and includes `health_router`, `router`, and `admin_router`. [services/voice-speech/src/voice_speech/main.py:26-72]
- During FastAPI lifespan startup, `configure_logging` runs with `resolved_container.settings.service_name`, `seed_startup_defaults` executes, and `cleanup_runner.start()` is called only when `owns_container` is true and `cleanup_runner` is not `None`. [services/voice-speech/src/voice_speech/main.py:38-43]
- During FastAPI lifespan shutdown, `close_callback()` is awaited only when `owns_container` is true and `close_callback` is not `None`. [services/voice-speech/src/voice_speech/main.py:44-48]
- `build_container` creates the async SQLAlchemy engine and `async_sessionmaker` (`expire_on_commit=False`), initializes `PostgresConfigRepository` and `RuntimeConfigStore` with `DEFAULT_VOICE_CONFIG`, wires `HttpMediaStorageClient`, `HttpLlmClient`, `FfmpegAudioProcessor`, `ProviderRegistry.from_settings`, `build_alert_sink`, `SystemClock`, and `DailyCleanupRunner` unless overrides are passed. [services/voice-speech/src/voice_speech/bootstrap.py:68-136]
- `seed_startup_defaults` calls `container.config_store.startup_seed()` and inserts `DEFAULT_PANDIT_JI_PERSONA` if `uow.personas.get_default()` returns `None`. [services/voice-speech/src/voice_speech/bootstrap.py:203-209]
- Health routes expose `/healthz` returning `{"status": "ok"}` and `/readyz` returning HTTP `200` with `{"status": "ready"}` when `db_health_check()` is truthy or `503` with `{"status": "unavailable"}` otherwise. [services/voice-speech/src/voice_speech/api/health_router.py:11-24]
- Under prefix `/v1`, the `/stt` and `/tts` POST endpoints require `verify_internal_api_key`, propagate `X-Trace-Id` or mint a `trc_` ID via `resolve_trace_id`, delegate to `transcribe_voice_use_case` / `generate_voice_use_case`, and return `ApiResponse[SttData]` / `ApiResponse[TtsData]`. [services/voice-speech/src/voice_speech/api/router.py:15-94]
- Admin routes under prefix `/v1/admin` require `verify_admin_api_key`, resolve `X-Trace-Id`, and expose GET/PATCH `/config`, GET/PUT `/personas`, and GET `/metrics`. [services/voice-speech/src/voice_speech/api/admin_router.py:24-145]
- The PATCH `/config` handler dumps `VoiceConfigPatch` with `exclude_none=True` and passes `operator_id` from `verify_admin_api_key` to `manage_config_use_case.patch_config`. [services/voice-speech/src/voice_speech/api/admin_router.py:60-77]
- The PUT `/personas` handler strips `persona_id` and `display_name`, converts `speaking_pace` to `Decimal(str(round(body.speaking_pace, 2)))`, sets `updated_by=operator_id`, and calls `manage_personas_use_case.upsert_persona`. [services/voice-speech/src/voice_speech/api/admin_router.py:98-127]
- `DailyCleanupRunner` schedules `_cleanup_loop` to sleep until the next `02:30` Asia/Kolkata occurrence and run `run_daily_cleanup(engine)`. [services/voice-speech/src/voice_speech/worker/runner.py:16-62]
- `run_daily_cleanup` executes three `delete` statements inside a single `engine.begin()` transaction: expired `SttTranscriptCacheModel` rows (`expires_at <= ref_now`), `VoiceUsageLogModel` rows older than `90` days (`created_at < usage_cutoff`), and `DailyVoiceCounterModel` rows older than `365` days (`ist_date < counter_cutoff`). [services/voice-speech/src/voice_speech/worker/tasks.py:19-56]
- The service README documents service scope, environment variables, migration commands, local `uvicorn` and Docker Compose run commands, and test/lint commands. [services/voice-speech/README.md:1-120]

## 3. Public interface
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `VoiceSpeechSettings` | class | `(BaseSettings)` | Typed environment settings with defaults (`extra="ignore"`). | [services/voice-speech/src/voice_speech/settings.py:10-33] |
| `create_app` | function | `(container: VoiceSpeechContainer \| None = None, *, settings: VoiceSpeechSettings \| None = None) -> FastAPI` | FastAPI factory wiring lifespan, exception handlers, state, and routers. | [services/voice-speech/src/voice_speech/main.py:26-72] |
| `VoiceSpeechContainer` | class | `@dataclass` | Dependency container holding settings, UoW factory, clients, registry, alert sink, clock, DB check, cleanup runner, and close callback. | [services/voice-speech/src/voice_speech/bootstrap.py:38-54] |
| `VoiceUseCases` | class | `@dataclass(frozen=True)` | Frozen bundle of the five application use cases. | [services/voice-speech/src/voice_speech/bootstrap.py:57-65] |
| `build_container` | function | `(settings: VoiceSpeechSettings \| None = None, *, media_client=..., llm_client=..., audio_processor=..., provider_registry=..., alert_sink=..., clock=...) -> VoiceSpeechContainer` | Builds engine, session factory, config store, default adapters, cleanup runner, and `_close` callback. | [services/voice-speech/src/voice_speech/bootstrap.py:68-163] |
| `build_use_cases` | function | `(container: VoiceSpeechContainer) -> VoiceUseCases` | Instantiates `TranscribeVoiceUseCase`, `GenerateVoiceUseCase`, `ManageConfigUseCase`, `ManagePersonasUseCase`, and `GetMetricsUseCase`. | [services/voice-speech/src/voice_speech/bootstrap.py:166-200] |
| `seed_startup_defaults` | async function | `(container: VoiceSpeechContainer) -> None` | Seeds `service_config` and inserts `DEFAULT_PANDIT_JI_PERSONA` if no default persona exists. | [services/voice-speech/src/voice_speech/bootstrap.py:203-209] |
| `healthz` | endpoint | `@health_router.get("/healthz") -> dict[str, str]` | Liveness probe returning `{"status": "ok"}`. | [services/voice-speech/src/voice_speech/api/health_router.py:11-14] |
| `readyz` | endpoint | `@health_router.get("/readyz") -> JSONResponse` | Readiness probe returning `200`/`503` based on `db_health_check()`. | [services/voice-speech/src/voice_speech/api/health_router.py:17-24] |
| `resolve_trace_id` | function | `(header_value: str \| None) -> str` | Returns stripped `header_value` if non-empty, else `generate_id("trc_")`. | [services/voice-speech/src/voice_speech/api/router.py:18-22] |
| `transcribe_voice` | endpoint | `@router.post("/stt") -> ApiResponse[SttData]` | Internal-auth endpoint delegating to `TranscribeVoiceUseCase`. | [services/voice-speech/src/voice_speech/api/router.py:25-56] |
| `generate_voice` | endpoint | `@router.post("/tts") -> ApiResponse[TtsData]` | Internal-auth endpoint delegating to `GenerateVoiceUseCase`. | [services/voice-speech/src/voice_speech/api/router.py:59-94] |
| `get_admin_config` | endpoint | `@admin_router.get("/config") -> ApiResponse[dict[str, Any]]` | Admin-auth endpoint returning current non-secret runtime config. | [services/voice-speech/src/voice_speech/api/admin_router.py:42-57] |
| `patch_admin_config` | endpoint | `@admin_router.patch("/config") -> ApiResponse[dict[str, Any]]` | Admin-auth endpoint patching runtime config with `exclude_none=True`. | [services/voice-speech/src/voice_speech/api/admin_router.py:60-77] |
| `list_admin_personas` | endpoint | `@admin_router.get("/personas") -> ApiResponse[list[PersonaProfileInput]]` | Admin-auth endpoint listing all persona profiles. | [services/voice-speech/src/voice_speech/api/admin_router.py:80-95] |
| `upsert_admin_persona` | endpoint | `@admin_router.put("/personas") -> ApiResponse[PersonaProfileInput]` | Admin-auth endpoint creating/updating a persona profile. | [services/voice-speech/src/voice_speech/api/admin_router.py:98-127] |
| `get_admin_metrics` | endpoint | `@admin_router.get("/metrics") -> ApiResponse[VoiceMetricsData]` | Admin-auth endpoint returning usage, budgets, cost, and provider health. | [services/voice-speech/src/voice_speech/api/admin_router.py:130-145] |
| `SttRequest` | class | `(BaseModel)` | Request DTO for STT endpoint (`extra="ignore"`). | [services/voice-speech/src/voice_speech/api/schemas.py:10-26] |
| `SttData` | class | `(BaseModel)` | Response DTO for `SttEnvelope` (`extra="ignore"`). | [services/voice-speech/src/voice_speech/api/schemas.py:29-39] |
| `TtsRequest` | class | `(BaseModel)` | Request DTO for TTS endpoint (`extra="ignore"`). | [services/voice-speech/src/voice_speech/api/schemas.py:42-71] |
| `TtsData` | class | `(BaseModel)` | Response DTO for `TtsEnvelope` (`extra="ignore"`). | [services/voice-speech/src/voice_speech/api/schemas.py:74-83] |
| `VoiceConfigPatch` | class | `(BaseModel)` | Patch DTO for `PATCH /v1/admin/config` (`extra="forbid"`). | [services/voice-speech/src/voice_speech/api/schemas.py:86-121] |
| `PersonaProfileInput` | class | `(BaseModel)` | Input/output DTO for `/v1/admin/personas` (`extra="ignore"`). | [services/voice-speech/src/voice_speech/api/schemas.py:124-138] |
| `ProviderHealthItem` | class | `(BaseModel)` | Provider health entry DTO inside `VoiceMetricsData`. | [services/voice-speech/src/voice_speech/api/schemas.py:141-150] |
| `VoiceMetricsData` | class | `(BaseModel)` | Response DTO for `VoiceMetricsEnvelope`. | [services/voice-speech/src/voice_speech/api/schemas.py:153-168] |
| `seconds_until_next_cleanup` | function | `(now: datetime \| None = None) -> float` | Seconds from `now` until next `02:30` Asia/Kolkata, minimum `1.0`. | [services/voice-speech/src/voice_speech/worker/runner.py:21-29] |
| `DailyCleanupRunner` | class | `(engine: AsyncEngine)` | Manages `start()` / `stop()` lifecycle of the daily cleanup `asyncio.Task`. | [services/voice-speech/src/voice_speech/worker/runner.py:49-70] |
| `run_daily_cleanup` | async function | `(engine: AsyncEngine, *, now: datetime \| None = None) -> dict[str, int]` | Deletes expired cache rows, `>90d` usage logs, and `>365d` daily counters. | [services/voice-speech/src/voice_speech/worker/tasks.py:23-56] |

Internal helpers skipped as private: `_persona_to_dto` [services/voice-speech/src/voice_speech/api/admin_router.py:27-39], `_cleanup_loop` [services/voice-speech/src/voice_speech/worker/runner.py:32-46]. Package marker modules contain docstrings only: [services/voice-speech/src/voice_speech/api/__init__.py:1-1], [services/voice-speech/src/voice_speech/worker/__init__.py:1-1].

## 4. Data and state
- `SttRequest` fields: `audio_media_id: str` (non-empty after strip), `language_hint: str | None = None`, `turn_id: str | None = None`, `part_index: int | None = None`. [services/voice-speech/src/voice_speech/api/schemas.py:15-26]
- `SttData` fields: `transcript: str`, `detected_language: str | None = None`, `audio_duration_sec: float | None = None`, `from_cache: bool`, `turn_id: str | None = None`, `part_index: int | None = None`. [services/voice-speech/src/voice_speech/api/schemas.py:34-39]
- `TtsRequest` fields: `text: str` (non-empty after strip), `language: str = "hinglish"`, `persona_profile_id: str | None = None`, `priority: str = "free"` (must be `'paid'` or `'free'`), `extended_mode: bool = False`, `include_final_script: bool = False`, `protected_terms: list[str] = []`, `turn_id: str | None = None`, `part_index: int | None = None`. [services/voice-speech/src/voice_speech/api/schemas.py:47-71]
- `TtsData` fields: `audio_media_id: str | None = None`, `audio_duration_sec: float | None = None`, `final_spoken_script: str | None = None`, `turn_id: str | None = None`, `part_index: int | None = None`. [services/voice-speech/src/voice_speech/api/schemas.py:79-83]
- `VoiceConfigPatch` (`extra="forbid"`) validates 20 optional runtime config fields with bounds including `stt_retry_window_sec >= 10`, `tts_retry_window_sec >= 10`, `provider_failure_threshold >= 1`, `provider_cooldown_sec >= 5`, `min_length=1` for `stt_provider_order`/`tts_provider_order`/`supported_languages`, `stt_max_file_bytes >= 1024`, `>= 1` for duration/char caps, `>= 0` for daily caps, `0 <= tts_paid_reserve_pct <= 100`, and non-negative values in `provider_pricing_usd_micros`. [services/voice-speech/src/voice_speech/api/schemas.py:89-121]
- `PersonaProfileInput` fields: `persona_id` (`min_length=1`), `display_name` (`min_length=1`), `is_default: bool = False`, `is_active: bool = True`, `tone_description: str`, `speaking_pace: float` (`default=0.85, ge=0.5, le=2.0`), `pronunciation_dict_json`, `pause_timings_json`, `language_rules_json`, `provider_voice_map_json`. [services/voice-speech/src/voice_speech/api/schemas.py:129-138]
- `VoiceMetricsData` fields: `ist_date`, `stt_seconds_used`, `stt_seconds_remaining`, `tts_chars_used_total`, `tts_chars_used_paid`, `tts_chars_used_free`, `tts_free_remaining`, `tts_total_remaining`, `estimated_cost_usd_micros`, `stt_cache_hit_rate`, and `provider_health: list[ProviderHealthItem]`. [services/voice-speech/src/voice_speech/api/schemas.py:146-168]
- `app.state` stores `container`, `transcribe_voice_use_case`, `generate_voice_use_case`, `manage_config_use_case`, `manage_personas_use_case`, and `get_metrics_use_case`. [services/voice-speech/src/voice_speech/main.py:62-67]
- `run_daily_cleanup` returns `{"stt_cache_deleted": int, "usage_logs_deleted": int, "daily_counters_deleted": int}` and logs `"voice_daily_cleanup_completed"`. [services/voice-speech/src/voice_speech/worker/tasks.py:50-56]

## 5. Key flows
### Startup and shutdown lifecycle
1. `create_app` resolves the container via `build_container(settings)` when none is supplied (`owns_container = container is None`). [services/voice-speech/src/voice_speech/main.py:32-35]
2. `build_use_cases` wires all five application use cases from the container. [services/voice-speech/src/voice_speech/main.py:36-36]
3. Lifespan configures logging, awaits `seed_startup_defaults`, and starts `cleanup_runner` if `owns_container`. [services/voice-speech/src/voice_speech/main.py:40-43]
4. On shutdown, `_close()` stops `cleanup_runner`, closes `owned_provider_http_client`, `owned_llm_http_client`, and `owned_media_http_client` when non-`None`, and calls `engine.dispose()`. [services/voice-speech/src/voice_speech/bootstrap.py:140-148]

### STT / TTS request flow
1. FastAPI validates caller auth via `verify_internal_api_key` and request body via `SttRequest` / `TtsRequest`. [services/voice-speech/src/voice_speech/api/router.py:25-65]
2. `resolve_trace_id` keeps a non-blank `X-Trace-Id` header or generates `trc_*`. [services/voice-speech/src/voice_speech/api/router.py:18-22]
3. The handler constructs `TranscribeVoiceCommand` / `GenerateVoiceCommand` and awaits `use_case.execute(...)`. [services/voice-speech/src/voice_speech/api/router.py:34-82]
4. The response is wrapped in `ApiResponse` with `status=result.status.value`, `error=None`, and `trace_id`. [services/voice-speech/src/voice_speech/api/router.py:44-94]

### Daily retention cleanup loop
1. `DailyCleanupRunner.start()` clears `_stop_event` and creates an `asyncio.Task` running `_cleanup_loop`. [services/voice-speech/src/voice_speech/worker/runner.py:57-62]
2. `_cleanup_loop` computes `wait_sec = seconds_until_next_cleanup()` and waits on `stop_event.wait()` with `timeout=wait_sec`, returning early if signalled before timeout. [services/voice-speech/src/voice_speech/worker/runner.py:33-37]
3. On timeout, `run_daily_cleanup(engine)` deletes expired cache rows, `>90d` usage logs, and `>365d` daily counters in one transaction. [services/voice-speech/src/voice_speech/worker/tasks.py:33-48]
4. `CancelledError` propagates out of `_cleanup_loop`; any other `Exception` is caught and logged as `"voice_daily_cleanup_failed"` with `error_type`. [services/voice-speech/src/voice_speech/worker/runner.py:40-46]

## 6. Dependencies
- Internal (`libs/shared`) in app factory: `shared.errors` (`make_validation_error_handler`, `register_exception_handlers`) and `shared.logging` (`configure_logging`). [services/voice-speech/src/voice_speech/main.py:10-11]
- Internal (`libs/shared`) in composition root: `shared.alerts` (`AlertSink`, `build_alert_sink`) and `shared.config_store` (`PostgresConfigRepository`, `RuntimeConfigStore`). [services/voice-speech/src/voice_speech/bootstrap.py:10-11]
- Internal (`libs/shared`) in voice router: `shared.auth` (`verify_internal_api_key`), `shared.envelope` (`ApiResponse`), and `shared.ids` (`generate_id`). [services/voice-speech/src/voice_speech/api/router.py:6-8]
- Internal (`libs/shared`) in admin router: `shared.auth` (`verify_admin_api_key`) and `shared.envelope` (`ApiResponse`). [services/voice-speech/src/voice_speech/api/admin_router.py:9-10]
- Internal (`libs/shared`) in worker: `shared.logging` (`get_logger`). [services/voice-speech/src/voice_speech/worker/runner.py:10-10]
- Internal (`voice_speech`) in composition root: `adapters.clients.llm_client.HttpLlmClient`, `adapters.clients.media_storage_client.HttpMediaStorageClient`, `adapters.clock.SystemClock`, `adapters.db.uow`, `adapters.providers.audio_processor.FfmpegAudioProcessor`, `adapters.providers.registry.ProviderRegistry`, all five use cases in `application/`, `domain.entities`, and `ports.*`. [services/voice-speech/src/voice_speech/bootstrap.py:14-35]
- Internal (`voice_speech`) in cleanup task: `DailyVoiceCounterModel`, `SttTranscriptCacheModel`, and `VoiceUsageLogModel` from `voice_speech.adapters.db.models`. [services/voice-speech/src/voice_speech/worker/tasks.py:11-15]
- Internal (`voice_speech`) in app factory: `VoiceStatus` from `voice_speech.domain.state_machine`. [services/voice-speech/src/voice_speech/main.py:22-22]
- External imports in composition root: `httpx` and `sqlalchemy.ext.asyncio`. [services/voice-speech/src/voice_speech/bootstrap.py:9-12]
- External imports in app factory: `fastapi`. [services/voice-speech/src/voice_speech/main.py:8-9]
- External imports in schemas: `pydantic`. [services/voice-speech/src/voice_speech/api/schemas.py:7-7]
- External runtime packages declared in manifest: `alembic`, `pydantic-settings`, and `uvicorn`. [services/voice-speech/pyproject.toml:6-11]
- External stdlib modules in worker: `asyncio`, `zoneinfo`. [services/voice-speech/src/voice_speech/worker/runner.py:5-8]

## 7. Configuration
`VoiceSpeechSettings` reads environment variables with `env_prefix=""` and `extra="ignore"`: [services/voice-speech/src/voice_speech/settings.py:13-33]
- `service_name: str = "voice-speech"` [services/voice-speech/src/voice_speech/settings.py:15-15]
- `port: int = 8002` [services/voice-speech/src/voice_speech/settings.py:16-16]
- `database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5433/db_voice"` [services/voice-speech/src/voice_speech/settings.py:17-17]
- `internal_api_key: str = ""` and `admin_api_key: str = ""` [services/voice-speech/src/voice_speech/settings.py:18-19]
- `media_storage_base_url: str = "http://media-storage:8007"` and `llm_base_url: str = "http://llm:8003"` [services/voice-speech/src/voice_speech/settings.py:20-21]
- `alert_webhook_url: str = ""` [services/voice-speech/src/voice_speech/settings.py:22-22]
- `navana_mode: Literal["real", "fake"] = "real"`, `navana_base_url: str = "https://tts.navana.ai"`, `navana_stt_base_url: str = "https://stt.navana.ai"`, `navana_tts_base_url: str = "https://tts.navana.ai"`, `navana_stt_model` (default "hi-banking-v2-8khz"), `navana_api_key: str = ""` [services/voice-speech/src/voice_speech/settings.py:23-28]
- `bolna_mode: Literal["real", "fake"] = "real"`, `bolna_base_url: str = "https://api.bolna.ai"`, `bolna_api_key: str = ""` [services/voice-speech/src/voice_speech/settings.py:29-31]
- `local_voice_mode: Literal["real", "fake"] = "fake"`, `local_voice_base_url: str = ""` [services/voice-speech/src/voice_speech/settings.py:32-33]

## 8. Errors and edge cases handled
- `RequestValidationError` is handled by `make_validation_error_handler(VoiceStatus.INVALID_INPUT)` alongside `register_exception_handlers(app)`. [services/voice-speech/src/voice_speech/main.py:56-60]
- `_validate_audio_media_id` and `_validate_text` strip whitespace and raise `ValueError` if empty. [services/voice-speech/src/voice_speech/api/schemas.py:20-63]
- `_validate_priority` normalizes case/whitespace and rejects values outside `("paid", "free")`. [services/voice-speech/src/voice_speech/api/schemas.py:65-71]
- `VoiceConfigPatch` forbids unknown fields (`extra="forbid"`) and raises `ValueError` for any negative value in `provider_pricing_usd_micros`. [services/voice-speech/src/voice_speech/api/schemas.py:89-121]
- `readyz` returns HTTP `503` with `{"status": "unavailable"}` when `db_health_check()` returns false. [services/voice-speech/src/voice_speech/api/health_router.py:21-24]
- `seconds_until_next_cleanup` advances `target` by one day when `02:30` IST has already passed (`target <= ref`) and clamps the return value with `max(1.0, ...)`. [services/voice-speech/src/voice_speech/worker/runner.py:27-29]
- `_cleanup_loop` catches non-`CancelledError` exceptions and logs `"voice_daily_cleanup_failed"` so the scheduler loop continues. [services/voice-speech/src/voice_speech/worker/runner.py:40-46]
- `DailyCleanupRunner.stop()` sets `_stop_event`, cancels `_task`, suppresses `asyncio.CancelledError`, and resets `_task = None`. [services/voice-speech/src/voice_speech/worker/runner.py:64-70]

## 9. Tests
- Contract tests `test_2_3c_13_admin_auth_headers_bounds_and_envelopes` and `test_2_3c_17_dockerfile_compose_and_health_contract` cover admin routes, auth, bounds, Dockerfile/compose, and `/healthz` + `/readyz`. [services/voice-speech/tests/contract/test_admin_and_deploy_contract.py:33-172]
- Contract tests `test_2_3a_10_stt_auth_validation_and_extra_ignore` and `test_2_3a_11_stt_envelope_matches_openapi_voice_status_schema` cover `/v1/stt` auth, validation, ignoring extra fields, and OpenAPI envelopes. [services/voice-speech/tests/contract/test_stt_contract.py:33-94]
- Contract test `test_2_3b_13_tts_auth_validation_extra_ignore_and_openapi` covers TTS auth, validation, ignoring extra fields, and OpenAPI envelopes. [services/voice-speech/tests/contract/test_tts_contract.py:33-33]
- Integration test `test_2_3a_15_postgres_schema_constraints_seed_and_health` exercises `/healthz` and `/readyz`. [services/voice-speech/tests/integration/test_postgres_stt_integration.py:80-127]
- Integration test `test_2_3c_16_daily_cleanup_worker_retention_and_idempotency` calls `run_daily_cleanup` twice to assert retention and idempotency. [services/voice-speech/tests/integration/test_budgets_admin_cleanup_integration.py:285-375]
- `DailyCleanupRunner` and `seconds_until_next_cleanup` have no direct test references. NOT_IN_CODE: searched grep "DailyCleanupRunner|seconds_until_next_cleanup" --path services/voice-speech/tests --kind test (0 matches). [services/voice-speech/src/voice_speech/worker/runner.py:21-70]

## 10. Unknowns and gaps
- UNKNOWN: `navana_base_url` is declared on `VoiceSpeechSettings` (`"https://tts.navana.ai"`) but has no other references inside `services/voice-speech/src` (grep "navana_base_url" --path services/voice-speech/src matched only settings.py:24). [services/voice-speech/src/voice_speech/settings.py:24-24]
- UNKNOWN: Exact authentication behavior of `shared.auth.verify_internal_api_key` and `shared.auth.verify_admin_api_key` lives outside this shard in `libs/shared`. [services/voice-speech/src/voice_speech/api/router.py:6-6]
- UNKNOWN: Exact lines 121-139 of `services/voice-speech/README.md` (tail of Test & Lint section) were not read. [services/voice-speech/README.md:109-120]
- NOT_IN_CODE: No rate limiting, throttling, or CORS middleware is configured in the app factory or API routers. searched: grep "rate|throttle|CORSMiddleware|add_middleware|middleware" --path services/voice-speech/src/voice_speech/main.py (only `generate_voice_use_case`) and --path services/voice-speech/src/voice_speech/api (only `generate_id`, `generate_voice`, `stt_cache_hit_rate`). [services/voice-speech/src/voice_speech/main.py:50-72]
