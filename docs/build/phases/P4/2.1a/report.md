# Task `2.1a` Report — `astrology-kundli` Schema, Bundled Gazetteer, Prokerala + SwissEph Engines & Dedup

## Round 1 — FAIL (lint/format/mypy only; 15/15 task tests passed, 95% coverage)
- **Test lock:** PASS (`OK: 72 locked test file(s) unchanged`)
- **Import Linter:** PASS (`Contracts: 8 kept, 0 broken`)
- **Task 2.1a tests:** PASS (`15/15 passed`, `95%` coverage on `domain/` + `application/`)
- **Ruff lint:** FAIL (14 errors: `E501` x8, `RUF046` x3, `I001` x1, `B008` x1)
- **Ruff format:** FAIL (4 files unformatted)
- **Mypy strict:** FAIL (2 errors in `swisseph_engine.py:9` — `import-not-found` vs `import-untyped`)
- **Full suite:** 238 passed, 5 failed (2 `make lint` tests due to the ruff errors above; 3 `infra` docker-compose tests due to host port `127.0.0.1:5433` already allocated by running Postgres container).
- **Fixes applied:** Fixed `swisseph_engine.py` ignore code, switched `Query` default to `Annotated[date | None, Query()] = None` in `api/router.py`, removed redundant `int(math.floor(...))` casts in `chart_assembly.py`, wrapped lines `<= 88` chars, and ran `ruff check --fix` + `ruff format` on `services/astrology-kundli/`.

## Round 2 — PASS (all Task `2.1a` tests & quality gates passed; 3 `infra` docker-compose tests skipped/blocked by host port `5433` worktree conflict)
- **Test lock:** PASS (`OK: 72 locked test file(s) unchanged`)
- **Ruff lint & format:** PASS (`All checks passed!`, `379 files already formatted`)
- **Mypy strict:** PASS (`Success: no issues found in 266 source files`)
- **Import Linter:** PASS (`Contracts: 8 kept, 0 broken`)
- **Task 2.1a tests:** PASS (`7 unit`, `4 contract`, `4 integration` = `15/15 passed` in `3.05s`)
- **Coverage (`domain/` + `application/`):** PASS (`95.30%` — `447` stmts, `21` miss, threshold `>= 80%`)
- **Full monorepo suite:** `240 passed`, `3 failed` (all 3 are `infra/tests/integration` docker-compose tests unable to bind `127.0.0.1:5433` because `shubhmanglam-start-postgres-1` from the main worktree is already listening on `5433`).

## Quality Review & Post-Quality Verification — PASS
- **Applied findings:** `#1` (guarded Prokerala item parsing), `#3` (emit quota alerts after `uow.commit()`), `#4a` (`configure_logging("astrology-kundli")` when unconfigured), `#5` (empty API-key defaults per `D-040`), `#7`–`#9` (`execute()` decomposition, `_increment_both_periods`, `build_kundli_result`, `parse_hms`, `SwissEphEngine._compute_positions`, `_to_candidate_response`, `py.typed`), `#10` (`services/astrology-kundli/README.md`).
- **Post-quality verification:**
  - `python3 .agents/scripts/tests_lock.py check` → `OK: 72 locked test file(s) unchanged`
  - `uv run ruff check .` → `All checks passed!`
  - `uv run ruff format --check .` → `380 files already formatted`
  - `uv run mypy --strict .` → `Success: no issues found in 266 source files`
  - `uv run lint-imports` → `Contracts: 8 kept, 0 broken.`
  - `PROKERALA_MODE=fake uv run pytest services/astrology-kundli/tests/ -v --cov=astrology_kundli.domain --cov=astrology_kundli.application --cov-report=term-missing` → `15 passed in 3.18s` (`95%` coverage: `459` stmts, `21` miss; `domain/` `97.4%`, `application/` `92.7%`)
  - Full monorepo suite (`WHATSAPP_MODE=fake VOICE_PROVIDER_MODE=fake LLM_PROVIDER_MODE=fake PROKERALA_MODE=fake RAZORPAY_MODE=fake STORAGE_MODE=fake uv run pytest`) → `240 passed, 3 failed` (3 unrelated `infra/tests/integration` docker-compose tests blocked by host port `127.0.0.1:5433` already allocated by `shubhmanglam-start-postgres-1`).

## Final Summary
- **Task:** `2.1a` — `astrology-kundli` Schema, Bundled Gazetteer, Prokerala + SwissEph Engines & Dedup
- **Commit message:** `feat(astrology): add schema, gazetteer, Prokerala and SwissEph engines, and dedup APIs`

## Human Smoke Check
- **Live Prokerala API (`POST /v1/kundlis`, Jaipur `1995-08-15 14:30:00 Exact`):** PASS (verified by user; output as expected).
