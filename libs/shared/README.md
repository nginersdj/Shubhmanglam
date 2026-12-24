# `shared` (`libs/shared`)

Cross-cutting utilities shared by all 7 Shubhmanglam v1 microservices (`D-001`).

**Boundary:** Contains only transport envelopes, IDs, auth dependencies, error handling, structured logging, alerting, `KeyValueStore`/`LockStore`, runtime config helpers, and the internal `httpx` client. Never add domain rules, service-specific ORM tables, or Alembic migrations here.

## Modules (`src/shared/`)

| Module | Purpose |
| :--- | :--- |
| `envelope.py` | `ApiResponse[T]`, `ErrorDetail`, `Money`, `PaginationCursor`, `SignalEnvelope[T]` (`extra="ignore"`) |
| `ids.py` | Prefixed RFC 9562 UUIDv7 generator (`generate_id`, `ALLOWED_PREFIXES`) |
| `errors.py` | `DomainError` and `register_exception_handlers(app)` mapping `DomainError`, `StarletteHTTPException` (`404`/other HTTP errors), `RequestValidationError` (`422` via `jsonable_encoder`, omitting raw `input`), and unhandled exceptions (`500`) to `ApiResponse` (`D-030`, `D-031`, `D-032`) |
| `auth.py` | `verify_internal_api_key`, `verify_admin_api_key`, `verify_whatsapp_signature`, `verify_razorpay_signature` |
| `logging.py` | `structlog` JSON setup (`configure_logging`, `get_logger`, `bind_log_context`, `get_trace_id`, `get_turn_id`) |
| `alerts.py` | `AlertPayload`, `AlertSink`, `StdoutJsonAlertSink`, `WebhookAlertSink`, `CompositeAlertSink`, `build_alert_sink` |
| `kv_store.py` | `KeyValueStore`, `LockStore` Protocols + `InMemory*` and `Postgres*` implementations |
| `config_store.py` | `ConfigEntry`, `ConfigRepository`, `PostgresConfigRepository`, `RuntimeConfigStore` (30s TTL cache) |
| `http_client.py` | `SharedHttpClient` propagating `X-Caller-Service`, `X-Internal-Api-Key`, `X-Trace-Id`, `X-Turn-Id`, `X-Idempotency-Key` |

## Environment Variables

| Variable | Used By | Purpose |
| :--- | :--- | :--- |
| `INTERNAL_API_KEY` | `shared.auth` | Shared secret checked by `verify_internal_api_key` |
| `ADMIN_API_KEY` | `shared.auth` | Separate admin secret checked by `verify_admin_api_key` |
| `ALERT_WEBHOOK_URL` | `shared.alerts` | Optional webhook URL for `WebhookAlertSink` (empty disables webhook; stdout stays enabled) |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT` | Integration tests | Postgres 18 connection settings (default port `5433` per `D-028`) |

## Lint & Test

Run from the monorepo root (requires `make up` / running Postgres 18 on `POSTGRES_PORT` for `tests/integration/test_postgres_stores.py` and `tests/integration/test_postgres_stores_d030.py`):

```bash
uv run pytest libs/shared/tests/unit -v
uv run pytest libs/shared/tests/integration -v
make lint
```
