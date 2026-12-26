# Task Report — 2.1b (`astrology-kundli` D1/D9, Vimshottari Dasha, 24 Yogas/Doshas & Parity Validation)

## Round 1 — FAIL (Blocked on Locked Test Fixes + Postgres Environment)

| Check | Command | Result |
| :--- | :--- | :--- |
| Locked tests check | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 77 locked test file(s) unchanged`) |
| `astrology-kundli` unit tests + cov | `uv run pytest services/astrology-kundli/tests/unit --cov=astrology_kundli.domain --cov=astrology_kundli.application --cov-report=term-missing` | PASS (`23 passed in 0.37s`; `87%` combined `domain/` + `application/` coverage; **16/16 `2.1b` unit tests passed**) |
| Import-linter | `uv run lint-imports` | PASS (`Contracts: 8 kept, 0 broken`) |
| Ruff check (`src/` after fix) | `uv run ruff check services/astrology-kundli/src` | PASS (`All checks passed!`) |
| Ruff format (`src/` after fix) | `uv run ruff format --check services/astrology-kundli/src` | PASS (37 files clean) |
| Mypy strict (`src/`) | `uv run mypy services/astrology-kundli/src` | PASS (`Success: no issues found in 37 source files`) |
| Ruff check (full repo) | `uv run ruff check .` | FAIL (33 errors remaining in locked `2.1b` test files) |
| Ruff format (full repo) | `uv run ruff format --check .` | FAIL (4 locked `2.1b` test files need formatting) |
| Mypy strict (full repo) | `uv run mypy .` | FAIL (10 errors in 2 locked `2.1b` test files) |
| `astrology-kundli` contract tests | `uv run pytest services/astrology-kundli/tests/contract -v` | ERROR (`5 errors`: Postgres unreachable at `localhost:5433`) |
| `astrology-kundli` integration tests | `uv run pytest services/astrology-kundli/tests/integration -v` | ERROR (`7 errors`: Postgres unreachable at `localhost:5433`) |
| `git rev-parse HEAD` / `git status` | `git rev-parse HEAD` | NOT RUN (worktree `.git` metadata outside sandbox) |

### Post-Round-1 Source Fixes Applied
- Fixed `I001` import sorting in `application/get_or_create_kundli_use_case.py`.
- Fixed `RUF046` unnecessary `int(math.floor(...))` in `domain/dasha.py` and `domain/vedic_rules.py`.
- Fixed `E501` line length in `domain/dasha.py` and `domain/yogas.py`.
- Ran `uv run ruff format services/astrology-kundli/src` (`ruff check`, `ruff format`, `mypy` all pass on `src/`).

### Remaining Blockers (Require User Decision / Environment)
1. **Locked `2.1b` test files** contain lint, formatting, mypy, and a runtime kwarg bug:
   - `services/astrology-kundli/tests/integration/test_kundli_full_engine.py:251` passes `planetary_snapshot=cusp_snap` to `FakeAstrologyEngine(...)`, whose `__init__` parameter is `snapshot_override` (will raise `TypeError` at runtime when Postgres is running).
   - `services/astrology-kundli/tests/unit/test_vedic_rules_d1_d9.py:207-215`: 9 mypy errors (`sorted(p["Sun"]["aspects_houses"])` typed as `object`), plus `I001`/`RUF046`/`E501`.
   - `services/astrology-kundli/tests/unit/test_dasha_and_parity.py`: `SIM300`, `E501`.
   - `services/astrology-kundli/tests/unit/test_yogas_and_doshas.py`: `I001`, `E501`, formatting.
   - `services/astrology-kundli/tests/contract/test_kundli_chart_contract.py`: formatting.
2. **Postgres (`localhost:5433`)** is not running in this environment, so `2.1b#17`–`2.1b#20` and earlier DB-backed tests could not execute.

## Round 2 — PASS (All Unit, Contract, Integration, Lint, Type, Architecture & Lock Checks Passed)

| Check | Command | Result |
| :--- | :--- | :--- |
| Locked tests check | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 77 locked test file(s) unchanged`, after user-approved Option 1 unlock/fix/re-lock of 5 `2.1b` test files) |
| Monorepo lint/type/arch (`make lint`) | `make lint` | PASS (`ruff check`: 0 errors; `ruff format --check`: 391 files clean; `mypy`: 274 files clean; `lint-imports`: 8 kept, 0 broken) |
| `astrology-kundli` unit tests + cov | `uv run pytest services/astrology-kundli/tests/unit --cov=astrology_kundli.domain --cov=astrology_kundli.application --cov-report=term-missing` | PASS (`23 passed in 0.44s`; `87%` combined `domain/` + `application/` coverage; 16/16 `2.1b#1`–`2.1b#16` passed) |
| `astrology-kundli` contract & integration tests (host Postgres 18 `127.0.0.1:5433`) | `uv run pytest services/astrology-kundli/tests/contract services/astrology-kundli/tests/integration -v` | PASS (`12 passed in 4.59s`; all `2.1a` + `2.1b#17`–`2.1b#20` passed) |
| Non-DB workspace regression suite | `uv run pytest libs/shared/tests/unit libs/shared/tests/integration/test_workspace_lint.py tools/eval-cli/tests/unit tools/eval-cli/tests/contract services/media-storage/tests/unit services/llm/tests/unit services/orders-payments/tests/unit services/astrology-kundli/tests/unit` | PASS (`146 passed in 1.50s`) |

### Fixes Applied Between Round 1 and Round 2
- Unlocked the 5 `2.1b` test files under `services/astrology-kundli/tests/` per user-approved Option 1 (`D-045` to be recorded on `main`).
- Fixed `planetary_snapshot=cusp_snap` → `snapshot_override=cusp_snap` in `test_kundli_full_engine.py`.
- Fixed `ruff` lint/format violations and mypy `object` typing in `_by_name` (`test_vedic_rules_d1_d9.py`), then re-locked all 5 files with `tests_lock.py lock`.

## Post-Quality Verification — PASS

### Quality Fixes Applied (Findings #1, #3, #4, #5, #6, #7, #8)
- **#1 (`domain/vedic_rules.py`)**: Clamped formatted `degree_in_sign`/`lagna_degree` to `29.9999` and `longitude` to `359.9999` so `[29.99995, 30.0)` never wraps to `0.0` in D9.
- **#3 & #5 (`application/saturn_transit.py`)**: Extracted shared `ist_to_utc` and `resolve_saturn_transit_sign` (catching `ProviderCalculationError` → `AllProvidersFailedError`, resolving before DB commit in `_persist_snapshot`).
- **#4 (`services/astrology-kundli/README.md`)**: Updated README with `2.1b` scope, endpoints, and test commands.
- **#6 & #7 (`domain/chart_assembly.py`, `application/get_or_create_kundli_use_case.py`)**: Added `merge_dynamic_chart_data` to avoid recomputing D1/D9/22 static yogas on cache miss; deleted unused `assemble_baseline_chart_data`.
- **#8 (`domain/vedic_rules.py`, `domain/dasha.py`)**: Deduplicated Nakshatra position math and reused `STATIONARY_SPEED_THRESHOLD` from `domain/validation.py`.

### Final Verification Summary
- `python3 .agents/scripts/tests_lock.py check` → `OK: 77 locked test file(s) unchanged`
- `make lint` (`ruff check`, `ruff format --check`, `mypy .`, `lint-imports`) → PASS (0 errors across 275 source files; 8 import-linter contracts kept, 0 broken)
- `uv run pytest services/astrology-kundli/tests -v --cov=astrology_kundli.domain --cov=astrology_kundli.application --cov-report=term-missing` (host Postgres 18 `127.0.0.1:5433`) → **35 passed in 5.40s**, **95%** combined `domain/` + `application/` coverage (`vedic_rules.py` 100%, `chart_assembly.py` 100%, `yogas.py` 99%, `dasha.py` 98%)
- Non-DB workspace regression (`test-runner`) → **186 passed in 2.53s**

---

## Task Report
- **Task:** `2.1b` — `astrology-kundli D1/D9, Vimshottari Dasha, 24 Yogas/Doshas & Parity Validation`
- **Status:** `awaiting_commit`
- **Commit message:** `feat(astrology-kundli): implement D1/D9 rules, Vimshottari Dasha, 24 Yogas/Doshas and parity validation`
