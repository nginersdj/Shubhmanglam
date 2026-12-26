# `astrology-kundli` Service

User-agnostic, provider-agnostic Vedic astrology and Kundli microservice (`:8005`, `db_astrology`) for Shubhmanglam v1 (`REQ-ASTRO-001`, `REQ-ASTRO-002`, `D-005`). Stores immutable deduplicated birth-chart snapshots (`knd_<uuidv7>`) with zero user PII and resolves Indian birthplaces locally with zero external geocoding calls.

## Scope

### Implemented (`2.1a` & `2.1b` — Phase P4)
- **Alembic schema (`db_astrology`, `0001_initial_astrology_schema.py`):** creates all 4 tables upfront (`kundli_snapshots`, `daily_transit_cache`, `api_quota_counters`, `service_config`) with India-bounds, `birth_date >= 1900-01-01`, and `time_accuracy` `CHECK` constraints, unique `birth_fingerprint`, and zero PII columns.
- **Bundled data assets (`data/`):**
  - `data/indian_gazetteer.json` (125 Indian cities/districts, historical aliases, ambiguous names such as `Aurangabad`).
  - `data/ephe/sepl_18.se1` & `data/ephe/semo_18.se1` (official Swiss Ephemeris files per `D-042`).
- **Pure domain layer (`domain/`):**
  - 9-status `AstrologyStatus` vocabulary and typed `DomainError` subclasses (`errors.py`).
  - Canonical `HH:MM:SS` normalization & SHA-256 `birth_fingerprint` (`fingerprint.py`), India-bounds & IST future-date validation, and cusp/stationary boundary-caution detection (`validation.py`).
  - Full Vedic D1 & Navamsa (D9) rules: whole-sign houses, 27 Nakshatras & padas, retrograde/stationary flags, classical dignities (nodes Neutral), Vedic aspects, combustion orbs with 0°/360° wrap-around, Darakaraka (7 classical planets), Parashara D9 element start signs, and Vargottama flags (`vedic_rules.py`).
  - 120-year Vimshottari Dasha (`365.2425` days/year): birth balance, active Mahadasha/Antardasha, and next 8 contiguous Antardashas across Mahadasha boundaries (`dasha.py`).
  - All 24 classical Yogas & Doshas: 22 static natal rules (persisted in `chart_data_json`) + 2 dynamic Saturn-transit rules (Sade Sati rising/peak/setting and Shani Dhaiya) evaluated per `reference_date` (`yogas.py`, `chart_assembly.py`).
- **Adapters (`adapters/`):** `JsonGazetteer` (in-memory normalization, state-only detection, aliases, `state_hint`, population/district ranking, bounded fuzzy match `>= 0.82`), `ProkeralaEngine` (OAuth2 client-credentials token cached until `expires_in - 60s`, `/v2/astrology/planet-position`, 0 long retries), `SwissEphEngine` (`pyswisseph`, Lahiri, Mean Node, Whole-Sign, bundled `data/ephe/`, parity `<= 0.01°` longitude and `<= 1 day` Dasha), `FakeAstrologyEngine`, and async SQLAlchemy repositories/`UnitOfWork`.
- **Use cases (`application/`):** `ResolveLocationUseCase`, `GetOrCreateKundliUseCase` (cache dedup, daily/monthly quota checks, deduplicated 75%/90% `prokerala_quota_threshold` alerts, `quota_fallback_on_cap` per `D-024`, primary-to-`SwissEphEngine` fallback with ops alerts, `pass-with-caution` vs `strict` boundary mode, `ON CONFLICT (birth_fingerprint) DO NOTHING` idempotent insert, persists 22 static yogas and returns full 24), `GetKundliUseCase` (zero external calls, `reference_date >= birth_date`, recomputes active Dasha + next 8 Antardashas + Sade Sati/Shani Dhaiya using `daily_transit_cache` for today IST or local `SwissEphEngine` otherwise), and shared `saturn_transit.py` helper.
- **API & probes (`api/`):** `POST /v1/locations/resolve`, `POST /v1/kundlis`, `GET /v1/kundlis/{kundli_id}`, `GET /healthz`, `GET /readyz`.
- **Layer enforcement:** `import-linter` contracts keep `astrology_kundli.domain` pure and isolate `astrology_kundli.application` from adapters/FastAPI/SQLAlchemy/`httpx`.

### Not Yet Implemented (Deferred to `2.2`)
- `GET /v1/kundlis/{kundli_id}/transits` (daily cache, 30-month Jupiter/Saturn windows, 48-month marriage windows).
- `POST /v1/kundlis/{kundli_id}/chart-image` (`Pillow` `1080×1350` parchment renderer + bundled Noto fonts + `media-storage` client).
- `/v1/admin/config`, `/v1/admin/metrics`, `00:05 IST` daily transit worker, `Dockerfile`, and `docker-compose.yml` service wiring.

## Endpoints

Internal `/v1/...` routes require `X-Internal-Api-Key` (`401` on missing/invalid key) and `X-Caller-Service` (`403` on missing caller). `X-Trace-Id` (echoed on envelopes; mints `trc_...` if omitted) and `X-Turn-Id` (bound to structured logs) are optional. Responses use the uniform `ApiResponse` envelope (`schema_version`, `status`, `data`, `error`, `trace_id`) with `extra="ignore"` Pydantic DTOs.

| Method & Path | Auth | Input / Notes |
| :--- | :--- | :--- |
| `POST /v1/locations/resolve` | Internal | JSON: `{ "query": str, "state_hint": str \| null }`. Resolves via in-memory gazetteer (zero DB writes, zero external calls). Returns `200 Success` (`match_type`: `"exact"` \| `"ambiguous"`), `400 Invalid Input` (blank query), `422 Needs Location / Boundary Review` (`state_only` \| `not_found_in_india_gazetteer`), or `503 Service Disabled`. |
| `POST /v1/kundlis` | Internal | JSON: `{ "birth_date", "birth_time", "time_accuracy": "Exact" \| "Approximate", "latitude", "longitude", "timezone": "Asia/Kolkata", "ayanamsa": "lahiri" }`. Persists `raw_positions_json` and 22 static yogas/doshas in `chart_data_json`; returns `200 Success` (`KundliData` with `cache_hit`, full D1, D9, Vimshottari Dasha, and 24 `yogas_and_doshas`), `400 Invalid Input`, `422 Needs Location / Boundary Review` (`unsupported_timezone`, `out_of_india_bounds`, or `boundary_cusp_strict` without persisting), `429 Quota / Budget Exceeded`, or `503` (`Service Disabled` / `All Providers Failed`). |
| `GET /v1/kundlis/{kundli_id}` | Internal | Optional query `reference_date` (`YYYY-MM-DD`, default today IST; `400` if `< birth_date`). Zero external API calls; recomputes active Mahadasha/Antardasha, next 8 Antardashas, and Sade Sati / Shani Dhaiya for `reference_date` (reading `daily_transit_cache` for today IST or local `SwissEphEngine` otherwise). Returns `200 Success` (`KundliData` with all 24 `yogas_and_doshas`), `400 Invalid Input`, `404 Not Found`, or `503 Service Disabled`. |
| `GET /healthz` | None | Liveness probe (`200 {"status": "ok"}`). |
| `GET /readyz` | None | Readiness probe executing `SELECT 1` on `db_astrology` (`200 {"status": "ok"}` or `503 {"status": "unavailable"}`). |

`AstrologyStatus` vocabulary (all 9 values per `docs/tech/contracts/api/astrology-kundli.yaml`): `Success` (`200`), `Not Found` (`404`), `Invalid Input` (`400`; `422` on schema validation via `shared.errors` with `D-032` input stripping), `Needs Location / Boundary Review` (`422`), `Partial Result` (`200`, `2.2`), `Image Storage Failed` (`502`, `2.2`), `Quota / Budget Exceeded` (`429`), `Service Disabled` (`503`), `All Providers Failed` (`503`).

## Environment Variables

| Variable | Default (`AstrologySettings`) | Notes |
| :--- | :--- | :--- |
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@localhost:5433/db_astrology` | Async Postgres DSN for `db_astrology` (host port `5433` per `D-028`; also read by `alembic/env.py`) |
| `INTERNAL_API_KEY` | `""` | Read directly from `os.environ` by `shared.auth`; must be exported in the environment (fails closed with `401` if unset/empty) |
| `ADMIN_API_KEY` | `""` | Read directly from `os.environ` by `shared.auth` (for `/v1/admin/*` in Task `2.2`) |
| `MEDIA_STORAGE_BASE_URL` | `http://media-storage:8007` | Internal URL for `media-storage` (used in Task `2.2`) |
| `PROKERALA_MODE` | `real` | `real` (Prokerala API v2) or `fake` (`FakeAstrologyEngine` for tests/offline dev) |
| `PROKERALA_CLIENT_ID` | `""` | Required when `PROKERALA_MODE=real` (never logged) |
| `PROKERALA_CLIENT_SECRET` | `""` | Required when `PROKERALA_MODE=real` (never logged) |
| `PROKERALA_BASE_URL` | `https://api.prokerala.com` | Prokerala API base URL |
| `SWISSEPH_EPHE_PATH` | `services/astrology-kundli/data/ephe` | Directory containing `sepl_18.se1` and `semo_18.se1` (relative to monorepo root) |
| `GAZETTEER_PATH` | `services/astrology-kundli/data/indian_gazetteer.json` | Path to bundled Indian gazetteer JSON (relative to monorepo root) |
| `FONTS_DIR` | `services/astrology-kundli/data/fonts` | Reserved for Task `2.2` Noto font files |
| `ALERT_WEBHOOK_URL` | `""` | Optional webhook URL for `WebhookAlertSink` (`StdoutJsonAlertSink` is always enabled) |
| `LOG_LEVEL` | `INFO` | Reserved in `AstrologySettings` |
| `ASTROLOGY_TEST_DATABASE_URL` | *(unset)* | Optional override DSN for Postgres tests (`tests/conftest.py` creates/drops an isolated `db_astrology_test_*` DB; refuses live `db_astrology` unless `ALLOW_LIVE_DB_ASTROLOGY_TESTS=1`) |

Seeded `service_config` runtime defaults (13 keys, idempotently seeded on startup via `config_store.startup_seed()`): `service_enabled` (`true`), `primary_provider` (`"prokerala"`), `backup_engine_enabled` (`true`), `prokerala_timeout_seconds` (`15`), `prokerala_daily_limit` (`500`), `prokerala_monthly_limit` (`10000`), `quota_fallback_on_cap` (`true`), `transits_module_enabled` (`true`), `marriage_windows_module_enabled` (`true`), `chart_image_module_enabled` (`true`), `boundary_review_mode` (`"pass-with-caution"`), `planet_cusp_degrees` (`0.025`), `ascendant_cusp_degrees` (`0.1`).

## Migrate

Requires PostgreSQL 18 with `db_astrology` created (e.g., `make up` from the repo root):

```bash
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_astrology \
  uv run --directory services/astrology-kundli alembic upgrade head
```

Or run migrations for all services from the repo root:

```bash
make migrate
```

## Run

Run from the monorepo root (so default relative `data/` paths resolve). `astrology_kundli.main` exposes a factory (`create_app`), so pass `--factory` to `uvicorn`. Lifespan seeds `service_config` defaults automatically:

```bash
INTERNAL_API_KEY=change-me-internal-api-key \
ADMIN_API_KEY=change-me-admin-api-key \
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_astrology \
PROKERALA_MODE=fake \
  uv run uvicorn --factory astrology_kundli.main:create_app --host 0.0.0.0 --port 8005
```

To use the live Prokerala API instead of the fake adapter, set `PROKERALA_MODE=real`, `PROKERALA_CLIENT_ID`, and `PROKERALA_CLIENT_SECRET`.

*(Docker Compose service wiring and `services/astrology-kundli/Dockerfile` are scheduled for Task `2.2`.)*

## Test & Lint

Run from the monorepo root:

```bash
# DB-free unit tests (incl. D1/D9, Dasha, 24 Yogas/Doshas & SwissEph parity) and >=80% coverage gate
uv run pytest services/astrology-kundli/tests/unit -v \
  --cov=astrology_kundli.domain --cov=astrology_kundli.application --cov-fail-under=80

# Contract & Postgres integration tests (requires Postgres 18 on POSTGRES_PORT, default 5433)
uv run pytest services/astrology-kundli/tests/contract services/astrology-kundli/tests/integration -v

# Full astrology-kundli suite
uv run pytest services/astrology-kundli/tests -v

# Ruff lint/format, mypy --strict, and import-linter boundary checks
make lint
```
