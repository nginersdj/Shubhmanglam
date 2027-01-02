---
doc: modules/messaging-gateway-entry
title: Messaging Gateway — Entry, API & Worker
kind: module
covers:
  - services/messaging-gateway/*
  - services/messaging-gateway/src/*/*.py
  - services/messaging-gateway/src/*/api/**
  - services/messaging-gateway/src/*/worker/**
verified: true
---

# Messaging Gateway — Entry, API & Worker

## 1. Purpose

This shard covers the packaging, runtime configuration, FastAPI application factory, dependency composition root, HTTP route controllers, request/response schemas, and background asyncio worker runner for the channel-neutral Messaging Gateway Service (WhatsApp v1). [services/messaging-gateway/src/messaging_gateway/__init__.py:1-1]

The FastAPI service exposes health probes, channel webhook endpoints, internal outbound/typing/reachability endpoints, and operator admin endpoints, backed by a container of wired use cases and five background worker loops. [services/messaging-gateway/src/messaging_gateway/main.py:20-46] [services/messaging-gateway/src/messaging_gateway/bootstrap.py:75-104] [services/messaging-gateway/src/messaging_gateway/worker/runner.py:45-149]

## 2. Responsibilities and behaviour

- The container build uses `python:3.13-slim`, installs dependencies with `uv sync --frozen --package messaging-gateway --no-dev`, runs as non-root `appuser`, exposes port `8001`, runs `alembic upgrade head`, and starts `uvicorn --factory messaging_gateway.main:create_app --host 0.0.0.0 --port 8001`. [services/messaging-gateway/Dockerfile:1-35]
- The package targets Python `>=3.13,<3.14` with dependencies `alembic>=1.14`, `pydantic-settings>=2.7`, workspace package `shared`, and `uvicorn>=0.34`, built via `hatchling` from `packages = ["src/messaging_gateway"]`. [services/messaging-gateway/pyproject.toml:1-21]
- Alembic is configured with `script_location = alembic` and `prepend_sys_path = src`. [services/messaging-gateway/alembic.ini:1-4]
- `create_app` resolves `GatewaySettings`, calls `build_container`, stores the result at `app.state.container`, registers shared exception handlers, and mounts `health_router`, `webhook_router`, and `admin_router`. [services/messaging-gateway/src/messaging_gateway/main.py:20-46]
- During FastAPI lifespan startup, the app calls `configure_logging("messaging-gateway")`, seeds `config_store`, and starts `worker_runner`; on shutdown it stops `worker_runner` and disposes `container.engine`. [services/messaging-gateway/src/messaging_gateway/main.py:29-38]
- `build_default_adapter_registry` constructs a `ChannelAdapterRegistry` seeded with `build_whatsapp_adapter()`. [services/messaging-gateway/src/messaging_gateway/bootstrap.py:107-109]
- `_resolve_registry_and_default_channel` falls back to `build_default_adapter_registry()` when `adapter_registry` is omitted, defaults `default_channel` to `"whatsapp"` when `settings.default_channel.strip()` is empty, and raises `ValueError` if `not registry.contains(default_channel)`. [services/messaging-gateway/src/messaging_gateway/bootstrap.py:142-153]
- `build_container` calls `_resolve_registry_and_default_channel`, creates an async SQLAlchemy engine with `pool_pre_ping=True` and `connect_args={"timeout": 5}`, initializes `RuntimeConfigStore` on table `"service_config"` with `ttl_seconds=30.0`, and delegates wiring to `_build_clients`, `_make_uow_factory`, `_build_worker_stack`, `_build_request_use_cases`, and `_assemble_container`. [services/messaging-gateway/src/messaging_gateway/bootstrap.py:314-359]
- `_build_clients` keeps injected clients/alert sink or constructs `build_alert_sink`, `HttpMediaStorageClient`, `HttpVoiceSpeechClient`, and `HttpConversationBrainClient` from `settings`. [services/messaging-gateway/src/messaging_gateway/bootstrap.py:156-180]
- `_build_worker_stack` wires `PruneRecordsUseCase`, `FetchVoiceMediaUseCase`, `FlushBurstUseCase`, `DispatchOutboxUseCase`, and `GatewayWorkerRunner` (passing `config_store.get_all` and `metrics` where required). [services/messaging-gateway/src/messaging_gateway/bootstrap.py:192-232]
- `_build_request_use_cases` wires webhook, outbound, activity, reachability, and admin use cases, passing `default_channel` to `ManageBlocklistUseCase` and `ManageAllowlistUseCase`. [services/messaging-gateway/src/messaging_gateway/bootstrap.py:235-272]
- `resolve_trace_id` returns the `X-Trace-Id` header if present, otherwise `get_trace_id()`, otherwise a new ID from `generate_id("trc_")`. [services/messaging-gateway/src/messaging_gateway/api/dependencies.py:11-19]
- `require_idempotency_key` rejects missing or whitespace-only `X-Idempotency-Key` headers by raising `DomainError` with `http_status=422` and `code="VALIDATION_ERROR"`. [services/messaging-gateway/src/messaging_gateway/api/dependencies.py:22-33]
- GET `/healthz` returns `{"status": "ok"}`, while GET `/readyz` calls `container.check_ready()`, returning HTTP `200` with `{"status": "ready"}` on truthy result or HTTP `503` with `{"status": "not_ready"}` on falsy result or any exception. [services/messaging-gateway/src/messaging_gateway/api/health_router.py:11-27]
- GET `/webhooks/{channel}` (under router `prefix="/v1"`) looks up the adapter via `adapter_registry.get(channel)`, calls `adapter.verify_challenge(dict(request.query_params))`, and returns the result as `PlainTextResponse` (`status_code=200`). [services/messaging-gateway/src/messaging_gateway/api/router.py:24-24] [services/messaging-gateway/src/messaging_gateway/api/router.py:27-35]
- POST `/webhooks/{channel}` (under router `prefix="/v1"`) looks up the adapter via `container.adapter_registry.get(channel)`, verifies auth via `adapter.verify_webhook_signature(request.headers, raw_body)`, parses the raw body as a JSON object (`dict`), calls `container.ingest_webhook.execute(channel, payload, trace_id=trace_id)`, and returns `{"status": "Success"}`. [services/messaging-gateway/src/messaging_gateway/api/router.py:24-24] [services/messaging-gateway/src/messaging_gateway/api/router.py:38-61]
- POST `/messages` (under router `prefix="/v1"`) requires `verify_internal_api_key` and `require_idempotency_key`, passes `payload.turn_id or x_turn_id` to `container.send_message.execute`, and returns the returned envelope as `JSONResponse(status_code=200, content=envelope)`. [services/messaging-gateway/src/messaging_gateway/api/router.py:24-24] [services/messaging-gateway/src/messaging_gateway/api/router.py:64-90]
- POST `/activity/typing` and GET `/users/{channel}/{channel_user_id}/reachability` (under router `prefix="/v1"`) require `verify_internal_api_key` and return `ApiResponse` with `status="Success"` and `trace_id=resolve_trace_id(request)`. [services/messaging-gateway/src/messaging_gateway/api/router.py:24-24] [services/messaging-gateway/src/messaging_gateway/api/router.py:93-132]
- Admin routes under `prefix="/v1/admin"` (GET `/metrics`, GET `/config`, PATCH `/config`, POST `/blocklist`, POST `/allowlist`) all require `verify_admin_api_key` and return `ApiResponse` with `status="Success"`. [services/messaging-gateway/src/messaging_gateway/api/admin_router.py:19-108]
- `GatewayWorkerRunner.start` spawns four polling tasks (`fetch_pending_voice`, `flush_due_bursts`, `dispatch_outbox`, `sweep_stuck_voice`) and optionally `gw-daily-prune` if `self._prune_old_records` is not `None`; `start` is a no-op if `self._tasks` is already non-empty. [services/messaging-gateway/src/messaging_gateway/worker/runner.py:105-149]
- `GatewayWorkerRunner.stop` sets `_stop_event`, cancels all tasks, awaits `asyncio.gather(*self._tasks, return_exceptions=True)`, and clears `self._tasks`. [services/messaging-gateway/src/messaging_gateway/worker/runner.py:151-157]
- The API controller and background worker package initializers contain module docstrings only. [services/messaging-gateway/src/messaging_gateway/api/__init__.py:1-1] [services/messaging-gateway/src/messaging_gateway/worker/__init__.py:1-1]
- The service README documents migration (`uv run --directory services/messaging-gateway alembic upgrade head`), Docker Compose (`docker compose up -d --build messaging-gateway`), local `uvicorn` startup (`uv run uvicorn --factory messaging_gateway.main:create_app --host 0.0.0.0 --port 8001`), and test/lint commands (`pytest`, `ruff`, `mypy`, `lint-imports`, `docker compose config -q`). [services/messaging-gateway/README.md:68-106]

## 3. Public interface

| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `GatewaySettings` | class | `BaseSettings` | Loads 9 runtime env settings with `extra="ignore"`. | [services/messaging-gateway/src/messaging_gateway/settings.py:8-23] |
| `create_app` | function | `(settings: GatewaySettings \| None = None, *, adapter_registry: ChannelAdapterRegistry \| None = None) -> FastAPI` | Builds container, registers lifespan/exception handlers, and includes 3 routers. | [services/messaging-gateway/src/messaging_gateway/main.py:20-46] |
| `GatewayContainer` | dataclass | `@dataclass(slots=True)` | Holds wired engine, config store, `adapter_registry`, clients, metrics, use cases, and worker runner; provides `check_ready() -> bool`. | [services/messaging-gateway/src/messaging_gateway/bootstrap.py:75-104] |
| `build_default_adapter_registry` | function | `() -> ChannelAdapterRegistry` | Builds default `ChannelAdapterRegistry` with `build_whatsapp_adapter()`. | [services/messaging-gateway/src/messaging_gateway/bootstrap.py:107-109] |
| `build_container` | function | `(settings: GatewaySettings, *, adapter_registry: ChannelAdapterRegistryPort \| None = None, media_storage_client: MediaStorageClient \| None = None, voice_speech_client: VoiceSpeechClient \| None = None, brain_client: ConversationBrainClient \| None = None, alert_sink: AlertSink \| None = None) -> GatewayContainer` | Composition root delegating to helper builders to wire DB, config store, registry, clients, use cases, and worker runner. | [services/messaging-gateway/src/messaging_gateway/bootstrap.py:314-359] |
| `resolve_trace_id` | function | `(request: Request) -> str` | Resolves trace ID from header, structlog contextvar, or mints `trc_*`. | [services/messaging-gateway/src/messaging_gateway/api/dependencies.py:11-19] |
| `require_idempotency_key` | async function | `(x_idempotency_key: str \| None = Header(...)) -> str` | Strips and returns mandatory `X-Idempotency-Key` or raises `422`. | [services/messaging-gateway/src/messaging_gateway/api/dependencies.py:22-33] |
| `healthz` | endpoint | GET `/healthz` | Liveness probe returning `{"status": "ok"}`. | [services/messaging-gateway/src/messaging_gateway/api/health_router.py:11-14] |
| `readyz` | endpoint | GET `/readyz` | Readiness probe returning `200` `ready` or `503` `not_ready`. | [services/messaging-gateway/src/messaging_gateway/api/health_router.py:17-27] |
| `verify_channel_webhook` | endpoint | GET `/webhooks/{channel}` (prefix `/v1`) | Delegates webhook subscription challenge verification to the registered adapter. | [services/messaging-gateway/src/messaging_gateway/api/router.py:24-24] [services/messaging-gateway/src/messaging_gateway/api/router.py:27-35] |
| `receive_channel_webhook` | endpoint | POST `/webhooks/{channel}` (prefix `/v1`) | Verifies webhook auth via registered adapter, parses JSON object, invokes `ingest_webhook.execute`. | [services/messaging-gateway/src/messaging_gateway/api/router.py:24-24] [services/messaging-gateway/src/messaging_gateway/api/router.py:38-61] |
| `send_message` | endpoint | POST `/messages` (prefix `/v1`) | Internal-key + idempotency-key outbound message endpoint returning raw envelope JSON (`200`). | [services/messaging-gateway/src/messaging_gateway/api/router.py:24-24] [services/messaging-gateway/src/messaging_gateway/api/router.py:64-90] |
| `show_typing` | endpoint | POST `/activity/typing` (prefix `/v1`) | Internal-key endpoint invoking `show_activity.execute`. | [services/messaging-gateway/src/messaging_gateway/api/router.py:24-24] [services/messaging-gateway/src/messaging_gateway/api/router.py:93-109] |
| `check_reachability` | endpoint | GET `/users/{channel}/{channel_user_id}/reachability` (prefix `/v1`) | Internal-key endpoint invoking `check_reachability.execute`. | [services/messaging-gateway/src/messaging_gateway/api/router.py:24-24] [services/messaging-gateway/src/messaging_gateway/api/router.py:112-132] |
| `get_metrics` | endpoint | GET `/metrics` (prefix `/v1/admin`) | Admin-key endpoint returning `ApiResponse[AdminMetricsData]`. | [services/messaging-gateway/src/messaging_gateway/api/admin_router.py:19-19] [services/messaging-gateway/src/messaging_gateway/api/admin_router.py:22-33] |
| `get_config` | endpoint | GET `/config` (prefix `/v1/admin`) | Admin-key endpoint returning current runtime config dict. | [services/messaging-gateway/src/messaging_gateway/api/admin_router.py:19-19] [services/messaging-gateway/src/messaging_gateway/api/admin_router.py:36-47] |
| `patch_config` | endpoint | PATCH `/config` (prefix `/v1/admin`) | Admin-key endpoint passing `payload` and `operator_id` to `patch_config.execute`. | [services/messaging-gateway/src/messaging_gateway/api/admin_router.py:19-19] [services/messaging-gateway/src/messaging_gateway/api/admin_router.py:50-63] |
| `manage_blocklist` | endpoint | POST `/blocklist` (prefix `/v1/admin`) | Admin-key endpoint executing `BlocklistCommand` (forwarding optional `channel`). | [services/messaging-gateway/src/messaging_gateway/api/admin_router.py:19-19] [services/messaging-gateway/src/messaging_gateway/api/admin_router.py:66-85] |
| `manage_allowlist` | endpoint | POST `/allowlist` (prefix `/v1/admin`) | Admin-key endpoint executing `AllowlistCommand` (forwarding optional `channel`). | [services/messaging-gateway/src/messaging_gateway/api/admin_router.py:19-19] [services/messaging-gateway/src/messaging_gateway/api/admin_router.py:88-108] |
| `AdminBlocklistRequest` | class | `BaseModel` | Fields: `action` (`"add"`, `"remove"`), `channel_user_id`, optional `channel`, optional `reason`. | [services/messaging-gateway/src/messaging_gateway/api/schemas.py:12-18] |
| `AdminAllowlistRequest` | class | `BaseModel` | Fields: `action` (`"add"`, `"remove"`), `channel_user_id`, optional `channel`, `is_tester: bool = False`, optional `note`. | [services/messaging-gateway/src/messaging_gateway/api/schemas.py:21-28] |
| `SendMessageRequest` | class | `BaseModel` | Fields: `channel`, `channel_user_id`, `message_type` (`"text"`, `"voice"`, `"image"`, `"interactive"`), optional `text`, `media_id`, `caption`, `fallback_text`, `interactive` (`InteractivePayload`), `turn_id`. | [services/messaging-gateway/src/messaging_gateway/api/schemas.py:31-42] |
| `TypingRequest` | class | `BaseModel` | Fields: `channel`, `channel_user_id`. | [services/messaging-gateway/src/messaging_gateway/api/schemas.py:45-49] |
| `AdminMetricsData` | class | `BaseModel` | 13 integer counters defaulting to `0`. | [services/messaging-gateway/src/messaging_gateway/api/schemas.py:52-65] |
| `GatewayWorkerRunner` | class | `GatewayWorkerRunner(...)` | Manages polling asyncio tasks (`start`, `stop`) and daily IST prune loop. | [services/messaging-gateway/src/messaging_gateway/worker/runner.py:45-157] |
| `run_fetch_pending_voice` | async function | `(use_case: FetchVoiceMediaUseCase) -> int` | Delegates to `use_case.execute_once()`. | [services/messaging-gateway/src/messaging_gateway/worker/tasks.py:19-20] |
| `run_flush_due_bursts` | async function | `(use_case: FlushBurstUseCase) -> int` | Delegates to `use_case.execute_once()`. | [services/messaging-gateway/src/messaging_gateway/worker/tasks.py:23-24] |
| `run_sweep_stuck_voice` | async function | `(use_case: FlushBurstUseCase) -> int` | Delegates to `use_case.sweep_stuck_voice()`. | [services/messaging-gateway/src/messaging_gateway/worker/tasks.py:27-28] |
| `run_dispatch_outbox` | async function | `(use_case: DispatchOutboxUseCase) -> int` | Delegates to `use_case.execute_once()`. | [services/messaging-gateway/src/messaging_gateway/worker/tasks.py:31-32] |
| `run_daily_prune` | async function | `(use_case: PruneRecordsUseCase) -> int` | Executes `use_case.execute()` and returns `sum(counts.values())`. | [services/messaging-gateway/src/messaging_gateway/worker/tasks.py:35-37] |

## 4. Data and state

- `GatewayContainer` holds runtime state/handles including `engine`, `session_factory`, `config_store`, `adapter_registry`, `alert_sink`, `metrics`, clients, use cases, and `worker_runner`. [services/messaging-gateway/src/messaging_gateway/bootstrap.py:75-100]
- `AdminMetricsData` defines 13 integer fields defaulting to `0`: `inbound_received`, `inbound_deduped`, `inbound_blocked`, `inbound_paused`, `bursts_flushed`, `stt_succeeded`, `stt_failed`, `outbound_accepted`, `outbound_window_closed`, `outbound_failed`, `outbound_uncertain`, `outbox_pending`, `outbox_dead_letter`. [services/messaging-gateway/src/messaging_gateway/api/schemas.py:52-65]
- Request schemas (`AdminBlocklistRequest`, `AdminAllowlistRequest`, `SendMessageRequest`, `TypingRequest`) all set `ConfigDict(extra="ignore")` and require `min_length=1` on `channel_user_id` and `channel` (optional on admin schemas). [services/messaging-gateway/src/messaging_gateway/api/schemas.py:12-49]
- `GatewayWorkerRunner` keeps `_stop_event` (`asyncio.Event`) and `_tasks` (`list[asyncio.Task[None]]`), and schedules the daily prune against `_IST = ZoneInfo("Asia/Kolkata")` at `hour=3, minute=0, second=0`. [services/messaging-gateway/src/messaging_gateway/worker/runner.py:34-42] [services/messaging-gateway/src/messaging_gateway/worker/runner.py:68-69]

## 5. Key flows

### App startup and shutdown
1. `create_app` resolves `settings or GatewaySettings()` and calls `build_container(resolved_settings, adapter_registry=adapter_registry)`. [services/messaging-gateway/src/messaging_gateway/main.py:26-27]
2. On lifespan enter, it calls `configure_logging("messaging-gateway")`, `await container.config_store.startup_seed()`, and `await container.worker_runner.start()`. [services/messaging-gateway/src/messaging_gateway/main.py:31-33]
3. On lifespan exit, it calls `await container.worker_runner.stop()` and `await container.engine.dispose()`. [services/messaging-gateway/src/messaging_gateway/main.py:36-38]

### Inbound channel webhook (POST `/webhooks/{channel}`)
1. Looks up `adapter = container.adapter_registry.get(channel)` and reads raw bytes with `await request.body()`. [services/messaging-gateway/src/messaging_gateway/api/router.py:44-46]
2. Calls `adapter.verify_webhook_signature(request.headers, raw_body)`; on falsy result, raises `WebhookSignatureError()`. [services/messaging-gateway/src/messaging_gateway/api/router.py:48-49]
3. Parses `raw_body` with `json.loads`; raises `InvalidGatewayInputError` on `JSONDecodeError`, `UnicodeDecodeError`, or non-`dict` payload. [services/messaging-gateway/src/messaging_gateway/api/router.py:51-57]
4. Resolves `trace_id`, awaits `container.ingest_webhook.execute(channel, payload, trace_id=trace_id)`, and returns `{"status": "Success"}`. [services/messaging-gateway/src/messaging_gateway/api/router.py:59-61]

### Background polling and daily prune loops
1. `start` spawns `gw-fetch-pending-voice` (`voice_poll_sec: float = 1.0`), `gw-flush-due-bursts` (`burst_poll_sec: float = 1.0`), `gw-dispatch-outbox` (`outbox_poll_sec: float = 2.0`), and `gw-sweep-stuck-voice` (`stuck_sweep_sec: float = 15.0`). [services/messaging-gateway/src/messaging_gateway/worker/runner.py:55-58] [services/messaging-gateway/src/messaging_gateway/worker/runner.py:109-142]
2. Each `_poll_loop` invokes its task function, logs any exception with `"worker_loop_error"`, and waits on `_stop_event` with `timeout=interval_sec`. [services/messaging-gateway/src/messaging_gateway/worker/runner.py:71-87]
3. If `self._prune_old_records` is not `None`, `start` also spawns `gw-daily-prune`, which waits `_seconds_until_next_0300_ist()` (minimum `1.0` second) and invokes `run_daily_prune(prune_uc)`. [services/messaging-gateway/src/messaging_gateway/worker/runner.py:37-42] [services/messaging-gateway/src/messaging_gateway/worker/runner.py:89-103] [services/messaging-gateway/src/messaging_gateway/worker/runner.py:143-149]

## 6. Dependencies

- Internal (`shared`): `shared.errors` (`register_exception_handlers`, `DomainError`), `shared.logging` (`configure_logging`, `get_trace_id`, `get_logger`), `shared.ids` (`generate_id`), `shared.auth` (`verify_internal_api_key`, `verify_admin_api_key`), `shared.envelope` (`ApiResponse`), `shared.alerts` (`AlertSink`, `build_alert_sink`), `shared.config_store` (`PostgresConfigRepository`, `RuntimeConfigStore`). [services/messaging-gateway/src/messaging_gateway/main.py:9-10] [services/messaging-gateway/src/messaging_gateway/api/dependencies.py:6-8] [services/messaging-gateway/src/messaging_gateway/api/router.py:10-11] [services/messaging-gateway/src/messaging_gateway/api/admin_router.py:8-9] [services/messaging-gateway/src/messaging_gateway/bootstrap.py:8-9] [services/messaging-gateway/src/messaging_gateway/worker/runner.py:11-11]
- Internal (`messaging_gateway`): bootstrap.py imports clients, database repositories/uow, WhatsApp providers, application use cases and metrics, `domain.rules`, `ports.clients`, `ports.providers` (aliasing `ChannelAdapterRegistry` as `ChannelAdapterRegistryPort`), `settings`, and `worker.runner`. [services/messaging-gateway/src/messaging_gateway/bootstrap.py:17-72]
- Internal (API and worker layers): router.py imports `SendMessageCommand` and `domain.errors`; schemas.py imports `InteractivePayload` from `domain.messages`; admin_router.py imports `application.dto`; tasks.py and runner.py import the four worker use cases. [services/messaging-gateway/src/messaging_gateway/api/router.py:18-22] [services/messaging-gateway/src/messaging_gateway/api/schemas.py:9-9] [services/messaging-gateway/src/messaging_gateway/api/admin_router.py:17-17] [services/messaging-gateway/src/messaging_gateway/worker/tasks.py:5-16] [services/messaging-gateway/src/messaging_gateway/worker/runner.py:13-31]
- External: `fastapi` (`FastAPI`, `Depends`, `Header`, `Request`, `JSONResponse`, `PlainTextResponse`), `pydantic` (`BaseModel`, `ConfigDict`, `Field`), `pydantic_settings` (`BaseSettings`, `SettingsConfigDict`), `sqlalchemy.ext.asyncio` (`AsyncEngine`, `AsyncSession`, `async_sessionmaker`, `create_async_engine`), `uvicorn` (container CMD), `alembic` (container CMD). [services/messaging-gateway/src/messaging_gateway/main.py:8-8] [services/messaging-gateway/src/messaging_gateway/api/router.py:8-9] [services/messaging-gateway/src/messaging_gateway/api/schemas.py:7-7] [services/messaging-gateway/src/messaging_gateway/settings.py:5-5] [services/messaging-gateway/src/messaging_gateway/bootstrap.py:10-15] [services/messaging-gateway/Dockerfile:35-35]

## 7. Configuration

All settings are defined on `GatewaySettings` with `model_config = SettingsConfigDict(extra="ignore")` (loaded from environment variables by `pydantic_settings`). [services/messaging-gateway/src/messaging_gateway/settings.py:5-23]

| Field | Default | Source |
|---|---|---|
| `database_url` | `"postgresql+asyncpg://postgres:postgres@localhost:5433/db_gateway"` | [services/messaging-gateway/src/messaging_gateway/settings.py:13-15] |
| `internal_api_key` | `""` | [services/messaging-gateway/src/messaging_gateway/settings.py:16-16] |
| `admin_api_key` | `""` | [services/messaging-gateway/src/messaging_gateway/settings.py:17-17] |
| `default_channel` | `""` | [services/messaging-gateway/src/messaging_gateway/settings.py:18-18] |
| `media_storage_url` | `"http://media-storage:8007"` | [services/messaging-gateway/src/messaging_gateway/settings.py:19-19] |
| `voice_speech_url` | `"http://voice-speech:8002"` | [services/messaging-gateway/src/messaging_gateway/settings.py:20-20] |
| `conversation_brain_url` | `"http://conversation-brain:8004"` | [services/messaging-gateway/src/messaging_gateway/settings.py:21-21] |
| `alert_webhook_url` | `""` | [services/messaging-gateway/src/messaging_gateway/settings.py:22-22] |
| `log_level` | `"INFO"` | [services/messaging-gateway/src/messaging_gateway/settings.py:23-23] |

The service README also documents adapter-level `GATEWAY_WHATSAPP__MODE`, `GATEWAY_WHATSAPP__API_BASE_URL`, `GATEWAY_WHATSAPP__API_VERSION`, `GATEWAY_WHATSAPP__TIMEOUT_SEC`, `GATEWAY_WHATSAPP__PHONE_NUMBER_ID`, `GATEWAY_WHATSAPP__ACCESS_TOKEN`, `GATEWAY_WHATSAPP__APP_SECRET`, `GATEWAY_WHATSAPP__VERIFY_TOKEN`, and `GATEWAY_WHATSAPP__FAKE_MEDIA_BASE_URL` settings. [services/messaging-gateway/README.md:53-61]

## 8. Errors and edge cases handled

- `_resolve_registry_and_default_channel` (called by `build_container`) raises `ValueError` when `default_channel` (defaulting to `"whatsapp"`) is not registered in `registry`. [services/messaging-gateway/src/messaging_gateway/bootstrap.py:142-153] [services/messaging-gateway/src/messaging_gateway/bootstrap.py:324-326]
- `readyz` catches any `Exception` from `container.check_ready()` and maps it to HTTP `503` `{"status": "not_ready"}`. [services/messaging-gateway/src/messaging_gateway/api/health_router.py:21-27]
- `require_idempotency_key` raises `DomainError` (`422`, `code="VALIDATION_ERROR"`) when `X-Idempotency-Key` is missing or blank. [services/messaging-gateway/src/messaging_gateway/api/dependencies.py:26-32]
- `receive_channel_webhook` raises `WebhookSignatureError` when `adapter.verify_webhook_signature` returns falsy, and `InvalidGatewayInputError` on malformed JSON, UTF-8 decode error, or non-object JSON payload. [services/messaging-gateway/src/messaging_gateway/api/router.py:39-57]
- `GatewayWorkerRunner._poll_loop` and `_daily_prune_loop` catch `Exception`, log `"worker_loop_error"` with `loop` and `error_type`, and continue running until `_stop_event` is set. [services/messaging-gateway/src/messaging_gateway/worker/runner.py:77-87] [services/messaging-gateway/src/messaging_gateway/worker/runner.py:90-103]
- `_seconds_until_next_0300_ist` adds one day when 03:00 IST has already passed today and clamps the return value with `max(..., 1.0)`. [services/messaging-gateway/src/messaging_gateway/worker/runner.py:37-42]

## 9. Tests

- Contract tests in `services/messaging-gateway/tests/contract/test_4_1a_webhooks_admin_contract.py` include `test_4_1a_09_whatsapp_webhook_get_challenge`, `test_4_1a_10_whatsapp_webhook_post_hmac_verification`, `test_4_1a_11_admin_endpoints_enforce_api_key_and_operator_id`, `test_4_1a_12_admin_config_patch_rejects_invalid_values`, `test_4_1a_13_healthz_and_readyz_contract`, and `test_4_1a_18_domain_purity_and_api_layer_import_boundaries`. [services/messaging-gateway/tests/contract/test_4_1a_webhooks_admin_contract.py:52-281]
- Contract tests in `services/messaging-gateway/tests/contract/test_4_2_outbound_admin_contract.py` include `test_4_2_17_internal_and_admin_auth_and_header_validation` and `test_4_2_17_admin_metrics_envelope_contract`. [services/messaging-gateway/tests/contract/test_4_2_outbound_admin_contract.py:84-265]
- `create_app` is also exercised in `services/messaging-gateway/tests/integration/test_4_1a_schema_admin_gating_integration.py`, `services/messaging-gateway/tests/integration/test_4_2_fix1_integration.py`, `services/messaging-gateway/tests/integration/test_4_2_outbound_receipts_pruning_integration.py`, and `services/messaging-gateway/tests/unit/test_4_2_outbound_reachability_receipts_unit.py`. [services/messaging-gateway/tests/integration/test_4_1a_schema_admin_gating_integration.py:23-23] [services/messaging-gateway/tests/integration/test_4_2_fix1_integration.py:27-27] [services/messaging-gateway/tests/integration/test_4_2_outbound_receipts_pruning_integration.py:27-27] [services/messaging-gateway/tests/unit/test_4_2_outbound_reachability_receipts_unit.py:42-42]

## 10. Unknowns and gaps

- NOT_IN_CODE: no CORS middleware, custom FastAPI middleware, or rate limiting is registered in `main.py` or `api/`. searched: `grep "cors|CORS|middleware|add_middleware|rate|throttle|limit" --path services/messaging-gateway/src/messaging_gateway/main.py` and `services/messaging-gateway/src/messaging_gateway/api`.
- UNKNOWN: exact behaviour of `shared.auth.verify_internal_api_key`, `shared.auth.verify_admin_api_key`, `shared.errors.register_exception_handlers`, and `shared.config_store.RuntimeConfigStore` (defined outside this shard in `libs/shared`).
- UNKNOWN: `GatewaySettings.log_level` is declared in `settings.py` but not passed to `configure_logging("messaging-gateway")` in `main.py`. [services/messaging-gateway/src/messaging_gateway/settings.py:23-23] [services/messaging-gateway/src/messaging_gateway/main.py:31-31]
- UNKNOWN: PATCH `/v1/admin/config` accepts an untyped `dict[str, Any]` at the router boundary; schema validation happens inside the application use case (outside this shard). [services/messaging-gateway/src/messaging_gateway/api/admin_router.py:50-58]
- Deferred items noted in the service README are full-stack `docker compose up` E2E verification across all 7 services and human verification against the real Meta WhatsApp Cloud API. [services/messaging-gateway/README.md:20-22]
