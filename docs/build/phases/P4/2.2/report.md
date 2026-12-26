# Test Report — Task 2.2: `astrology-kundli` Transits, Pillow Chart Renderer, Admin & Daily Worker

## Round 1 — FAIL

| Check | Command | Result |
| :--- | :--- | :--- |
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 80 locked test file(s) unchanged`) |
| Ruff check | `uv run ruff check .` | FAIL (`Found 5 errors.`) |
| Ruff format | `uv run ruff format --check .` | FAIL (`5 files would be reformatted`) |
| Mypy (`strict = true`) | `uv run mypy .` | FAIL (`Found 15 errors in 3 files`) |
| Import-linter | `uv run lint-imports` | PASS (`Contracts: 8 kept, 0 broken.`) |
| Task 2.2 tests | `uv run pytest ...test_transits*.py -v` | FAIL (`22 passed, 3 failed, 0 skipped`) |
| Service suite + coverage | `uv run pytest --cov=... services/astrology-kundli/tests/` | FAIL (`56 passed, 4 failed, 0 skipped; 91% coverage`) |
| Full test suite | `uv run pytest -q` | FAIL (`275 passed, 13 failed, 0 skipped`) |

### Code Fixes Applied After Round 1
1. Fixed `docker-compose.yml` indentation on `volumes:` blocks under `postgres:` and `media-storage:` (resolves 7 YAML-parse failures across `infra`, `llm`, `media-storage`).
2. Fixed `adapters/db/repositories.py` `CursorResult[Any]` cast for `.rowcount`.
3. Split `ExtendedKundliRepository` / `ExtendedDailyTransitRepository` / `ExtendedQuotaCounterRepository` / `ExtendedUnitOfWork` from the core `2.1a` protocols so locked `test_kundli_use_case.py` stays strictly mypy-clean without edits.
4. Fixed `E501` line lengths and ran `uv run ruff format`.

### Blocked Pending User Approval (4 Locked Test Fixes)
1. `services/astrology-kundli/tests/unit/test_transits_and_renderer.py` (`2.2#10`): imports non-existent `assemble_kundli_chart_data` and `compute_birth_fingerprint` instead of `assemble_static_chart_data` and `build_birth_fingerprint(BirthInput(...))`.
2. `services/astrology-kundli/tests/integration/test_transits_image_admin_integration.py` (`2.2#16`): resets DB with empty `daily_transit_cache`, so spec-required startup warm (`astrology-kundli.md` §3b) consumes the 1-call quota before `r1`.
3. `services/astrology-kundli/tests/integration/test_transits_image_admin_integration.py` (`2.2#25`): hardcodes `TEST_INTERNAL_KEY` against the running local `media-storage` container (which uses `change-me-internal-api-key`).
4. `services/astrology-kundli/tests/contract/test_api_contract.py` (`2.1a#02`): asserts `transit_call_count == 0` right after `lifespan` exits without pre-seeding `daily_transit_cache` (now warmed at startup per `astrology-kundli.md` §3b).

## Round 2 — PASS (Task 2.2 & all service checks GREEN; 3 `infra` env port-collision failures)

| Check | Command | Result |
| :--- | :--- | :--- |
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 80 locked test file(s) unchanged`) |
| Ruff check | `uv run ruff check .` | PASS (`All checks passed!`) |
| Ruff format | `uv run ruff format --check .` | PASS (`413 files already formatted`) |
| Mypy (`strict = true`) | `uv run mypy .` | PASS (`Success: no issues found in 293 source files`) |
| Import-linter | `uv run lint-imports` | PASS (`Contracts: 8 kept, 0 broken.`) |
| Task 2.2 tests | `PROKERALA_MODE=fake uv run pytest ...test_transits*.py -v` | PASS (`25 passed, 0 failed, 0 skipped` in `8.10s`; live `media-storage` for `2.2#25`) |
| `astrology-kundli` suite + coverage | `PROKERALA_MODE=fake uv run pytest services/astrology-kundli/tests/ --cov=astrology_kundli.domain --cov=astrology_kundli.application --cov-report=term-missing -v` | PASS (`60 passed, 0 failed, 0 skipped` in `13.30s`; `90%` coverage >= `80%`) |
| Full test suite | `WHATSAPP_MODE=fake VOICE_PROVIDER_MODE=fake LLM_PROVIDER_MODE=fake PROKERALA_MODE=fake RAZORPAY_MODE=fake STORAGE_MODE=fake uv run pytest -q` | `285 passed, 3 failed` (only `infra` Docker Compose `127.0.0.1:5433` port collision with sibling `shubhmanglam-start-postgres-1`) |

## Quality Cleanups Applied
- `#1`: Updated `services/astrology-kundli/README.md` with Task 2.2 endpoints, `data/fonts/`, worker, Docker Compose run steps, and test DB notes.
- `#5` (non-blocking half): Offloaded `Pillow` chart rendering via `asyncio.to_thread` in `generate_chart_image_use_case.py`.
- `#6`: Extracted shared quota-counter and 75%/90% alert helpers into `application/quota_and_fallback.py`.
- `#7`: Added `windows_from_daily_signs` in `domain/transits.py` so `get_transits_use_case.py` extracts 30-month windows directly from the already-computed `sign_cache`.
- `#9`: Typed `kundli: KundliSnapshotRecord` on `ChartImageRenderer`, `PillowChartRenderer`, and `FakeChartImageRenderer`; deleted dead `DELHI_LAT`/`DELHI_LON` constants.
- `#10`: Shared `_get_container` and `_resolve_trace_id` between `api/router.py` and `api/admin_router.py`.

## Round 3 (Post-Cleanup) — PASS

| Check | Command | Result |
| :--- | :--- | :--- |
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 80 locked test file(s) unchanged`) |
| Ruff check | `uv run ruff check .` | PASS (`All checks passed!`) |
| Ruff format | `uv run ruff format --check .` | PASS (`414 files already formatted`) |
| Mypy (`--strict`) | `uv run mypy .` | PASS (`Success: no issues found in 294 source files`) |
| Import-linter | `uv run lint-imports` | PASS (`Contracts: 8 kept, 0 broken.`) |
| Task 2.2 tests | `PROKERALA_MODE=fake uv run pytest ...test_transits*.py -v` | PASS (`25 passed, 0 failed, 0 skipped` in `8.27s`; live `media-storage` for `2.2#25`) |
| `astrology-kundli` suite + coverage | `PROKERALA_MODE=fake uv run pytest services/astrology-kundli/tests/ --cov=astrology_kundli.domain --cov=astrology_kundli.application --cov-report=term-missing -v` | PASS (`60 passed, 0 failed, 0 skipped` in `13.37s`; `89%` coverage >= `80%`) |
| Full workspace suite | `WHATSAPP_MODE=fake VOICE_PROVIDER_MODE=fake LLM_PROVIDER_MODE=fake PROKERALA_MODE=fake RAZORPAY_MODE=fake STORAGE_MODE=fake uv run pytest -q` | `285 passed, 3 failed, 0 skipped` (only `infra` Docker Compose `127.0.0.1:5433` port collision with sibling Postgres container) |

## Summary
- **Human check pending:** `2.2#26` (visual inspection of rendered `1080×1350` parchment North Indian chart PNG).
- **Deferred quality findings (behaviour-changing):** `#2` (runtime `prokerala_timeout_seconds`/`primary_provider`), `#3` (admin auth `domain_status` `"Invalid Input"` vs `"Unauthorized"`/`"Forbidden"`), `#4` (fail-fast font loading), `#5` (lock scope across HTTP upload), `#8` (`reference_date` `422` vs `400` consistency).
- **Commit message:** `feat(astrology-kundli): add transits, pillow renderer, admin APIs, and daily worker`
