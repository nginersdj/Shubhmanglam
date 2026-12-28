---
doc: modules/media-storage-entry
title: Media & Storage Service Entry, API, and Worker
kind: module
covers:
  - services/media-storage/*
  - services/media-storage/src/*/*.py
  - services/media-storage/src/*/api/**
  - services/media-storage/src/*/worker/**
verified: true
---

# Media & Storage Service Entry, API, and Worker

## 1. Purpose
This shard contains the entry point, composition root, settings, FastAPI HTTP routers, request/response schemas, in-process background cleanup worker, and packaging/migration configuration for the `media-storage` microservice (`services/media-storage/src/media_storage/__init__.py` [services/media-storage/src/media_storage/__init__.py:1-1], [services/media-storage/pyproject.toml:1-4]). It wires application use cases, database/storage/fetcher adapters, runtime configuration, health/admin/internal endpoints, and periodic TTL cleanup into a FastAPI application factory `create_app` [services/media-storage/src/media_storage/main.py:66-120].

## 2. Responsibilities and behaviour
- The module constructs the `MediaStorageContainer` with SQLAlchemy async engine/session factory, `PostgresConfigRepository` + `RuntimeConfigStore`, `StorageAdapter` (`local_volume` or `fake`), `HttpxSourceFetcher`, and `alert_sink` (`build_alert_sink`), raising `ValueError` for unsupported `MEDIA_STORAGE_BACKEND` values [services/media-storage/src/media_storage/bootstrap.py:52-99].
- The module wires all seven application use cases (`store_media`, `get_media_info`, `delete_media`, `issue_temp_link`, `download_media`, `admin`, `cleanup_expired`) into `MediaUseCases` and stores them on `app.state` [services/media-storage/src/media_storage/bootstrap.py:102-170] [services/media-storage/src/media_storage/main.py:107-115].
- On FastAPI lifespan startup, the module calls `configure_logging("media-storage")`, runs `resolved_container.config_store.startup_seed()`, and starts `CleanupWorkerRunner` when `start_worker` is `True`; on shutdown, it stops the worker and calls `close_callback` only when `create_app` created the container [services/media-storage/src/media_storage/main.py:72-96].
- The module registers shared exception handlers via `register_exception_handlers(app)` and overrides `RequestValidationError` with `_handle_media_validation_error`, which strips `"input"` keys from error dicts and returns HTTP `422` with `ApiResponse` status `"Invalid File / Limit Exceeded"` and error code `"VALIDATION_ERROR"` [services/media-storage/src/media_storage/main.py:32-63] [services/media-storage/src/media_storage/main.py:104-105].
- The internal router `/v1` protects all six media routes with `verify_internal_api_key` [services/media-storage/src/media_storage/api/router.py:14-14], validates non-blank `X-Idempotency-Key` on `POST /v1/media`, `DELETE /v1/media/{media_id}`, and `POST /v1/media/batch-delete` (not on `POST /v1/media/{media_id}/temp-link`) [services/media-storage/src/media_storage/api/router.py:215-230] [services/media-storage/src/media_storage/api/router.py:289-360], binds `trace_id`/`turn_id`/`caller_service` in log context, and logs `request_completed` with `latency_ms` on normal exit [services/media-storage/src/media_storage/api/router.py:37-96].
- The admin router `/v1/admin` protects all three routes with `verify_admin_api_key`, binds `trace_id` and `operator_id` in log context, and returns `ApiResponse` JSON envelopes [services/media-storage/src/media_storage/api/admin_router.py:24-131].
- The health router exposes unauthenticated `/healthz` (always `{"status": "ok"}`) and `/readyz` (HTTP `200` when both `db_health_check()` and `storage.check_health().available` are truthy, else `503`) [services/media-storage/src/media_storage/api/health_router.py:10-34].
- `CleanupWorkerRunner` runs an asyncio loop that invokes `run_scheduled_cleanup_task` every `cleanup_poll_seconds` (default `60.0`) and `run_temp_link_hygiene_task` every `link_hygiene_interval_seconds` (default `900.0`), both firing immediately on startup, and cancels cleanly on stop [services/media-storage/src/media_storage/worker/runner.py:20-79].
- Worker task wrappers catch `Exception`, log only `error_type` (never the exception message), and return `None` or `0` [services/media-storage/src/media_storage/worker/tasks.py:13-51].
- The container image builds with `uv sync --frozen --package media-storage --no-dev`, runs as non-root `appuser`, creates `/data/media`, exposes `8007`, runs `alembic upgrade head`, and starts `uvicorn --factory media_storage.main:create_app --host 0.0.0.0 --port 8007` [services/media-storage/Dockerfile:1-36].

## 3. Public interface
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `MediaStorageSettings` | class | `(BaseSettings)` | Environment settings with local defaults for DB, storage, URLs, keys, webhook, and logging | [services/media-storage/src/media_storage/settings.py:8-21] |
| `MediaStorageContainer` | dataclass | `(settings, uow_factory, storage, source_fetcher, config_store, alert_sink, db_health_check, clock, error_counter, close_callback)` | Dependency container injected into the FastAPI app | [services/media-storage/src/media_storage/bootstrap.py:36-49] |
| `build_container` | function | `(settings: MediaStorageSettings \| None=None) -> MediaStorageContainer` | Builds production container, validating `media_storage_backend` is `"fake"` or `"local_volume"` | [services/media-storage/src/media_storage/bootstrap.py:52-99] |
| `MediaUseCases` | dataclass | `(frozen=True)` | Holds wired instances of the 7 application use cases | [services/media-storage/src/media_storage/bootstrap.py:102-112] |
| `build_use_cases` | function | `(container: MediaStorageContainer) -> MediaUseCases` | Instantiates and wires all application use cases | [services/media-storage/src/media_storage/bootstrap.py:115-170] |
| `create_app` | function | `(container: MediaStorageContainer \| None=None, *, settings: MediaStorageSettings \| None=None, start_worker: bool=True) -> FastAPI` | FastAPI app factory wiring lifespan, exception handlers, state, and routers | [services/media-storage/src/media_storage/main.py:66-120] |
| `resolve_trace_id` | function | `(x_trace_id: str \| None) -> str` | Returns trimmed `X-Trace-Id`, contextvar `get_trace_id()`, or `generate_id("trc_")` | [services/media-storage/src/media_storage/api/router.py:40-47] |
| `store_media` | endpoint | POST /v1/media | Accepts multipart/form-data or application/json; requires `X-Idempotency-Key` | [services/media-storage/src/media_storage/api/router.py:215-246] |
| `get_media_info` | endpoint | GET /v1/media/{media_id} | Returns `MediaInfoData` envelope without issuing/extending temp links | [services/media-storage/src/media_storage/api/router.py:249-286] |
| `delete_media` | endpoint | DELETE /v1/media/{media_id} | Deletes single media item; requires `X-Idempotency-Key` | [services/media-storage/src/media_storage/api/router.py:289-316] |
| `batch_delete_media` | endpoint | POST /v1/media/batch-delete | Deletes `BatchDeleteRequest.media_ids` (1–100); requires `X-Idempotency-Key` | [services/media-storage/src/media_storage/api/router.py:319-343] |
| `issue_temp_link` | endpoint | POST /v1/media/{media_id}/temp-link | Issues or slides active internal temp link; returns `TempLinkData` envelope | [services/media-storage/src/media_storage/api/router.py:346-380] |
| `download_media` | endpoint | GET /v1/internal/download/{token} | Streams raw bytes with `Content-Length` and `Cache-Control: no-store` | [services/media-storage/src/media_storage/api/router.py:383-412] |
| `get_admin_config` | endpoint | GET /v1/admin/config | Returns runtime `service_config` dict in `ApiResponse` | [services/media-storage/src/media_storage/api/admin_router.py:27-44] |
| `patch_admin_config` | endpoint | PATCH /v1/admin/config | Validates JSON object body and persists partial config updates as `operator_id` | [services/media-storage/src/media_storage/api/admin_router.py:47-78] |
| `get_admin_metrics` | endpoint | GET /v1/admin/metrics | Returns `AdminMetricsData` envelope | [services/media-storage/src/media_storage/api/admin_router.py:81-131] |
| `healthz` | endpoint | GET /healthz | Unauthenticated liveness probe returning `{"status": "ok"}` | [services/media-storage/src/media_storage/api/health_router.py:13-16] |
| `readyz` | endpoint | GET /readyz | Unauthenticated readiness probe checking DB and storage (`200`/`503`) | [services/media-storage/src/media_storage/api/health_router.py:19-34] |
| `CleanupWorkerRunner` | class | `(use_case, cleanup_poll_seconds=60.0, link_hygiene_interval_seconds=900.0)` | Manages background asyncio task `media-storage-cleanup-worker` | [services/media-storage/src/media_storage/worker/runner.py:20-79] |
| `run_scheduled_cleanup_task` | function | `async (use_case: CleanupExpiredUseCase) -> CleanupRun \| None` | Calls `use_case.run_daily_cleanup()` with sanitized error logging | [services/media-storage/src/media_storage/worker/tasks.py:13-34] |
| `run_temp_link_hygiene_task` | function | `async (use_case: CleanupExpiredUseCase) -> int` | Calls `use_case.prune_stale_temp_links()` with sanitized error logging | [services/media-storage/src/media_storage/worker/tasks.py:37-51] |

Package init files `services/media-storage/src/media_storage/api/__init__.py` [services/media-storage/src/media_storage/api/__init__.py:1-1] and `services/media-storage/src/media_storage/worker/__init__.py` [services/media-storage/src/media_storage/worker/__init__.py:1-1] contain docstrings only (no exported symbols).

## 4. Data and state
All HTTP schema models use `ConfigDict(extra="ignore")` [services/media-storage/src/media_storage/api/schemas.py:10-103]:
- `StoreSourceUrlRequest`: `category: str` (`min_length=1`), `source_url: str` (`min_length=1`), `source_auth_header: str | None = None`, `file_type: str | None = None`, `ttl_seconds: int | None` (`ge=1`) [services/media-storage/src/media_storage/api/schemas.py:10-19].
- `MediaInfoData`: `media_id: str`, `availability: str`, `category: str`, `file_type: str`, `size_bytes: int`, `created_at: datetime`, `expires_at: datetime | None = None` [services/media-storage/src/media_storage/api/schemas.py:22-33].
- `BatchDeleteRequest`: `media_ids: list[str]` (`min_length=1, max_length=100`) [services/media-storage/src/media_storage/api/schemas.py:36-41].
- `TempLinkData`: `media_id: str`, `download_url: str`, `expires_at: datetime`, `file_type: str`, `size_bytes: int` [services/media-storage/src/media_storage/api/schemas.py:44-53].
- `CategoryUsageData`: `count: int`, `bytes: int` [services/media-storage/src/media_storage/api/schemas.py:56-62].
- `DiskUsageData`: `total_bytes: int`, `used_bytes: int`, `free_bytes: int`, `used_pct: float` [services/media-storage/src/media_storage/api/schemas.py:65-73].
- `CleanupRunSummaryData`: `run_id: str`, `scheduled_for: datetime`, `status: str`, `files_deleted: int`, `bytes_reclaimed: int`, `error_count: int`, `started_at: datetime | None = None`, `finished_at: datetime | None = None`, `last_error: str | None = None` [services/media-storage/src/media_storage/api/schemas.py:76-89].
- `AdminMetricsData`: `total_bytes: int`, `total_active_files: int`, `by_category: dict[str, CategoryUsageData]`, `active_temp_links: int`, `disk_usage: DiskUsageData`, `last_cleanup_run: CleanupRunSummaryData | None = None`, `storage_error_count_24h: int` [services/media-storage/src/media_storage/api/schemas.py:92-103].
- Process-local state stored on `app.state`: `container`, all 7 use case instances, and `cleanup_worker_runner` [services/media-storage/src/media_storage/main.py:107-115].

## 5. Key flows
### Store media (`POST /v1/media`)
1. Authenticate caller via `verify_internal_api_key` and open `_observe_request` context [services/media-storage/src/media_storage/api/router.py:215-228].
2. Strip `X-Idempotency-Key`; raise `InvalidFileError` (`http_status=422`) if blank [services/media-storage/src/media_storage/api/router.py:57-65] [services/media-storage/src/media_storage/api/router.py:229-229].
3. Dispatch on lowercased `content-type` header: multipart/form-data parses form fields (`category`, `file`, optional `file_type`, `ttl_seconds`) and streams upload chunks of `_UPLOAD_CHUNK_SIZE` (65,536 bytes, closing upload in `finally`); application/json parses `StoreSourceUrlRequest`; any other value raises `InvalidFileError` (`http_status=422`) [services/media-storage/src/media_storage/api/router.py:34-34] [services/media-storage/src/media_storage/api/router.py:99-212].
4. Execute `store_media_use_case.execute(cmd, trace_id=trace_id)`, record `status`, `category`, and optional `media_id`/`size_bytes` in `log_fields`, and return `JSONResponse` with `result.http_status` and `result.envelope_json` [services/media-storage/src/media_storage/api/router.py:235-246].

### Admin config patch (`PATCH /v1/admin/config`)
1. Authenticate operator via `verify_admin_api_key` and resolve `trace_id` [services/media-storage/src/media_storage/api/admin_router.py:47-54].
2. Parse request JSON; malformed JSON raises `InvalidFileError` (`http_status=422`), and non-`dict` payload raises `InvalidFileError` (`http_status=400`) [services/media-storage/src/media_storage/api/admin_router.py:55-67].
3. Execute `use_case.patch_config(raw_body, operator_id=operator_id)` inside `bind_log_context` and return HTTP `200` `ApiResponse` [services/media-storage/src/media_storage/api/admin_router.py:69-78].

### Background worker loop
1. `start()` creates asyncio task named `"media-storage-cleanup-worker"` if none exists or previous task is done [services/media-storage/src/media_storage/worker/runner.py:57-69].
2. `run_forever()` initializes `next_cleanup` and `next_hygiene` to `time.monotonic()`, executes due tasks, advances schedules by `_cleanup_poll_seconds` / `_link_hygiene_interval_seconds`, and sleeps `max(0.0, min(next_cleanup, next_hygiene) - time.monotonic())` [services/media-storage/src/media_storage/worker/runner.py:35-55].
3. `stop()` cancels the task and awaits it inside `contextlib.suppress(asyncio.CancelledError)` [services/media-storage/src/media_storage/worker/runner.py:71-79].

## 6. Dependencies
- Internal (`libs/shared`): `shared.alerts` (`AlertSink`, `build_alert_sink`), `shared.auth` (`verify_admin_api_key`, `verify_internal_api_key`), `shared.config_store` (`PostgresConfigRepository`, `RuntimeConfigStore`), `shared.envelope` (`ApiResponse`, `ErrorDetail`), `shared.errors` (`register_exception_handlers`), `shared.ids` (`generate_id`), `shared.logging` (`bind_log_context`, `configure_logging`, `get_logger`, `get_trace_id`) [services/media-storage/src/media_storage/bootstrap.py:9-10] [services/media-storage/src/media_storage/main.py:12-14] [services/media-storage/src/media_storage/api/router.py:14-17] [services/media-storage/src/media_storage/api/admin_router.py:10-12].
- Internal (`media_storage`): `adapters.db.uow`, `adapters.providers.{fake_storage, httpx_source_fetcher, local_volume_storage}`, `application.*` use cases & `dto`, `domain.{entities, errors, rules}`, `ports.{providers, repositories}` [services/media-storage/src/media_storage/bootstrap.py:13-32] [services/media-storage/src/media_storage/api/router.py:26-32] [services/media-storage/src/media_storage/worker/tasks.py:7-8].
- External packages declared in `pyproject.toml`: `alembic>=1.14`, `pydantic-settings>=2.7`, `python-multipart>=0.0.20`, `shared` (workspace), `uvicorn>=0.34`, Python `>=3.13,<3.14` [services/media-storage/pyproject.toml:5-15]. Also directly imports `fastapi`, `pydantic`, `sqlalchemy.ext.asyncio`, and `starlette` [services/media-storage/src/media_storage/main.py:8-11] [services/media-storage/src/media_storage/api/schemas.py:7-7] [services/media-storage/src/media_storage/bootstrap.py:11-11] [services/media-storage/src/media_storage/api/router.py:18-18].

## 7. Configuration
`MediaStorageSettings` (`env_prefix=""`, `extra="ignore"`) [services/media-storage/src/media_storage/settings.py:8-21]:
- `database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5433/db_media"` [services/media-storage/src/media_storage/settings.py:13-13]
- `media_storage_backend: str = "local_volume"` [services/media-storage/src/media_storage/settings.py:14-14]
- `media_storage_root: str = "/data/media"` [services/media-storage/src/media_storage/settings.py:15-15]
- `media_internal_base_url: str = "http://media-storage:8007"` [services/media-storage/src/media_storage/settings.py:16-16]
- `media_allow_private_source_urls: bool = False` [services/media-storage/src/media_storage/settings.py:17-17]
- `internal_api_key: str = ""` [services/media-storage/src/media_storage/settings.py:18-18]
- `admin_api_key: str = ""` [services/media-storage/src/media_storage/settings.py:19-19]
- `alert_webhook_url: str | None = None` [services/media-storage/src/media_storage/settings.py:20-20]
- `log_level: str = "INFO"` [services/media-storage/src/media_storage/settings.py:21-21]

Alembic config sets `script_location = alembic`, `prepend_sys_path = src`, `version_path_separator = os`, and logs `alembic` at `INFO` while `root` and `sqlalchemy.engine` are at `WARN` [services/media-storage/alembic.ini:1-36].

## 8. Errors and edge cases handled
- Unsupported `media_storage_backend` raises `ValueError` during `build_container` [services/media-storage/src/media_storage/bootstrap.py:75-77].
- Request validation errors (`RequestValidationError`) return HTTP `422` with `"input"` stripped and `bytes`/`BaseException` encoded to strings [services/media-storage/src/media_storage/main.py:28-63].
- Blank/whitespace-only `X-Idempotency-Key` raises `InvalidFileError` (`http_status=422`) [services/media-storage/src/media_storage/api/router.py:57-65].
- Multipart store rejects missing/blank `category`, missing `file`, or non-integer `ttl_seconds` with `InvalidFileError` (`http_status=422`) [services/media-storage/src/media_storage/api/router.py:121-143].
- JSON store rejects malformed JSON or `ValidationError` with `InvalidFileError` (`http_status=422`) [services/media-storage/src/media_storage/api/router.py:163-176].
- PATCH /v1/admin/config rejects malformed JSON with `422` and non-object JSON with `400` [services/media-storage/src/media_storage/api/admin_router.py:55-67].
- Worker tasks swallow all `Exception` subclasses, log `error_type` only, and return `None` / `0` so the polling loop continues [services/media-storage/src/media_storage/worker/tasks.py:29-34] [services/media-storage/src/media_storage/worker/tasks.py:46-51].

## 9. Tests
- Contract tests (import `create_app`): test_admin_controls_contract.py (test_1_1b_8_admin_config_toggles_and_storage_capacity_alerts, test_1_1b_9_runtime_category_extensibility_and_invalid_patch, test_1_1b_10_admin_metrics_auth_and_operator_audit) [services/media-storage/tests/contract/test_admin_controls_contract.py:12-12]; test_fix1_logging_and_idempotency_contract.py (test_1_2_fix1_2_all_media_routes_emit_structured_request_logs_without_secrets, test_1_2_fix1_3_whitespace_idempotency_key_rejected_with_422) [services/media-storage/tests/contract/test_fix1_logging_and_idempotency_contract.py:15-15]; test_info_delete_ops_contract.py (test_1_1a_12_get_media_info_active_missing_deleted_and_lazy_expired, test_1_1a_13_delete_media_invalidates_link_and_is_idempotent, test_1_1a_14_batch_delete_dedup_partial_failure_retry_and_bounds, test_1_1a_15_maintenance_writes_paused_storage_errors_and_compensation, test_1_1a_16_auth_enforcement_and_health_endpoints) [services/media-storage/tests/contract/test_info_delete_ops_contract.py:12-12]; test_store_media_contract.py (test_1_1a_7_store_media_multipart_png_chart_image, test_1_1a_8_store_media_source_url_auth_hygiene_and_30d_ttl, test_1_1a_9_store_media_rejects_empty_bad_magic_and_oversized, test_1_1a_10_store_media_source_download_failed_502, test_1_1a_11_idempotency_replay_conflict_and_missing_key) [services/media-storage/tests/contract/test_store_media_contract.py:17-17]; test_temp_link_download_contract.py (test_1_1b_4_temp_link_issue_and_sliding_extension, test_1_1b_5_temp_link_no_accidental_shortening, test_1_1b_6_internal_download_valid_expired_reissued_unknown_and_auth, test_1_1b_7_temp_link_and_download_error_states_and_io_alert) [services/media-storage/tests/contract/test_temp_link_download_contract.py:12-12].
- Integration tests (import `build_container`, `create_app`): test_cleanup_worker_integration.py (test_1_2_10_postgres_daily_cleanup_and_end_to_end_api_metrics, test_1_2_11_postgres_concurrent_claim_due_run_skip_locked, test_1_2_12_postgres_local_volume_zero_orphan_files_across_all_paths) [services/media-storage/tests/integration/test_cleanup_worker_integration.py:15-16]; test_postgres_media_integration.py (test_1_1a_17_postgres_schema_and_end_to_end_lifecycle, test_1_1a_18_concurrent_duplicate_idempotency_key_no_orphan_files) [services/media-storage/tests/integration/test_postgres_media_integration.py:13-14]; test_temp_link_admin_integration.py (test_1_1b_11_postgres_temp_link_download_sliding_and_delete_invalidation, test_1_1b_12_concurrent_temp_link_single_row_same_token, test_1_1b_13_postgres_admin_config_persistence_and_metrics) [services/media-storage/tests/integration/test_temp_link_admin_integration.py:13-14].
- Unit tests: test_cleanup_worker.py (test_1_2_9_worker_runner_ticks_and_cancels_cleanly, test_1_2_13_dockerfile_compose_wiring_and_import_linter) [services/media-storage/tests/unit/test_cleanup_worker.py:1-1].

## 10. Unknowns and gaps
- NOT_IN_CODE: No CORS middleware, rate limiting, or HTTP retry logic in the entry, API, or worker layers. searched: `grep.py "CORSMiddleware|cors|rate|throttle|retry|backoff"` under `services/media-storage/src/media_storage/main.py`, `services/media-storage/src/media_storage/api`, and `services/media-storage/src/media_storage/worker` (only `generate_id` matched the substring `rate`).
- UNKNOWN: `internal_api_key`, `admin_api_key`, and `log_level` are declared on `MediaStorageSettings` [services/media-storage/src/media_storage/settings.py:18-21], but are not referenced in `bootstrap.py` or `main.py` (README notes `shared.auth` reads keys from `os.environ` and `shared.logging.configure_logging` logs at `INFO` [services/media-storage/README.md:49-52]).
- UNKNOWN: Because `_observe_request` logs `request_completed` after `yield` without a `try/finally` block, requests that raise an exception do not emit `request_completed` [services/media-storage/src/media_storage/api/router.py:88-96].
