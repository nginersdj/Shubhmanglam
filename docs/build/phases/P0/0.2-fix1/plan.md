# Task 0.2-fix1 Plan — Fix `RequestValidationError` JSON Serialization & Add `D-030` Handler/Store Tests

*Phase: `P0` | Depends on: `0.2` | Folders: `libs/shared/`*

## Files to Create or Change (by Layer)

### Shared Library (`libs/shared/src/shared/`)
- **Modify `libs/shared/src/shared/errors.py`**:
  - Import `jsonable_encoder` from `fastapi.encoders`.
  - In `_handle_validation_error`, serialize `exc.errors()` via `jsonable_encoder(exc.errors(), custom_encoder={BaseException: str})` before placing into `ErrorDetail.details={"errors": ...}` so non-JSON-serializable `ctx["error"]` values (such as `ValueError` raised by custom `@field_validator` / `@model_validator` hooks) serialize cleanly to strings instead of raising `PydanticSerializationError` → HTTP `500`.

### Tests (`libs/shared/tests/`) — Written in `test-design` Step 2
- **Create `libs/shared/tests/unit/test_errors_d030.py`** (`0.2-fix1#1`, `#2`, `#3`):
  - Standard `RequestValidationError` (`422` + `ApiResponse` + `X-Trace-Id`).
  - Custom `@field_validator` & `@model_validator` raising `ValueError` (`422` + `ApiResponse`, no `500`, error message preserved).
  - `StarletteHTTPException` (`404 Not Found` and `405 HTTP Error` in `ApiResponse`).
- **Create `libs/shared/tests/unit/test_stores_d030.py`** (`0.2-fix1#4`, `#6`, `#7`):
  - `InMemoryKeyValueStore` `ttl_seconds=None` and `delete()` (present & missing keys).
  - `PostgresLockStore` connection invalidation when `pg_advisory_unlock` raises an error.
  - `RuntimeConfigStore` `get_all()`, `invalidate()`, and unknown-key `KeyError`.
- **Create `libs/shared/tests/integration/test_postgres_stores_d030.py`** (`0.2-fix1#5`, `#8`):
  - `PostgresKeyValueStore` `ttl_seconds=None` (`expires_at IS NULL`, `updated_at IS NOT NULL`), raw JSONB dict decode, and `delete()`.
  - `PostgresConfigRepository.upsert_many()` (including `None` JSONB value and `updated_by` update) + `RuntimeConfigStore.invalidate()` / `get_all()`.

## Contracts, Tables & Migrations Involved
- **Contracts:** `ApiResponse` envelope (`D-006`, `D-012`, `D-030`). No breaking API changes.
- **Tables:** Existing `kv_store` and `service_config` test tables only (no Alembic migrations; `libs/shared` never owns migrations).

## Order of Work
1. (`test-design` Step 2, new chat) Write and lock the 3 new test files (`test_errors_d030.py`, `test_stores_d030.py`, `test_postgres_stores_d030.py`), confirming `0.2-fix1#2` fails against current `errors.py` with HTTP `500` and reporting any cases that already pass against existing `D-030` code.
2. (`build-phase` Implement, new chat) Update `_handle_validation_error` in `libs/shared/src/shared/errors.py` using `jsonable_encoder(exc.errors(), custom_encoder={BaseException: str})`.
3. Run `test-runner` (unit + integration + `make lint`), then `quality-reviewer`, then write `report.md`.

## Open Questions
- None.

## Deliberately Not Doing
- Not modifying any existing locked test files from Task `0.2`.
- Not touching `.github/workflows/ci.yml` (tracked separately in `0.1-fix1`).
- Not extending `ALLOWED_PREFIXES` (deferred to service phases if needed).
- Not adding new dependencies (`fastapi.encoders.jsonable_encoder` is already part of `fastapi`).
