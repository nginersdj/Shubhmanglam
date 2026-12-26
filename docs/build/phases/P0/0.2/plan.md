# Task 0.2 — Implementation Plan: `libs/shared` Cross-Cutting Utilities

*Planned strictly from `docs/tech/00-baseline.md`, `docs/tech/01-code-architecture.md`, `docs/tech/02-orchestration.md`, `docs/tech/DECISIONS.md`, `docs/tech/contracts/events.md`, `docs/build/phases/P0/card.md`, and `docs/build/phases/P0/0.2/cases.md`.*

---

## 1. Files to Create or Change (by Layer)

`libs/shared/` is the cross-cutting library (`01-code-architecture.md` §1) — zero domain logic, zero service-specific ORM tables (`D-001`).

### Package & Workspace Configuration
- **Create** `libs/shared/pyproject.toml` — `shared` package (`src`-layout with `hatchling` or `setuptools`), declaring runtime dependencies pinned per `00-baseline.md` §2 (`fastapi`, `pydantic`, `httpx`, `sqlalchemy[asyncio]`, `asyncpg`, `structlog`).
- **Change (pending Question 1)** `pyproject.toml` & `uv.lock` (root) — add `shared` (`workspace = true`) to `[dependency-groups] dev` so `uv run mypy .` and `uv run pytest` resolve `shared` and its dependencies automatically.

### Shared Library Modules (`libs/shared/src/shared/`)
- **Create** `libs/shared/src/shared/__init__.py` — public re-exports + `py.typed` marker (`libs/shared/src/shared/py.typed`) for `mypy --strict`.
- **Create** `libs/shared/src/shared/ids.py` — pure-Python RFC 9562 UUIDv7 generator (monotonic millisecond timestamp + random bits, zero extra deps) with strict validation of the 11 baseline prefixes (`usr_`, `knd_`, `med_`, `hld_`, `ord_`, `srv_`, `clm_`, `trn_`, `msg_`, `evt_`, `trc_`) and typed prefix helper (`generate_id(prefix)`).
- **Create** `libs/shared/src/shared/envelope.py` — Pydantic v2 DTOs with `ConfigDict(extra="ignore")` (`D-008`):
  - `Money(amount_minor: StrictInt, currency: str = "INR")`
  - `ErrorDetail(code: str, message: str, details: dict[str, Any] | None = None)`
  - `PaginationCursor(limit: int, cursor: str | None = None, next_cursor: str | None = None, has_more: bool = False)`
  - `ApiResponse[T](schema_version: str = "1.0", status: str = "Success", data: T | None = None, error: ErrorDetail | None = None, trace_id: str)`
  - `SignalEnvelope[T](schema_version: str = "1.0", event_id: str, event_type: str, occurred_at: datetime, trace_id: str, turn_id: str | None = None, payload: T)`
- **Create** `libs/shared/src/shared/logging.py` — `structlog` JSON-to-`stdout` setup (`configure_logging(service_name)`), `trace_id` / `turn_id` `ContextVar` bindings + async-safe context manager (`bind_trace_context`), and automatic injection of `service`, `trace_id`, `turn_id` into every log event (`D-010`).
- **Create** `libs/shared/src/shared/errors.py` — `DomainError(http_status: int, domain_status: str, message: str, code: str | None = None, details: dict[str, Any] | None = None)` and `register_exception_handlers(app: FastAPI)` mapping `DomainError` → HTTP `err.http_status` + uniform `ApiResponse`, and unhandled `Exception` → HTTP `500` with sanitized message + full `structlog` error log (`D-012`).
- **Create** `libs/shared/src/shared/auth.py` — FastAPI `Depends` factories `verify_internal_api_key(expected_key)` (checks `X-Internal-Api-Key` via `hmac.compare_digest` + non-empty `X-Caller-Service`, returns caller service name) and `verify_admin_api_key(expected_key)` (checks `X-Admin-Api-Key` via `hmac.compare_digest` + non-empty `X-Operator-Id`, returns operator ID), raising `DomainError(401/403)` on failure; plus constant-time HMAC-SHA256 helpers `verify_whatsapp_signature(body, signature_header, secret)` (`sha256=<hex>`) and `verify_razorpay_signature(body, signature_header, secret)` (`<hex>`) (`D-007`).
- **Create** `libs/shared/src/shared/alerts.py` — `AlertEvent` model (`service`, `severity`, `category`, `message`, `context`), `AlertSink` Protocol, `StdoutJsonAlertSink` (sync JSON write to `stdout`), `WebhookAlertSink` (async `httpx` POST when `ALERT_WEBHOOK_URL` is non-empty; swallows & logs transport errors without raising), `CompositeAlertSink`, and `build_alert_sink(webhook_url)` factory (`D-009`, `contracts/events.md` §6).
- **Create** `libs/shared/src/shared/kv_store.py` — `KeyValueStore` and `LockStore` Protocols, `InMemoryKeyValueStore` / `InMemoryLockStore` (for fast unit tests), and `PostgresKeyValueStore` (TTL table `kv_store(key, value_json, expires_at)` with `get`, `set`, `delete`, `cleanup_expired`) + `PostgresLockStore` (`pg_try_advisory_lock` / `pg_advisory_unlock` keyed by deterministic 64-bit signed hash of lock key) using SQLAlchemy 2.1 async (`D-004`).
- **Create** `libs/shared/src/shared/config_store.py` — `ConfigRepository` Protocol, `InMemoryConfigRepository`, `PostgresConfigRepository` (for `service_config(key, value_json, updated_at, updated_by)`), and `RuntimeConfigStore` with startup default seeding (never overwriting existing DB overrides), 30s in-memory TTL cache (injectable clock for deterministic testing), and immediate cache invalidation on `set`/`patch`/`invalidate` (`D-009`).
- **Create** `libs/shared/src/shared/http_client.py` — `SharedHttpClient` async `httpx.AsyncClient` wrapper that injects `X-Caller-Service`, `X-Internal-Api-Key`, `X-Trace-Id` / `X-Turn-Id` from `logging` contextvars, and optional `X-Idempotency-Key`, omitting unset optional headers and never logging secret header values (`D-006`, `D-007`).

### Tests (`libs/shared/tests/`, written in Step 2 after approval)
- `libs/shared/tests/unit/test_ids.py` (`shared#1`)
- `libs/shared/tests/unit/test_envelope_and_errors.py` (`shared#2`, `shared#2b`)
- `libs/shared/tests/unit/test_auth.py` (`shared#3`, `shared#3b`)
- `libs/shared/tests/unit/test_kv_store.py` (`shared#4`)
- `libs/shared/tests/unit/test_config_store.py` (`shared#5`)
- `libs/shared/tests/unit/test_alerts.py` (`shared#6`)
- `libs/shared/tests/unit/test_logging_and_http_client.py` (`shared#7`, `shared#8`)
- `libs/shared/tests/integration/test_postgres_stores.py` (`shared#4b`, `shared#5b`, `shared#9`)

---

## 2. Contracts, Tables & Migrations Involved

- **Contracts produced:**
  - Uniform HTTP `ApiResponse` & `SignalEnvelope` (`00-baseline.md` §4, `contracts/events.md`, `D-006`, `D-008`)
  - Prefixed UUIDv7 ID format (`D-008`)
  - `DomainError` HTTP mapping (`D-012`)
  - Auth headers & HMAC verification (`D-007`)
  - `ops.alert.emitted` payload & `AlertSink` Protocol (`D-009`, `contracts/events.md` §6)
  - `KeyValueStore` / `LockStore` Protocols (`D-004`) and `RuntimeConfigStore` (`D-009`)
- **Tables & Migrations:**
  - `libs/shared` owns **zero** Alembic migrations (`D-001`, `D-003`). Each microservice will create `service_config` (and `kv_store` where needed) in its own Alembic migrations.
  - `libs/shared` provides standard SQLAlchemy Core DDL/table helpers for:
    - `kv_store(key TEXT PRIMARY KEY, value_json JSONB NOT NULL, expires_at TIMESTAMPTZ NOT NULL)`
    - `service_config(key TEXT PRIMARY KEY, value_json JSONB NOT NULL, updated_at TIMESTAMPTZ NOT NULL, updated_by TEXT NOT NULL)`
  - Integration tests (`shared#4b`, `shared#5b`) create and tear down temporary tables in local Postgres 18 (`db_llm` or `postgres` via `POSTGRES_PORT`, default `5433` per `D-028`).

---

## 3. Order of Work

1. Create `libs/shared/pyproject.toml` (+ root `pyproject.toml` / `uv.lock` update per Q1) and run `uv sync`.
2. Implement pure zero-I/O modules first: `ids.py`, `envelope.py`, `logging.py`, `errors.py`.
3. Implement auth and alerting: `auth.py`, `alerts.py`.
4. Implement HTTP client and Postgres-backed stores: `http_client.py`, `kv_store.py`, `config_store.py`.
5. Wire `__init__.py` and `py.typed`, run `make lint` (`ruff` + `mypy --strict` + `import-linter`) and full unit + integration test suite via `test-runner`.

---

## 4. Open Questions (Resolved)

### Q1 — Files outside `libs/shared/` (`pyproject.toml` & `uv.lock`) — **Resolved (`D-029`)**
Approved **Option A**: `pyproject.toml` and `uv.lock` added to Task `0.2`'s `folders` in `docs/build/dag.json`, and `shared` (`workspace = true`) will be added to root `pyproject.toml` `[dependency-groups] dev`.

---

## 5. Deliberately Not Being Done

- No domain entities, business rules, or service-specific SQLAlchemy ORM models (`D-001`).
- No Redis adapter in v1 (`D-004` — Postgres adapter only; `KeyValueStore`/`LockStore` Protocols keep Redis as a future 1-file swap).
- No Alembic migrations inside `libs/shared` (each service owns its own migrations per `D-003`).
- No FastAPI app instance or runnable container in `libs/shared`.
- No Fernet encryption helper (Fernet key encryption is scoped to `services/llm` per `00-baseline.md` §5 and `BUILD.md` Task 1.3).
