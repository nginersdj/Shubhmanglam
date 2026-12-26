# Task `1.5a` Verification Report

## Round 1 — FAIL

| Check | Command | Result |
| :--- | :--- | :--- |
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 56 locked test file(s) unchanged`) |
| Ruff lint | `uv run ruff check .` | FAIL (1 error: `RUF002` in `orders_payments/worker/__init__.py`) |
| Ruff format | `uv run ruff format --check .` | PASS (`230 files already formatted`) |
| Mypy strict | `uv run mypy .` | FAIL (Duplicate module `"env"` / `"conftest"`; `orders-payments` src+tests pass when isolated) |
| Import-linter | `uv run lint-imports` | PASS (`Contracts: 6 kept, 0 broken.`) |
| 1.5a Unit + Contract | `uv run pytest -v services/orders-payments/tests/unit services/orders-payments/tests/contract` | PASS (`10 passed in 0.36s`) |
| 1.5a Coverage | `uv run pytest --cov=orders_payments.domain --cov=orders_payments.application --cov-report=term-missing services/orders-payments/tests/unit services/orders-payments/tests/contract` | PASS (`90%` combined: `623` stmts, `62` miss; >=80% threshold met) |
| 1.5a Integration | `uv run pytest -v services/orders-payments/tests/integration` | ERROR (`9 errors` at setup — Postgres `127.0.0.1:5433` & Docker socket unavailable in sandbox) |
| Shared regression | `uv run pytest -v libs/shared/tests` | FAIL (`test_ids.py` locked at 14 prefixes vs `D-039` 19 prefixes; `make lint` failed on `RUF002`; 4 Postgres tests unavailable) |

### Round 1 Fixes Applied
- Replaced en-dash `–` with `-` in `services/orders-payments/src/orders_payments/worker/__init__.py` (`RUF002`).
- Added `^services/[^/]+/alembic/` and `(^|/)conftest\.py$` to `[tool.mypy] exclude` in `pyproject.toml` so `uv run mypy .` passes cleanly across all hyphenated services.

## Round 2 — PASS

| Check | Command | Result |
| :--- | :--- | :--- |
| Test lock integrity | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 56 locked test file(s) unchanged`) |
| Workspace lint, format, types, architecture | `make lint` (`ruff check .`, `ruff format --check .`, `mypy .`, `lint-imports`) | PASS (ruff: 0 errors, 230 formatted; mypy: 0 issues in 191 files; import-linter: 6 kept, 0 broken) |
| Task `1.5a` unit + contract + integration & coverage | `uv run pytest services/orders-payments/tests --cov=orders_payments.domain --cov=orders_payments.application --cov-report=term-missing -v` | PASS (`19 passed in 1.94s`; **91%** combined coverage on `domain/` + `application/`) |
| `libs/shared` regression | `uv run pytest libs/shared/tests -v` | PASS (`33 passed in 2.38s`) |
| Full monorepo test suite | `make test` (`uv run pytest`) | PASS (`183 passed in 35.54s`) |

## Quality Review & Post-Quality Verification — PASS

Applied behaviour-preserving cleanups from `quality-reviewer`:
- `#4`: Added `services/orders-payments/README.md`.
- `#5`: Updated `services/orders-payments/alembic.ini` (`path_separator = os`), eliminating all 9 Alembic deprecation warnings.
- `#7`: Extracted shared `adapters/db/defaults.py` for `DEFAULT_CATALOG_ITEMS` & `DEFAULT_SERVICE_CONFIG` used by both `seed.py` and `fake_uow.py`.
- `#8`: Extracted `application/_helpers.py` and private helpers in `entitlement_use_case.py` and `spend_use_case.py`.
- `#9`: Extracted `_traced_request(...)` context manager in `api/router.py`.
- `#10` (tie-breaker): Added `lot.id` final tie-breaker in `FakeWalletRepository.list_active_lots_for_update`.

| Check | Command | Result |
| :--- | :--- | :--- |
| Test lock check | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 56 locked test file(s) unchanged`) |
| Workspace lint/types/boundaries | `make lint` | PASS (`ruff`, `ruff format`, `mypy .` 193 files, `lint-imports` 6/6 kept) |
| `1.5a` full suite + coverage | `uv run pytest services/orders-payments/tests/ --cov=orders_payments.domain --cov=orders_payments.application --cov-report=term-missing -v` | PASS (`19 passed in 2.23s`, **92%** coverage on `domain/` + `application/`) |
| `libs/shared` regression | `uv run pytest libs/shared/tests/ -v` | PASS (`33 passed in 2.43s`) |
| Full monorepo suite | `LLM_PROVIDER_MODE=fake make test` | PASS (`183 passed in 35.47s`) |

## Final Summary

```text
Task:           1.5a — orders-payments Schema, Wallet, Ledger, FIFO Grants, Catalog, Discounts & Direct Spend
Result:         PASSED across all levels:
                - Unit + Contract + Integration (1.5a): 19 passed in 2.23s, 92% coverage on domain/ & application/ (uv run pytest services/orders-payments/tests/ --cov=orders_payments.domain --cov=orders_payments.application --cov-report=term-missing -v)
                - Shared regression: 33 passed in 2.43s (uv run pytest libs/shared/tests/ -v)
                - Full monorepo: 183 passed in 35.47s (LLM_PROVIDER_MODE=fake make test)
                - Lint/Types/Architecture: PASS (make lint)
Rounds:         Round 1 FAIL (RUF002 en-dash in worker/__init__.py, mypy duplicate env/conftest across hyphenated services, locked libs/shared/tests/unit/test_ids.py missing 5 D-039 prefixes, Postgres unreachable in sandbox) -> fixed en-dash, added alembic/ & conftest.py to [tool.mypy] exclude, unlocked/updated/re-locked test_ids.py per user approval (1A), verified against live Postgres 18 on localhost:5433 -> Round 2 PASS -> Quality cleanups (#4, #5, #7, #8, #9, #10 tie-breaker) -> Post-quality verification PASS.
Human checks:   None required for 1.5a (all 18 cases automated; Razorpay sandbox check is deferred to 1.6a).
Changed files:  docs/build/dag.json, docs/build/state.json, docs/build/test-lock.json, docs/build/phases/P3/1.5a/report.md, docs/tech/DECISIONS.md, libs/shared/src/shared/ids.py, libs/shared/tests/unit/test_ids.py, pyproject.toml, uv.lock, services/orders-payments/
Changed tests:  OK: 56 locked test file(s) unchanged
Not done:       Hold lifecycle (1.5b); Razorpay payments & webhooks (1.6a); Manual UPI claims, admin APIs, expiry workers, anonymizer, Dockerfile & docker-compose wiring (1.6b); quality-reviewer behaviour-changing items (#1 cross-user idempotency race, #2 RuntimeConfigStore wiring, #3 OrdersSettings defaults, #10 idempotency TTL filter) deferred to 1.5b/1.6b.
Commit message: feat(orders-payments): add 14-table schema, wallet, FIFO ledger, catalog, no-op discounts, and direct spend (1.5a)
```
