# Task `1.5b` Report — `orders-payments` Hold Lifecycle & Family Profile Unlock

## Round 1 — FAIL

| Check | Command | Result |
| :--- | :--- | :--- |
| Locked tests | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 59 locked test file(s) unchanged`) |
| Lint (`ruff check`) | `uv run ruff check .` (via `make lint`) | PASS (`All checks passed!`) |
| Format (`ruff format`) | `uv run ruff format --check .` (via `make lint`) | FAIL (`2 files would be reformatted`) |
| Type check (`mypy`) | `uv run mypy .` | PASS (`Success: no issues found in 203 source files`) |
| Architecture (`import-linter`) | `uv run lint-imports` | PASS (`Contracts: 6 kept, 0 broken.`) |
| Task 1.5b tests (unit, contract, Postgres 18 integration) | `uv run pytest services/orders-payments/tests/unit/test_hold_lifecycle_and_outbox_use_cases.py services/orders-payments/tests/contract/test_holds_api_contract.py services/orders-payments/tests/integration/test_postgres_holds_and_outbox_integration.py -v` | PASS (`12 passed in 1.67s`) |
| `orders-payments` coverage gate (>=80% on `domain/` & `application/`) | `uv run pytest services/orders-payments/tests --cov=orders_payments.domain --cov=orders_payments.application --cov-report=term-missing --cov-fail-under=80` | PASS (`31 passed in 3.29s`, `Total coverage: 93.56%`) |
| Full monorepo test suite | `uv run pytest -v` | FAIL (`3 failed, 192 passed in 36.23s` — all 3 failures caused by `make lint` / `ruff format --check .`) |

### Failures
- `ruff format --check .` flagged 2 files:
  1. `services/orders-payments/src/orders_payments/application/hold_use_case.py` (line 506 — formatted).
  2. `services/orders-payments/tests/integration/test_postgres_holds_and_outbox_integration.py` (lines 364 & 775 — **locked test file**, requires user approval to format and re-lock).

## Round 2 — PASS (Task 1.5b + `make lint` + `orders-payments` 93.56% coverage; full monorepo `uv run pytest` deferred to post-quality run due to prompt timeout)

| Check | Command | Result |
| :--- | :--- | :--- |
| Locked tests | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 59 locked test file(s) unchanged`) |
| Lint & format (`ruff`) | `make lint` (`uv run ruff check . && uv run ruff format --check .`) | PASS (`All checks passed!`, `243 files already formatted`) |
| Type check (`mypy`) | `make lint` (`uv run mypy .`) | PASS (`Success: no issues found in 203 source files`) |
| Architecture (`import-linter`) | `make lint` (`uv run lint-imports`) | PASS (`Contracts: 6 kept, 0 broken.`) |
| Task 1.5b unit & contract tests | `uv run pytest -v services/orders-payments/tests/unit/test_hold_lifecycle_and_outbox_use_cases.py services/orders-payments/tests/contract/test_holds_api_contract.py` | PASS (`6 passed in 0.36s`) |
| Task 1.5b Postgres 18 integration tests | `uv run pytest -v services/orders-payments/tests/integration/test_postgres_holds_and_outbox_integration.py` | PASS (`6 passed in 1.56s`) |
| `orders-payments` coverage gate (>=80%) | `uv run pytest services/orders-payments/tests --cov=orders_payments.domain --cov=orders_payments.application --cov-report=term-missing --cov-fail-under=80` | PASS (`31 passed in 3.71s`, `Total coverage: 93.56%`) |
| Full monorepo pytest suite | `uv run pytest` | NOT RUN (unsandboxed permission prompt timed out after 60s; will be run after quality review) |

## Quality Review & Post-Quality Verification — PASS

Applied user-selected behaviour-preserving findings (`#5`, `#6`, `#7`, `#8`, `#9`, `#10`):
- `#5`: Wrapped `SharedHttpClient` in `HttpConversationBrainCallbackClient` with connection pooling and `aclose()` in `main.py` lifespan.
- `#6`: Extracted shared `utc_now`, `IDEMPOTENCY_TTL`, `check_idempotency`, `save_idempotency_200`, and `allocate_and_debit_fifo_lots` into `application/_helpers.py`.
- `#7`: Removed unused `is_hold_orphan()` from `domain/ledger_rules.py`.
- `#8`: Moved `FakeBrainCallbackClient` to `adapters/clients/brain_callback_client.py` (re-exported from `fake_uow.py`), enforced single-active-hold in `FakeCreditHoldRepository.add()`, and exposed `alert_sink` in `build_test_harness()`.
- `#9`: Made the 5 hold use-case fields required on `OrdersContainer` and removed the 4 dead `None` guards in `api/router.py`.
- `#10`: Updated `services/orders-payments/README.md` for Task `1.5b`.

Deferred behaviour-changing risk items (`#1`–`#4` — background worker default, per-hold orphan isolation, cross-resource idempotency race, unexpected outbox exception isolation) per user selection.

| Check | Command | Result |
| :--- | :--- | :--- |
| Locked tests | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 59 locked test file(s) unchanged`) |
| Lint & format (`ruff`) | `make lint` (`uv run ruff check . && uv run ruff format --check .`) | PASS (`All checks passed!`, `243 files already formatted`) |
| Type check (`mypy --strict`) | `make lint` (`uv run mypy .`) | PASS (`Success: no issues found in 203 source files`) |
| Architecture (`import-linter`) | `make lint` (`uv run lint-imports`) | PASS (`Contracts: 6 kept, 0 broken.`) |
| Task 1.5b unit & contract tests | `uv run pytest services/orders-payments/tests/unit/test_hold_lifecycle_and_outbox_use_cases.py services/orders-payments/tests/contract/test_holds_api_contract.py -v` | PASS (`6 passed in 0.38s`) |
| Task 1.5b Postgres 18 integration tests | `uv run pytest services/orders-payments/tests/integration/test_postgres_holds_and_outbox_integration.py -v` | PASS (`6 passed in 1.39s`) |
| `orders-payments` coverage gate (>=80%) | `uv run pytest services/orders-payments/tests --cov=orders_payments.domain --cov=orders_payments.application --cov-report=term-missing --cov-fail-under=80` | PASS (`31 passed in 3.62s`, `93.64%` total coverage) |
| Full monorepo pytest suite | `uv run pytest -v` | PASS (`195 passed in 37.25s`) |

## Final Summary
- **Task:** `1.5b` — `orders-payments` Hold Lifecycle & Family Profile Unlock
- **Status:** `awaiting_commit`
- **Commit message:** `feat(orders-payments): implement hold lifecycle, family profile unlock, and callback outbox`
