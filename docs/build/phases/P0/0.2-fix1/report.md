# Task 0.2-fix1 Report — Fix `RequestValidationError` JSON Serialization & Add `D-030` Handler/Store Tests

## Test Runner Log

### Round 1 — PASS

| Check | Command | Result |
| :--- | :--- | :--- |
| Locked test check | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 16 locked test file(s) unchanged`) |
| Lint & type checks | `make lint` | PASS (`ruff check .` all passed; `ruff format --check .` 53 files formatted; `mypy .` 26 source files, 0 issues; `lint-imports` skipped — no contracts configured yet) |
| Task `0.2-fix1` tests (unit + integration) | `uv run pytest -v libs/shared/tests/unit/test_errors_d030.py libs/shared/tests/unit/test_stores_d030.py libs/shared/tests/integration/test_postgres_stores_d030.py` | PASS (`8 passed in 0.33s`) |
| Full test suite (P0 `0.1`, `0.2`, `0.2-fix1`) | `make test` (`uv run pytest`) | PASS (`41 passed in 11.69s`) |
| Beyond-green checks | `cases.md` assertion audit; `grep` for skips/xfails/commented asserts; `git status --short` | PASS (all 8 cases `0.2-fix1#1`–`0.2-fix1#8` assert their "Then"; 0 skips/xfails/commented asserts) |

- **Failures:** None.
- **Missing coverage:** None.
- **Not run:** `pytest --cov` (`pytest-cov` not installed; ≥80% threshold applies to service `domain/` and `application/` layers, none exist in P0); `lint-imports` (skipped by `Makefile` until `[[tool.importlinter.contracts]]` exist).

### Round 2 (Post-Quality) — FAIL

| Check | Command | Result |
| :--- | :--- | :--- |
| Locked test check | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 16 locked test file(s) unchanged`) |
| Lint & format | `make lint` | FAIL (`ruff format --check .` flagged `libs/shared/src/shared/errors.py:96` unformatted ternary) |
| Type check | `uv run mypy .` | PASS (`0 issues in 26 source files`) |
| P0 unit tests | `uv run pytest infra/tests/unit libs/shared/tests/unit -v` | PASS (`33 passed`) |
| Docker/Postgres integration | `make test` (inside sandbox) | FAIL (environment: Docker socket / `localhost:5433` blocked in sandbox) |

- **Fix applied:** Collapsed the ternary in `libs/shared/src/shared/errors.py` to match `ruff format`.

### Round 3 (Post-Quality) — PASS

| Check | Command | Result |
| :--- | :--- | :--- |
| Locked test hashes | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 16 locked test file(s) unchanged`) |
| Lint & type checks | `make lint` | PASS (`ruff check .`, `ruff format --check .` 53 files, `mypy .` 26 source files; `lint-imports` skipped — no contracts yet) |
| Targeted `0.2-fix1` unit tests | `uv run pytest libs/shared/tests/unit/test_errors_d030.py libs/shared/tests/unit/test_stores_d030.py -v` | PASS (`6 passed in 0.27s`) |
| Targeted `0.2-fix1` integration tests | `uv run pytest libs/shared/tests/integration/test_postgres_stores_d030.py -v` | PASS (`2 passed in 0.32s` against Postgres 18 on `localhost:5433`) |
| Full P0 test suite | `make test` (`uv run pytest`) | PASS (`41 passed in 11.60s`) |

## Quality Review Summary

- **Applied:**
  - **#1 & #2 (`D-032`):** Hardened `_handle_validation_error` in `libs/shared/src/shared/errors.py` to decode non-UTF-8 `bytes` with `errors="replace"` and strip raw `"input"` from `422` validation error payloads to prevent secret/PII echo.
  - **#3:** Updated `libs/shared/README.md` to document `D-030`/`D-031`/`D-032` error handlers and `tests/integration/test_postgres_stores_d030.py`.
- **Skipped:**
  - **#4 & #5:** Extracting duplicated test helpers into `conftest.py` (deferred to avoid churning/re-locking 4 locked test files).

## Final Summary

```text
Task:           0.2-fix1 — Fix RequestValidationError JSON Serialization & Add D-030 Handler/Store Tests
Result:
  - Unit:        PASS — uv run pytest libs/shared/tests/unit/test_errors_d030.py libs/shared/tests/unit/test_stores_d030.py -v (6 passed)
  - Integration: PASS — uv run pytest libs/shared/tests/integration/test_postgres_stores_d030.py -v (2 passed)
  - Full P0:     PASS — make test (41 passed)
  - Lint/Types:  PASS — make lint (ruff check, ruff format --check, mypy --strict; lint-imports skipped until contracts exist)
  - Coverage:    NOT RUN — pytest-cov not installed; 80% threshold applies to service domain/ and application/ layers (none in P0)
Rounds:
  - Round 1:     PASS (all 8 task tests + 41 full P0 tests + make lint passed)
  - Round 2:     FAIL after quality edits — ruff format --check flagged multi-line ternary in libs/shared/src/shared/errors.py:96; fixed by collapsing ternary to one line
  - Round 3:     PASS (all checks green after formatting fix)
Human checks:   None
Changed files:
  M docs/build/dag.json
  M docs/build/state.json
  M docs/tech/DECISIONS.md
  M libs/shared/README.md
  M libs/shared/src/shared/errors.py
  ?? docs/build/phases/P0/0.2-fix1/report.md
  ?? libs/shared/tests/integration/test_postgres_stores_d030.py
  ?? libs/shared/tests/unit/test_errors_d030.py
  ?? libs/shared/tests/unit/test_stores_d030.py
Changed tests:  OK: 16 locked test file(s) unchanged
Not done:       Quality findings #4 & #5 (conftest.py test-helper deduplication, intentionally skipped to avoid touching locked tests); pytest-cov & import-linter contracts (not applicable in P0)
Commit message: fix(shared): serialize RequestValidationError cleanly and add D-030 handler/store tests
```
