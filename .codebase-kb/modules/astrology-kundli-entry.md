---
doc: modules/astrology-kundli-entry
title: Astrology & Kundli Service — Entry, API, Worker & Config
kind: module
covers:
  - services/astrology-kundli/*
  - services/astrology-kundli/src/*/*.py
  - services/astrology-kundli/src/*/api/**
  - services/astrology-kundli/src/*/worker/**
verified: true
---

# Astrology & Kundli Service — Entry, API, Worker & Config

## 1. Purpose
This area is the HTTP entry point, composition root, runtime configuration, in-process background worker, and container/build packaging for the `astrology-kundli` FastAPI microservice (package version `0.1.0`; FastAPI title `Astrology & Kundli Service`, version `1.0.0`). [services/astrology-kundli/pyproject.toml:1-4] [services/astrology-kundli/src/astrology_kundli/main.py:84-88]

The package init files contain only module docstrings. [services/astrology-kundli/src/astrology_kundli/__init__.py:1-1] [services/astrology-kundli/src/astrology_kundli/api/__init__.py:1-1] [services/astrology-kundli/src/astrology_kundli/worker/__init__.py:1-1]

## 2. Responsibilities and behaviour
- The application factory `create_app` configures `structlog` via `configure_logging("astrology-kundli")` only if `structlog.is_configured()` is false. [services/astrology-kundli/src/astrology_kundli/main.py:41-42]
- `create_app` resolves `AstrologySettings()` when `settings` is `None`, builds `container` via `build_container` with optional overrides for primary/backup engines, alert sink, chart renderer, and media storage client, attaches it to `app.state.container`, registers exception handlers via `register_exception_handlers(app)`, and mounts `health_router`, `router`, and `admin_router`. [services/astrology-kundli/src/astrology_kundli/main.py:31-51] [services/astrology-kundli/src/astrology_kundli/main.py:89-94]
- On startup, `lifespan` calls `container.config_store.startup_seed()`, checks if today's IST row exists in `daily_transits`, runs `run_daily_transit_refresh(..., prune_old=True)` if missing, and spawns `daily_transit_worker_loop` as an `asyncio.create_task`. [services/astrology-kundli/src/astrology_kundli/main.py:53-75]
- On shutdown, `lifespan` cancels `worker_task`, suppresses `asyncio.CancelledError`, awaits it, and calls `container.aclose()`. [services/astrology-kundli/src/astrology_kundli/main.py:54-54] [services/astrology-kundli/src/astrology_kundli/main.py:78-82]
- `AppContainer.aclose` closes `primary_engine` when it is a `ProkeralaEngine`, closes `media_client` when it is an `HttpMediaStorageClient`, and disposes `engine`. [services/astrology-kundli/src/astrology_kundli/bootstrap.py:74-79]
- `build_container` selects `primary_engine` in order: `primary_engine_override`, then `FakeAstrologyEngine(provider_name="prokerala")` when `settings.prokerala_mode.lower() == "fake"`, otherwise `ProkeralaEngine` initialized with `DEFAULT_RUNTIME_CONFIG["prokerala_timeout_seconds"]`. [services/astrology-kundli/src/astrology_kundli/bootstrap.py:104-114]
- `build_container` wires `backup_engine` to `SwissEphEngine(settings.swisseph_ephe_path)`, `chart_renderer` to `PillowChartRenderer(fonts_dir=settings.fonts_dir)`, and `media_client` to `HttpMediaStorageClient` unless overridden, plus all 7 application use cases. [services/astrology-kundli/src/astrology_kundli/bootstrap.py:116-175]
- All `prefix="/v1"` business routes on `router` require `verify_internal_api_key` via FastAPI `Depends` and return `ApiResponse` envelopes with `trace_id` taken from `X-Trace-Id` or generated via `generate_id("trc_")`. [services/astrology-kundli/src/astrology_kundli/api/router.py:44-53] [services/astrology-kundli/src/astrology_kundli/api/router.py:86-97]
- All `prefix="/v1/admin"` routes on `admin_router` require `require_admin_auth`, which wraps `verify_admin_api_key` and remaps any `DomainError` to `domain_status=AstrologyStatus.INVALID_INPUT.value` while preserving `http_status`, `message`, and `code`. [services/astrology-kundli/src/astrology_kundli/api/admin_router.py:19-39]
- `_public_config_snapshot` filters config dictionaries to only the keys present in `DEFAULT_RUNTIME_CONFIG` so secrets are never returned. [services/astrology-kundli/src/astrology_kundli/api/admin_router.py:42-44]
- The background worker sleeps until the next `00:05` IST (`SCHEDULE_HOUR_IST = 0`, `SCHEDULE_MINUTE_IST = 5`), runs `run_daily_transit_refresh(use_case, prune_old=True)`, and repeats until cancelled. [services/astrology-kundli/src/astrology_kundli/worker/runner.py:18-48]
- The container runs `alembic upgrade head` and then launches `uvicorn --factory astrology_kundli.main:create_app --host 0.0.0.0 --port 8005` as non-root `appuser`. [services/astrology-kundli/Dockerfile:27-38]

## 3. Public interface
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `create_app` | function | `(settings: AstrologySettings \| None = None, *, primary_engine_override=None, backup_engine_override=None, alert_sink_override=None, chart_renderer_override=None, media_storage_client_override=None) -> FastAPI` | Creates FastAPI app, wires `container`, mounts routers, registers exception handlers and lifespan. | [services/astrology-kundli/src/astrology_kundli/main.py:31-94] |
| `seed_defaults` | async function | `(engine: AsyncEngine) -> None` | Idempotently seeds `DEFAULT_RUNTIME_CONFIG` via `PostgresConfigRepository` `seed_missing` with `updated_by="system"`. | [services/astrology-kundli/src/astrology_kundli/bootstrap.py:46-49] |
| `AppContainer` | dataclass | fields: `settings`, `engine`, `session_factory`, `config_store`, `alert_sink`, `gazetteer`, `primary_engine`, `backup_engine`, `chart_renderer`, `media_client`, 7 use cases | Wired dependency container; exposes `async def aclose(self) -> None`. | [services/astrology-kundli/src/astrology_kundli/bootstrap.py:52-79] |
| `build_container` | function | `(settings: AstrologySettings, ...) -> AppContainer` | Creates async SQLAlchemy engine (`pool_pre_ping=True`), adapters, and use cases. | [services/astrology-kundli/src/astrology_kundli/bootstrap.py:82-195] |
| `AstrologySettings` | class | `BaseSettings` subclass | Environment-backed settings with `extra="ignore"`. | [services/astrology-kundli/src/astrology_kundli/settings.py:26-49] |
| `DEFAULT_RUNTIME_CONFIG` | const | `dict[str, Any]` (13 keys) | Default runtime configuration dictionary (13 entries). | [services/astrology-kundli/src/astrology_kundli/settings.py:9-23] |
| `healthz` | endpoint | `@health_router.get("/healthz")` | Returns `{"status": "ok"}` (no auth). | [services/astrology-kundli/src/astrology_kundli/api/health_router.py:17-20] |
| `readyz` | endpoint | `@health_router.get("/readyz")` | Runs `SELECT 1` on `container.engine`; returns `200` `{"status": "ok"}` or `503` `{"status": "unavailable"}`. | [services/astrology-kundli/src/astrology_kundli/api/health_router.py:23-32] |
| `resolve_location` | endpoint | `@router.post("/locations/resolve")` | Resolves `query` and `state_hint` via `resolve_location_use_case`; returns `ApiResponse[LocationResolveDataResponse]`. | [services/astrology-kundli/src/astrology_kundli/api/router.py:44-44] [services/astrology-kundli/src/astrology_kundli/api/router.py:86-128] |
| `create_or_get_kundli` | endpoint | `@router.post("/kundlis")` | Gets or creates snapshot via `get_or_create_kundli_use_case`; returns `ApiResponse[KundliDataResponse]`. | [services/astrology-kundli/src/astrology_kundli/api/router.py:44-44] [services/astrology-kundli/src/astrology_kundli/api/router.py:131-174] |
| `get_kundli` | endpoint | `@router.get("/kundlis/{kundli_id}")` | Fetches snapshot with optional `reference_date: date \| None` query param. | [services/astrology-kundli/src/astrology_kundli/api/router.py:44-44] [services/astrology-kundli/src/astrology_kundli/api/router.py:177-213] |
| `get_transits` | endpoint | `@router.get("/kundlis/{kundli_id}/transits")` | Parses optional ISO `reference_date: str \| None` and `include_marriage_windows: bool = True`; returns `PARTIAL_RESULT` when `result.partial_result` is true. | [services/astrology-kundli/src/astrology_kundli/api/router.py:44-44] [services/astrology-kundli/src/astrology_kundli/api/router.py:216-309] |
| `generate_chart_image` | endpoint | `@router.post("/kundlis/{kundli_id}/chart-image")` | Uses optional `ChartImageRequest` body (defaults to `ChartImageRequest()`), passes `trace_id`, returns `ApiResponse[ChartImageDataResponse]`. | [services/astrology-kundli/src/astrology_kundli/api/router.py:44-44] [services/astrology-kundli/src/astrology_kundli/api/router.py:312-355] |
| `require_admin_auth` | async function | `(x_admin_api_key, x_operator_id) -> str` | Calls `verify_admin_api_key` and remaps `DomainError` status to `AstrologyStatus.INVALID_INPUT.value`. | [services/astrology-kundli/src/astrology_kundli/api/admin_router.py:23-39] |
| `get_admin_config` | endpoint | `@admin_router.get("/config")` | Returns filtered public config snapshot from `config_store.get_all()`. | [services/astrology-kundli/src/astrology_kundli/api/admin_router.py:19-19] [services/astrology-kundli/src/astrology_kundli/api/admin_router.py:47-64] |
| `patch_admin_config` | endpoint | `@admin_router.patch("/config")` | Validates via `validate_admin_config_patch`, patches store with `updated_by=operator_id`, logs sorted keys. | [services/astrology-kundli/src/astrology_kundli/api/admin_router.py:19-19] [services/astrology-kundli/src/astrology_kundli/api/admin_router.py:67-95] |
| `get_admin_metrics` | endpoint | `@admin_router.get("/metrics")` | Returns `AdminMetricsDataResponse` from `get_admin_metrics_use_case.execute()`. | [services/astrology-kundli/src/astrology_kundli/api/admin_router.py:19-19] [services/astrology-kundli/src/astrology_kundli/api/admin_router.py:98-129] |
| `seconds_until_next_run` | function | `(now_ist: datetime \| None = None) -> float` | Computes seconds until next `00:05` IST, rolling forward by 1 day if `target <= current`, floored at `1.0`. | [services/astrology-kundli/src/astrology_kundli/worker/runner.py:22-33] |
| `daily_transit_worker_loop` | async function | `(use_case: RefreshDailyTransitsUseCase) -> None` | Infinite loop sleeping `seconds_until_next_run()` then calling `run_daily_transit_refresh(use_case, prune_old=True)`. | [services/astrology-kundli/src/astrology_kundli/worker/runner.py:36-48] |
| `run_daily_transit_refresh` | async function | `(use_case: RefreshDailyTransitsUseCase, *, prune_old: bool = True) -> None` | Calls `use_case.execute(today_ist, prune_old=prune_old)` and logs completion or warning on exception. | [services/astrology-kundli/src/astrology_kundli/worker/tasks.py:17-36] |

## 4. Data and state
All HTTP schemas in `services/astrology-kundli/src/astrology_kundli/api/schemas.py` are Pydantic `BaseModel` classes configured with `ConfigDict(extra="ignore")`. [services/astrology-kundli/src/astrology_kundli/api/schemas.py:8-15]
- Location schemas: `LocationResolveRequest` (`query` min length 1, optional `state_hint`), `LocationCandidateResponse` (defaults `timezone` to `"Asia/Kolkata"`), `LocationResolveDataResponse` (`match_type: Literal["exact", "ambiguous"]`, `resolved`, `candidates`). [services/astrology-kundli/src/astrology_kundli/api/schemas.py:11-34]
- Kundli request/response: `CreateKundliRequest` (`birth_date: date`, `birth_time: str`, `time_accuracy: Literal["Exact", "Approximate"]`, `latitude`, `longitude`, `timezone`, `ayanamsa: str = "lahiri"`), `KundliDataResponse` containing `d1: D1ChartResponse`, `d9: D9ChartResponse`, `dasha: DashaDataResponse`, and `yogas_and_doshas: list[YogaDoshaItemResponse]`. [services/astrology-kundli/src/astrology_kundli/api/schemas.py:37-46] [services/astrology-kundli/src/astrology_kundli/api/schemas.py:139-150]
- Chart sub-schemas: `PlanetDetailResponse` (13 fields including `aspects_houses: list[int]`), `D1ChartResponse` (7 fields), `D9PlanetResponse` (4 fields), `D9ChartResponse` (8 fields). [services/astrology-kundli/src/astrology_kundli/api/schemas.py:49-98]
- Dasha and yoga sub-schemas: `ActiveMahadashaResponse`, `DashaPeriodResponse`, `DashaDataResponse`, and `YogaDoshaItemResponse` (`category: Literal["yoga", "dosha"]`). [services/astrology-kundli/src/astrology_kundli/api/schemas.py:101-136]
- Transit schemas: `TransitPlanetResponse`, `TransitWindowResponse` (`planet: Literal["Jupiter", "Saturn"]`), `MarriageWindowResponse`, `TransitsDataResponse` (`marriage_windows_48m` optional). [services/astrology-kundli/src/astrology_kundli/api/schemas.py:153-193]
- Chart image schemas: `ChartImageRequest` (`display_birth_label: str | None = None`, `force_regenerate: bool = False`), `ChartImageDataResponse` (`kundli_id`, `media_id`, `reused`). [services/astrology-kundli/src/astrology_kundli/api/schemas.py:196-208]
- Admin metrics schema: `AdminMetricsDataResponse` (`total_kundlis`, `cache_hit_rate`, `prokerala_calls_today`, `prokerala_calls_month`, `fallback_count_today`, `fallback_rate_today`, `provider_error_rate_today`, `daily_transit_cache_date: str | None = None`). [services/astrology-kundli/src/astrology_kundli/api/schemas.py:211-221]
- `_to_candidate_response` hardcodes `timezone="Asia/Kolkata"` regardless of any candidate attribute. [services/astrology-kundli/src/astrology_kundli/api/router.py:56-66]
- Alembic configuration sets `script_location = alembic`, `prepend_sys_path = src`, and `version_path_separator = os`. [services/astrology-kundli/alembic.ini:1-4]

## 5. Key flows
### Startup and background transit warm
1. `create_app` configures logging if needed, builds `AstrologySettings`, and calls `build_container`. [services/astrology-kundli/src/astrology_kundli/main.py:41-51]
2. `lifespan` seeds missing runtime config via `await container.config_store.startup_seed()`. [services/astrology-kundli/src/astrology_kundli/main.py:54-55]
3. Next, `lifespan` queries `uow.daily_transits.get_by_date(today_ist)`; if `None`, it calls `run_daily_transit_refresh(..., prune_old=True)`. Exceptions during this warm are caught and logged as `startup_transit_warm_failed`. [services/astrology-kundli/src/astrology_kundli/main.py:54-71]
4. Finally, `lifespan` starts `daily_transit_worker_loop` as a background task, yields to serve requests, and on shutdown cancels/awaits the task and calls `container.aclose()`. [services/astrology-kundli/src/astrology_kundli/main.py:54-54] [services/astrology-kundli/src/astrology_kundli/main.py:73-82]

### GET /v1/kundlis/{kundli_id}/transits
1. `verify_internal_api_key` authenticates the caller and `_resolve_trace_id` picks `X-Trace-Id` or generates an ID with prefix `trc_`. [services/astrology-kundli/src/astrology_kundli/api/router.py:52-53] [services/astrology-kundli/src/astrology_kundli/api/router.py:225-229]
2. If `reference_date` query string is supplied, `date.fromisoformat(reference_date)` parses it; `ValueError` raises `InvalidInputError(..., code="invalid_reference_date")`. [services/astrology-kundli/src/astrology_kundli/api/router.py:233-241]
3. Inside `bind_log_context(trace_id=trace_id, turn_id=x_turn_id)`, `get_transits_use_case.execute` is called and `status_val` is set to `PARTIAL_RESULT` if `result.partial_result` is true, else `SUCCESS`. [services/astrology-kundli/src/astrology_kundli/api/router.py:243-253]
4. The handler logs `transits_retrieved` with `latency_ms` and returns `ApiResponse[TransitsDataResponse]`. [services/astrology-kundli/src/astrology_kundli/api/router.py:254-309]

### PATCH /v1/admin/config
1. `require_admin_auth` calls `verify_admin_api_key` and returns `operator_id`. [services/astrology-kundli/src/astrology_kundli/api/admin_router.py:23-32] [services/astrology-kundli/src/astrology_kundli/api/admin_router.py:74-74]
2. `validate_admin_config_patch(body)` validates the raw JSON dict. [services/astrology-kundli/src/astrology_kundli/api/admin_router.py:79-79]
3. `config_store.patch(validated, updated_by=operator_id)` persists the patch, `get_all()` reloads it, `admin_config_updated` is logged with sorted key names only, and `_public_config_snapshot(updated)` is returned. [services/astrology-kundli/src/astrology_kundli/api/admin_router.py:81-95]

## 6. Dependencies
- Internal (`shared`): `shared.alerts`, `shared.auth`, `shared.config_store`, `shared.envelope`, `shared.errors`, `shared.ids`, `shared.logging`. [services/astrology-kundli/src/astrology_kundli/bootstrap.py:7-8] [services/astrology-kundli/src/astrology_kundli/main.py:13-15] [services/astrology-kundli/src/astrology_kundli/api/router.py:10-13]
- Internal (`astrology_kundli`): `adapters.clients.media_storage_client`, `adapters.db.uow`, `adapters.providers` (`fake_engine`, `json_gazetteer`, `pillow_renderer`, `prokerala_engine`, `swisseph_engine`), `application` (`admin_use_case`, `dto`, `generate_chart_image_use_case`, `get_kundli_use_case`, `get_or_create_kundli_use_case`, `get_transits_use_case`, `refresh_daily_transits_use_case`, `resolve_location_use_case`), `domain` (`entities`, `errors`, `validation`), `ports` (`calculation_engine`, `chart_renderer`, `clients`). [services/astrology-kundli/src/astrology_kundli/bootstrap.py:16-42] [services/astrology-kundli/src/astrology_kundli/main.py:17-28] [services/astrology-kundli/src/astrology_kundli/api/router.py:32-39]
- External packages declared in `pyproject.toml`: `alembic>=1.14`, `pillow>=11.0`, `pydantic-settings>=2.7`, `pyswisseph>=2.10.3.2`, `shared` (workspace), `uvicorn>=0.34`, Python `>=3.13,<3.14`. [services/astrology-kundli/pyproject.toml:5-16]
- External packages imported directly in this shard: `fastapi`, `pydantic`, `pydantic_settings`, `sqlalchemy`, `structlog`. [services/astrology-kundli/src/astrology_kundli/main.py:11-12] [services/astrology-kundli/src/astrology_kundli/api/schemas.py:8-8] [services/astrology-kundli/src/astrology_kundli/settings.py:7-7] [services/astrology-kundli/src/astrology_kundli/bootstrap.py:9-14]

## 7. Configuration
`AstrologySettings` fields and defaults: [services/astrology-kundli/src/astrology_kundli/settings.py:35-49]
- `database_url`: `"postgresql+asyncpg://postgres:postgres@localhost:5433/db_astrology"` [services/astrology-kundli/src/astrology_kundli/settings.py:35-37]
- `internal_api_key`: `""` (docstring notes `INTERNAL_API_KEY` is also read from `os.environ` by `shared.auth`) [services/astrology-kundli/src/astrology_kundli/settings.py:29-31] [services/astrology-kundli/src/astrology_kundli/settings.py:38-38]
- `admin_api_key`: `""` (docstring notes `ADMIN_API_KEY` is also read from `os.environ` by `shared.auth`) [services/astrology-kundli/src/astrology_kundli/settings.py:29-31] [services/astrology-kundli/src/astrology_kundli/settings.py:39-39]
- `media_storage_base_url`: `"http://media-storage:8007"` [services/astrology-kundli/src/astrology_kundli/settings.py:40-40]
- `prokerala_mode`: `"real"` [services/astrology-kundli/src/astrology_kundli/settings.py:41-41]
- `prokerala_client_id`: `""`, `prokerala_client_secret`: `""` [services/astrology-kundli/src/astrology_kundli/settings.py:42-43]
- `prokerala_base_url`: `"https://api.prokerala.com"` [services/astrology-kundli/src/astrology_kundli/settings.py:44-44]
- `swisseph_ephe_path`: `"services/astrology-kundli/data/ephe"` [services/astrology-kundli/src/astrology_kundli/settings.py:45-45]
- `gazetteer_path`: `"services/astrology-kundli/data/indian_gazetteer.json"` [services/astrology-kundli/src/astrology_kundli/settings.py:46-46]
- `fonts_dir`: `"services/astrology-kundli/data/fonts"` [services/astrology-kundli/src/astrology_kundli/settings.py:47-47]
- `alert_webhook_url`: `""` [services/astrology-kundli/src/astrology_kundli/settings.py:48-48]
- `log_level`: `"INFO"` [services/astrology-kundli/src/astrology_kundli/settings.py:49-49]

`DEFAULT_RUNTIME_CONFIG` keys (13): `service_enabled` (`True`), `primary_provider` (`"prokerala"`), `backup_engine_enabled` (`True`), `prokerala_timeout_seconds` (`15`), `prokerala_daily_limit` (`500`), `prokerala_monthly_limit` (`10000`), `quota_fallback_on_cap` (`True`), `transits_module_enabled` (`True`), `marriage_windows_module_enabled` (`True`), `chart_image_module_enabled` (`True`), `boundary_review_mode` (`"pass-with-caution"`), `planet_cusp_degrees` (`0.025`), `ascendant_cusp_degrees` (`0.1`). [services/astrology-kundli/src/astrology_kundli/settings.py:9-23]

Note: `services/astrology-kundli/README.md` also documents `ASTROLOGY_KUNDLI_PORT` (`8005`) and `ASTROLOGY_TEST_DATABASE_URL`, which are not fields on `AstrologySettings`. [services/astrology-kundli/README.md:54-55] [services/astrology-kundli/src/astrology_kundli/settings.py:26-49]

## 8. Errors and edge cases handled
- Startup transit warm failure is caught and logged as `startup_transit_warm_failed` with `error_type`; startup proceeds. [services/astrology-kundli/src/astrology_kundli/main.py:67-71]
- `readyz` catches any exception from `SELECT 1` and returns HTTP `503` with `{"status": "unavailable"}`. [services/astrology-kundli/src/astrology_kundli/api/health_router.py:27-31]
- `get_transits` validates `reference_date` via `date.fromisoformat` and raises `InvalidInputError` with `code="invalid_reference_date"` on `ValueError`. [services/astrology-kundli/src/astrology_kundli/api/router.py:234-241]
- `require_admin_auth` catches `DomainError` from `verify_admin_api_key` and re-raises with `domain_status=AstrologyStatus.INVALID_INPUT.value`. [services/astrology-kundli/src/astrology_kundli/api/admin_router.py:29-39]
- `run_daily_transit_refresh` catches any `Exception` and logs `daily_transit_refresh_failed` without crashing the worker loop. [services/astrology-kundli/src/astrology_kundli/worker/tasks.py:31-36]
- `daily_transit_worker_loop` catches `asyncio.CancelledError`, logs `daily_transit_worker_stopped`, and re-raises. [services/astrology-kundli/src/astrology_kundli/worker/runner.py:46-48]
- `seconds_until_next_run` returns at least `1.0` second and advances to the next day when `target <= current`. [services/astrology-kundli/src/astrology_kundli/worker/runner.py:31-33]

## 9. Tests
- Contract tests in `services/astrology-kundli/tests/contract/test_api_contract.py`: `test_2_1a_01_envelope_extra_ignore_and_zero_pii`, `test_2_1a_02_locations_resolve_contract`, `test_2_1a_14_auth_validation_service_disabled_and_status_vocabulary`, `test_2_1a_15_healthz_readyz_and_structured_logs`. [services/astrology-kundli/tests/contract/test_api_contract.py:85-85] [services/astrology-kundli/tests/contract/test_api_contract.py:162-162] [services/astrology-kundli/tests/contract/test_api_contract.py:268-268] [services/astrology-kundli/tests/contract/test_api_contract.py:373-373]
- Contract test in `services/astrology-kundli/tests/contract/test_kundli_chart_contract.py`: `test_2_1b_17_kundli_data_matches_openapi_schema`. [services/astrology-kundli/tests/contract/test_kundli_chart_contract.py:130-130]
- Contract tests in `services/astrology-kundli/tests/contract/test_transits_image_admin_contract.py`: `test_2_2_23_admin_and_internal_auth_and_invalid_config_patch`, `test_2_2_24_openapi_contract_transits_chart_image_and_admin`. [services/astrology-kundli/tests/contract/test_transits_image_admin_contract.py:99-99] [services/astrology-kundli/tests/contract/test_transits_image_admin_contract.py:174-174]
- Unit test reference in `services/astrology-kundli/tests/unit/test_transits_and_renderer.py`: imports and calls `seed_defaults`. [services/astrology-kundli/tests/unit/test_transits_and_renderer.py:28-28] [services/astrology-kundli/tests/unit/test_transits_and_renderer.py:129-129]

## 10. Unknowns and gaps
- NOT_IN_CODE: No CORS middleware or other HTTP middleware is registered in `main.py`. searched: `grep.py "CORSMiddleware|add_middleware" --path services/astrology-kundli/src/astrology_kundli/main.py`
- NOT_IN_CODE: No rate limiting or retry/backoff logic exists in `api/`. searched: `grep.py "CORSMiddleware|rate_limit|throttle|limiter|Retry|backoff" --path services/astrology-kundli/src/astrology_kundli/api`
- UNKNOWN: `AstrologySettings.log_level` is declared with default `"INFO"`, but `create_app` calls `configure_logging("astrology-kundli")` without passing `resolved_settings.log_level`. [services/astrology-kundli/src/astrology_kundli/settings.py:49-49] [services/astrology-kundli/src/astrology_kundli/main.py:41-42]
- UNKNOWN: `bootstrap.py` passes `float(DEFAULT_RUNTIME_CONFIG["prokerala_timeout_seconds"])` to `ProkeralaEngine` at startup rather than reading the live value from `config_store`; whether `ProkeralaEngine` refreshes it dynamically is outside this shard. [services/astrology-kundli/src/astrology_kundli/bootstrap.py:109-114]
- UNKNOWN: No direct unit tests for `seconds_until_next_run`, `run_daily_transit_refresh`, or `daily_transit_worker_loop` were found under `services/astrology-kundli/tests/unit`. searched: `grep.py "seconds_until_next_run|run_daily_transit_refresh|daily_transit_worker_loop|seed_defaults|build_container" --kind test --path services/astrology-kundli/tests/unit`
