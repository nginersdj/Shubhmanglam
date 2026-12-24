# Astrology & Kundli Service (`astrology-kundli`)
Status: READY

---

## 1. Purpose, and What Is Explicitly Out of Scope

**Purpose:**
`astrology-kundli` is the single authoritative, **100% user-agnostic** and **provider-agnostic** Vedic astrology engine for Shubhmanglam (`REQ-ASTRO-001`, `REQ-ASTRO-002`). It resolves Indian birthplaces via a bundled local gazetteer (zero external geocoding calls), fetches minimal planetary positions from **Prokerala** (primary) with automatic fallback to an independent built-in **`pyswisseph`** engine behind an extensible `AstrologyCalculationEngine` adapter (`D-005`), derives complete D1/D9/Vimshottari Dasha/24 Yogas & Doshas, persists immutable deduplicated **`Kundli ID` (`knd_*`)** snapshots in `db_astrology`, serves modular slow-planet transits and timing windows, and renders branded **`1080×1350` North Indian parchment Kundli PNGs** internally via `Pillow` before uploading them to `media-storage` (`Chart Images`, No Expiry).

**Explicitly Out of Scope (v1):**
- User identities, phone numbers, `user_id`s, family relationship labels, or any user PII (`REQ-ASTRO-002`, `D-007`).
- Birth-detail confirmation cards, astrological prose, Lal Kitab text, and remedies (owned by `conversation-brain`, with post-v1 Scripture & Knowledge Service plug-in).
- Compatibility Matching (Kundli Milan / 36-Guna), Panchang & Muhurat lookups, Daily Rashifal/Vrat/Moonrise.
- Additional divisional charts (D10, D7, etc.), Pratyantardasha (3rd Dasha level), and South/East Indian chart styles.
- Worldwide coordinates, non-`Asia/Kolkata` timezones, and non-Lahiri ayanamsas (interfaces and config remain extensible for post-v1).
- External chart-image rendering APIs (zero external image-API calls; all chart visuals are rendered locally via `Pillow`).

---

## 2. Requirements Covered

Covers **`REQ-ASTRO-001` through `REQ-ASTRO-029`** from `docs/tech/inventory.md` and `prds/05-astrology-and-kundli-service.md`:

- **Core Architecture, Isolation & Ops:** `REQ-ASTRO-001`, `REQ-ASTRO-002`, `REQ-ASTRO-003`, `REQ-ASTRO-004`, `REQ-ASTRO-028`, `REQ-ASTRO-029`
- **Bundled Indian Gazetteer:** `REQ-ASTRO-005`, `REQ-ASTRO-006`
- **Deduplication, Immutability & `Kundli ID`:** `REQ-ASTRO-007`, `REQ-ASTRO-008`, `REQ-ASTRO-009`, `REQ-ASTRO-010`
- **Primary Provider & Built-In Backup Engine:** `REQ-ASTRO-011`, `REQ-ASTRO-012`, `REQ-ASTRO-013`, `REQ-ASTRO-014`
- **Vedic Calculations (D1, D9, Dasha, 24 Yogas/Doshas):** `REQ-ASTRO-015`, `REQ-ASTRO-016`, `REQ-ASTRO-017`, `REQ-ASTRO-018`
- **Modular Transits & Timing Windows:** `REQ-ASTRO-019`, `REQ-ASTRO-020`, `REQ-ASTRO-021`
- **Branded Chart Image Rendering & `media-storage` Handoff:** `REQ-ASTRO-022`, `REQ-ASTRO-023`, `REQ-ASTRO-024`
- **Accuracy & Boundary Guardrails:** `REQ-ASTRO-025`, `REQ-ASTRO-026`, `REQ-ASTRO-027`

---

## 3. Stack

Follows `docs/tech/00-baseline.md` with service-specific approved dependency `D-005`:

| Layer | Choice | Decision |
| :--- | :--- | :---: |
| Language & Workspace | Python `3.13.x`, `uv` workspace | `D-002` |
| Web / API | FastAPI `0.168.x`, Uvicorn, Pydantic `2.14.x`, `pydantic-settings` | `D-002` |
| Async HTTP Client | `httpx >= 0.28` (Prokerala API + `media-storage` client) | `D-002`, `D-006` |
| Database & Migrations | PostgreSQL 18 (`db_astrology`), SQLAlchemy `2.1.x` async + `asyncpg`, Alembic `1.20.x` | `D-003` |
| Ephemeris & Backup Engine | `pyswisseph` (Swiss Ephemeris, Lahiri ayanamsa, Mean Node) behind `AstrologyCalculationEngine` Protocol | `D-005` |
| Chart Image Rendering | `Pillow` (PIL) + bundled Devanagari & Latin `.ttf` fonts (`1080×1350` parchment PNG) | `D-005` |
| Gazetteer Dataset | Bundled static JSON (`data/indian_gazetteer.json`) loaded in memory at startup | `D-NA-03`, `REQ-ASTRO-005` |
| Shared Infrastructure | `libs/shared/` (`envelope`, `ids`, `errors`, `auth`, `logging`, `alerts`, `config_store`, `http_client`) | `D-001`, `D-007`–`D-010` |
| Quality & Testing | `pytest`, `pytest-asyncio`, `ruff`, `mypy --strict`, `import-linter` | `D-010`, `D-012` |

---

## 3a. Internal Architecture

Follows `docs/tech/01-code-architecture.md` (`D-011`, `D-012`) with strict inward dependency direction enforced by `import-linter`.

### Module & Folder Tree

```text
services/astrology-kundli/
├── Dockerfile
├── pyproject.toml
├── alembic.ini
├── alembic/
│   ├── env.py
│   └── versions/
├── data/
│   ├── indian_gazetteer.json          # Bundled Indian cities/districts: [{city, district, state, aliases: [str], latitude, longitude, population}]
│   ├── ephe/                          # Bundled Swiss Ephemeris data files: sepl_18.se1 (planets) & semo_18.se1 (Moon)
│   └── fonts/                         # Bundled Noto fonts: NotoSansDevanagari-Regular.ttf, NotoSerif-Regular.ttf, NotoSerif-Bold.ttf
├── src/astrology_kundli/
│   ├── main.py                        # FastAPI app factory, lifespan (loads gazetteer, starts daily transit worker)
│   ├── bootstrap.py                   # Composition root: wires settings, DB, Prokerala, pyswisseph, Pillow, media client
│   ├── settings.py                    # pydantic-settings env config + safe local defaults
│   ├── api/                           # CONTROLLER LAYER (HTTP validation, auth, ApiResponse mapping only)
│   │   ├── router.py                  # /v1/locations/resolve, /v1/kundlis, /v1/kundlis/{id}, /transits, /chart-image
│   │   ├── admin_router.py            # /v1/admin/config, /v1/admin/metrics
│   │   ├── health_router.py           # /healthz, /readyz
│   │   └── schemas.py                 # Pydantic v2 DTOs (ConfigDict(extra="ignore"))
│   ├── application/                   # CALLER / USE CASE LAYER (orchestration, UoW, quotas, alerts)
│   │   ├── resolve_location_use_case.py
│   │   ├── get_or_create_kundli_use_case.py
│   │   ├── get_kundli_use_case.py
│   │   ├── get_transits_use_case.py
│   │   ├── generate_chart_image_use_case.py
│   │   ├── refresh_daily_transits_use_case.py
│   │   └── dto.py
│   ├── domain/                        # PURE DOMAIN LAYER (zero I/O, zero FastAPI/SQLAlchemy/httpx)
│   │   ├── entities.py                # BirthInput, PlanetPosition, KundliChart, D9Chart, DashaSummary, YogaResult, TransitWindow
│   │   ├── fingerprint.py             # Canonical SHA-256 birth-input fingerprint builder
│   │   ├── validation.py              # India bounds (lat 6–38, lon 68–98), future-date check, boundary-caution detector
│   │   ├── vedic_rules.py             # D1 dignities, Vedic aspects, combustion, Darakaraka, Navamsa (D9)
│   │   ├── dasha.py                   # 120-year Vimshottari Dasha (365.2425 d/y), birth balance, active + next 8 Antardashas
│   │   ├── yogas.py                   # All 24 classical Yogas & Doshas (incl. Mangal cancellation & Sade Sati/Dhaiya)
│   │   ├── transits.py                # House impact from Lagna/Moon, 30m Jupiter/Saturn windows, 48m top-2 marriage windows
│   │   └── errors.py                  # Subclasses of shared.DomainError mapped to AstrologyStatus
│   ├── ports/                         # INTERFACES (Python Protocols)
│   │   ├── repositories.py            # KundliRepository, DailyTransitRepository, QuotaCounterRepository, UnitOfWork
│   │   ├── calculation_engine.py      # AstrologyCalculationEngine Protocol (D-005 extensibility seam)
│   │   ├── chart_renderer.py          # ChartImageRenderer Protocol
│   │   ├── gazetteer.py               # GazetteerProvider Protocol
│   │   └── clients.py                 # MediaStorageClient Protocol
│   ├── adapters/                      # CONCRETE INFRASTRUCTURE
│   │   ├── db/
│   │   │   ├── models.py              # SQLAlchemy 2.1 ORM models (kundli_snapshots, daily_transit_cache, api_quota_counters, service_config)
│   │   │   ├── repositories.py        # Async repository implementations
│   │   │   └── uow.py                 # SqlAlchemyUnitOfWork
│   │   ├── providers/
│   │   │   ├── prokerala_engine.py    # Primary AstrologyCalculationEngine (OAuth2 + /v2/astrology/planet-position, 15s timeout)
│   │   │   ├── swisseph_engine.py     # Built-in backup AstrologyCalculationEngine (pyswisseph, Lahiri, Mean Node)
│   │   │   ├── fake_engine.py         # Deterministic test adapter for unit/contract tests
│   │   │   ├── pillow_renderer.py     # Pillow 1080x1350 North Indian parchment PNG renderer (D-005)
│   │   │   ├── fake_renderer.py       # Lightweight test renderer
│   │   │   └── json_gazetteer.py      # In-memory normalized Indian gazetteer + fuzzy/alias matching
│   │   └── clients/
│   │       ├── media_storage_client.py # httpx client calling media-storage POST /v1/media
│   │       └── fake_media_storage_client.py
│   └── worker/                        # WORKER LAYER
│       ├── runner.py                  # Async scheduler loop (daily 00:05 IST transit cache warm)
│       └── tasks.py                   # Calls RefreshDailyTransitsUseCase
└── tests/
    ├── unit/                          # Pure domain/ & application/ tests (Vedic parity, all 24 yogas, Dasha, gazetteer, renderer)
    ├── contract/                      # OpenAPI schema & AstrologyEnvelope contract tests
    └── integration/                   # Real Postgres + pyswisseph + Pillow integration tests
```

### Key Interfaces (`ports/`)

1. **`AstrologyCalculationEngine` (`ports/calculation_engine.py` — `D-005`):**
   ```python
   class AstrologyCalculationEngine(Protocol):
       @property
       def provider_name(self) -> str: ...

       async def calculate_planetary_positions(
           self,
           birth_utc: datetime,
           latitude: float,
           longitude: float,
           ayanamsa: str = "lahiri",
       ) -> RawPlanetarySnapshot:
           """Returns sidereal Ascendant (Lagna) + 9 Vedic grahas (longitude 0–360°, daily speed °/day)."""
           ...

       async def calculate_transit_positions(
           self,
           target_utc: datetime,
           ayanamsa: str = "lahiri",
       ) -> RawTransitSnapshot:
           """Returns sidereal longitudes & speeds for Jupiter, Saturn, Rahu, Ketu at target_utc."""
           ...
   ```
   - **Why this satisfies `D-005`:** Any custom, manual, or third-party Vedic calculation engine implements only these two methods and plugs into `bootstrap.py` via config (`PRIMARY_ASTROLOGY_PROVIDER` / `BACKUP_ASTROLOGY_PROVIDER`) with zero changes to `domain/` (D1, D9, Dasha, 24 Yogas, 30m/48m windows) or `api/`.
   - **Concrete v1 adapters:** `ProkeralaEngine` (primary, `15s` timeout) and `SwissEphEngine` (`pyswisseph`, built-in backup and multi-month transit scanner).

2. **`ChartImageRenderer` (`ports/chart_renderer.py`):**
   ```python
   class ChartImageRenderer(Protocol):
       def render_north_indian_png(
           self,
           kundli: KundliChart,
           display_birth_label: str | None,
       ) -> bytes: ...
   ```

3. **`MediaStorageClient` (`ports/clients.py`):**
   - `async def upload_chart_image(self, image_bytes: bytes, filename: str, idempotency_key: str, trace_id: str) -> str` (returns `med_*` via `POST /v1/media`, `category="chart_images"`, `content_type="image/png"`, passing `X-Idempotency-Key: chart:<kundli_id>:<version+1>`).

---

## 3b. Orchestration

Follows `docs/tech/02-orchestration.md` (`D-013`, `D-014`, `D-015`) and `docs/tech/contracts/flows.md`:

- **Flows Joined (Sync REST Callee):**
  1. **Birth Collection & Kundli Generation (`flows.md` §2):** Called by `conversation-brain` (`ResolveBirthplace` → `GetOrCreateKundli` → `GenerateChartImage`). `astrology-kundli` calls `Prokerala` (if cache miss) and `media-storage` (on chart-image generation).
  2. **Free & Paid Reading Assembly (`flows.md` §3):** Called by `conversation-brain` during an active credit hold (`GET /v1/kundlis/{knd_id}` + `GET /v1/kundlis/{knd_id}/transits`). Zero external API calls on repeat `Kundli ID` lookup.
- **Background Flow Owned (`D-015`):**
  - **Daily Slow-Planet Transit Cache Warm:** In-process `worker/` runs daily at **`00:05 IST`** (and on startup if today's IST row is missing; startup warm is **non-fatal** — logs a warning and continues boot if providers fail), fetching Jupiter, Saturn, Rahu, and Ketu sidereal positions once globally into `daily_transit_cache` using fixed Delhi coordinates (`28.6139, 77.2090`) when calling Prokerala (counted against `api_quota_counters`), with automatic `pyswisseph` fallback + ops alert.
- **State Owned:** `KundliSnapshot` (immutable `knd_*`), `DailyTransitCache` (global per IST date), `ApiQuotaCounter` (daily/monthly Prokerala usage), `ServiceConfig` (runtime settings), and bundled read-only `IndianGazetteer`.
- **Time Budgets:**
  - `POST /v1/locations/resolve`: **≤ 200 ms** (in-memory local gazetteer).
  - `POST /v1/kundlis` (cache hit): **≤ 150 ms**; (cache miss): **≤ 20 s** worst-case (`15s` Prokerala timeout + `<1s` `pyswisseph` fallback + Vedic rules + DB write), fitting cleanly within Brain's `20s` astrology budget in Flow B.
  - `GET /v1/kundlis/{kundli_id}`: **≤ 200 ms** (zero external calls).
  - `GET /v1/kundlis/{kundli_id}/transits`: **≤ 2 s** (cached daily transits + local `pyswisseph` 30m/48m scan).
  - `POST /v1/kundlis/{kundli_id}/chart-image`: **≤ 5 s** (Pillow render + `media-storage` upload).
- **Compensation & Isolation (`REQ-ASTRO-003`, `REQ-ASTRO-024`):**
  - Prokerala failure/timeout/quota-exceeded automatically compensates via `pyswisseph` fallback + ops alert (zero caller disruption).
  - `media-storage` upload failure returns `Image Storage Failed` + ops alert without rolling back or mutating the saved `KundliSnapshot`.
  - Transit module failure or pause never affects core `KundliSnapshot` creation or lookup.

---

## 4. Data

Logical database: **`db_astrology`** on PostgreSQL 18 (`D-003`). **Zero user PII** in any table (`REQ-ASTRO-002`).

### Table 1: `kundli_snapshots`
Stores immutable deduplicated birth charts (`REQ-ASTRO-007`, `REQ-ASTRO-009`).

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `kundli_id` | `VARCHAR(40)` | `PRIMARY KEY` | Prefixed UUIDv7 `knd_019...` (`D-008`) |
| `birth_fingerprint` | `CHAR(64)` | `UNIQUE NOT NULL` | SHA-256 of canonical `birth_date\|birth_time\|time_accuracy\|lat_4dp\|lon_4dp\|timezone\|ayanamsa` |
| `birth_date` | `DATE` | `NOT NULL CHECK (birth_date >= DATE '1900-01-01')` | YYYY-MM-DD (`>= 1900-01-01`) |
| `birth_time` | `TIME` | `NOT NULL` | Normalized `HH:MM:SS` (local time in `timezone`; `HH:MM` normalized to `HH:MM:00`) |
| `time_accuracy` | `VARCHAR(16)` | `NOT NULL CHECK (time_accuracy IN ('Exact','Approximate'))` | `REQ-ASTRO-025` |
| `latitude` | `NUMERIC(7,4)` | `NOT NULL CHECK (latitude BETWEEN 6.0 AND 38.0)` | India bounds (`REQ-ASTRO-026`) |
| `longitude` | `NUMERIC(7,4)` | `NOT NULL CHECK (longitude BETWEEN 68.0 AND 98.0)` | India bounds (`REQ-ASTRO-026`) |
| `timezone` | `VARCHAR(64)` | `NOT NULL DEFAULT 'Asia/Kolkata'` | `Asia/Kolkata` in v1 |
| `ayanamsa` | `VARCHAR(32)` | `NOT NULL DEFAULT 'lahiri'` | `lahiri` in v1 |
| `source_provider` | `VARCHAR(32)` | `NOT NULL` | `'prokerala'` or `'pyswisseph'` (internal audit only; never leaked as provider coupling) |
| `boundary_caution` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | Internal flag (`REQ-ASTRO-027`) |
| `boundary_caution_reasons` | `JSONB` | `NOT NULL DEFAULT '[]'` | e.g. `["planet_sign_cusp:Mars", "ascendant_cusp"]` |
| `raw_positions_json` | `JSONB` | `NOT NULL` | Canonical sidereal longitudes & speeds (Lagna + 9 grahas) so future D10/D7/Pratyantardasha can be computed without re-fetching |
| `chart_data_json` | `JSONB` | `NOT NULL` | Precomputed D1, dignities, aspects, combustion, Darakaraka, D9, birth Dasha balance, static Yogas/Doshas (excl. dynamic Sade Sati/Dhaiya) |
| `chart_image_media_id` | `VARCHAR(40)` | `NULL` | Linked `med_019...` from `media-storage` (`REQ-ASTRO-023`) |
| `chart_image_version` | `INTEGER` | `NOT NULL DEFAULT 0` | Monotonic render/upload version used for deterministic `X-Idempotency-Key: chart:{kundli_id}:{version+1}` |
| `chart_image_updated_at` | `TIMESTAMPTZ` | `NULL` | Last image link timestamp |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | UTC |

- **Indexes:** Unique index on `birth_fingerprint`; index on `created_at`.
- **Retention:** Permanent (immutable snapshots; zero PII).

### Table 2: `daily_transit_cache`
Global shared daily slow-planet transit positions (`REQ-ASTRO-019`).

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `transit_date_ist` | `DATE` | `PRIMARY KEY` | Calendar date in `Asia/Kolkata` |
| `ayanamsa` | `VARCHAR(32)` | `NOT NULL DEFAULT 'lahiri'` | Part of logical standard |
| `source_provider` | `VARCHAR(32)` | `NOT NULL` | `'prokerala'` or `'pyswisseph'` |
| `positions_json` | `JSONB` | `NOT NULL` | Sidereal longitude, sign, degree, retrograde flag for Jupiter, Saturn, Rahu, Ketu (at `00:00 IST`) |
| `fetched_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | UTC |

- **Retention:** Keep last 365 days (negligible size; pruned optionally in daily worker).

### Table 3: `api_quota_counters`
Tracks daily and monthly Prokerala API call counts, fallback counts, and cache hit/miss metrics (`REQ-ASTRO-029`).

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `period_type` | `VARCHAR(16)` | `NOT NULL` | `'daily'` or `'monthly'` |
| `period_key` | `VARCHAR(16)` | `NOT NULL` | `'YYYY-MM-DD'` (IST) or `'YYYY-MM'` (IST) |
| `provider_name` | `VARCHAR(32)` | `NOT NULL` | `'prokerala'`, `'pyswisseph'`, `'cache'` |
| `call_count` | `INTEGER` | `NOT NULL DEFAULT 0` | Atomic `INSERT ... ON CONFLICT DO UPDATE` increment |
| `error_count` | `INTEGER` | `NOT NULL DEFAULT 0` | Provider failures/timeouts |
| `fallback_count` | `INTEGER` | `NOT NULL DEFAULT 0` | Automatic fallbacks triggered |
| `alert_75_sent` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | Prevents duplicate 75% threshold alerts |
| `alert_90_sent` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | Prevents duplicate 90% threshold alerts |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | UTC |

- **Primary Key:** `(period_type, period_key, provider_name)`.

### Table 4: `service_config`
Standard runtime config table per `D-009` (`key VARCHAR(128) PRIMARY KEY`, `value_json JSONB NOT NULL`, `updated_at TIMESTAMPTZ NOT NULL`, `updated_by VARCHAR(128) NOT NULL`), seeded on startup from safe defaults and cached in memory for 30s (invalidated on `PATCH /v1/admin/config`).

### Migrations
- Managed exclusively by Alembic in `services/astrology-kundli/alembic/versions/` and executed automatically on container startup (`D-003`, `D-010`).

---

## 5. API

Contract file: [`docs/tech/contracts/api/astrology-kundli.yaml`](../contracts/api/astrology-kundli.yaml).

All endpoints return the uniform `AstrologyEnvelope` (`D-006`, `D-008`):
```json
{
  "schema_version": "1.0",
  "status": "Success",
  "data": {},
  "error": null,
  "trace_id": "trc_019..."
}
```
**Domain Status Vocabulary (`AstrologyStatus`, `REQ-ASTRO-028`):**
`Success`, `Not Found`, `Invalid Input`, `Needs Location / Boundary Review`, `Partial Result`, `Image Storage Failed`, `Quota / Budget Exceeded`, `Service Disabled`, `All Providers Failed`.

**Auth Headers (`D-007`):**
- `/v1/...` (non-admin): `X-Internal-Api-Key` + `X-Caller-Service` + `X-Trace-Id` (optional `X-Turn-Id`).
- `/v1/admin/...`: `X-Admin-Api-Key` + `X-Operator-Id` + `X-Trace-Id`.
- `/healthz`, `/readyz`: Unauthenticated.

### Endpoint Summary

| Endpoint | Auth | Purpose | Request / Query | Success `data` | Error / Non-Success Statuses & HTTP Codes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `POST /v1/locations/resolve` | Internal | Resolve Indian birthplace via bundled gazetteer (`REQ-ASTRO-005`, `REQ-ASTRO-006`) | Body: `{ "query": str, "state_hint": str \| null }` | `{ "match_type": "exact" \| "ambiguous", "resolved": { "city", "district", "state", "latitude", "longitude", "timezone": "Asia/Kolkata" } \| null, "candidates": [...] }` | `400` `Invalid Input` (blank query); `422` `Needs Location / Boundary Review` (`error.code`: `state_only` \| `not_found_in_india_gazetteer`); `503` `Service Disabled` |
| `POST /v1/kundlis` | Internal | Get or create immutable birth chart by fingerprint (`REQ-ASTRO-007`–`018`, `025`–`027`) | Body: `{ "birth_date", "birth_time", "time_accuracy": "Exact"\|"Approximate", "latitude", "longitude", "timezone": "Asia/Kolkata", "ayanamsa": "lahiri" }` | Typed `KundliData` (`kundli_id`, `cache_hit`, `approximate_time`, `boundary_caution`, `chart_image_media_id`, `d1`, `d9`, `dasha`, `yogas_and_doshas`) | `400` `Invalid Input` (malformed/future/`<1900-01-01` date); `422` `Needs Location / Boundary Review` (out-of-India coords/tz, or cusp under `strict` mode); `429` `Quota / Budget Exceeded`; `503` `Service Disabled` or `All Providers Failed` |
| `GET /v1/kundlis/{kundli_id}` | Internal | Retrieve saved chart with zero external calls (`REQ-ASTRO-008`, `REQ-ASTRO-010`) | Path: `kundli_id`; Query: `reference_date` (optional `YYYY-MM-DD`, default today IST) | Same typed `KundliData` as `POST /v1/kundlis` with active Mahadasha/Antardasha, next 8 Antardashas, and Sade Sati / Shani Dhaiya evaluated as of `reference_date` | `400` `Invalid Input` (bad `reference_date` or `reference_date < birth_date`); `404` `Not Found`; `503` `Service Disabled` |
| `GET /v1/kundlis/{kundli_id}/transits` | Internal | Modular current transits, 30m Jupiter/Saturn windows, 48m marriage windows (`REQ-ASTRO-019`–`021`) | Path: `kundli_id`; Query: `reference_date` (optional), `include_marriage_windows` (`bool`, default `true`) | Typed `TransitsData` (`kundli_id`, `reference_date`, `current_transits`, `thirty_month_windows`, `marriage_windows_48m`) | `400` `Invalid Input` (bad `reference_date` or `reference_date < birth_date`); `404` `Not Found`; `200` `Partial Result` (marriage windows paused); `503` `Service Disabled` or `All Providers Failed` |
| `POST /v1/kundlis/{kundli_id}/chart-image` | Internal | Render or reuse `1080×1350` parchment PNG `Media ID` (`REQ-ASTRO-022`–`024`) | Path: `kundli_id`; Body (optional): `{ "display_birth_label": str \| null, "force_regenerate": bool }` | `{ "kundli_id", "media_id", "reused": bool }` | `404` `Not Found`; `502` `Image Storage Failed` (media-storage error; core chart unaffected); `503` `Service Disabled` |
| `GET /v1/admin/config` | Admin | Read current runtime config (`REQ-ASTRO-029`) | — | Map of all runtime config keys & values | `401`/`403` Auth error |
| `PATCH /v1/admin/config` | Admin | Update provider, quotas, timeout, toggles, boundary mode, global pause | Partial JSON map of allowed keys | Updated config map (immediately invalidates 30s cache) | `400` `Invalid Input`; `401`/`403` Auth error |
| `GET /v1/admin/metrics` | Admin | Operational metrics (`REQ-ASTRO-029`) | — | `{ "total_kundlis", "cache_hit_rate", "prokerala_calls_today", "prokerala_calls_month", "fallback_count_today", "fallback_rate_today", "provider_error_rate_today", "daily_transit_cache_date" }` | `401`/`403` Auth error |
| `GET /healthz` / `GET /readyz` | None | Liveness & DB readiness (`D-010`) | — | `{"status": "ok"}` | `503` if `db_astrology` unreachable |

---

## 6. Logic

### Operation 1: `Resolve Indian Birthplace` (`POST /v1/locations/resolve`)
1. Check `service_enabled` in `RuntimeConfigStore` → if false, raise `ServiceDisabledError`.
2. Normalize `query` (strip whitespace, lowercase, remove punctuation, expand common Indian spelling aliases e.g. `bombay→mumbai`, `banaras/benaras→varanasi`, `bangalore→bengaluru`, `calcutta→kolkata`, `poona→pune`).
3. If normalized `query` matches an Indian state/UT name only (e.g., `"Rajasthan"`, `"UP"`, `"Maharashtra"`) without a city/district, return HTTP **`422`** with `status="Needs Location / Boundary Review"` and `error.code="state_only"`.
4. Search in-memory `IndianGazetteer`:
   - Filter by `state_hint` if provided.
   - Exact city/alias match → if 1 unique city, return `Success` (`match_type: "exact"`, `resolved: {...}`, `timezone: "Asia/Kolkata"`).
   - If multiple cities share the name (e.g., `Aurangabad` in Maharashtra vs Bihar), rank by population/district status and return `Success` (`match_type: "ambiguous"`, `candidates: [...]` up to 5).
   - If no exact match, run bounded fuzzy match (Levenshtein/token similarity ≥ 0.82); if matches found, return `Success` (`match_type: "ambiguous"`, `candidates: [...]`).
   - Otherwise (non-Indian or unknown place), return HTTP **`422`** with `status="Needs Location / Boundary Review"` and `error.code="not_found_in_india_gazetteer"`.
5. **Transaction / I/O:** Zero DB writes, zero external API calls (`REQ-ASTRO-005`).

### Operation 2: `Get or Create Birth Chart` (`POST /v1/kundlis`)
1. Check `service_enabled` → else `ServiceDisabledError`.
2. **Validate & normalize inputs (`domain/validation.py`):**
   - Normalize `birth_time` (`HH:MM` → `HH:MM:00`) to canonical `HH:MM:SS` before fingerprinting and validation.
   - Reject malformed date/time, `birth_date < 1900-01-01`, or `birth_datetime_ist > now_ist` → `400 Invalid Input` (`REQ-ASTRO-026`).
   - Reject `timezone != "Asia/Kolkata"` (`error.code="unsupported_timezone"`), `latitude` outside `[6.0, 38.0]`, or `longitude` outside `[68.0, 98.0]` (`error.code="out_of_india_bounds"`) → HTTP **`422`** `Needs Location / Boundary Review` (`REQ-ASTRO-026`).
   - Reject unsupported `ayanamsa != "lahiri"` → `400 Invalid Input`.
3. **Fingerprint & Deduplication (`REQ-ASTRO-007`, `REQ-ASTRO-008`):**
   - Compute `birth_fingerprint = sha256(f"{birth_date}|{birth_time}|{time_accuracy}|{latitude:.4f}|{longitude:.4f}|{timezone}|{ayanamsa}")`.
   - Query `kundli_snapshots` by `birth_fingerprint`.
   - **Cache Hit:** Increment `cache` counter; evaluate dynamic fields (active Mahadasha/Antardasha + next 8 Antardashas + Sade Sati / Shani Dhaiya as of today IST using cached daily Saturn transit); return `Success` with `cache_hit: true` and zero external calls.
4. **Cache Miss — Provider Execution & Fallback (`REQ-ASTRO-011`–`014`):**
   - Convert `(birth_date, birth_time, Asia/Kolkata)` to `birth_utc`.
   - Check Prokerala daily/monthly quota in `api_quota_counters` against `RuntimeConfigStore` (`prokerala_daily_limit`, `prokerala_monthly_limit`).
   - Emit `ops.alert.emitted` (`warning`) if crossing `75%` or `90%` thresholds (guarded by `alert_75_sent` / `alert_90_sent`).
   - If primary provider (`prokerala`) is enabled and under quota:
     - Call `ProkeralaEngine.calculate_planetary_positions(birth_utc, lat, lon, "lahiri")` with configured timeout (default `15s`).
     - Increment `prokerala.call_count`.
   - If Prokerala quota is exceeded:
     - If `quota_fallback_on_cap` is `false` **OR** `backup_engine_enabled` is `false` → raise `QuotaExceededError` (`Quota / Budget Exceeded`, HTTP `429`) (`D-024`, even when `backup_engine_enabled=true`).
     - Otherwise (`quota_fallback_on_cap=true` and `backup_engine_enabled=true`), fall back to `SwissEphEngine.calculate_planetary_positions(...)`, increment `fallback_count`, and emit `ops.alert.emitted` (`warning`, category `astrology_provider_fallback`).
   - If Prokerala fails, times out, or is disabled (non-quota):
     - If `backup_engine_enabled` is `false` → raise `AllProvidersFailedError` (`All Providers Failed`, HTTP `503`).
     - Otherwise, call `SwissEphEngine.calculate_planetary_positions(birth_utc, lat, lon, "lahiri")`, increment `fallback_count`, and emit `ops.alert.emitted` (`warning`, category `astrology_provider_fallback`) (`REQ-ASTRO-014`).
     - If backup also fails → emit `critical` ops alert and raise `AllProvidersFailedError`.
5. **Pure Vedic Rules Assembly (`domain/`):**
   - **Boundary Caution (`REQ-ASTRO-027`):** Flag `boundary_caution = true` if any planet is within `0.025°` of a 30° sign cusp, Lagna is within `0.1°` of a sign cusp, or any classical planet (Mars–Saturn) has `abs(daily_speed) < 0.001°/day` (stationary). Under default `boundary_review_mode = "pass-with-caution"`, do **not** block; persist and return `Success` with internal `boundary_caution: true`. Under `boundary_review_mode = "strict"`, when `boundary_caution == true`, return HTTP **`422`** (`Needs Location / Boundary Review`, `error.code="boundary_cusp_strict"`) **without persisting** a `kundli_snapshots` row.
   - **D1 (`REQ-ASTRO-015`):** Whole-sign house (`((planet_sign - lagna_sign) % 12) + 1`), Nakshatra (`floor(lon / (13 + 1/3))`, 27 lunar mansions), retrograde (`speed < 0`; Rahu/Ketu always `true`; Sun/Moon always `false`), stationary (`abs(speed) < 0.001`), classical dignities (Exalted/Debilitated/Own for 7 classical planets), Vedic aspects (Sun/Moon/Mercury/Venus: 7th; Mars: 4,7,8; Jupiter/Rahu/Ketu: 5,7,9; Saturn: 3,7,10), combustion (Moon ≤12°, Mars ≤17°, Mercury ≤14°, Jupiter ≤11°, Venus ≤10°, Saturn ≤15°), Darakaraka (lowest degree within sign among Sun–Saturn).
   - **Navamsa D9 (`REQ-ASTRO-016`):** Divide each 30° sign into 9 padas of `3°20′` using classical Parashara element start signs (Fire→Aries, Earth→Capricorn, Air→Libra, Water→Cancer) for Lagna, 7th house, lords, and 9 grahas; compute `Chandra Vargottama` and `Lagna Vargottama`.
   - **Vimshottari Dasha (`REQ-ASTRO-017`):** From natal Moon longitude within its Nakshatra, compute birth balance using standard 120-year sequence (`Ketu 7, Venus 20, Sun 6, Moon 10, Mars 7, Rahu 18, Jupiter 16, Saturn 19, Mercury 17`) and `365.2425` days/year; compute active Mahadasha/Antardasha and next 8 Antardashas for today IST.
   - **24 Classical Yogas & Doshas (`REQ-ASTRO-018`):** Evaluate all 22 static natal Yogas/Doshas (Gajakesari, Budhaditya, Ruchaka, Bhadra, Hamsa, Malavya, Shasha, Raja, Dhana, Viparita Raja, Kemadruma w/ cancellations, Vish, Guru Chandal, Chandra-Mangal, Kaal Sarp, Manglik, Manglik Cancelled w/ reasons list, Manglik Strong, Chandra Vargottama, Lagna Vargottama, Shukra Combust, Lagna Lord in Dusthana) + 2 dynamic Saturn-transit Doshas (Sade Sati rising/peak/setting, Shani Dhaiya 4th/8th from natal Moon).
6. **Atomic Persist & Concurrency Idempotency:**
   - Inside `SqlAlchemyUnitOfWork`, execute `INSERT INTO kundli_snapshots ... ON CONFLICT (birth_fingerprint) DO NOTHING`, then re-read by `birth_fingerprint` if a concurrent request raced on the same birth input. Guarantees at-most-one `Kundli ID` per unique birth fingerprint (`REQ-ASTRO-007`).

### Operation 3: `Retrieve Chart by Kundli ID` (`GET /v1/kundlis/{kundli_id}`)
1. Check `service_enabled`.
2. Load `KundliSnapshot` by `kundli_id` → if missing, raise `KundliNotFoundError` (`Not Found`, HTTP `404`).
3. Determine `ref_date = reference_date or today_ist`. If `ref_date < kundli.birth_date`, raise `400 Invalid Input`.
4. Recompute active Mahadasha/Antardasha + next 8 Antardashas from stored natal Moon longitude as of `ref_date` (pure math, zero external calls).
5. Compute Sade Sati & Shani Dhaiya as of `ref_date`:
   - If `ref_date == today_ist`, read Saturn sign from `daily_transit_cache` (or compute via local `SwissEphEngine` if cache unpopulated).
   - If `ref_date != today_ist`, compute Saturn sign at `ref_date 00:00 IST` via local `SwissEphEngine` (**zero external API calls**, preserving `REQ-ASTRO-008`, `REQ-ASTRO-010`).
6. Return `Success` with complete chart payload + `chart_image_media_id`.

### Operation 4: `Get Transits & Timing Windows` (`GET /v1/kundlis/{kundli_id}/transits`)
1. Check `service_enabled` and `transits_module_enabled` → if disabled, `Service Disabled`.
2. Load `KundliSnapshot` by `kundli_id` → else `Not Found`. Determine `ref_date = reference_date or today_ist`; if `ref_date < kundli.birth_date`, raise `400 Invalid Input`.
3. **Current Slow-Planet Transits (`REQ-ASTRO-019`):**
   - For `today_ist`, read `daily_transit_cache`. If missing, invoke `RefreshDailyTransitsUseCase` (Prokerala at fixed Delhi coordinates `28.6139, 77.2090`, counted in `api_quota_counters` → `pyswisseph` fallback) and persist globally.
   - For non-today `reference_date`, compute Jupiter/Saturn/Rahu/Ketu via local `SwissEphEngine`.
   - Compute whole-sign house from both natal Lagna and natal Moon.
4. **30-Month Jupiter & Saturn Windows (`REQ-ASTRO-020`):**
   - Using local `SwissEphEngine`, step across `[ref_date, ref_date + 30 months]` (coarse 7-day sample + binary-search sign-ingress refinement to 1-day precision) to list all Jupiter & Saturn sign periods with start/end dates and house impacts from Lagna & Moon.
5. **48-Month Marriage Timing Windows (`REQ-ASTRO-021`):**
   - If `include_marriage_windows=true` and `marriage_windows_module_enabled=true`:
     - Identify marriage significators: 7th lord, Venus, 7th-house occupants, D9 Lagna lord, D9 7th lord, Darakaraka.
     - Scan `[ref_date, ref_date + 48 months]` in 15-day increments. Score each tick deterministically: `+3` when **double transit** holds (both Jupiter and Saturn simultaneously influencing the 7th house, 7th lord's sign, or Venus's sign by placement or classical Vedic aspect), `+2` if active Mahadasha lord is a marriage significator, `+2` if active Antardasha lord is a marriage significator. A tick qualifies only when double transit holds (`+3`) AND at least one of Mahadasha/Antardasha is a marriage significator (`tick_score >= 5`).
     - Merge contiguous qualifying intervals (bridging gaps `<= 30 days`) into candidate windows. Discard intervals `< 6 months` (`< 180 days`). For any interval `> 9 months` (`> 270 days`), slide a `270-day` window across it and keep the highest-scoring `270-day` sub-window.
     - Rank candidate windows by total window score descending (tie-break by earliest `start_date`) and return the **top 2 windows**. If no qualifying windows exist, return `marriage_windows_48m: []` with `status: "Success"`.
   - If `marriage_windows_module_enabled=false` while requested, return `Partial Result` with `marriage_windows_48m: null`.

### Operation 5: `Generate or Retrieve Chart Image` (`POST /v1/kundlis/{kundli_id}/chart-image`)
1. Check `service_enabled` and `chart_image_module_enabled` → else `Service Disabled`.
2. Inside `SqlAlchemyUnitOfWork`, lock `kundli_snapshots` row (`SELECT ... FOR UPDATE`) by `kundli_id` → else `Not Found` (prevents concurrent duplicate renders/uploads).
3. If `kundli.chart_image_media_id` is present and `force_regenerate == false`:
   - Return `Success` (`media_id`, `reused: true`) immediately — zero rendering, zero `media-storage` call (`REQ-ASTRO-023`).
4. **Internal `Pillow` Rendering (`REQ-ASTRO-022`, `D-005`):**
   - Canvas: `1080×1350 px` PNG (4:5 portrait), warm cream parchment background with deterministic subtle paper grain (seeded from `birth_fingerprint`) and warm-brown vignette + traditional ink border.
   - Top header (deep blue ink, centered): `Lagna: <Sign> • Rashi: <Sign>`.
   - Center: Classic 12-house North Indian fixed-house diamond grid (House 1 top-center, counter-clockwise). Deep blue Rashi numbers (`1`–`12`) in inner corners; crimson red Hindi/Vedic planet labels centered in balanced rows of ≤2 planets/row; retrograde planets marked with retrograde indicator `(व)` / `*` in crimson red.
   - Bottom footer (crimson red ink, centered): formatted birth date + 12-hour birth time with natural time-of-day label (`Morning` 04:00–11:59, `Afternoon` 12:00–15:59, `Evening` 16:00–19:59, `Night` 20:00–03:59), or `display_birth_label` if supplied (never persisted).
   - Conditional caution stamp (crimson red ink directly beneath footer): rendered **only** when `time_accuracy == "Approximate"`.
5. **Upload to `media-storage` (`REQ-ASTRO-023`, `REQ-ASTRO-024`):**
   - Compute `next_version = kundli.chart_image_version + 1` and call `MediaStorageClient.upload_chart_image(png_bytes, f"{kundli_id}.png", idempotency_key=f"chart:{kundli_id}:{next_version}", trace_id=trace_id)` (`category="chart_images"`, No Expiry).
   - On success: update `kundli_snapshots.chart_image_media_id`, `chart_image_version = next_version`, and `chart_image_updated_at` in `UnitOfWork`, return `Success` (`media_id`, `reused: false`).
   - On failure (`Invalid File / Limit Exceeded`, `Service Disabled`, `Storage Unavailable`, timeout): emit `ops.alert.emitted` (`error`, category `chart_image_storage_failed`) and return HTTP **`502`** (`Image Storage Failed`) without modifying `kundli_snapshots`.

---

## 7. State Machines

`astrology-kundli` owns **immutable** chart snapshots (`KundliSnapshot` has no mutable lifecycle status). The only stateful lifecycle is the optional **Chart Image Link** on a `KundliSnapshot`:

```mermaid
stateDiagram-v2
    [*] --> Unlinked : KundliSnapshot created (knd_*)
    Unlinked --> Linked : Pillow render + media-storage Store Media succeeds (med_*)
    Unlinked --> Unlinked : media-storage fails (returns Image Storage Failed)
    Linked --> Linked : Repeat request (reuses med_*) OR force_regenerate succeeds (replaces med_*)
    Linked --> Linked : force_regenerate upload fails (keeps prior med_*, returns Image Storage Failed)
```

---

## 8. Events Published and Consumed

Per `docs/tech/contracts/events.md`:

- **Events Consumed:** None. All incoming requests are synchronous REST calls (`/v1/...`).
- **Events Published:**
  - **`ops.alert.emitted`** via `libs/shared/alerts.py` (`StdoutJsonAlertSink` always on + optional `WebhookAlertSink` when `ALERT_WEBHOOK_URL` is set, `D-009`):
    - `astrology_provider_fallback` (`warning`): Prokerala failed/timed out/over-quota and `pyswisseph` served the chart or daily transits (`REQ-ASTRO-014`).
    - `prokerala_quota_threshold` (`warning`): Daily or monthly Prokerala calls crossed `75%` or `90%` (deduplicated per period via `alert_75_sent` / `alert_90_sent`, `REQ-ASTRO-029`).
    - `astrology_all_providers_failed` (`critical`): Both Prokerala and `pyswisseph` failed.
    - `chart_image_storage_failed` (`error`): `media-storage` rejected or failed chart image upload (`REQ-ASTRO-024`).
- **Duplicate / Failure Handling:** Alert emission is fire-and-forget for webhook (never fails a chart response) and synchronous JSON logging to `stdout`.

---

## 9. Dependencies, Timeouts, Retries, and Fallbacks

| Dependency | Purpose | Timeout | Retry Policy | Fallback When Down |
| :--- | :--- | :-: | :--- | :--- |
| **PostgreSQL (`db_astrology`)** | Snapshots, daily transit cache, quota counters, runtime config | `5s` connect / `10s` query | None on write (caller retries); `asyncpg` pool reconnect | `/readyz` returns `503`; requests return `500` |
| **Prokerala API (External)** | Primary Lagna + 9 grahas fetch (OAuth2 token cached in memory until `expires_in - 60s`) | **`15s`** (configurable, `REQ-ASTRO-011`) | **0 long retries** — immediate failover to `pyswisseph` (`D-014`) | Automatic fallback to `SwissEphEngine` (`pyswisseph`) + `ops.alert.emitted` (`REQ-ASTRO-012`, `REQ-ASTRO-014`) |
| **`media-storage` (`http://media-storage:8007`)** | Persist rendered `1080×1350` parchment PNG (`Chart Images`, No Expiry) | `10s` | **0 long retries** (`D-014`) | Return `Image Storage Failed` + `ops.alert.emitted`; core chart (`KundliSnapshot`) completely unaffected (`REQ-ASTRO-024`) |
| **`pyswisseph` + Bundled Gazetteer + `Pillow`** | Local backup ephemeris, city resolution, PNG rendering | Local CPU (`<1s` math, `<2s` PNG) | N/A | None (local in-process); if ephemeris fails alongside Prokerala → `All Providers Failed` |

---

## 10. Security and Privacy

- **Zero User PII (`REQ-ASTRO-002`, `D-007`):** This service never accepts, logs, or stores `user_id`, phone numbers, names, chat text, or family labels. `display_birth_label` on `POST /v1/kundlis/{id}/chart-image` is used strictly in memory for rendering and never persisted or logged.
- **Authentication (`D-007`):**
  - `/v1/...` endpoints require `X-Internal-Api-Key` + `X-Caller-Service` validated via `libs/shared/auth.py`.
  - `/v1/admin/...` endpoints require `X-Admin-Api-Key` + `X-Operator-Id` (recorded in `service_config.updated_by` and audit logs).
- **Secret Hygiene:** `PROKERALA_CLIENT_ID` and `PROKERALA_CLIENT_SECRET` are loaded from `.env` only, never returned by `GET /v1/admin/config`, and never logged in errors or `structlog` output.
- **Input Safety:** Strict Pydantic v2 validation + parameterized SQLAlchemy 2.1 queries; `boundary_caution` details are logged internally and never expose internal provider internals.

---

## 11. Performance Targets, Caching, and Observability

- **Latency Targets (p95):**
  - `POST /v1/locations/resolve`: `< 50 ms`
  - `POST /v1/kundlis` (cache hit) / `GET /v1/kundlis/{id}`: `< 100 ms`
  - `POST /v1/kundlis` (cache miss, Prokerala): `< 2.5 s` (hard timeout `15 s` → backup `< 1 s`)
  - `GET /v1/kundlis/{id}/transits`: `< 1.0 s`
  - `POST /v1/kundlis/{id}/chart-image` (reuse): `< 50 ms`; (fresh render + upload): `< 3.0 s`
- **Caching:**
  - **Permanent Birth-Chart Deduplication:** `kundli_snapshots.birth_fingerprint` (zero repeat external calls).
  - **Global Daily Transit Cache:** `daily_transit_cache` (1 Prokerala call/day across all users, pre-warmed at `00:05 IST`).
  - **In-Memory Static Caches:** `IndianGazetteer` (loaded at startup), Prokerala OAuth2 token (until expiry `- 60s`), `RuntimeConfigStore` (30s TTL, invalidated on `PATCH /v1/admin/config`).
- **Observability (`D-010`):**
  - `structlog` JSON logs to `stdout` carrying `service="astrology-kundli"`, `trace_id`, `turn_id`, `kundli_id`, `source_provider`, `cache_hit`, `boundary_caution`, `latency_ms`, and `status`.
  - `GET /healthz`, `GET /readyz`, and `GET /v1/admin/metrics` (total Kundlis, cache hit rate, daily/monthly Prokerala calls, fallback rate, error rate).

---

## 12. Configuration and Environment Variables

### Environment Variables (`.env`)

| Variable | Required | Default | Description |
| :--- | :-: | :--- | :--- |
| `DATABASE_URL` | Yes | `postgresql+asyncpg://postgres:postgres@postgres:5432/db_astrology` | Async SQLAlchemy URL for `db_astrology` |
| `INTERNAL_API_KEY` | Yes | — | Shared internal auth secret (`X-Internal-Api-Key`) |
| `ADMIN_API_KEY` | Yes | — | Admin-ready endpoint auth secret (`X-Admin-Api-Key`) |
| `MEDIA_STORAGE_BASE_URL` | Yes | `http://media-storage:8007` | Internal URL for `media-storage` |
| `PROKERALA_MODE` | No | `real` | `real` \| `fake` (`D-009`; `fake` used in `pytest`) |
| `PROKERALA_CLIENT_ID` | If `real` | `""` | Prokerala OAuth2 client ID |
| `PROKERALA_CLIENT_SECRET` | If `real` | `""` | Prokerala OAuth2 client secret |
| `PROKERALA_BASE_URL` | No | `https://api.prokerala.com` | Prokerala API base URL |
| `SWISSEPH_EPHE_PATH` | No | `/app/data/ephe` | Path to bundled Swiss Ephemeris `.se1` files (`sepl_18.se1`, `semo_18.se1`) |
| `GAZETTEER_PATH` | No | `/app/data/indian_gazetteer.json` | Path to bundled Indian cities/districts JSON (`[{city, district, state, aliases, latitude, longitude, population}]`) |
| `FONTS_DIR` | No | `/app/data/fonts` | Path to bundled Noto fonts (`NotoSansDevanagari-Regular.ttf`, `NotoSerif-Regular.ttf`, `NotoSerif-Bold.ttf`) |
| `ALERT_WEBHOOK_URL` | No | `""` | Optional webhook sink URL (disabled when empty, `D-009`) |
| `LOG_LEVEL` | No | `INFO` | `structlog` level |

### Runtime Config Keys (`service_config`, seeded on startup & editable via `PATCH /v1/admin/config`)

| Key | Default | Description |
| :--- | :--- | :--- |
| `service_enabled` | `true` | Global pause switch (`false` → `Service Disabled`) |
| `primary_provider` | `"prokerala"` | Active primary `AstrologyCalculationEngine` |
| `backup_engine_enabled` | `true` | Auto-fallback to `pyswisseph` on failure/timeout/quota |
| `prokerala_timeout_seconds` | `15` | Primary provider HTTP timeout (`REQ-ASTRO-011`) |
| `prokerala_daily_limit` | `500` | Daily Prokerala call cap (`REQ-ASTRO-029`) |
| `prokerala_monthly_limit` | `10000` | Monthly Prokerala call cap (`REQ-ASTRO-029`) |
| `quota_fallback_on_cap` | `true` | `true`: auto-fallback to `pyswisseph`; `false`: return `Quota / Budget Exceeded` |
| `transits_module_enabled` | `true` | Modular toggle for `/transits` (`REQ-ASTRO-003`) |
| `marriage_windows_module_enabled` | `true` | Modular toggle for 48m marriage windows |
| `chart_image_module_enabled` | `true` | Modular toggle for `/chart-image` |
| `boundary_review_mode` | `"pass-with-caution"` | `"pass-with-caution"` (default `REQ-ASTRO-027`) or `"strict"` |
| `planet_cusp_degrees` | `0.025` | Planet sign-cusp caution threshold |
| `ascendant_cusp_degrees` | `0.1` | Ascendant sign-cusp caution threshold |

---

## 13. Acceptance Tests

| Test ID | Requirement IDs | Given / When / Then |
| :--- | :--- | :--- |
| `AT-ASTRO-01` | `REQ-ASTRO-001`, `002`, `028` | **Given** a valid internal caller with `X-Internal-Api-Key`, **When** calling any of the 5 `/v1/...` endpoints without any user identity fields, **Then** the service responds with `AstrologyEnvelope` (`schema_version: "1.0"`, valid `AstrologyStatus`, `trace_id`) and persists zero PII in `db_astrology`. |
| `AT-ASTRO-02` | `REQ-ASTRO-005`, `006` | **Given** the bundled Indian gazetteer is loaded, **When** `POST /v1/locations/resolve` is called with `"Jaipur"`, `"Aurangabad"`, `"Rajasthan"`, and `"London"`, **Then** `"Jaipur"` returns `Success` (`exact`, `Asia/Kolkata`), `"Aurangabad"` returns `Success` (`ambiguous` with ranked candidates), and `"Rajasthan"` / `"London"` return `Needs Location / Boundary Review` — all with **0 external API calls**. |
| `AT-ASTRO-03` | `REQ-ASTRO-007`, `008`, `009` | **Given** a birth input `(1995-08-15, 14:30:00, Exact, Jaipur)`, **When** `POST /v1/kundlis` is called twice with identical inputs and once with edited time `14:45:00`, **Then** calls 1 and 2 return the exact same `knd_*` with only 1 external Prokerala call (`cache_hit: true` on call 2), and call 3 creates a distinct new `knd_*` without mutating the first snapshot. |
| `AT-ASTRO-04` | `REQ-ASTRO-008`, `010` | **Given** a saved `knd_*`, **When** `GET /v1/kundlis/{knd_id}?reference_date=2030-01-01` is called, **Then** active Mahadasha/Antardasha, next 8 Antardashas, and Sade Sati / Shani Dhaiya reflect `2030-01-01` with **0 external API calls**. |
| `AT-ASTRO-05` | `REQ-ASTRO-011`, `012`, `013`, `014` | **Given** Prokerala times out (>15s) or returns HTTP 500, **When** `POST /v1/kundlis` is called for a new birth input, **Then** the service automatically falls back to `SwissEphEngine` (`pyswisseph`, Lahiri, Whole-Sign, Mean Node), returns `Success` with planetary longitudes within **`≤ 0.01°`** and Dasha transitions within **`≤ 1 day`** of Prokerala reference fixtures, and emits `ops.alert.emitted` (`astrology_provider_fallback`). |
| `AT-ASTRO-06` | `REQ-ASTRO-015`, `016`, `017`, `018` | **Given** known Vedic reference charts covering exalted/debilitated/combust/retrograde planets, Vargottama placements, and Mangal Dosha cancellations, **When** `POST /v1/kundlis` computes the chart, **Then** D1 dignities/aspects/combustion/Darakaraka, Navamsa D9, Vimshottari Dasha (`365.2425 d/y`, birth balance + active + next 8 Antardashas), and all **24 classical Yogas & Doshas** (including Mangal cancellation reasons list) match exact specification in `prds/05` §4.3. |
| `AT-ASTRO-07` | `REQ-ASTRO-019`, `020`, `021`, `003` | **Given** a saved `knd_*` and populated `daily_transit_cache`, **When** `GET /v1/kundlis/{knd_id}/transits` is called for 2 different `Kundli ID`s on the same IST day, **Then** current slow-planet transits are served from the shared daily cache (zero extra Prokerala calls), 30-month Jupiter/Saturn windows and top-2 48-month marriage windows are returned; and pausing `marriage_windows_module_enabled` returns `Partial Result` without affecting core `GET /v1/kundlis/{id}`. |
| `AT-ASTRO-08` | `REQ-ASTRO-022`, `023`, `025` | **Given** a saved `knd_*` with `time_accuracy="Approximate"`, **When** `POST /v1/kundlis/{knd_id}/chart-image` is called twice, **Then** call 1 renders a `1080×1350` PNG parchment North Indian chart with the approximate-time caution stamp, uploads it to `media-storage` (`chart_images`), links and returns `med_*` (`reused: false`), and call 2 returns the identical `med_*` (`reused: true`) with zero re-render/re-upload; calling with `force_regenerate: true` re-renders and links a fresh `med_*`. |
| `AT-ASTRO-09` | `REQ-ASTRO-024`, `003` | **Given** `media-storage` returns `Storage Unavailable`, **When** `POST /v1/kundlis/{knd_id}/chart-image` is called, **Then** the endpoint returns `Image Storage Failed`, emits `chart_image_storage_failed` alert, and `GET /v1/kundlis/{knd_id}` continues to return `Success`. |
| `AT-ASTRO-10` | `REQ-ASTRO-026`, `027` | **Given** a future birth date, coordinates outside India (`lat: 51.5, lon: -0.1`), and a valid Indian birth with Mars at `29.99°` (within `0.025°` sign cusp), **When** submitted to `POST /v1/kundlis`, **Then** future date returns `Invalid Input`, out-of-India returns `Needs Location / Boundary Review`, and the cusp birth returns `Success` with `boundary_caution: true` (non-blocking). |
| `AT-ASTRO-11` | `REQ-ASTRO-004`, `029` | **Given** admin credentials (`X-Admin-Api-Key` + `X-Operator-Id`), **When** `PATCH /v1/admin/config` sets `prokerala_daily_limit: 1` with `quota_fallback_on_cap: false` and 2 new charts are requested, **Then** chart 2 returns `Quota / Budget Exceeded`; setting `service_enabled: false` causes `/v1/...` endpoints to return `Service Disabled`; and `GET /v1/admin/metrics` reports accurate counts and cache hit rate. |

---

## 14. Open Questions

*None — all technical decisions (`D-001`–`D-015`), contracts (`astrology-kundli.yaml`, `ownership.md`, `events.md`, `flows.md`), and requirements (`REQ-ASTRO-001`–`REQ-ASTRO-029`) are fully specified.*
