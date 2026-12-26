# Implementation Plan — Task 2.2: `astrology-kundli` Transits, Pillow Chart Renderer, Admin & Daily Worker

> **Task:** `2.2` (Phase `P4`)
> **Folders:** `services/astrology-kundli/`, `docker-compose.yml`
> **Requirements:** `REQ-ASTRO-004`, `REQ-ASTRO-019`, `REQ-ASTRO-020`, `REQ-ASTRO-021`, `REQ-ASTRO-022`, `REQ-ASTRO-023`, `REQ-ASTRO-024`, `REQ-ASTRO-029`
> **Acceptance Tests:** `AT-ASTRO-07`, `AT-ASTRO-08`, `AT-ASTRO-09`, `AT-ASTRO-11`
> **Cases:** [`cases.md`](file:///media/jaindev/Extreme%20SSD1/PROJECTS/wt-p4-astrology/docs/build/phases/P4/2.2/cases.md) (`2.2#1`–`2.2#26`)

---

## 1. Files to Create / Change (by Layer)

### Bundled Assets & Packaging
- **Create** `services/astrology-kundli/data/fonts/`: copy system-installed `NotoSansDevanagari-Regular.ttf`, `NotoSerif-Regular.ttf`, and `NotoSerif-Bold.ttf` from `/usr/share/fonts/truetype/noto/` (zero external downloads).
- **Create** `services/astrology-kundli/Dockerfile`: Python 3.13 multi-stage / `uv` workspace container matching existing service Dockerfiles (`services/media-storage/Dockerfile`, `services/orders-payments/Dockerfile`), bundling `data/ephe/`, `data/fonts/`, `data/indian_gazetteer.json`, running Alembic migrations on startup, and serving Uvicorn on port `8005`.
- **Change** `docker-compose.yml`: add `astrology-kundli` service on `127.0.0.1:${ASTROLOGY_KUNDLI_PORT:-8005}:8005`, DB `db_astrology`, `MEDIA_STORAGE_BASE_URL`, `PROKERALA_*`, `SWISSEPH_EPHE_PATH=/app/data/ephe`, `GAZETTEER_PATH=/app/data/indian_gazetteer.json`, `FONTS_DIR=/app/data/fonts`, `depends_on: postgres (healthy), media-storage (healthy)`, healthcheck `/readyz`.

### Domain Layer (`src/astrology_kundli/domain/` — pure Python, zero I/O)
- **Create** `domain/transits.py`:
  - `build_current_transits(positions, lagna_sign_number, moon_sign_number)` → `CurrentTransits` (`jupiter`, `saturn`, `rahu`, `ketu` with `sign`, `sign_number`, `degree_in_sign`, `is_retrograde`, `house_from_lagna`, `house_from_moon`).
  - `scan_thirty_month_windows(reference_date, lagna_sign_number, moon_sign_number, get_sign_fn)` → 7-day coarse scan + 1-day binary-search sign-ingress refinement across `[ref_date, ref_date + 30 months]` for Jupiter and Saturn (accepts a pure callable so `domain/` has zero `pyswisseph` / I/O dependency).
  - `scan_marriage_windows_48m(reference_date, kundli_chart, get_positions_fn)` → 15-day scan across `[ref_date, ref_date + 48 months]`:
    - Significators: 7th lord, Venus, 7th-house occupants, D9 Lagna lord, D9 7th lord, Darakaraka.
    - Tick score: `+3` double transit (both Jupiter and Saturn influencing 7th house, 7th lord's sign, or Venus's sign by placement or classical Vedic aspect), `+2` active Mahadasha lord is significator, `+2` active Antardasha lord is significator; qualifies iff double transit holds AND `tick_score >= 5`.
    - Merge contiguous qualifying intervals bridging gaps `<= 30 days`.
    - Discard intervals `< 180 days`.
    - For intervals `> 270 days`, slide a `270-day` sub-window and keep the highest-scoring sub-window.
    - Rank by `score DESC, start_date ASC`, return top **2** (or `[]` if none).
  - `format_birth_footer_label(birth_date, birth_time)` → 12-hour time with `Morning` (`04:00–11:59`), `Afternoon` (`12:00–15:59`), `Evening` (`16:00–19:59`), `Night` (`20:00–03:59`).
- **Change** `domain/entities.py` (additive only): add dataclasses `TransitPlanetInfo`, `TransitWindowInfo`, `MarriageWindowInfo`, `TransitsResult`, `ChartImageResult`, `AdminMetricsResult` if not already present.

### Ports Layer (`src/astrology_kundli/ports/` — Python Protocols)
- **Create** `ports/chart_renderer.py`: `ChartImageRenderer` Protocol (`render_north_indian_png(kundli, display_birth_label: str | None) -> bytes`).
- **Create** `ports/clients.py`: `MediaStorageClient` Protocol (`upload_chart_image(image_bytes: bytes, filename: str, idempotency_key: str, trace_id: str) -> str`).
- **Change** `ports/repositories.py`:
  - `KundliRepository`: add `get_by_id_for_update(kundli_id: str) -> KundliSnapshotRecord | None`, `update_chart_image(kundli_id: str, media_id: str, version: int, updated_at: datetime) -> None`, `count_total() -> int`.
  - `DailyTransitRepository`: add `get_latest_date() -> date | None`, `prune_older_than(cutoff_date: date) -> int`.
  - `QuotaCounterRepository`: add `sum_provider_metrics(...)` helper (or query method for `cache` vs `prokerala` vs `pyswisseph` today/month totals) so `GetAdminMetricsUseCase` computes accurate rates without raw SQL in `application/`.

### Adapters Layer (`src/astrology_kundli/adapters/`)
- **Change** `adapters/db/repositories.py`: implement the new methods on `SqlAlchemyKundliRepository`, `SqlAlchemyDailyTransitRepository`, and `SqlAlchemyQuotaCounterRepository`.
- **Create** `adapters/providers/pillow_renderer.py`: `PillowChartRenderer` implementing `ChartImageRenderer`:
  - `1080×1350` PNG (4:5 portrait), warm cream parchment background with deterministic grain seeded from `birth_fingerprint` and warm-brown vignette + ink border.
  - Bundled Noto fonts (`NotoSerif-Bold.ttf`, `NotoSerif-Regular.ttf`, `NotoSansDevanagari-Regular.ttf`).
  - Top header (`Lagna: <Sign> • Rashi: <Sign>`), 12-house fixed North Indian diamond grid (House 1 top-center, counter-clockwise), deep blue Rashi numbers (`1`–`12`), crimson red Hindi/Vedic planet labels in rows of ≤2 planets/row with retrograde marker `(व)` / `*`, bottom footer date + 12h time label (or transient `display_birth_label`, never logged/persisted), and conditional crimson approximate-time caution stamp rendered **only** when `time_accuracy == "Approximate"`.
- **Create** `adapters/providers/fake_renderer.py`: lightweight deterministic `FakeChartRenderer` for fast unit tests.
- **Create** `adapters/clients/__init__.py`, `adapters/clients/media_storage_client.py`: `HttpMediaStorageClient` (`httpx.AsyncClient`, `10s` timeout, 0 long retries) calling `POST {base_url}/v1/media` multipart (`category="chart_images"`, `file`, `file_type="image/png"`, headers `X-Internal-Api-Key`, `X-Caller-Service="astrology-kundli"`, `X-Idempotency-Key`, `X-Trace-Id`), raising `ImageStorageFailedError` on non-200/timeout/transport failure.
- **Create** `adapters/clients/fake_media_storage_client.py`: `FakeMediaStorageClient` returning deterministic `med_*` IDs (configurable failure mode + call recording).

### Application Layer (`src/astrology_kundli/application/`)
- **Create** `application/refresh_daily_transits_use_case.py`:
  - Fetches global slow-planet positions (`jupiter`, `saturn`, `rahu`, `ketu`) for `today_ist` using fixed Delhi coordinates `(28.6139, 77.2090)`.
  - Increments `api_quota_counters` (and emits deduplicated 75%/90% `prokerala_quota_threshold` alerts).
  - Respects `backup_engine_enabled` / `quota_fallback_on_cap`, falling back to `SwissEphEngine` + `astrology_provider_fallback` alert if Prokerala fails.
  - Upserts `daily_transit_cache` row and optionally prunes rows older than 365 days.
- **Create** `application/get_transits_use_case.py`:
  - Checks `service_enabled` and `transits_module_enabled` (`ServiceDisabledError`).
  - Loads `KundliSnapshot` (`KundliNotFoundError`); validates `reference_date >= birth_date` (`InvalidInputError`).
  - For `today_ist`, reads `daily_transit_cache` (calling `RefreshDailyTransitsUseCase` on miss); for non-today `reference_date`, uses local `SwissEphEngine` (0 Prokerala calls).
  - Builds `current_transits`, `thirty_month_windows`, and `marriage_windows_48m` (handling `include_marriage_windows=false` → `null` / `Success`, and `marriage_windows_module_enabled=false` while requested → `Partial Result` + `marriage_windows_48m: null`).
- **Create** `application/generate_chart_image_use_case.py`:
  - Checks `service_enabled` and `chart_image_module_enabled` (`ServiceDisabledError`).
  - Inside `UnitOfWork`, locks row via `get_by_id_for_update(kundli_id)` (`KundliNotFoundError`).
  - Reuses existing `chart_image_media_id` when present and `force_regenerate=false` (`reused: true`, 0 render/upload).
  - Renders PNG (passing transient `display_birth_label` strictly in memory, never logged or saved).
  - Calls `MediaStorageClient.upload_chart_image(..., idempotency_key=f"chart:{kundli_id}:{next_version}", trace_id=trace_id)`.
  - On success: updates `chart_image_media_id`, `chart_image_version = next_version`, `chart_image_updated_at`, commits UoW, returns `reused: false`.
  - On failure: emits `ops.alert.emitted` (`error`, `chart_image_storage_failed`), leaves `kundli_snapshots` untouched, raises `ImageStorageFailedError` (HTTP `502`).
- **Create** `application/admin_use_case.py`:
  - `GetAdminMetricsUseCase`: computes `total_kundlis`, `cache_hit_rate`, `prokerala_calls_today`, `prokerala_calls_month`, `fallback_count_today`, `fallback_rate_today`, `provider_error_rate_today`, `daily_transit_cache_date`.
  - Validation helper for `PATCH /v1/admin/config` rejecting unknown keys / invalid values (e.g. `prokerala_timeout_seconds < 1`, invalid `boundary_review_mode`, negative limits) with `InvalidInputError` (400/422).

### Worker Layer (`src/astrology_kundli/worker/`)
- **Create** `worker/tasks.py`: runs `RefreshDailyTransitsUseCase` + `prune_older_than(today_ist - 365 days)` with structured logging (sanitized error type on failure).
- **Create** `worker/runner.py`: in-process async scheduler loop computing seconds until next `00:05 IST`, running daily transit refresh + 365-day prune, handling graceful cancellation on shutdown.

### API Layer (`src/astrology_kundli/api/`)
- **Change** `api/schemas.py`: add Pydantic v2 DTOs matching `astrology-kundli.yaml` (`TransitPlanetSchema`, `TransitWindowSchema`, `MarriageWindowSchema`, `TransitsDataSchema`, `ChartImageRequest`, `ChartImageDataSchema`, `AdminConfigPatchRequest`, `AdminMetricsDataSchema`).
- **Change** `api/router.py`: add `GET /v1/kundlis/{kundli_id}/transits` and `POST /v1/kundlis/{kundli_id}/chart-image`.
- **Create** `api/admin_router.py`: add `GET /v1/admin/config`, `PATCH /v1/admin/config`, and `GET /v1/admin/metrics` protected by `require_admin_auth` (`X-Admin-Api-Key` + `X-Operator-Id`).
- **Change** `bootstrap.py` & `main.py`:
  - Wire `ChartImageRenderer`, `MediaStorageClient` (with override params on `create_app` / `build_container` for tests), `RefreshDailyTransitsUseCase`, `GetTransitsUseCase`, `GenerateChartImageUseCase`, `GetAdminMetricsUseCase`.
  - Include `admin_router`.
  - In `lifespan`: perform **non-fatal** startup daily transit warm if today's IST row is missing (log warning on failure and keep booting), and start/cancel the `00:05 IST` background worker loop.
  - Close `HttpMediaStorageClient` in `AppContainer.aclose()`.

---

## 2. Contracts, Tables & Migrations

- **Contracts used:** `docs/tech/contracts/api/astrology-kundli.yaml` (all remaining endpoints), `docs/tech/contracts/api/media-storage.yaml` (`POST /v1/media` multipart upload, `category="chart_images"`).
- **Tables used (no new tables or migrations required!):**
  - `kundli_snapshots` (existing `chart_image_media_id`, `chart_image_version`, `chart_image_updated_at` columns from `0001_initial_astrology_schema.py`)
  - `daily_transit_cache` (existing)
  - `api_quota_counters` (existing)
  - `service_config` (existing)
- **Zero schema/migration changes** needed.

---

## 3. Order of Work

1. Bundle Noto TTF fonts in `services/astrology-kundli/data/fonts/`.
2. Pure domain: `domain/transits.py` (+ additive entities in `domain/entities.py`).
3. Ports & DB repository extensions (`ports/chart_renderer.py`, `ports/clients.py`, `ports/repositories.py`, `adapters/db/repositories.py`).
4. Adapters: `PillowChartRenderer`, `FakeChartRenderer`, `HttpMediaStorageClient`, `FakeMediaStorageClient`.
5. Use cases: `RefreshDailyTransitsUseCase`, `GetTransitsUseCase`, `GenerateChartImageUseCase`, `admin_use_case.py`.
6. Worker: `worker/tasks.py`, `worker/runner.py`.
7. API & wiring: `api/schemas.py`, `api/router.py`, `api/admin_router.py`, `bootstrap.py`, `main.py`.
8. Packaging: `services/astrology-kundli/Dockerfile`, `docker-compose.yml` entry.
9. Run tests via `test-runner`, fix any failures, then quality review.

---

## 4. Questions

None — all requirements, schemas, algorithms, and assets (including local Noto TTF fonts) are fully specified and available locally.

---

## 5. Deliberately Not Being Done

- No new Alembic migrations (all tables and columns already exist from `0001_initial_astrology_schema.py`).
- No new Python dependencies (`pillow`, `httpx`, `pyswisseph`, `pydantic-settings`, `alembic`, `uvicorn` are already installed).
- No changes to `services/media-storage/` or `libs/shared/`.
- No external chart-rendering APIs or font downloads (bundled local Noto TTFs + `Pillow` only).
- No changes to existing locked `2.1a`/`2.1b` tests.
