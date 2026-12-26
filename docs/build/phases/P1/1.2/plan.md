# Task 1.2 — Implementation Plan (`media-storage` Daily Cleanup Worker & Integration Tests)

## 1. Files to Create or Change (by Architecture Layer)

### Domain Layer (`services/media-storage/src/media_storage/domain/`) — Pure Python, zero I/O
- **Modify `domain/entities.py`**:
  - Add `CleanupRunRecord` dataclass (`run_id`, `scheduled_for`, `status`, `locked_until`, `attempts`, `files_deleted`, `bytes_reclaimed`, `error_count`, `started_at`, `finished_at`, `last_error`) alongside existing `CleanupRunSummary` (preserving backward compatibility with `1.1b` metrics).
  - Add `CleanupExecutionResult` value object (`run_id`, `status`, `files_deleted`, `bytes_reclaimed`, `error_count`, `temp_links_pruned`, `idempotency_records_pruned`).
- **Modify `domain/rules.py`**:
  - Add pure IST schedule helpers using `zoneinfo.ZoneInfo("Asia/Kolkata")`:
    - `parse_cleanup_schedule_ist(value: str) -> tuple[int, int]` (validates `HH:MM`, raises `InvalidFileError` / `ValueError` on malformed values).
    - `compute_daily_cleanup_slot_utc(now_utc: datetime, schedule_ist: str) -> datetime` (computes today's `Asia/Kolkata` calendar date at `HH:MM` converted to UTC).
    - `is_cleanup_slot_due(now_utc: datetime, scheduled_for_utc: datetime) -> bool` (`now_utc >= scheduled_for_utc`, supporting same-day catch-up).
  - Add constants: `CLEANUP_BATCH_SIZE = 100`, `CLEANUP_LEASE_SECONDS = 900` (15m), `CLEANUP_MAX_ATTEMPTS = 3`, `STALE_TEMP_LINK_RETENTION_HOURS = 24`, `IDEMPOTENCY_RETENTION_DAYS = 7`.

### Ports Layer (`services/media-storage/src/media_storage/ports/`) — Protocols only
- **Modify `ports/repositories.py`**:
  - Extend `MediaRepository`:
    - `list_expired_active_batch(now_utc: datetime, *, limit: int = 100) -> list[MediaRecord]`
  - Extend `TempLinkRepository`:
    - `prune_expired_before(cutoff_utc: datetime) -> int`
  - Extend `IdempotencyRepository`:
    - `prune_created_before(cutoff_utc: datetime) -> int`
  - Extend `CleanupRunRepository`:
    - `ensure_scheduled_run(run_id: str, scheduled_for: datetime) -> bool`
    - `claim_due_run(now_utc: datetime, *, lease_until: datetime, max_attempts: int = 3) -> CleanupRunRecord | None`
    - `extend_lease(run_id: str, *, lease_until: datetime) -> None`
    - `mark_completed(run_id: str, *, files_deleted: int, bytes_reclaimed: int, error_count: int, finished_at: datetime, last_error: str | None = None) -> None`
    - `mark_failed_attempt(run_id: str, *, status: str, last_error: str, finished_at: datetime | None) -> None`

### Application Layer (`services/media-storage/src/media_storage/application/`) — Use Cases, zero FastAPI/SQLAlchemy/httpx
- **Create `application/cleanup_expired_use_case.py`**:
  - `CleanupExpiredUseCase`:
    - `run_daily_cleanup(now_utc: datetime | None = None) -> CleanupExecutionResult | None`:
      1. Read `cleanup_schedule_ist` from `config_store` (default `"02:00"`).
      2. Compute today's `scheduled_for` UTC slot. If `is_cleanup_slot_due(now, scheduled_for)`, open short UoW and call `cleanup_runs.ensure_scheduled_run(new_id("cln"), scheduled_for)` + commit.
      3. Open short UoW and call `cleanup_runs.claim_due_run(now, lease_until=now + 15m, max_attempts=3)` + commit. If `None`, return `None`.
      4. Inside `try`:
         - Loop in batches of 100 (`list_expired_active_batch`):
           - For each record: in its own short UoW, re-check `status == active` and `expires_at <= now`, delete `temp_access_links` row, call `storage.delete(record.storage_key)`. If storage raises an error, rollback that item's tx, increment `error_count`, record in `error_counter`, and continue to remaining items; else mark `media_records.status = 'expired'`, `deleted_at = now`, `updated_at = now`, commit, and increment `files_deleted` & `bytes_reclaimed`.
           - Extend run lease (`cleanup_runs.extend_lease(run_id, lease_until=clock() + 15m)`) after each batch.
           - Break when batch size < 100 or no progress is made on remaining failed items (avoiding infinite loop when every remaining expired item fails storage delete).
         - Prune stale `temp_access_links` (`expires_at < now - 24h`) and expired `idempotency_records` (`created_at < now - 7d`).
         - Mark run `completed` (`finished_at = clock()`, `locked_until = NULL`, counts).
         - If `error_count > 0`, emit `AlertPayload(event_type="media_cleanup_error", severity="error", ...)` to `alert_sink`.
      5. On unhandled `Exception`:
         - Determine next status: `"pending"` if `run.attempts < 3` else `"failed"`.
         - Sanitize error summary (type + truncated message, no secrets/PII).
         - Call `cleanup_runs.mark_failed_attempt(...)` releasing `locked_until = NULL`.
         - Emit `AlertPayload(event_type="media_cleanup_error", severity="error", ...)` to `alert_sink`.
    - `prune_stale_temp_links(now_utc: datetime | None = None) -> int`:
      - Standalone 15-minute hygiene sweep deleting `temp_access_links` with `expires_at < now - 24h`.

### Adapters Layer (`services/media-storage/src/media_storage/adapters/`)
- **Modify `adapters/db/repositories.py`**:
  - Implement `list_expired_active_batch` on `SqlAlchemyMediaRepository` (leveraging `idx_media_records_cleanup`).
  - Implement `prune_expired_before` on `SqlAlchemyTempLinkRepository` (leveraging `idx_temp_access_links_expires_at`).
  - Implement `prune_created_before` on `SqlAlchemyIdempotencyRepository`.
  - Implement `ensure_scheduled_run` (`INSERT ... ON CONFLICT (scheduled_for) DO NOTHING`), `claim_due_run` (`SELECT ... FOR UPDATE SKIP LOCKED`), `extend_lease`, `mark_completed`, and `mark_failed_attempt` on `SqlAlchemyCleanupRunRepository`.
- **Modify `adapters/db/fake_uow.py`**:
  - Implement the new repository methods in `_InMemoryMediaRepo`, `_InMemoryTempLinkRepo`, `_InMemoryIdempotencyRepo`, and `_InMemoryCleanupRunRepo` (with commit/rollback staging for `cleanup_runs`, while remaining backward-compatible with `CleanupRunSummary` entries from `1.1b` tests).

### Worker Layer (`services/media-storage/src/media_storage/worker/`)
- **Create `worker/tasks.py`**:
  - Thin task handlers `run_daily_cleanup_tick(use_case)` and `run_temp_link_hygiene_tick(use_case)` logging structured JSON events via `structlog` and catching unexpected loop errors so the worker stays alive.
- **Create `worker/runner.py`**:
  - `MediaWorkerRunner` managing an `asyncio.Task` loop:
    - Polls daily cleanup (`cleanup_poll_interval_sec`, default `60.0s`, runs immediately on startup for same-day catch-up).
    - Runs expired temp-link hygiene sweep every `temp_link_prune_interval_sec` (default `900.0s` = 15 minutes).
    - Clean `start()` and `stop()` (cancels task and awaits completion cleanly without propagating `CancelledError`).

### Composition Root, App & Packaging (`services/media-storage/` & `docker-compose.yml`)
- **Modify `bootstrap.py`**:
  - Add `cleanup_expired: CleanupExpiredUseCase` to `MediaUseCases` and wire it in `build_use_cases()`.
- **Modify `main.py`**:
  - Attach `app.state.cleanup_expired_use_case = use_cases.cleanup_expired`.
  - In `lifespan`, start `MediaWorkerRunner` on startup (when `start_worker=True`, default) and call `await runner.stop()` in `finally` before closing DB pool.
- **Create `services/media-storage/Dockerfile`**:
  - Multi-stage Python `3.13-slim` + `uv` workspace build installing `libs/shared` and `services/media-storage`, creating `/data/media`, running `alembic upgrade head` on startup, and launching `uvicorn media_storage.main:create_app --factory --host 0.0.0.0 --port 8007`.
- **Modify `docker-compose.yml`**:
  - Add `media-storage` service building from repo root with `services/media-storage/Dockerfile`, port `127.0.0.1:${MEDIA_STORAGE_PORT:-8007}:8007`, `DATABASE_URL` pointing to `postgres:5432/db_media`, mounting `media_data:/data/media`, `depends_on: postgres (service_healthy)`, and healthcheck probing `http://127.0.0.1:8007/readyz`.
- **Modify `services/media-storage/README.md`**:
  - Document the daily cleanup worker, hygiene sweep, Docker build/run commands, and new test suites.

### Tests (written in Step 2 after approval)
- `services/media-storage/tests/unit/test_cleanup_worker.py` (`1.2#1`–`1.2#9`, `1.2#13`)
- `services/media-storage/tests/integration/test_cleanup_and_orphans_integration.py` (`1.2#10`–`1.2#12`)

---

## 2. Contracts, Tables, and Migrations Involved

- **Tables used (existing in `0001_initial_media_tables.py` — no new migration needed):**
  - `media_records` (uses partial index `idx_media_records_cleanup` on `(status, expires_at) WHERE status = 'active' AND expires_at IS NOT NULL`)
  - `temp_access_links` (uses `idx_temp_access_links_expires_at`)
  - `idempotency_records`
  - `cleanup_runs` (`UNIQUE (scheduled_for)`, `locked_until`, `attempts`, `files_deleted`, `bytes_reclaimed`, `error_count`, `started_at`, `finished_at`, `last_error`)
  - `service_config` (`cleanup_schedule_ist`)
- **Contracts verified:**
  - `GET /v1/admin/metrics` (`last_cleanup_run`, `total_active_files`, `total_bytes`, `active_temp_links`)
  - `GET /v1/media/{id}` (`410 Expired / Deleted` after cleanup)
  - `GET /v1/internal/download/{token}` (`404 Not Found` after link deletion per `D-034`)
  - `GET /healthz`, `GET /readyz`
  - `ops.alert.emitted` (`media_cleanup_error`)

---

## 3. Order of Work

1. **Domain:** Add `CleanupRunRecord`, `CleanupExecutionResult`, and IST schedule helpers/constants in `domain/entities.py` and `domain/rules.py`.
2. **Ports:** Extend repository protocols in `ports/repositories.py`.
3. **Adapters:** Implement SQLAlchemy Postgres methods in `adapters/db/repositories.py` and in-memory equivalents in `adapters/db/fake_uow.py`.
4. **Application:** Implement `application/cleanup_expired_use_case.py`.
5. **Worker & Wiring:** Implement `worker/tasks.py` and `worker/runner.py`; wire into `bootstrap.py` and `main.py` lifespan.
6. **Packaging:** Create `services/media-storage/Dockerfile`, add `media-storage` to `docker-compose.yml`, update `services/media-storage/README.md`.
7. **Verification:** Run `test-runner` (unit, contract, integration, `ruff`, `mypy --strict`, `import-linter`, ≥80% coverage check).

---

## 4. Open Questions

None — all requirements, lease/retry/catch-up semantics (`SA-M05`, `D-015`), download-after-delete status (`D-034`), and Docker packaging (`P1/card.md`, `00-baseline.md`) are already settled.

---

## 5. Deliberately Not Being Done

- No S3/R2/MinIO `StorageAdapter` implementation (out of scope for v1; interface already in place).
- No new Alembic migration (all `cleanup_runs` columns and cleanup indexes already exist from `0001_initial_media_tables.py`).
- No edits to `.env.example`, `Makefile`, or other services (outside Task `1.2` folders).
- No external scheduler (Celery/Temporal) or Redis (per `D-004`, `D-015`).
