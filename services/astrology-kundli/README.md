# `astrology-kundli` Service

User-agnostic, provider-agnostic Vedic astrology and Kundli microservice (`:8005`, `db_astrology`) for Shubhmanglam v1 (`REQ-ASTRO-001`–`REQ-ASTRO-029`, `D-005`). Stores immutable deduplicated birth-chart snapshots (`knd_<uuidv7>`) with zero user PII, resolves Indian birthplaces locally with zero external geocoding calls, serves modular slow-planet transits and timing windows, and renders branded `1080×1350` North Indian parchment Kundli PNGs via `Pillow` for storage in `media-storage`.

## Scope & Architecture

- **Alembic schema (`db_astrology`, `0001_initial_astrology_schema.py`):** 4 tables (`kundli_snapshots`, `daily_transit_cache`, `api_quota_counters`, `service_config`) with India-bounds, `birth_date >= 1900-01-01`, and `time_accuracy` `CHECK` constraints, unique `birth_fingerprint`, and zero PII columns.
- **Bundled data assets (`data/`):**
  - `data/indian_gazetteer.json` (125 Indian cities/districts, historical aliases, ambiguous names such as `Aurangabad`).
  - `data/ephe/sepl_18.se1` & `data/ephe/semo_18.se1` (Swiss Ephemeris data files per `D-042`).
  - `data/fonts/NotoSansDevanagari-Regular.ttf`, `NotoSerif-Regular.ttf`, `NotoSerif-Bold.ttf` (bundled locally; zero external font downloads).
  - `data/kundli_assets/` (`template_0.bin.z`, `template_1.bin.z`, `atlas.bin.z`, `atlas_index.json` — hand-drawn parchment templates & glyph atlas ported pixel-for-pixel from the JS renderer).
- **Pure domain layer (`domain/`):**
  - 9-status `AstrologyStatus` vocabulary and `DomainError` subclasses (`errors.py`).
  - Canonical `HH:MM:SS` normalization & SHA-256 `birth_fingerprint` (`fingerprint.py`), India-bounds & IST future-date validation, and cusp/stationary boundary-caution detection (`validation.py`).
  - Full Vedic D1 & Navamsa (D9) rules (`vedic_rules.py`), 120-year Vimshottari Dasha (`dasha.py`), and all 24 classical Yogas & Doshas (`yogas.py`, `chart_assembly.py`).
  - Slow-planet transits, 30-month Jupiter/Saturn sign windows, 48-month marriage timing windows (`<=30d` gap merge, drop `<180d`, slide `270d`, top 2), and 12-hour birth footer formatting (`transits.py`).
- **Adapters (`adapters/`):** `JsonGazetteer`, `ProkeralaEngine` (OAuth2 cached, `/v2/astrology/planet-position`, 0 long retries), `SwissEphEngine` (`pyswisseph`, Lahiri, Mean Node, Whole-Sign), `FakeAstrologyEngine`, `PillowChartRenderer` (`1080×1350` deterministic parchment PNG), `FakeChartImageRenderer`, `HttpMediaStorageClient` (`POST /v1/media`, `10s` timeout, 0 long retries), `FakeMediaStorageClient`, and async SQLAlchemy repositories/`UnitOfWork`.
- **Use cases (`application/`):** `ResolveLocationUseCase`, `GetOrCreateKundliUseCase`, `GetKundliUseCase`, `RefreshDailyTransitsUseCase`, `GetTransitsUseCase`, `GenerateChartImageUseCase`, `GetAdminMetricsUseCase`, `validate_admin_config_patch`, `quota_and_fallback.py`, and `saturn_transit.py`.
- **Background worker (`worker/`):** Non-fatal startup warm in `main.py` lifespan if today's IST row is missing, plus an in-process async scheduler (`runner.py`, `tasks.py`) running daily at `00:05 IST` to refresh `daily_transit_cache` and prune rows older than `365` days.
- **Layer enforcement:** `import-linter` contracts keep `astrology_kundli.domain` pure and isolate `astrology_kundli.application` from adapters/FastAPI/SQLAlchemy/`httpx`.

## Endpoints

Internal `/v1/...` routes require `X-Internal-Api-Key` (`401`) and `X-Caller-Service` (`403`). Admin `/v1/admin/...` routes require `X-Admin-Api-Key` (`401`) and `X-Operator-Id` (`403`). `X-Trace-Id` and `X-Turn-Id` are optional.

| Method & Path | Auth | Notes |
| :--- | :--- | :--- |
| `POST /v1/locations/resolve` | Internal | In-memory gazetteer (`exact` / `ambiguous`, `422` for `state_only` / `not_found_in_india_gazetteer`). |
| `POST /v1/kundlis` | Internal | Get or create deduplicated `knd_*` snapshot (D1, D9, Dasha, 24 Yogas/Doshas). |
| `GET /v1/kundlis/{kundli_id}` | Internal | Retrieve saved chart with zero external calls (optional `reference_date`). |
| `GET /v1/kundlis/{kundli_id}/transits` | Internal | Cached daily transits, 30m Jupiter/Saturn windows, 48m top-2 marriage windows (`200 Partial Result` if marriage module disabled). |
| `POST /v1/kundlis/{kundli_id}/chart-image` | Internal | Render/reuse `1080×1350` PNG via `media-storage` (`502 Image Storage Failed` leaves snapshot untouched). |
| `GET /v1/admin/config` | Admin | Returns all 13 documented `service_config` runtime keys (never secrets). |
| `PATCH /v1/admin/config` | Admin | Validates and patches runtime config keys (`updated_by = X-Operator-Id`), invalidating the 30s cache. |
| `GET /v1/admin/metrics` | Admin | `total_kundlis`, `cache_hit_rate`, `prokerala_calls_today/month`, `fallback_count/rate_today`, `provider_error_rate_today`, `daily_transit_cache_date`. |
| `GET /healthz` / `GET /readyz` | None | Liveness and DB readiness probes. |

## Environment Variables

| Variable | Default (`AstrologySettings`) | Notes |
| :--- | :--- | :--- |
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@localhost:5433/db_astrology` | Async Postgres DSN (host port `5433` per `D-028`) |
| `INTERNAL_API_KEY` | `""` | Shared internal auth secret (fails closed with `401`) |
| `ADMIN_API_KEY` | `""` | Admin auth secret for `/v1/admin/*` (fails closed with `401`) |
| `MEDIA_STORAGE_BASE_URL` | `http://media-storage:8007` | Internal URL for `media-storage` `POST /v1/media` |
| `PROKERALA_MODE` | `real` | `real` or `fake` (`FakeAstrologyEngine` for tests/offline dev) |
| `PROKERALA_CLIENT_ID` / `PROKERALA_CLIENT_SECRET` | `""` | Required when `PROKERALA_MODE=real` (never logged) |
| `PROKERALA_BASE_URL` | `https://api.prokerala.com` | Prokerala API base URL |
| `SWISSEPH_EPHE_PATH` | `services/astrology-kundli/data/ephe` | Docker sets `/app/services/astrology-kundli/data/ephe` |
| `GAZETTEER_PATH` | `services/astrology-kundli/data/indian_gazetteer.json` | Docker sets `/app/services/astrology-kundli/data/indian_gazetteer.json` |
| `FONTS_DIR` | `services/astrology-kundli/data/fonts` | Docker sets `/app/services/astrology-kundli/data/fonts` |
| `ALERT_WEBHOOK_URL` | `""` | Optional webhook URL for `WebhookAlertSink` |
| `ASTROLOGY_KUNDLI_PORT` | `8005` | Host port mapping in `docker-compose.yml` |
| `ASTROLOGY_TEST_DATABASE_URL` | *(unset)* | Optional test DB DSN override (`db_astrology_test_*`) |

## Migrate, Run & Test

```bash
# Migrate
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_astrology \
  uv run --directory services/astrology-kundli alembic upgrade head

# Run locally
INTERNAL_API_KEY=change-me-internal-api-key \
ADMIN_API_KEY=change-me-admin-api-key \
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_astrology \
MEDIA_STORAGE_BASE_URL=http://127.0.0.1:8007 \
PROKERALA_MODE=fake \
  uv run uvicorn --factory astrology_kundli.main:create_app --host 0.0.0.0 --port 8005

# Run via Docker Compose
docker compose up -d astrology-kundli

# Test & coverage (note: 9 tests in tests/unit/test_transits_and_renderer.py require Postgres 18 on 5433;
# 2.2#25 requires live local media-storage on 8007)
PROKERALA_MODE=fake uv run pytest services/astrology-kundli/tests/ \
  --cov=astrology_kundli.domain --cov=astrology_kundli.application --cov-fail-under=80 -v

# Lint, format, mypy --strict, import-linter
make lint
```
