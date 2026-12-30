# C2.4 Task Report

## Round 1 — FAIL

- **Test lock:** PASS (`178` locked test files unchanged)
- **DAG check:** PASS (`OK`)
- **Import-linter:** PASS (`15` kept, `0` broken)
- **`libs/shared` unit:** PASS (`28` passed, incl. `test_ids.py` `ntf_`)
- **`conversation-brain` contract:** PASS (`43` passed)
- **`conversation-brain` coverage:** 90% (`domain/` + `application/`)
- **Ruff lint/format:** FAIL (2 lint errors, 2 files unformatted)
- **Mypy strict:** FAIL (2 code errors in `runner.py` / `worker_main.py`; 8 test-side errors in locked C2.4 test files)
- **`conversation-brain` unit:** FAIL (`190` passed, `4` failed):
  1. `test_c2_4_13_worker_main_entrypoint_and_signal_handlers` — code bug (`configure_logging` kwargs)
  2. `test_3_1a_10_turn_worker_stale_lease_recovery_and_max_attempts` — code bug (`claim_and_process_next` returned `None` instead of `ProcessTurnResult(status="failed")`)
  3. `test_3_2c_14_credits_released_dedup_timeout_refund_and_window_closed` — locked test missing `clock=lambda: FIXED_NOW` on `CreditsReleasedUseCase`
  4. `test_c2_2_05_refactored_modules_use_copy_catalog_and_domain_copy_is_pure` — locked test `_REFACTORED_MODULES` still lists `payment_confirmed_use_case.py` / `credits_released_use_case.py` instead of `outbound_notification_use_case.py`
- **Not run (env):** `conversation-brain` / `libs/shared` Postgres integration tests & `tests/e2e/` (Postgres 18 and Docker daemon not running).
- **Pre-existing unrelated failure:** `services/voice-speech/tests/contract/test_admin_and_deploy_contract.py::test_2_3c_17_dockerfile_compose_and_health_contract` (tracked by `2.3c-fix2`).

### Code Fixes Applied After Round 1
- `credits_released_use_case.py`: removed blank line in import block (`I001`).
- `fakes.py` & `runner.py`: formatted with `uv run ruff format` (`E501` / format).
- `worker/runner.py`: narrowed `claim_fn` / `process_fn` types for `mypy --strict`.
- `worker_main.py`: fixed `configure_logging("conversation-brain-worker")` call signature (fixes `test_c2_4_13`).
- `process_turn_use_case.py`: moved `item.attempts > MAX_TURN_ATTEMPTS` check into `process_claimed()` so `claim_and_process_next()` returns `ProcessTurnResult(status="failed")` (fixes `test_3_1a_10`).
- Verification: `uv run ruff check .` PASS; `uv run mypy services/conversation-brain/src/ libs/shared/src/` PASS (108 source files, 0 issues).

### Blocked Waiting on Locked-Test Approval
4 locked test files need small updates (via `tests_lock.py`):
1. `test_callbacks_delayed_flow_and_pii_unit.py` (`clock=lambda: FIXED_NOW` on `CreditsReleasedUseCase`)
2. `test_copy_catalog_unit.py` (replace `payment_confirmed_use_case.py` & `credits_released_use_case.py` with `outbound_notification_use_case.py` in `_REFACTORED_MODULES`)
3. `test_workers_ingress_notifications_unit.py` (assign dict `gw.send_outcomes = {...}` on line 324 + drop 2 unused `# type: ignore` comments)
4. `test_workers_ingress_notifications_integration.py` (drop 4 unused `# type: ignore` comments)

## Round 2 — PASS (code + unit/contract/lint/lock; DB/E2E env-skipped)

- **Test lock:** PASS (`178` locked test files unchanged)
- **DAG check:** PASS (`OK`)
- **Make lint (`ruff`, `ruff format`, `mypy --strict`, `lint-imports`):** PASS (`851` files formatted, `598` source files, `15` import contracts kept)
- **`libs/shared` unit:** PASS (`28` passed)
- **`conversation-brain` unit + contract:** PASS (`194` unit + `43` contract = `237` passed, `85%` overall coverage / `90%` domain+application)
- **Follow-up code wiring after Round 2:** Wired `worker_runner.reading_bulkhead` into `ReadingOrchestrator.execute_reading` via `set_reading_bulkhead(...)` in `bootstrap.py` and re-verified (`ruff`, `mypy`, `237 passed`, `tests_lock.py check` OK).
- **Not run (environment):** `services/conversation-brain/tests/integration/` (`C2.4#14`–`#17`) and `tests/e2e/` (`C2.4#21`) — Docker daemon and Postgres 18 are not running in this environment.
- **Pre-existing unrelated failure:** `services/voice-speech/tests/contract/test_admin_and_deploy_contract.py::test_2_3c_17_dockerfile_compose_and_health_contract` (tracked by `2.3c-fix2`).

## Quality Cleanup Applied (User Approved Option A)
- **#1 (`worker/runner.py`):** Fixed `_turn_semaphore` leak on `claim_fn()`/`create_task()` errors using `transferred = False` + `try`/`finally`.
- **#3 (`worker/runner.py`):** Added brief grace wait on `self._tasks` in `stop()` after setting `_stop_event` before cancelling loop tasks.
- **#7 (`domain/state_machine.py`, `domain/entities.py`, use cases, `repositories.py`, `fakes.py`):** Used `OutboundNotificationStatus` enum consistently instead of raw strings.
- **#8 (`domain/state_machine.py`, `outbound_notification_use_case.py`, `hold_settlement_outbox_use_case.py`):** Extracted shared `compute_backoff_seconds()` helper.
- **#9 (`adapters/clients/fakes.py`):** Extracted `_coerce_send_result()` helper.
- **#10 (`services/conversation-brain/README.md`):** Updated README to document 15 tables, `outbound_notifications` (`ntf_*`), `OutboundNotificationUseCase`, `InboundEvent`, `worker_main.py` / `conversation-brain-worker`, and new env vars.

## Round 3 (Post-Cleanup) — PASS
- **`make lint`:** PASS (`ruff check .`, `ruff format --check .`: `851` files formatted, `mypy .`: `598` source files clean, `lint-imports`: `15` kept, `0` broken)
- **`tests_lock.py check`:** PASS (`OK: 178 locked test file(s) unchanged`)
- **`check_dag.py`:** PASS (`OK`)
- **Unit & contract + coverage:** PASS (`265 passed, 1 warning`, `90.18%` >= `80%` on `domain/` + `application/`)
- **C2.4 unit & contract verbose:** PASS (`16 passed`)
- **Not run (env):** `services/conversation-brain/tests/integration/` (`C2.4#14`–`#17`) and `tests/e2e/` (`C2.4#21`) — Postgres 18 and Docker daemon unavailable.

## Status
`awaiting_commit` — ready for user commit and push.
