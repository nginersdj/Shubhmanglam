# Task `1.2-fix1` — Implementation Plan

**Task:** `media-storage` Coverage Gate, Request Log Context & Hygiene Fixes  
**Phase:** `P1`  
**Depends on:** `1.2`  
**Decisions:** `D-008`, `D-010`, `D-025`, `D-035`

## 1. Files to Create or Change (by Layer)

### Root Workspace & Dependencies
- `pyproject.toml`
  - Add `"pytest-cov>=6.0"` to `[dependency-groups] dev`.
- `uv.lock`
  - Updated via `uv lock` / `uv sync` when `pytest-cov` is added.

### Shared Library (`libs/shared/`)
- `libs/shared/src/shared/ids.py`
  - Add `"cln_"` to `ALLOWED_PREFIXES` (`media-storage.md` §4.4, `D-035`).
- `libs/shared/tests/unit/test_ids.py` *(locked test — unlock, update, re-lock during Step 2 `test-design`)*
  - Add `"cln_"` to `EXPECTED_PREFIXES` (12 prefixes total).

### `media-storage` — `application/` Layer
- `services/media-storage/src/media_storage/application/cleanup_expired_use_case.py`
  - Replace `f"cln_{generate_id('med_').removeprefix('med_')}"` with `generate_id("cln_")`.

### `media-storage` — `api/` Layer
- `services/media-storage/src/media_storage/api/router.py`
  - Add helper `_resolve_turn_id(x_turn_id: str | None) -> str | None` and `_validate_idempotency_key(raw: str) -> str` (strips whitespace; raises `InvalidFileError("X-Idempotency-Key must not be blank", http_status=422)` if empty).
  - Accept optional `X-Turn-Id` header on all `/v1/media*` and `/v1/internal/download/{token}` routes.
  - Wrap every `/v1/media*` and `/v1/internal/download/{token}` route handler execution in `bind_log_context(trace_id=trace_id, turn_id=turn_id, caller_service=caller_service)` and emit a structured `request_completed` log with `route`, `status` (domain/HTTP status), `latency_ms` (`round((perf_counter() - start) * 1000, 2)`), and `media_id`/`category`/`size_bytes` where applicable — never logging `source_auth_header` or raw API keys.
  - Validate & pass stripped `idempotency_key` on `POST /v1/media`, `DELETE /v1/media/{media_id}`, and `POST /v1/media/batch-delete`.

### `media-storage` — `worker/` Layer
- `services/media-storage/src/media_storage/worker/tasks.py`
  - Replace `error=f"{type(exc).__name__}: {str(exc)[:500]}"` in `run_scheduled_cleanup_task` and `run_temp_link_hygiene_task` with `error_type=type(exc).__name__`.

### Tests (written & locked in Step 2 `test-design` in a new chat)
- `libs/shared/tests/unit/test_ids.py` (unlocked → updated for `"cln_"` → re-locked)
- `services/media-storage/tests/unit/test_worker_hygiene.py` (`1.2-fix1#1` cleanup use case `cln_` usage, `1.2-fix1#4`)
- `services/media-storage/tests/contract/test_observability_and_hygiene.py` (`1.2-fix1#2`, `1.2-fix1#3`)
- `services/media-storage/tests/integration/test_coverage_gate.py` (`1.2-fix1#5`)

## 2. Contracts, Tables, and Migrations
- **OpenAPI / Contracts:** No breaking changes; strictly enforces existing `media-storage.md` §4.4, §5, §10, §11 and `00-baseline.md` §7.
- **Database Tables / Migrations:** None (no schema or Alembic changes).

## 3. Order of Work
1. Add `"pytest-cov>=6.0"` to root `pyproject.toml` and sync lockfile (`uv sync`).
2. Add `"cln_"` to `libs/shared/src/shared/ids.py` and switch `cleanup_expired_use_case.py` to `generate_id("cln_")`.
3. Update `services/media-storage/src/media_storage/worker/tasks.py` to log `error_type=type(exc).__name__` only.
4. Update `services/media-storage/src/media_storage/api/router.py` to:
   - strip/validate `X-Idempotency-Key` (`422 Invalid File / Limit Exceeded` when blank),
   - bind `trace_id`, `turn_id` (`X-Turn-Id`), and `caller_service` across all internal routes, and
   - emit `latency_ms` structured completion logs on all internal routes.
5. Run `make lint`, full `make test`, and `pytest --cov=media_storage.domain --cov=media_storage.application --cov-fail-under=80` (via `test-runner` subagent).

## 4. Open Questions
None — all scope items were settled in `D-035`.

## 5. Deliberately Not Done
- No changes to `docker-compose.yml`, Alembic migrations, or `LocalVolumeStorageAdapter`.
- No changes to `shared/auth.py` env-reading behavior (works in Docker Compose and tests).
- No changes to MIME normalization for `audio/ogg; codecs=opus` (already compatible with P5 `voice-speech`).
- No edits to already-done `P0` or `P1` task code beyond the exact `D-035` scope.
