# Task `2.1a` Plan — `astrology-kundli` Schema, Bundled Gazetteer, Prokerala + SwissEph Engines & Dedup

## 1. Files to Create / Change (by Layer)

### Workspace & Packaging
- `pyproject.toml`: add `astrology-kundli` to `[dependency-groups] dev`, `[tool.uv.sources]`, `[tool.mypy].mypy_path`, `[tool.importlinter].root_packages`, and add the two `import-linter` forbidden-dependency contracts (`astrology_kundli.domain` purity & `astrology_kundli.application` adapter/framework isolation).
- `uv.lock`: updated by `uv sync` when adding workspace member `services/astrology-kundli` *(requires approval to add `"uv.lock"` to `2.1a.folders` in `docs/build/dag.json`, matching `D-029`, `D-033`, `D-036`, `D-039`)*.
- `services/astrology-kundli/pyproject.toml`: package `astrology-kundli` (`astrology_kundli` under `src/`), dependencies (`fastapi`, `uvicorn[standard]`, `pydantic`, `pydantic-settings`, `httpx`, `sqlalchemy[asyncio]`, `asyncpg`, `alembic`, `pyswisseph`, `shared`).
- `services/astrology-kundli/alembic.ini`, `services/astrology-kundli/alembic/env.py`, `services/astrology-kundli/alembic/versions/0001_initial_astrology_schema.py`.

### Bundled Data Assets (`services/astrology-kundli/data/`)
- `services/astrology-kundli/data/indian_gazetteer.json`: curated bundled Indian cities/districts dataset (`[{city, district, state, aliases, latitude, longitude, population}]`) covering major Indian cities, districts, historical aliases (`Bombay`, `Banaras`, `Benaras`, `Bangalore`, `Calcutta`, `Poona`, etc.), and ambiguous names (e.g., `Aurangabad` in Maharashtra & Bihar).
- `services/astrology-kundli/data/ephe/sepl_18.se1` & `services/astrology-kundli/data/ephe/semo_18.se1`: bundled Swiss Ephemeris planetary & lunar ephemeris files (1800–2400 CE) for `SwissEphEngine`.

### Domain Layer (`services/astrology-kundli/src/astrology_kundli/domain/`) — Pure Python, zero I/O
- `errors.py`: `AstrologyStatus` enum (all 9 PRD statuses) and typed `DomainError` subclasses (`NotFoundError`, `InvalidInputError`, `BoundaryReviewError`, `QuotaExceededError`, `ServiceDisabledError`, `AllProvidersFailedError`, `ImageStorageFailedError`).
- `entities.py`: immutable dataclasses (`LocationCandidate`, `LocationResolution`, `BirthInput`, `RawPlanetPosition`, `RawPlanetarySnapshot`, `RawTransitSnapshot`, `KundliSnapshotRecord`, `KundliChartPayload`, `QuotaCounterStatus`).
- `fingerprint.py`: canonical `normalize_birth_time` (`HH:MM` → `HH:MM:00`) and `build_birth_fingerprint` (`sha256` of `birth_date|birth_time|time_accuracy|lat_4dp|lon_4dp|timezone|ayanamsa`).
- `validation.py`: birth input validation (`birth_date >= 1900-01-01`, not future in IST, `ayanamsa == "lahiri"`, `timezone == "Asia/Kolkata"`, India bounds `lat ∈ [6.0, 38.0]`, `lon ∈ [68.0, 98.0]`), `reference_date >= birth_date` validation, and `detect_boundary_caution` (`planet_cusp_degrees=0.025`, `ascendant_cusp_degrees=0.1`, classical planet `abs(speed) < 0.001`).
- `chart_assembly.py`: minimal schema-valid `KundliData` assembler from `RawPlanetarySnapshot` (exact sidereal sign/degree/whole-sign house/retrograde/stationary on D1, plus contract-valid baseline `d9`, `dasha`, `yogas_and_doshas` structures that Task `2.1b` will enrich with full Vedic rules, Vimshottari Dasha, and all 24 Yogas/Doshas).

### Ports Layer (`services/astrology-kundli/src/astrology_kundli/ports/`) — `typing.Protocol`
- `calculation_engine.py`: `AstrologyCalculationEngine` (`provider_name`, `calculate_planetary_positions`, `calculate_transit_positions`) + `ProviderCalculationError`.
- `gazetteer.py`: `GazetteerProvider` (`resolve(query, state_hint)`).
- `repositories.py`: `KundliRepository`, `QuotaCounterRepository`, `UnitOfWork`.

### Application Layer (`services/astrology-kundli/src/astrology_kundli/application/`)
- `dto.py`: command & result dataclasses for `ResolveLocation`, `GetOrCreateKundli`, `GetKundli`.
- `config_defaults.py`: all 13 documented `service_config` default keys/values (`astrology-kundli.md` §12).
- `resolve_location_use_case.py`: checks `service_enabled`, delegates to `GazetteerProvider` (zero DB writes, zero external calls).
- `get_or_create_kundli_use_case.py`: checks `service_enabled`, validates & fingerprints, checks cache hit (increments `cache` counter), enforces Prokerala daily/monthly quota + 75%/90% deduped `prokerala_quota_threshold` alerts + `quota_fallback_on_cap` (`D-024`), executes primary → `SwissEphEngine` fallback + `astrology_provider_fallback` / `astrology_all_providers_failed` alerts, evaluates `boundary_caution` (`pass-with-caution` vs `strict` without persisting), persists atomically via `ON CONFLICT (birth_fingerprint) DO NOTHING` + re-read.
- `get_kundli_use_case.py`: checks `service_enabled`, loads snapshot by `kundli_id`, validates `reference_date >= birth_date`, returns `KundliData` with zero external calls.

### Adapters Layer (`services/astrology-kundli/src/astrology_kundli/adapters/`)
- `db/models.py`: SQLAlchemy 2.1 ORM models for `kundli_snapshots`, `daily_transit_cache`, `api_quota_counters`, `service_config` (all constraints & indexes from `astrology-kundli.md` §4, zero PII columns).
- `db/repositories.py`: `SqlAlchemyKundliRepository` (incl. `insert_or_get_by_fingerprint`), `SqlAlchemyQuotaCounterRepository` (atomic `INSERT ... ON CONFLICT DO UPDATE` + alert flag updates).
- `db/uow.py`: `SqlAlchemyUnitOfWork`.
- `providers/json_gazetteer.py`: in-memory `JsonGazetteer` (state-only detection, normalization, historical aliases, `state_hint` filtering, exact/ambiguous ranking by population/district, bounded fuzzy matching ≥ 0.82).
- `providers/prokerala_engine.py`: `ProkeralaEngine` (async `httpx`, OAuth2 client-credentials token cached until `expires_in - 60s`, `/v2/astrology/planet-position`, configurable timeout default `15s`, 0 long retries).
- `providers/swisseph_engine.py`: `SwissEphEngine` (`pyswisseph`, `SE_SIDM_LAHIRI`, Mean Node `SE_MEAN_NODE`, Whole-Sign, bundled `data/ephe/`).
- `providers/fake_engine.py`: deterministic `FakeAstrologyEngine` for unit/contract/integration tests.

### API & Composition Root (`services/astrology-kundli/src/astrology_kundli/`)
- `settings.py`: `AstrologySettings` (`pydantic-settings`, safe defaults, `prokerala_mode="real"`).
- `bootstrap.py`: wires `AsyncEngine`, `RuntimeConfigStore`, `AlertSink`, `JsonGazetteer`, `ProkeralaEngine`/`FakeAstrologyEngine`, `SwissEphEngine`, and use cases.
- `api/schemas.py`: Pydantic v2 DTOs (`ConfigDict(extra="ignore")`) matching `astrology-kundli.yaml` (`LocationResolveRequest/Data`, `CreateKundliRequest`, `KundliData`, `D1Chart`, `D9Chart`, `DashaData`, `YogaDoshaItem`).
- `api/router.py`: `POST /v1/locations/resolve`, `POST /v1/kundlis`, `GET /v1/kundlis/{kundli_id}` with `verify_internal_api_key`, `X-Trace-Id` / `X-Turn-Id` structlog binding, `latency_ms` logging.
- `api/health_router.py`: `GET /healthz`, `GET /readyz` (Postgres `SELECT 1`).
- `main.py`: FastAPI app factory, `register_exception_handlers(app)`, lifespan (seeds `service_config`, loads gazetteer, disposes engine/client cleanly).

### Tests (`services/astrology-kundli/tests/`)
- `tests/conftest.py`: isolated test DB setup (never truncating live `db_astrology`, matching `D-038`).
- `tests/unit/test_gazetteer_validation_and_engines.py` (`2.1a#03`, `2.1a#04`, `2.1a#08`, `2.1a#09`).
- `tests/unit/test_kundli_use_cases.py` (`2.1a#10`, `2.1a#11`, `2.1a#12`).
- `tests/contract/test_astrology_api_contract.py` (`2.1a#01`, `2.1a#02`, `2.1a#14`, `2.1a#15`).
- `tests/integration/test_postgres_kundli_integration.py` (`2.1a#05`, `2.1a#06`, `2.1a#07`, `2.1a#13`).

## 2. Contracts, Tables & Migrations Involved
- **Contract:** `docs/tech/contracts/api/astrology-kundli.yaml` (`/v1/locations/resolve`, `/v1/kundlis`, `/v1/kundlis/{kundli_id}`, `/healthz`, `/readyz`, `AstrologyEnvelope`, `AstrologyStatus`, `LocationResolveData`, `KundliData`).
- **Tables (`db_astrology`, Alembic `0001_initial_astrology_schema.py`):** `kundli_snapshots`, `daily_transit_cache`, `api_quota_counters`, `service_config` (all 4 tables created upfront so `2.1b` and `2.2` require no extra migrations).

## 3. Order of Work
1. Add `services/astrology-kundli/pyproject.toml`, wire into root `pyproject.toml` + `uv.lock`, sync dependencies (`pyswisseph`), and bundle `data/indian_gazetteer.json` + `data/ephe/{sepl_18.se1,semo_18.se1}`.
2. Implement `domain/` (`errors.py`, `entities.py`, `fingerprint.py`, `validation.py`, `chart_assembly.py`) and `ports/` (`calculation_engine.py`, `gazetteer.py`, `repositories.py`).
3. Implement `adapters/db/` (`models.py`, `repositories.py`, `uow.py`) and Alembic migration `0001_initial_astrology_schema.py`.
4. Implement `adapters/providers/` (`json_gazetteer.py`, `prokerala_engine.py`, `swisseph_engine.py`, `fake_engine.py`).
5. Implement `application/` (`config_defaults.py`, `dto.py`, `resolve_location_use_case.py`, `get_or_create_kundli_use_case.py`, `get_kundli_use_case.py`).
6. Implement `settings.py`, `bootstrap.py`, `api/` (`schemas.py`, `router.py`, `health_router.py`), and `main.py`.
7. Run `test-runner` loop (up to 3 rounds), `ruff`, `mypy --strict`, `import-linter`, and coverage gate (`>=80%` on `domain/` and `application/`).

## 4. Decisions (Resolved)
1. **`uv.lock` in `2.1a.folders` (`D-041` — Approved, Option A):** `"uv.lock"` is included in `2.1a.folders` in `docs/build/dag.json` so `uv sync` updates `uv.lock` reproducibly.
2. **Bundling `sepl_18.se1` & `semo_18.se1` (`D-042` — Approved, Option A):** Official Swiss Ephemeris `sepl_18.se1` & `semo_18.se1` are bundled under `services/astrology-kundli/data/ephe/` so `SwissEphEngine` runs exact `FLG_SWIEPH` with zero runtime downloads and `≤0.01°` parity with Prokerala (`AT-ASTRO-05`).

## 5. Deliberately Not Being Done in `2.1a`
- Full Vedic D1 dignities/aspects/combustion/Darakaraka, Navamsa D9, Vimshottari Dasha (`365.2425 d/y`), all 24 Yogas/Doshas, and Prokerala-vs-SwissEph `≤0.01°` / `≤1 day` parity fixtures (**Task `2.1b`**).
- `GET /v1/kundlis/{id}/transits`, 30m Jupiter/Saturn & 48m marriage windows, `POST /v1/kundlis/{id}/chart-image` (`Pillow` renderer + Noto fonts + `media-storage` client), `/v1/admin/config`, `/v1/admin/metrics`, `00:05 IST` daily transit worker, `Dockerfile`, and `docker-compose.yml` wiring (**Task `2.2`**).
