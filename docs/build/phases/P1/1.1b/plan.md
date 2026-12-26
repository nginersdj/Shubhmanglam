# Task 1.1b — Implementation Plan (`media-storage` Sliding Temp Links, Internal Download & Admin Controls)

*Sources: `docs/tech/services/media-storage.md`, `docs/tech/contracts/api/media-storage.yaml`, `docs/tech/00-baseline.md`, `docs/tech/01-code-architecture.md`, `docs/tech/02-orchestration.md`, `docs/tech/DECISIONS.md`, `docs/build/phases/P1/card.md`, `docs/build/phases/P1/1.1b/cases.md`.*

---

## 1. Files to Create or Change (by Architecture Layer)

All changes stay strictly inside `services/media-storage/` (the task's only listed folder in `dag.json`).

### Domain Layer (`src/media_storage/domain/` — pure Python, zero I/O)
- **Edit `src/media_storage/domain/entities.py`**
  - Add `CategoryUsage`, `CleanupRunSummary`, `StorageMetrics`, and `SlidingLinkDecision` frozen dataclasses.
- **Edit `src/media_storage/domain/rules.py`**
  - Add `compute_sliding_temp_link(existing, now_utc, base_sec, extend_sec) -> SlidingLinkDecision` implementing `REQ-MEDIA-007` / `REQ-MEDIA-008`:
    - Active existing link (`existing.expires_at > now_utc`) → reuse token, `expires_at = max(existing.expires_at, now_utc + extend_sec)` (never shortens).
    - Absent or expired (`existing.expires_at <= now_utc`) → mint fresh token, `expires_at = now_utc + base_sec`.
  - Add `validate_admin_config_patch(patch, current_config) -> dict[str, Any]` validating allowed runtime keys (`maintenance_mode`, `writes_paused`, `temp_link_base_sec`, `temp_link_extend_sec`, `source_fetch_timeout_sec`, `source_fetch_max_retries`, `cleanup_schedule_ist`, `capacity_warn_threshold_pct`, `capacity_critical_threshold_pct`, `categories`), positive numeric bounds, `warn <= critical`, and category shapes (`enabled`, `ttl_seconds > 0 | None`, `max_size_bytes > 0 | None`, `allowed_mime_types`). Invalid patches raise `InvalidFileError` (`400 Invalid File / Limit Exceeded`).
  - Add `evaluate_capacity_alert(used_pct, warn_pct, critical_pct) -> tuple[str, str] | None` returning `("critical", "storage_capacity_critical")` / `("warning", "storage_capacity_warning")` / `None`.
  - Add `RollingErrorCounter` (pure in-memory timestamped 24h rolling counter for `storage_error_count_24h`).

### Ports Layer (`src/media_storage/ports/` — Protocols only)
- **Edit `src/media_storage/ports/repositories.py`**
  - Extend `MediaRepository` with `get_active_usage_by_category(now_utc: datetime) -> dict[str, CategoryUsage]`.
  - Extend `TempLinkRepository` with:
    - `upsert(link: TempAccessLink) -> None`
    - `get_with_media_by_token(token: str) -> tuple[TempAccessLink, MediaRecord] | None`
    - `increment_access_count(media_id: str) -> None`
    - `count_active(now_utc: datetime) -> int`
  - Add `CleanupRunRepository` protocol with `get_latest() -> CleanupRunSummary | None` (read-only for `/v1/admin/metrics`; write/claim methods belong to Task `1.2`).
  - Expose `cleanup_runs: CleanupRunRepository` on `MediaUnitOfWork`.

### Application Layer (`src/media_storage/application/` — Use Cases, zero `fastapi` imports)
- **Create `src/media_storage/application/issue_temp_link_use_case.py`** (`IssueTempLinkUseCase`)
  - Checks `maintenance_mode` (`503 Service Disabled`; allowed when only `writes_paused=true`).
  - Inside one `UnitOfWork`: `get_for_update(media_id)` → `404 Not Found` if missing, `410 Expired / Deleted` if not active or lazily expired (`expires_at <= now_utc`).
  - Calls `compute_sliding_temp_link(...)`, generates `secrets.token_urlsafe(32)` when minting new link, calls `temp_links.upsert(link)`, commits `uow`.
  - Returns `TempLinkResult` (`media_id`, `download_url = f"{internal_base_url}/v1/internal/download/{token}"`, `expires_at`, `file_type`, `size_bytes`).
- **Create `src/media_storage/application/download_media_use_case.py`** (`DownloadMediaUseCase`)
  - Checks `maintenance_mode` (`503 Service Disabled`).
  - Looks up `(link, media)` by `token`:
    - Missing → `404 Not Found` (`MediaNotFoundError`).
    - `link.expires_at <= now_utc` OR `media.status != active` OR lazily expired → `404 Expired / Deleted` (`MediaExpiredOrDeletedError(http_status=404)`).
  - Opens `storage.open_stream(media.storage_key)` and verifies/starts the stream (or catches `StorageObjectMissingError` / storage error → records in `RollingErrorCounter`, emits `ops.alert.emitted` `storage_read_failed`, raises `503 Storage Unavailable`).
  - Increments `access_count` atomically and returns `DownloadMediaResult(file_type, size_bytes, chunks)`.
- **Create `src/media_storage/application/admin_use_case.py`** (`AdminUseCase`)
  - `get_config()` → returns full current runtime config dictionary.
  - `patch_config(patch, operator_id)` → merges & validates via `validate_admin_config_patch`, persists each updated key via `config_store.set(key, value, updated_by=operator_id)` (which invalidates the 30s cache immediately), logs `operator_id` via `structlog`, returns updated config.
  - `get_metrics()` → queries `uow.media.get_active_usage_by_category(now_utc)`, `uow.temp_links.count_active(now_utc)`, `uow.cleanup_runs.get_latest()`, `storage.check_health()`, and `error_counter.count_24h(now_utc)` to return `StorageMetrics`.
- **Edit `src/media_storage/application/dto.py`**
  - Add `TempLinkResult` and `DownloadMediaResult` dataclasses.
- **Edit `src/media_storage/application/store_media_use_case.py`** & **`src/media_storage/application/delete_media_use_case.py`**
  - Inject optional `RollingErrorCounter` (defaulting to a new instance if omitted) and record storage write/delete errors so `GET /v1/admin/metrics` reflects all storage errors.
  - Update `_check_capacity_alert` in `StoreMediaUseCase` to use `evaluate_capacity_alert(...)` and track rate-limiting per severity level (1/hour per level) so escalation from `warning` to `critical` is never suppressed.

### Adapters Layer (`src/media_storage/adapters/db/`)
- **Edit `src/media_storage/adapters/db/repositories.py`**
  - Implement new `SqlAlchemyMediaRepository.get_active_usage_by_category`, `SqlAlchemyTempLinkRepository.{upsert, get_with_media_by_token, increment_access_count, count_active}` (using PostgreSQL `INSERT ... ON CONFLICT (media_id) DO UPDATE`), and `SqlAlchemyCleanupRunRepository.get_latest`.
- **Edit `src/media_storage/adapters/db/uow.py`**
  - Wire `self.cleanup_runs = SqlAlchemyCleanupRunRepository(session)` in `SqlAlchemyMediaUnitOfWork`.
- **Edit `src/media_storage/adapters/db/fake_uow.py`**
  - Implement matching in-memory methods on `FakeMediaRepository`, `FakeTempLinkRepository`, `FakeCleanupRunRepository`, and `FakeMediaUnitOfWork`.

### API / Controller Layer (`src/media_storage/api/`)
- **Edit `src/media_storage/api/router.py`**
  - Add `POST /v1/media/{media_id}/temp-link` (internal auth, returns `200` `TempLinkEnvelope`).
  - Add `GET /v1/internal/download/{token}` (internal auth, returns `StreamingResponse` with `Content-Type`, `Content-Length`, `Cache-Control: no-store`).
- **Create `src/media_storage/api/admin_router.py`**
  - Add `GET /v1/admin/config`, `PATCH /v1/admin/config`, `GET /v1/admin/metrics` guarded by `libs/shared/auth.py` `require_admin_auth` (`X-Admin-Api-Key` + `X-Operator-Id`).
- **Edit `src/media_storage/bootstrap.py`** & **`src/media_storage/main.py`**
  - Add `error_counter: RollingErrorCounter` to `MediaStorageContainer`.
  - Instantiate `IssueTempLinkUseCase`, `DownloadMediaUseCase`, `AdminUseCase` on `app.state` and include `admin_router`.

---

## 2. Contracts, Tables & Migrations Involved

- **OpenAPI Contract:** `docs/tech/contracts/api/media-storage.yaml`
  - `POST /v1/media/{media_id}/temp-link` (`TempLinkEnvelope`)
  - `GET /v1/internal/download/{token}` (raw streaming binary / `MediaEnvelope` on 404/503)
  - `GET /v1/admin/config`, `PATCH /v1/admin/config` (`MediaEnvelope`)
  - `GET /v1/admin/metrics` (`AdminMetricsEnvelope`)
- **Database Tables (`db_media`):** `media_records`, `temp_access_links`, `cleanup_runs`, `service_config`.
- **Migrations:** **None needed** — all 5 tables and indexes were already created in `0001_initial_media_tables.py` during Task `1.1a`.

---

## 3. Order of Work

1. **Domain:** Add entities, sliding-link formula, config-patch validator, capacity-alert evaluator, and `RollingErrorCounter` in `domain/entities.py` and `domain/rules.py`.
2. **Ports & DB Adapters:** Extend repository protocols in `ports/repositories.py`, implement SQLAlchemy methods in `adapters/db/repositories.py` & `uow.py`, and mirror them in `adapters/db/fake_uow.py`.
3. **Application Use Cases:** Implement `IssueTempLinkUseCase`, `DownloadMediaUseCase`, `AdminUseCase`, update `dto.py`, and hook `RollingErrorCounter` + per-level capacity alert rate limiting into `StoreMediaUseCase` and `DeleteMediaUseCase`.
4. **API & Wiring:** Add temp-link and internal download endpoints to `api/router.py`, create `api/admin_router.py`, wire everything in `bootstrap.py` and `main.py`.
5. **Verification:** Run locked unit, contract, and Postgres integration tests plus `ruff`, `mypy --strict`, and `import-linter`.

---

## 4. Open Questions

None — all behaviours, auth headers, status codes, sliding expiry math, and admin schemas are specified in `docs/tech/services/media-storage.md`, `docs/tech/contracts/api/media-storage.yaml`, and `docs/tech/DECISIONS.md`.

---

## 5. Deliberately Not Being Done in Task 1.1b

- Daily `02:00 IST` TTL cleanup worker (`CleanupExpiredUseCase`, `worker/runner.py`, `worker/tasks.py`) and expired-link/idempotency pruning — scoped to Task `1.2`.
- `Dockerfile` and `docker-compose.yml` service wiring — scoped to Task `1.2`.
- Any S3/R2/MinIO `StorageAdapter` implementation — explicitly out of scope for v1.
