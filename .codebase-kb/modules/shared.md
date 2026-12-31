---
doc: modules/shared
title: Shared Utilities (libs/shared)
kind: module
covers:
  - libs/**
verified: true
---

# Shared Utilities (libs/shared)

## 1. Purpose
The `shared` package provides cross-cutting utilities for Shubhmanglam v1 microservices. [libs/shared/pyproject.toml:1-4]
Its README scopes the package to transport envelopes, IDs, auth dependencies, error handling, structured logging, alerting, `KeyValueStore`/`LockStore`, runtime config helpers, and the internal `httpx` client. [libs/shared/README.md:5-5]
The root module re-exports 35 symbols in `__all__` from nine submodules. [libs/shared/src/shared/__init__.py:3-47] [libs/shared/src/shared/__init__.py:49-85]

## 2. Responsibilities and behaviour
- The ID generator emits prefixed RFC 9562 UUIDv7 strings for the 31 prefixes in `ALLOWED_PREFIXES`. [libs/shared/src/shared/ids.py:10-44] [libs/shared/src/shared/ids.py:51-85]
- `_next_uuidv7` serializes timestamp and counter updates under `_LOCK`, seeding `_LAST_RAND_A` with 11 random bits on a new millisecond and incrementing within the same millisecond. [libs/shared/src/shared/ids.py:51-68]
- When `_LAST_RAND_A` exceeds 0x0FFF, `_next_uuidv7` increments `_LAST_TIMESTAMP_MS` and resets `_LAST_RAND_A` to `0`. [libs/shared/src/shared/ids.py:62-66]
- All envelope models set `extra="ignore"` via `ConfigDict` to discard unknown input fields. [libs/shared/src/shared/envelope.py:14-14] [libs/shared/src/shared/envelope.py:24-24] [libs/shared/src/shared/envelope.py:36-36] [libs/shared/src/shared/envelope.py:45-45] [libs/shared/src/shared/envelope.py:56-56]
- `Money.amount_minor` uses `StrictInt` with default `currency` `"INR"`. [libs/shared/src/shared/envelope.py:37-39]
- `register_exception_handlers` registers handlers for `DomainError`, `StarletteHTTPException`, `RequestValidationError`, and `Exception` on a `FastAPI` app. [libs/shared/src/shared/errors.py:157-162]
- `_resolve_trace_id` returns `X-Trace-Id` from request headers, else `get_trace_id()` from contextvars, else a new `trc_` ID via `generate_id`. [libs/shared/src/shared/errors.py:37-45]
- `make_validation_error_handler` strips the `"input"` key from each validation error dict and encodes errors with `jsonable_encoder` using custom encoders for `BaseException` and `bytes`. [libs/shared/src/shared/errors.py:92-112]
- `_handle_unhandled_error` logs `unhandled_exception` with `path`, `trace_id`, and `exc_info`, then returns HTTP `500` with `code` `"INTERNAL_ERROR"` and a static message. [libs/shared/src/shared/errors.py:134-154]
- `verify_whatsapp_signature` requires a `"sha256="` prefix, lowercases the hex suffix, computes HMAC-SHA256, and compares in constant time with `hmac.compare_digest`. [libs/shared/src/shared/auth.py:14-30]
- `verify_razorpay_signature` compares the lowercased signature against HMAC-SHA256 hex digest using `hmac.compare_digest`. [libs/shared/src/shared/auth.py:14-19] [libs/shared/src/shared/auth.py:33-38]
- `_verify_api_key_and_header` checks the configured env var key with `_constant_time_equals` (raising HTTP `401` on mismatch/missing) and checks the stripped identity header (raising HTTP `403` when blank). [libs/shared/src/shared/auth.py:41-68]
- `configure_logging` configures `structlog` with UTC ISO timestamps, log level, `_inject_context`, `format_exc_info`, and `JSONRenderer`, filtering at `logging.INFO`. [libs/shared/src/shared/logging.py:42-59]
- `bind_log_context` stores `trace_id`, `turn_id`, and merged extra fields in contextvars and resets their tokens in `finally`. [libs/shared/src/shared/logging.py:68-97]
- `build_alert_sink` always includes `StdoutJsonAlertSink` and wraps it with `WebhookAlertSink` inside `CompositeAlertSink` only when `resolved_url` is non-empty. [libs/shared/src/shared/alerts.py:98-113]
- `WebhookAlertSink.emit` POSTs the alert JSON and logs `alert_webhook_delivery_failed` on error HTTP statuses or `httpx.HTTPError` without re-raising. [libs/shared/src/shared/alerts.py:61-84]
- `InMemoryKeyValueStore` supports `get`, `set` (with optional `ttl_seconds`), `delete`, and `cleanup_expired`. [libs/shared/src/shared/kv_store.py:58-95]
- `PostgresKeyValueStore` stores entries in a SQLAlchemy `Table` with columns `key`, `value_json` (`JSONB`), `expires_at`, and `updated_at`, upserting via `pg_insert`. [libs/shared/src/shared/kv_store.py:129-194]
- `_advisory_lock_id` hashes the key with `blake2b` (`digest_size=8`) into a signed 64-bit integer. [libs/shared/src/shared/kv_store.py:123-126]
- `PostgresLockStore.acquire` executes `pg_advisory_lock` or `pg_try_advisory_lock` and unlocks with `pg_advisory_unlock` in `finally`. [libs/shared/src/shared/kv_store.py:218-252]
- On unlock failure in `PostgresLockStore.acquire`, `conn.invalidate()` is called and the exception is re-raised only if no body exception is active. [libs/shared/src/shared/kv_store.py:242-256]
- `RuntimeConfigStore` caches entries from `ConfigRepository.get_all()` for `ttl_seconds` (default `30.0`), guards against stale concurrent loads with `_cache_version`, and invalidates on `startup_seed`, `set`, and `patch`. [libs/shared/src/shared/config_store.py:180-266]
- `RuntimeConfigStore.patch` delegates atomically to `upsert_many` when the repository matches `_BatchUpsertRepository`; otherwise it calls `upsert` per key and invalidates in `finally`. [libs/shared/src/shared/config_store.py:246-266]
- `SharedHttpClient._build_headers` sets `X-Caller-Service`, `X-Internal-Api-Key`, optionally `X-Trace-Id` and `X-Turn-Id` from contextvars (when not already present), and `X-Idempotency-Key` when provided. [libs/shared/src/shared/http_client.py:39-60]

## 3. Public interface
| Symbol | Kind | Signature | Behaviour | Source |
| :--- | :--- | :--- | :--- | :--- |
| `ALLOWED_PREFIXES` | const | `frozenset[str]` | 31 permitted ID prefixes (`usr_`..`ntf_`) | [libs/shared/src/shared/ids.py:10-44] |
| `generate_id` | function | `(prefix: str) -> str` | Generates prefixed RFC 9562 UUIDv7; raises `ValueError` for unknown prefix | [libs/shared/src/shared/ids.py:81-85] |
| `ErrorDetail` | class | `BaseModel` | Error payload with `code`, `message`, optional `details` | [libs/shared/src/shared/envelope.py:11-18] |
| `ApiResponse` | class | `ApiResponse[T](BaseModel)` | Envelope with `schema_version`, `status`, `data`, `error`, `trace_id` | [libs/shared/src/shared/envelope.py:21-30] |
| `Money` | class | `BaseModel` | `amount_minor: StrictInt`, `currency: str = "INR"` | [libs/shared/src/shared/envelope.py:33-39] |
| `PaginationCursor` | class | `BaseModel` | `limit`, `cursor`, `next_cursor`, `has_more` | [libs/shared/src/shared/envelope.py:42-50] |
| `SignalEnvelope` | class | `SignalEnvelope[T](BaseModel)` | Event envelope with `schema_version`, `event_id`, `event_type`, `occurred_at`, `trace_id`, `turn_id`, `payload` | [libs/shared/src/shared/envelope.py:53-64] |
| `DomainError` | class | `Exception` | Stores `http_status`, `domain_status`, `message`, `details`, `code` | [libs/shared/src/shared/errors.py:18-35] |
| `make_validation_error_handler` | function | `(status: str = "Invalid Input") -> Any` | Returns 422 handler stripping `"input"` (not re-exported from package root) | [libs/shared/src/shared/errors.py:92-128] |
| `register_exception_handlers` | function | `(app: FastAPI) -> None` | Registers global error handlers on `app` | [libs/shared/src/shared/errors.py:157-162] |
| `verify_whatsapp_signature` | function | `(payload: bytes, signature: str, secret: str) -> bool` | Checks `sha256=<hex>` HMAC-SHA256 | [libs/shared/src/shared/auth.py:22-30] |
| `verify_razorpay_signature` | function | `(payload: bytes, signature: str, secret: str) -> bool` | Checks `<hex>` HMAC-SHA256 | [libs/shared/src/shared/auth.py:33-38] |
| `verify_internal_api_key` | async fn | `(x_internal_api_key, x_caller_service) -> str` | FastAPI dependency validating `INTERNAL_API_KEY` and `X-Caller-Service` | [libs/shared/src/shared/auth.py:71-82] |
| `verify_admin_api_key` | async fn | `(x_admin_api_key, x_operator_id) -> str` | FastAPI dependency validating `ADMIN_API_KEY` and `X-Operator-Id` | [libs/shared/src/shared/auth.py:85-96] |
| `configure_logging` | function | `(service_name: str, *, stream: TextIO \| None = None) -> None` | Configures `structlog` JSON logger and module `_service_name` | [libs/shared/src/shared/logging.py:42-59] |
| `get_logger` | function | `(name: str \| None = None) -> FilteringBoundLogger` | Returns bound `structlog` logger | [libs/shared/src/shared/logging.py:62-65] |
| `bind_log_context` | ctx mgr | `(*, trace_id=None, turn_id=None, **extra) -> Iterator[None]` | Temporarily binds contextvar log fields | [libs/shared/src/shared/logging.py:68-97] |
| `get_trace_id` | function | `() -> str \| None` | Reads `_trace_id_var` | [libs/shared/src/shared/logging.py:100-102] |
| `get_turn_id` | function | `() -> str \| None` | Reads `_turn_id_var` | [libs/shared/src/shared/logging.py:105-107] |
| `AlertPayload` | class | `BaseModel` | Alert fields `service`, `severity`, `category`, `message`, `context` | [libs/shared/src/shared/alerts.py:17-26] |
| `AlertSink` | protocol | `async emit(alert: AlertPayload) -> None` | Pluggable alert sink protocol | [libs/shared/src/shared/alerts.py:29-32] |
| `StdoutJsonAlertSink` | class | `(stream: TextIO \| None = None)` | Writes JSON line to `stream` or `sys.stdout` and flushes | [libs/shared/src/shared/alerts.py:35-44] |
| `WebhookAlertSink` | class | `(webhook_url, *, client=None, timeout_seconds=5.0)` | Best-effort HTTP POST alert sink | [libs/shared/src/shared/alerts.py:47-84] |
| `CompositeAlertSink` | class | `(sinks: Sequence[AlertSink])` | Sequentially emits alert to each sink in `self.sinks` | [libs/shared/src/shared/alerts.py:87-95] |
| `build_alert_sink` | function | `(webhook_url=None, *, stream=None, client=None) -> AlertSink` | Builds stdout sink or composite stdout + webhook sink | [libs/shared/src/shared/alerts.py:98-113] |
| `KeyValueStore` | protocol | `get`, `set`, `delete`, `cleanup_expired` | TTL-aware key-value protocol | [libs/shared/src/shared/kv_store.py:30-44] |
| `LockStore` | protocol | `acquire(key, *, blocking=False)` | Async context manager lock protocol | [libs/shared/src/shared/kv_store.py:47-55] |
| `InMemoryKeyValueStore` | class | `(*, clock=time.monotonic)` | In-memory TTL key-value store | [libs/shared/src/shared/kv_store.py:58-95] |
| `InMemoryLockStore` | class | `()` | In-memory `asyncio.Lock` store | [libs/shared/src/shared/kv_store.py:98-120] |
| `PostgresKeyValueStore` | class | `(engine: AsyncEngine, *, table_name="kv_store")` | Postgres `JSONB` TTL store with `ensure_table` | [libs/shared/src/shared/kv_store.py:129-209] |
| `PostgresLockStore` | class | `(engine: AsyncEngine)` | Postgres session advisory lock store | [libs/shared/src/shared/kv_store.py:212-256] |
| `ConfigEntry` | dataclass | `(key, value, updated_at, updated_by)` | Frozen runtime config entry | [libs/shared/src/shared/config_store.py:17-24] |
| `ConfigRepository` | protocol | `get_all`, `seed_missing`, `upsert` | Persistence protocol for `service_config` | [libs/shared/src/shared/config_store.py:27-45] |
| `PostgresConfigRepository` | class | `(engine: AsyncEngine, *, table_name="service_config")` | Postgres implementation with `ensure_table` and `upsert_many` | [libs/shared/src/shared/config_store.py:60-177] |
| `RuntimeConfigStore` | class | `(repo, defaults, *, ttl_seconds=30.0, clock=time.monotonic)` | Cached config store (`invalidate`, `startup_seed`, `get`, `get_entry`, `get_all`, `set`, `patch`) | [libs/shared/src/shared/config_store.py:180-266] |
| `SharedHttpClient` | class | `(*, caller_service, internal_api_key, base_url="", transport=None, timeout_seconds=30.0)` | Async HTTP client with `request`, `get`, `post`, `aclose`, async context manager | [libs/shared/src/shared/http_client.py:12-121] |

## 4. Data and state
- `PostgresKeyValueStore` defines table `table_name` (default `"kv_store"`) with `key` (`Text`, PK), `value_json` (`JSONB`, non-null), `expires_at` (`DateTime(timezone=True)`, nullable), and `updated_at` (`DateTime(timezone=True)`, non-null). [libs/shared/src/shared/kv_store.py:132-142]
- `PostgresConfigRepository` defines table `table_name` (default `"service_config"`) with `key` (`Text`, PK), `value_json` (`JSONB`, non-null), `updated_at` (`DateTime(timezone=True)`, non-null), and `updated_by` (`Text`, non-null). [libs/shared/src/shared/config_store.py:63-78]
- The logging module holds module-level `_service_name` (default `"unknown"`) and three `ContextVar` slots: `shared_trace_id`, `shared_turn_id`, and `shared_extra_log_context`. [libs/shared/src/shared/logging.py:14-20]
- The IDs module holds module-level `_LOCK`, `_LAST_TIMESTAMP_MS`, and `_LAST_RAND_A` for monotonic UUIDv7 generation. [libs/shared/src/shared/ids.py:46-48]
- `InMemoryKeyValueStore` holds `_entries: dict[str, tuple[str, float | None]]`. [libs/shared/src/shared/kv_store.py:61-63]
- `InMemoryLockStore` holds `_locks: dict[str, asyncio.Lock]`. [libs/shared/src/shared/kv_store.py:98-102]
- `RuntimeConfigStore` holds `_cache`, `_cache_expires_at`, and `_cache_version` in memory. [libs/shared/src/shared/config_store.py:194-196]

## 5. Key flows
### HTTP error handling flow
1. FastAPI invokes `_handle_domain_error`, `_handle_http_exception`, `_handle_validation_error`, or `_handle_unhandled_error`. [libs/shared/src/shared/errors.py:157-162]
2. Each handler resolves the trace ID from `X-Trace-Id`, `get_trace_id()`, or `generate_id("trc_")`. [libs/shared/src/shared/errors.py:37-45]
3. Each handler builds an `ApiResponse[None]` with `ErrorDetail` and returns a `JSONResponse`. [libs/shared/src/shared/errors.py:48-154]
4. `_handle_http_exception` labels `404` as `"Not Found"` and other codes as `"HTTP Error"`, preserving `exc.headers`. [libs/shared/src/shared/errors.py:67-85]

### RuntimeConfigStore read/write flow
1. `startup_seed` calls `self._repo.seed_missing(self._defaults, updated_by="system")` and calls `invalidate()`. [libs/shared/src/shared/config_store.py:217-219]
2. `_load_entries` returns `_cache` when `now < self._cache_expires_at`; otherwise it fetches `self._repo.get_all()` and updates `_cache` only if `_cache_version` is unchanged. [libs/shared/src/shared/config_store.py:204-215]
3. `get` checks loaded entries, falls back to `_defaults`, and raises `KeyError` if absent from both. [libs/shared/src/shared/config_store.py:221-227]
4. `get_entry` returns the `ConfigEntry` from loaded entries or raises `KeyError` (does not fall back to defaults). [libs/shared/src/shared/config_store.py:229-233]
5. `set` and `patch` persist updates via the repository and call `invalidate()`. [libs/shared/src/shared/config_store.py:241-266]

### SharedHttpClient outbound request flow
1. `_ensure_client` lazily creates `httpx.AsyncClient` using `_base_url`, `_transport`, and `_timeout_seconds`. [libs/shared/src/shared/http_client.py:30-37]
2. `_build_headers` copies caller headers, overwrites `X-Caller-Service` and `X-Internal-Api-Key`, propagates `X-Trace-Id`/`X-Turn-Id` if unset, and adds `X-Idempotency-Key` if given. [libs/shared/src/shared/http_client.py:39-60]
3. `request` forwards `method`, `url`, `headers`, `json`, and `params` to `client.request`. [libs/shared/src/shared/http_client.py:72-84]

## 6. Dependencies
- Internal: none (intra-package imports only, such as `shared.envelope`, `shared.errors`, `shared.ids`, and `shared.logging`). [libs/shared/src/shared/__init__.py:3-47]
- External: `asyncpg>=0.30`, `fastapi>=0.168,<0.169`, `httpx>=0.28`, `pydantic>=2.14,<2.15`, `sqlalchemy[asyncio]>=2.1,<2.2`, `structlog>=24.4`. [libs/shared/pyproject.toml:6-13]
- Build backend: `hatchling` packaging `libs/shared/src/shared` for Python `>=3.13,<3.14`. [libs/shared/pyproject.toml:5-20]
- Stdlib modules in `libs/shared/src/shared/ids.py`: `secrets`, `threading`, `time`, `uuid`. [libs/shared/src/shared/ids.py:5-8]
- Additional stdlib modules in `libs/shared/src/shared`: `asyncio`, `hashlib`, `json`, `collections.abc`, `contextlib`, `datetime`, `typing`. [libs/shared/src/shared/kv_store.py:5-12]

## 7. Configuration
| Variable / Setting | Default | Where Read | Effect | Source |
| :--- | :--- | :--- | :--- | :--- |
| `INTERNAL_API_KEY` | `""` | `verify_internal_api_key` via `_verify_api_key_and_header` | Required secret matching `X-Internal-Api-Key` | [libs/shared/src/shared/auth.py:41-68] [libs/shared/src/shared/auth.py:71-82] |
| `ADMIN_API_KEY` | `""` | `verify_admin_api_key` via `_verify_api_key_and_header` | Required secret matching `X-Admin-Api-Key` | [libs/shared/src/shared/auth.py:41-68] [libs/shared/src/shared/auth.py:85-96] |
| `ALERT_WEBHOOK_URL` | `""` | `build_alert_sink` | Enables `WebhookAlertSink` when non-empty after `strip()` | [libs/shared/src/shared/alerts.py:105-113] |
| `WebhookAlertSink.timeout_seconds` | `5.0` | `WebhookAlertSink.__init__` | HTTP timeout for webhook POST | [libs/shared/src/shared/alerts.py:54-59] |
| `RuntimeConfigStore.ttl_seconds` | `30.0` | `RuntimeConfigStore.__init__` | In-memory cache TTL in seconds | [libs/shared/src/shared/config_store.py:187-196] |
| `SharedHttpClient.timeout_seconds` | `30.0` | `SharedHttpClient.__init__` | HTTP timeout for outbound `httpx.AsyncClient` | [libs/shared/src/shared/http_client.py:21-28] |
| `PostgresKeyValueStore.table_name` | `"kv_store"` | `PostgresKeyValueStore.__init__` | Table name for Postgres KV store | [libs/shared/src/shared/kv_store.py:129-134] |
| `PostgresConfigRepository.table_name` | `"service_config"` | `PostgresConfigRepository.__init__` | Table name for Postgres config store | [libs/shared/src/shared/config_store.py:63-72] |

## 8. Errors and edge cases handled
- `generate_id` raises `ValueError` if `prefix` is not in `ALLOWED_PREFIXES`. [libs/shared/src/shared/ids.py:81-85]
- `verify_whatsapp_signature` returns `False` for empty signature, empty secret, missing `"sha256="` prefix, or empty hex suffix. [libs/shared/src/shared/auth.py:22-28]
- `verify_razorpay_signature` returns `False` for empty signature or empty secret. [libs/shared/src/shared/auth.py:33-36]
- `_verify_api_key_and_header` raises `DomainError` HTTP `401` (`"UNAUTHORIZED"`) if env secret is empty, header is missing, or key mismatch; raises HTTP `403` (`"FORBIDDEN"`) if identity header is missing or whitespace. [libs/shared/src/shared/auth.py:49-67]
- `PostgresKeyValueStore.get` returns `None` if expired or missing, and `json.dumps(value)` when `value_json` is not a `str`. [libs/shared/src/shared/kv_store.py:148-164]
- `PostgresConfigRepository.seed_missing` returns early without querying when passed an empty dict. [libs/shared/src/shared/config_store.py:109-111]
- `PostgresConfigRepository.upsert_many` returns `{}` without querying when passed an empty dict. [libs/shared/src/shared/config_store.py:140-147]
- `WebhookAlertSink.emit` catches `httpx.HTTPError` and logs warning `alert_webhook_delivery_failed` instead of raising. [libs/shared/src/shared/alerts.py:79-84]
- `RuntimeConfigStore.get` and `get_entry` raise `KeyError` for unknown keys. [libs/shared/src/shared/config_store.py:221-233]

## 9. Tests
- `libs/shared/tests/unit/test_ids.py`: `test_shared_1_all_12_prefixes_produce_valid_uuidv7`, `test_shared_1_sequential_ids_unique_and_monotonic`, `test_shared_1_invalid_prefix_raises_value_error`. [libs/shared/tests/unit/test_ids.py:45-77]
- `libs/shared/tests/unit/test_envelope.py`: `test_shared_2_api_response_success_and_error_roundtrip`, `test_shared_2_money_and_pagination_cursor`, `test_shared_2_signal_envelope_and_extra_fields_ignored`. [libs/shared/tests/unit/test_envelope.py:19-113]
- `libs/shared/tests/unit/test_errors.py`: `test_shared_2b_domain_error_returns_uniform_envelope`, `test_shared_2b_unhandled_exception_sanitized_500`. [libs/shared/tests/unit/test_errors.py:31-72]
- `libs/shared/tests/unit/test_errors_d030.py`: `test_02_fix1_1_validation_error_returns_api_response_envelope`, `test_02_fix1_2_custom_validator_value_error_serializes_to_422`, `test_02_fix1_3_starlette_http_exceptions_404_and_405_return_envelope`. [libs/shared/tests/unit/test_errors_d030.py:66-156]
- `libs/shared/tests/unit/test_auth.py`: `test_shared_3_whatsapp_and_razorpay_hmac_verification`, `test_shared_3b_internal_and_admin_auth_dependencies`. [libs/shared/tests/unit/test_auth.py:24-129]
- `libs/shared/tests/unit/test_alerts.py`: `test_shared_6_stdout_json_alert_sink`, `test_shared_6_webhook_alert_sink_posts_and_swallows_errors`, `test_shared_6_empty_webhook_url_disables_webhook_keeps_stdout`. [libs/shared/tests/unit/test_alerts.py:28-109]
- `libs/shared/tests/unit/test_kv_store.py`: `test_shared_4_kv_store_ttl_overwrite_and_cleanup`, `test_shared_4_in_memory_lock_store_mutual_exclusion`. [libs/shared/tests/unit/test_kv_store.py:9-62]
- `libs/shared/tests/unit/test_config_store.py`: `test_shared_5_runtime_config_seed_cache_ttl_and_invalidation`. [libs/shared/tests/unit/test_config_store.py:59-108]
- `libs/shared/tests/unit/test_stores_d030.py`: `test_02_fix1_4_in_memory_kv_store_no_ttl_and_delete`, `test_02_fix1_6_postgres_lock_store_invalidates_on_unlock_error`, `test_02_fix1_7_runtime_config_get_all_invalidate_and_unknown_key`. [libs/shared/tests/unit/test_stores_d030.py:99-165]
- `libs/shared/tests/unit/test_http_client.py`: `test_shared_8_http_client_propagates_headers_without_none_strings`. [libs/shared/tests/unit/test_http_client.py:10-52]
- `libs/shared/tests/unit/test_logging.py`: `test_shared_7_structlog_json_and_contextvar_isolation`. [libs/shared/tests/unit/test_logging.py:17-45]
- `libs/shared/tests/integration/test_postgres_stores.py`: `test_shared_4b_postgres_kv_store_and_advisory_lock_store`, `test_shared_5b_postgres_runtime_config_persists_across_restart`. [libs/shared/tests/integration/test_postgres_stores.py:28-104]
- `libs/shared/tests/integration/test_postgres_stores_d030.py`: `test_02_fix1_5_postgres_kv_store_no_ttl_raw_jsonb_and_delete`, `test_02_fix1_8_postgres_config_upsert_many_none_and_get_all`. [libs/shared/tests/integration/test_postgres_stores_d030.py:27-119]
- `libs/shared/tests/integration/test_workspace_lint.py`: `test_shared_9_make_lint_passes_with_libs_shared`. [libs/shared/tests/integration/test_workspace_lint.py:11-26]

## 10. Unknowns and gaps
- NOT_IN_CODE: no retry, backoff, circuit-breaker, or rate-limiting logic in `libs/shared/src`. searched: `grep "retry|backoff|circuit|rate|throttle" --path libs/shared/src` (only matches were `generate_id` / `generate` docstrings).
- NOT_IN_CODE: no Alembic migrations or ORM `Base` models in `libs/shared/src`. searched: `grep "alembic|migration|ORM|Base\b" --path libs/shared/src` (only match was docstring word `Base` in `errors.py:19`).
- UNKNOWN: exact behaviour of `sqlalchemy`, `httpx`, `fastapi`, `pydantic`, and `structlog` internals beyond the arguments passed at call sites.
- UNKNOWN: `libs/shared/src/shared/py.typed` was not read (PEP 561 marker file, not analysed).
