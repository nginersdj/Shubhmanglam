# Task 1.1a — Implementation Plan (`media-storage` Schema, Local Volume Adapter & Store/Info/Delete APIs)

*Sources: `docs/tech/00-baseline.md`, `docs/tech/01-code-architecture.md`, `docs/tech/02-orchestration.md`, `docs/tech/DECISIONS.md`, `docs/tech/services/media-storage.md`, `docs/tech/contracts/api/media-storage.yaml`, `docs/tech/contracts/ownership.md`, `docs/build/phases/P1/card.md`, `docs/build/phases/P1/1.1a/cases.md`.*

---

## 1. Files to Create or Change (by Layer)

### Workspace & Packaging
- **Modify** `pyproject.toml`:
  - Add `"media-storage"` to `[dependency-groups] dev` and `media-storage = { workspace = true }` to `[tool.uv.sources]` (mirroring `D-029` for `shared`).
  - Configure `[tool.importlinter]` with `root_packages = ["media_storage"]` and two contracts enforcing `01-code-architecture.md` §3:
    1. `media_storage.domain` must not import `media_storage.api`, `media_storage.adapters`, `media_storage.worker`, `fastapi`, `sqlalchemy`, or `httpx`.
    2. `media_storage.application` must not import `media_storage.adapters`, `fastapi`, `sqlalchemy`, or `httpx`.
- **Modify** `uv.lock` *(approved via `D-033`)*: updated via `uv lock` when `services/media-storage` is added to the workspace.
- **Create** `services/media-storage/pyproject.toml`:
  - Package `media-storage` (`src/media_storage`), `hatchling` build backend, workspace dependency `shared`, plus `alembic>=1.14`, `pydantic-settings>=2.7`, and `python-multipart>=0.0.20` *(approved via `D-033`)*.
- **Create** `services/media-storage/README.md`:
  - Service scope, env vars, migration command, and lint/test commands.

### Database Migrations (`services/media-storage/alembic/`)
- **Create** `services/media-storage/alembic.ini`: points `script_location` to `alembic`, async Postgres URL read from `DATABASE_URL` in `env.py`.
- **Create** `services/media-storage/alembic/env.py`: async SQLAlchemy 2.1 migration runner targeting `Base.metadata` from `media_storage.adapters.db.models`.
- **Create** `services/media-storage/alembic/versions/0001_initial_media_tables.py`: creates all 5 `db_media` tables (`media_records`, `temp_access_links`, `idempotency_records`, `cleanup_runs`, `service_config`) and all required CHECK constraints and indexes (`idx_media_records_cleanup`, `idx_media_records_category_status`, `uq_temp_access_links_token`, `idx_temp_access_links_expires_at`).

### Domain Layer (`services/media-storage/src/media_storage/domain/`) — pure Python, zero I/O
- **Create** `src/media_storage/__init__.py` & `src/media_storage/py.typed`
- **Create** `src/media_storage/domain/__init__.py`
- **Create** `src/media_storage/domain/entities.py`: dataclasses for `MediaRecord`, `TempAccessLink`, `IdempotencyRecord`, `CategoryConfig`, `MediaRuntimeConfig`, `StorageHealthInfo`, `BatchDeleteItemResult`.
- **Create** `src/media_storage/domain/state_machine.py`: `MediaLifecycleStatus` (`active`, `deleted`, `expired`), `can_transition()`, `is_terminal()`, `is_effectively_expired(record, now_utc)`.
- **Create** `src/media_storage/domain/errors.py`: `DomainError` subclasses mapping cleanly to all 7 `MediaStatus` strings (`InvalidFileError` `400`/`409`, `MediaNotFoundError` `404`, `MediaExpiredOrDeletedError` `410`, `SourceDownloadFailedError` `502`, `ServiceDisabledError` `503`, `StorageUnavailableError` `503`).
- **Create** `src/media_storage/domain/rules.py`:
  - `build_storage_key(category, created_at, media_id)` → `<category>/<YYYY>/<MM>/<DD>/<media_id>.bin` (validates safe slug / no path traversal).
  - `resolve_category_and_ttl(config, category, ttl_seconds)` (default v1 categories & TTLs, explicit override validation).
  - `resolve_file_type(explicit_file_type, fallback_content_type)` → defaults to `application/octet-stream`.
  - `validate_mime_allowed(category_cfg, file_type)`.
  - `validate_magic_bytes(file_type, first_chunk)` for `image/png`, `image/jpeg`, `audio/ogg`, `audio/mpeg` (ID3 + frame sync), `audio/wav` (`RIFF....WAVE`), `application/pdf`.
  - `validate_source_url_syntax_and_host(url, allow_private_urls)` + `is_blocked_ip(ip)` (HTTPS-only & RFC1918/loopback/link-local/ULA guard per `D-025`).
  - `compute_request_hash(...)` (canonical SHA-256 of non-secret request parameters; explicitly excludes `source_auth_header`).
  - `default_runtime_config()` (seeded safe defaults from `media-storage.md` §12.2).

### Ports Layer (`services/media-storage/src/media_storage/ports/`) — `typing.Protocol` only
- **Create** `src/media_storage/ports/__init__.py`
- **Create** `src/media_storage/ports/repositories.py`: `MediaRepository`, `TempLinkRepository`, `IdempotencyRepository`, `MediaUnitOfWork` protocols, plus `UniqueIdempotencyKeyError` domain/port marker exception.
- **Create** `src/media_storage/ports/providers.py`: `StorageAdapter` (`put_stream`, `open_stream`, `delete`, `check_health`), `SourceFetcher` (`fetch`), `FetchedSourceStream`, `Clock` (injectable UTC clock for deterministic tests).

### Application Layer (`services/media-storage/src/media_storage/application/`) — Use Cases, zero FastAPI/SQLAlchemy/httpx
- **Create** `src/media_storage/application/__init__.py`
- **Create** `src/media_storage/application/dto.py`: `StoreDirectCommand`, `StoreSourceUrlCommand`, `StoreMediaResult`, `MediaInfoResult`, `DeleteMediaResult`, `BatchDeleteResult`.
- **Create** `src/media_storage/application/config_helper.py`: loads typed `MediaRuntimeConfig` from `shared.config_store.RuntimeConfigStore` with defaults.
- **Create** `src/media_storage/application/store_media_use_case.py`: guards (`maintenance_mode`, `writes_paused`), idempotency lookup & `409` hash-mismatch check, rule/URL/MIME/magic-byte/size validation, streaming hash+size wrapper, atomic `StorageAdapter.put_stream`, single-UoW DB persist with `UniqueIdempotencyKeyError` catch → orphan delete → winner replay/409, generic DB-error orphan compensation, `storage_write_failed` alert, and post-write capacity warning/critical alert (rate-limited 1/hr).
- **Create** `src/media_storage/application/get_media_info_use_case.py`: `maintenance_mode` guard, read-only lookup (never touches `temp_access_links`), `404` / `410` (including lazy expiry) / `200` `availability="Active"`.
- **Create** `src/media_storage/application/delete_media_use_case.py`: single & batch delete — `maintenance_mode` guard, idempotency lookup & `409` conflict check, batch deduplication preserving order, per-item short UoW (`SELECT ... FOR UPDATE`, terminal state short-circuit without mutating `status`/`deleted_at`, immediate `temp_access_links` deletion, `StorageAdapter.delete`, rollback + `storage_delete_failed` alert on storage error), and conditional idempotency persistence (skip caching if any batch item returned `Storage Unavailable`).

### Adapters Layer (`services/media-storage/src/media_storage/adapters/`)
- **Create** `src/media_storage/adapters/__init__.py`
- **Create** `src/media_storage/adapters/db/__init__.py`
- **Create** `src/media_storage/adapters/db/models.py`: SQLAlchemy 2.1 ORM models for all 5 tables (`MediaRecordModel`, `TempAccessLinkModel`, `IdempotencyRecordModel`, `CleanupRunModel`, `ServiceConfigModel`).
- **Create** `src/media_storage/adapters/db/repositories.py`: async Postgres implementations of `MediaRepository`, `TempLinkRepository`, `IdempotencyRepository` (catching `IntegrityError` on `idempotency_records` PK and raising `UniqueIdempotencyKeyError`).
- **Create** `src/media_storage/adapters/db/uow.py`: `SqlAlchemyMediaUnitOfWork` + async engine/session factory (`pool_pre_ping=True`, `5s` statement timeout) + `check_db_ready()`.
- **Create** `src/media_storage/adapters/providers/__init__.py`
- **Create** `src/media_storage/adapters/providers/local_volume_storage.py`: `LocalVolumeStorageAdapter` (root containment check against path traversal, `.tmp/<media_id>.<rand>.tmp` write + `fsync` + `os.replace`, temp cleanup on error, idempotent `delete`, `shutil.disk_usage` + writability check in `check_health`).
- **Create** `src/media_storage/adapters/providers/fake_storage.py`: in-memory `FakeStorageAdapter` with injectable write/delete/health failure hooks for unit & contract tests.
- **Create** `src/media_storage/adapters/providers/httpx_source_fetcher.py`: async `httpx` streaming fetcher with `30s` total budget, up to `2` retries (`0.5s`, `1.5s`) on `httpx.TransportError` or HTTP `502`/`503`/`504`, `0` retries on `4xx`, `max_redirects=3` with manual redirect validation against SSRF private-IP guard, never logging `source_auth_header`.
- **Create** `src/media_storage/adapters/providers/fake_source_fetcher.py`: deterministic `FakeSourceFetcher` for pytest.

### API Layer (`services/media-storage/src/media_storage/api/`) & Composition Root
- **Create** `src/media_storage/settings.py`: `MediaStorageSettings(BaseSettings)` covering all env vars in `media-storage.md` §12.1.
- **Create** `src/media_storage/api/__init__.py`
- **Create** `src/media_storage/api/schemas.py`: Pydantic DTOs (`ConfigDict(extra="ignore")`) for `StoreSourceUrlRequest`, `StoredMediaData`, `MediaInfoData`, `DeleteMediaData`, `BatchDeleteRequest`, `BatchDeleteItemData`, `BatchDeleteData`.
- **Create** `src/media_storage/api/router.py`: `POST /v1/media` (handles both `multipart/form-data` — wrapping `UploadFile` into plain `AsyncIterator[bytes]` — and `application/json`), `GET /v1/media/{media_id}`, `DELETE /v1/media/{media_id}`, `POST /v1/media/batch-delete` (all authenticated via `shared.auth.verify_internal_api_key`).
- **Create** `src/media_storage/api/health_router.py`: unauthenticated `GET /healthz` (`200 {"status": "ok"}`) and `GET /readyz` (`200` / `503` checking DB + `StorageAdapter.check_health()`).
- **Create** `src/media_storage/bootstrap.py`: `AppContainer` wiring settings, engine/sessionmaker, `RuntimeConfigStore` (seeded with defaults), `StorageAdapter`, `SourceFetcher`, `AlertSink`, and use cases.
- **Create** `src/media_storage/main.py`: `create_app(container=None)` factory, `register_exception_handlers(app)` + service-local `RequestValidationError` handler returning `MediaEnvelope(status="Invalid File / Limit Exceeded")` with `D-032` sanitization (strips `"input"`, safe `bytes` decoding).

---

## 2. Contracts, Tables & Migrations Involved

- **OpenAPI Contract:** `docs/tech/contracts/api/media-storage.yaml` — `POST /v1/media`, `GET /v1/media/{media_id}`, `DELETE /v1/media/{media_id}`, `POST /v1/media/batch-delete`, `GET /healthz`, `GET /readyz`.
- **Database (`db_media`) & Migration `0001_initial_media_tables.py`:** Creates all 5 tables (`media_records`, `temp_access_links`, `idempotency_records`, `cleanup_runs`, `service_config`) with all constraints and indexes from `media-storage.md` §4 so subsequent tasks (`1.1b`, `1.2`) require zero schema rewrites.
- **Shared Contracts (`libs/shared/`):** `ApiResponse`, `ErrorDetail`, `generate_id("med_")`, `DomainError`, `register_exception_handlers`, `verify_internal_api_key`, `configure_logging`, `get_logger`, `AlertSink`, `RuntimeConfigStore`, `PostgresConfigRepository`.

---

## 3. Order of Work

1. Wire `services/media-storage/pyproject.toml`, root `pyproject.toml` (`dev` group, `uv.sources`, `import-linter` contracts), and `uv.lock`.
2. Implement `domain/` (`entities.py`, `state_machine.py`, `errors.py`, `rules.py`) and `ports/` (`repositories.py`, `providers.py`).
3. Implement `adapters/db/` (`models.py`, `repositories.py`, `uow.py`) and Alembic migration `0001_initial_media_tables.py`.
4. Implement `adapters/providers/` (`local_volume_storage.py`, `fake_storage.py`, `httpx_source_fetcher.py`, `fake_source_fetcher.py`).
5. Implement `application/` (`dto.py`, `config_helper.py`, `store_media_use_case.py`, `get_media_info_use_case.py`, `delete_media_use_case.py`).
6. Implement `settings.py`, `bootstrap.py`, `api/` (`schemas.py`, `router.py`, `health_router.py`), `main.py`, and `README.md`.
7. Run `make lint` (`ruff`, `mypy --strict`, `lint-imports`) and full `pytest` suite (`test-runner` loop).

---

## 4. Open Questions (Resolved)

### Q1 — `python-multipart` Dependency & `uv.lock` Workspace Update — **DECIDED (`D-033`: Option A)**
Approved adding `python-multipart` to `services/media-storage/pyproject.toml` (with `alembic` and `pydantic-settings`) and adding `uv.lock` to Task `1.1a`'s `folders` in `docs/build/dag.json`.

---

## 5. Deliberately Not Done in Task 1.1a

- `POST /v1/media/{media_id}/temp-link` and `GET /v1/internal/download/{token}` (Task `1.1b`).
- `GET/PATCH /v1/admin/config` and `GET /v1/admin/metrics` (Task `1.1b`).
- Daily `02:00 IST` cleanup worker (`worker/runner.py`, `worker/tasks.py`, `CleanupExpiredUseCase`) (Task `1.2`).
- `services/media-storage/Dockerfile` and `docker-compose.yml` service wiring (Task `1.2`).
- S3/R2/MinIO `StorageAdapter` implementations (out of scope for v1).
