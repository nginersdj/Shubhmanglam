# `media-storage` Service

Sole durable binary storage microservice (`:8007`, `db_media`) for Shubhmanglam v1. Other internal services store and reference files strictly via opaque `Media ID`s (`med_<uuidv7>`), with zero user PII persisted or logged and binary persistence abstracted behind `StorageAdapter`.

## Scope (Phase P1 — Tasks 1.1a, 1.1b, 1.2 & 1.2-fix1)
- Alembic schema (`db_media`): `media_records`, `temp_access_links`, `idempotency_records`, `cleanup_runs`, `service_config`.
- `LocalVolumeStorageAdapter`: atomic temp-file + `fsync` + `os.replace` writes under `MEDIA_STORAGE_ROOT` (offloaded via `asyncio.to_thread`), path-traversal guard, idempotent delete, disk usage health.
- `HttpxSourceFetcher`: 30s total fetch timeout budget (including streaming body reads), transient `502`/`503`/`504` and network-error retries, zero `4xx` retries, SSRF HTTPS/private-IP guard, redirect cap (`max_redirects=3`), and cross-origin `Authorization` stripping.
- Internal REST API (uniform `ApiResponse` envelope with `schema_version`, `status`, `data`, `error`, `trace_id`), including single active sliding internal temporary links (5m base / +3m extension, never shortening) and authenticated internal byte streaming.
- Admin runtime config (`GET/PATCH /v1/admin/config`) backed by `service_config` with immediate 30s cache invalidation, and storage/health metrics (`GET /v1/admin/metrics`) including process-local rolling 24h `storage_error_count_24h`.
- Background daily TTL cleanup worker (`02:00 IST` with same-day catch-up, `SELECT ... FOR UPDATE SKIP LOCKED`, 15m lease extension per 100-item batch, up to 3 retry attempts, stale `temp_access_links` >24h and `idempotency_records` >7d pruning, plus 15-minute expired-link hygiene sweep) wired into FastAPI lifespan (`worker/runner.py`, `worker/tasks.py`).
- Request observability & hygiene (`1.2-fix1`, `D-035`): `X-Turn-Id` binding and `request_completed` structured JSON logs (`service`, `trace_id`, `turn_id`, `caller_service`, `status`, `latency_ms`) across all internal `/v1/media*` and `/v1/internal/download/{token}` routes; whitespace trimming and `422` rejection for blank `X-Idempotency-Key`; sanitized worker error logs (`error_type` only); direct `generate_id("cln_")` prefix in `libs/shared`; and `pytest-cov` `>=80%` coverage gate on `media_storage.domain` and `media_storage.application`.
- Container packaging (`services/media-storage/Dockerfile`) and `docker-compose.yml` service wiring on `127.0.0.1:${MEDIA_STORAGE_PORT:-8007}:8007` with `/data/media` volume mount and `/readyz` healthcheck.

## Endpoints

Internal `/v1/...` routes require `X-Internal-Api-Key` (`401` on missing/invalid key) and `X-Caller-Service` (`403` on missing caller). Mutation routes (`POST /v1/media`, `DELETE /v1/media/{media_id}`, `POST /v1/media/batch-delete`) additionally require `X-Idempotency-Key` (trimmed; `422 Invalid File / Limit Exceeded` if missing or blank/whitespace-only, `409` if reused with different non-file parameters). `X-Trace-Id` is optional and echoed on JSON envelopes; `X-Turn-Id` is optional and bound alongside `trace_id` and `caller_service` in structured `request_completed` JSON logs (with `status` and `latency_ms`) on all internal `/v1/media*` and `/v1/internal/download/{token}` routes.

Admin `/v1/admin/...` routes require separate `X-Admin-Api-Key` (`401` on missing/invalid key) and `X-Operator-Id` (`403` on missing operator).

| Method & Path | Auth | Content-Type / Input | Notes |
| :--- | :--- | :--- | :--- |
| `POST /v1/media` | Internal + Idempotency | `multipart/form-data` (`category`, `file`, optional `file_type`, `ttl_seconds`) or `application/json` (`category`, `source_url`, optional `source_auth_header`, `file_type`, `ttl_seconds`) | Validates category, MIME allowlist, magic bytes, size cap, non-empty body, and `source_url` SSRF policy; `source_auth_header` is never logged or persisted; blocked by `maintenance_mode` and `writes_paused` |
| `GET /v1/media/{media_id}` | Internal | — | Read-only metadata lookup; never creates or extends a `temp_access_links` row |
| `DELETE /v1/media/{media_id}` | Internal + Idempotency | — | Deletes stored object, invalidates any active temp link, and tombstones record (`deleted`); idempotent on already terminal records |
| `POST /v1/media/batch-delete` | Internal + Idempotency | `application/json` (`media_ids`: 1–100 items) | Deduplicates IDs preserving order, commits per item, returns per-ID status (`Success`, `Not Found`, `Storage Unavailable`); caches idempotency only when no item returns `Storage Unavailable` |
| `POST /v1/media/{media_id}/temp-link` | Internal | — | Issues or slides the single active internal temporary link (`5m` base, `+3m` sliding extension, `max(existing, now + extend_sec)` so active links never shorten); allowed when only `writes_paused=true`, blocked by `maintenance_mode=true` |
| `GET /v1/internal/download/{token}` | Internal | — | Streams raw media bytes with `Content-Type`, `Content-Length`, and `Cache-Control: no-store`; increments `access_count`; returns `404 Not Found` for unknown tokens or after `DELETE` invalidates the link (`D-034`), `404 Expired / Deleted` for expired links or expired/non-active media, and `503 Storage Unavailable` (with `storage_read_failed` alert) on storage read failure |
| `GET /v1/admin/config` | Admin | — | Returns all current runtime `service_config` keys and category definitions |
| `PATCH /v1/admin/config` | Admin | `application/json` (partial map of allowed runtime keys) | Validates bounds/types and persists updates with `updated_by = X-Operator-Id`, invalidating the 30s cache immediately. Note: supplying `categories` replaces the entire `categories` map; invalid values return `400 Invalid File / Limit Exceeded`, malformed JSON returns `422` |
| `GET /v1/admin/metrics` | Admin | — | Returns `total_bytes`, `total_active_files`, `by_category`, `active_temp_links`, `disk_usage`, `last_cleanup_run`, and process-local `storage_error_count_24h` |
| `GET /healthz` | None | — | Liveness probe (`200 {"status": "ok"}`) |
| `GET /readyz` | None | — | Readiness probe verifying Postgres (`SELECT 1`) and `StorageAdapter.check_health()` (`200` / `503`) |

`MediaStatus` HTTP mapping: `Success` (`200`), `Not Found` (`404`), `Expired / Deleted` (`410`; `404` on `GET /v1/internal/download/{token}`), `Invalid File / Limit Exceeded` (`400` / `409` / `422`), `Source Download Failed` (`502`), `Service Disabled` (`503`), `Storage Unavailable` (`503`).

## Environment Variables

| Variable | Default | Notes |
| :--- | :--- | :--- |
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@localhost:5433/db_media` | Async Postgres DSN for `db_media` (host default per `D-028`; Docker Compose constructs it from `POSTGRES_USER` and `POSTGRES_PASSWORD` targeting `postgres:5432`) |
| `POSTGRES_USER` | `postgres` | Docker Compose only: Postgres user embedded in `DATABASE_URL` |
| `POSTGRES_PASSWORD` | `postgres` | Docker Compose only: Postgres password embedded in `DATABASE_URL` |
| `MEDIA_STORAGE_PORT` | `8007` | Docker Compose only: host port bound on `127.0.0.1` forwarding to container port `8007` |
| `MEDIA_STORAGE_BACKEND` | `local_volume` | `local_volume` or `fake` (tests only); unknown values fail fast at startup |
| `MEDIA_STORAGE_ROOT` | `/data/media` | Root directory for `LocalVolumeStorageAdapter` |
| `MEDIA_INTERNAL_BASE_URL` | `http://media-storage:8007` | Base URL prefix used to build `download_url` in `POST /v1/media/{media_id}/temp-link` |
| `MEDIA_ALLOW_PRIVATE_SOURCE_URLS` | `false` | When `true`, allows `http://` and private/loopback/link-local `source_url` targets (dev/tests only) |
| `INTERNAL_API_KEY` | *(required)* | Shared internal API key — read directly from `os.environ` by `shared.auth`, so export it in the process environment |
| `ADMIN_API_KEY` | *(required for `/v1/admin/*`)* | Separate admin API key — read directly from `os.environ` by `shared.auth`, so export it in the process environment |
| `ALERT_WEBHOOK_URL` | *(unset)* | Optional webhook target for `WebhookAlertSink` (`StdoutJsonAlertSink` is always enabled) |
| `LOG_LEVEL` | `INFO` | Accepted by `MediaStorageSettings` (currently `shared.logging.configure_logging` logs at `INFO`) |
| `MEDIA_TEST_DATABASE_URL` | *(unset)* | Optional override DSN for Postgres integration tests (otherwise uses `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT` defaulting to `localhost:5433`) |

Allowed runtime `service_config` keys (seeded defaults; see `docs/tech/services/media-storage.md` §12.2): `maintenance_mode` (`false`), `writes_paused` (`false`), `temp_link_base_sec` (`300`), `temp_link_extend_sec` (`180`), `source_fetch_timeout_sec` (`30`), `source_fetch_max_retries` (`2`), `cleanup_schedule_ist` (`"02:00"`), `capacity_warn_threshold_pct` (`80`), `capacity_critical_threshold_pct` (`90`), and `categories` (`user_voice_notes` 30d, `generated_voice_replies` 30d, `chart_images` no expiry).

## Migrate

Requires PostgreSQL 18 with `db_media` created (e.g., `make up` from the repo root):

```bash
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_media \
  uv run --directory services/media-storage alembic upgrade head
```

Or run migrations for all services from the repo root:

```bash
make migrate
```

## Run

### Local (uvicorn)

`media_storage.main` exposes a factory (`create_app`), so pass `--factory` to `uvicorn`. Lifespan runs `config_store.startup_seed()` and starts the in-process cleanup worker (`start_worker=True` by default; pass `start_worker=False` when embedding `create_app()` without background loops). The worker runs both ticks immediately on startup for catch-up, then polls daily cleanup every `60s` and expired-link hygiene every `900s` (15m). Run migrations first:

```bash
INTERNAL_API_KEY=change-me-internal-api-key \
ADMIN_API_KEY=change-me-admin-api-key \
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_media \
MEDIA_STORAGE_ROOT=/tmp/shubhmanglam-media \
  uv run uvicorn --factory media_storage.main:create_app --host 0.0.0.0 --port 8007
```

### Docker Compose

Builds `services/media-storage/Dockerfile`, runs `alembic upgrade head` on startup, mounts `media_data:/data/media`, and binds `127.0.0.1:${MEDIA_STORAGE_PORT:-8007}:8007` (loopback only on the host):

```bash
docker compose up -d --build postgres media-storage
docker compose ps media-storage
curl -sf http://localhost:8007/healthz
curl -sf http://localhost:8007/readyz
docker compose logs --tail=50 media-storage
```

## Test & Lint

Run from the monorepo root:

```bash
# DB-free unit, contract, import-linter, and coverage-gate tests
uv run pytest services/media-storage/tests/unit services/media-storage/tests/contract -v
uv run pytest services/media-storage/tests/integration/test_import_linter_contract.py services/media-storage/tests/integration/test_fix1_coverage_gate.py -v

# Direct coverage check (>=80% on domain/ and application/)
uv run pytest --cov=media_storage.domain --cov=media_storage.application --cov-fail-under=80 services/media-storage/tests/unit services/media-storage/tests/contract

# Shared ID prefix unit tests (incl. cln_)
uv run pytest libs/shared/tests/unit/test_ids.py -v

# Full media-storage suite (requires Postgres 18 on POSTGRES_PORT, default 5433)
uv run pytest services/media-storage/tests -v

# Ruff lint/format, mypy --strict, and import-linter boundary checks
make lint
```
