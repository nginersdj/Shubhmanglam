# Task C2.4-fix1 Test Report

## Round 1 — FAIL (lint/format/mypy on locked test files)

All 266 `conversation-brain` unit & contract tests **PASSED** (including all 11 `C2.4-fix1` tests and the updated `ReadingBulkhead` concurrency test `test_c2_4_11`). `tests_lock.py check` (182 files), `check_dag.py` (26 waves), and `lint-imports` (15/15) all **PASSED**.

| Check | Command | Result |
|-------|---------|--------|
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 182 locked test file(s) unchanged`) |
| DAG check | `python3 .agents/scripts/check_dag.py` | PASS (`OK`, 26 waves) |
| Lint suite (`make lint`) | `make lint` | FAIL (aborted on `uv run ruff check .`, exit 2) |
| Ruff lint | `uv run ruff check .` | FAIL (1 `E501` in locked `test_c2_4_fix1_contract.py:19`) |
| Ruff format | `uv run ruff format --check .` | FAIL (3 files: `outbound_notification_use_case.py` [fixed], locked `test_c2_4_fix1_contract.py:19`, pre-existing locked `test_goal_guided_fix1_unit.py:330`) |
| Mypy | `uv run mypy .` | FAIL (1 `arg-type` in locked `test_c2_4_fix1_unit.py:84`: `reason=None` vs `str`) |
| Import-linter | `uv run lint-imports` | PASS (15 kept, 0 broken) |
| Task unit & contract | `uv run pytest services/conversation-brain/tests/unit/test_c2_4_fix1_unit.py services/conversation-brain/tests/contract/test_c2_4_fix1_contract.py -v` | PASS (11 passed in 0.51s) |
| Updated ReadingBulkhead | `uv run pytest services/conversation-brain/tests/unit/test_workers_ingress_notifications_unit.py -k test_c2_4_11 -v` | PASS (1 passed in 0.58s) |
| Full unit & contract | `uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract` | PASS (266 passed in 3.37s) |
| Postgres 18 reachability | `127.0.0.1:5433` | UNREACHABLE (`ConnectionRefusedError`) |
| Integration (`C2.4-fix1#7`) | `uv run pytest services/conversation-brain/tests/integration -v` | NOT RUN (Postgres 18 unreachable) |
| Docker Compose E2E (`C2.4-fix1#8`) | human check | NOT RUN |

## Round 2 — PASS (integration & human E2E NOT RUN)

| Check | Command | Result |
|-------|---------|--------|
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 182 locked test file(s) unchanged`) |
| DAG check | `python3 .agents/scripts/check_dag.py` | PASS (`OK`, wave 26 `C2.4-fix1`) |
| Lint & static checks | `make lint` (`ruff check`, `ruff format --check`, `mypy`, `lint-imports`) | PASS (0 errors; 866 files formatted; 0 mypy issues in 603 files; 15/15 import contracts) |
| Task unit & contract | `uv run pytest services/conversation-brain/tests/unit/test_c2_4_fix1_unit.py services/conversation-brain/tests/contract/test_c2_4_fix1_contract.py -v` | PASS (11 passed in 0.55s) |
| Updated ReadingBulkhead | `uv run pytest services/conversation-brain/tests/unit/test_workers_ingress_notifications_unit.py -k test_c2_4_11 -v` | PASS (1 passed in 0.62s) |
| Full unit & contract | `uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract` | PASS (266 passed in 3.48s) |
| Postgres 18 reachability | `127.0.0.1:5433` | UNREACHABLE (`PG_REACHABLE: False`) |
| Integration (`C2.4-fix1#7`) | `uv run pytest services/conversation-brain/tests/integration -v` | NOT RUN (Postgres 18 unreachable) |
| Docker Compose E2E (`C2.4-fix1#8`) | human check | NOT RUN |

## Quality Review Fixes Applied (all 7, Option A for #2)
1. Fixed `render_reply(..., lang=language)` kwarg bug in `outbound_notification_use_case.py` and updated the spy in `test_c2_4_fix1_unit.py` (re-locked).
2. Added `error_code: str | None = None` to `SendMessageResult` (`ports/clients.py`), extracted `error["code"]` in `HttpMessagingGatewayClient.send_message` (`gateway_client.py`), skipped on `status="Failed"` with `error_code` in `{"Blocked", "Disallowed"}`, and added `test_c2_4_fix1_1b_failed_with_terminal_error_code_skips_without_retry`.
3. Aligned `D-083 (2)` in `docs/tech/DECISIONS.md` with bidirectional `notified_released_holds` dedup.
4. Extracted `_DEDUPED_RELEASE_REASONS` / `should_dedup_hold` in `credits_released_use_case.py` (and flattened nested `if` to clear `SIM102`).
5. Added optional `reason: str | None = None` log field to `_mark_skipped` in `outbound_notification_use_case.py`.
6. Documented `API_DB_POOL_SIZE=5` and `API_DB_MAX_OVERFLOW=5` in `.env.example`.
7. Updated `services/conversation-brain/README.md`.

## Round 3 — PASS (after `SIM102` cleanup; integration & human E2E NOT RUN)

| Check | Command | Result |
|-------|---------|--------|
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 182 locked test file(s) unchanged`) |
| DAG check | `python3 .agents/scripts/check_dag.py` | PASS (`OK`) |
| Lint (`ruff check`) | `uv run ruff check .` | PASS (after flattening `SIM102` in `credits_released_use_case.py:72`) |
| Format (`ruff format`) | `uv run ruff format --check .` | PASS (`866 files already formatted`) |
| Mypy | `uv run mypy .` | PASS (0 issues in 603 source files) |
| Import-linter | `uv run lint-imports` | PASS (15 kept, 0 broken) |
| Task unit & contract | `uv run pytest services/conversation-brain/tests/unit/test_c2_4_fix1_unit.py services/conversation-brain/tests/contract/test_c2_4_fix1_contract.py -v` | PASS (13 passed in 0.78s) |
| Updated ReadingBulkhead | `uv run pytest services/conversation-brain/tests/unit/test_workers_ingress_notifications_unit.py -k test_c2_4_11 -v` | PASS (1 passed in 0.83s) |
| Full unit & contract + cov | `uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract --cov=conversation_brain.domain --cov=conversation_brain.application --cov-fail-under=80` | PASS (268 passed; coverage `89.70%`) |
| Dedup re-check | `uv run pytest services/conversation-brain/tests/unit/test_c2_4_fix1_unit.py -k dedup -q` | PASS (2 passed in 0.53s) |
| Integration (`C2.4-fix1#7`) | `uv run pytest services/conversation-brain/tests/integration -v` | NOT RUN (Postgres 18 on `127.0.0.1:5433` unreachable) |
| Docker Compose E2E (`C2.4-fix1#8`) | human check | NOT RUN |

## Human Checks
- Reported **done** by user (2026-12-30): `C2.4-fix1#7` (Postgres 18 integration tests) and `C2.4-fix1#8` (Docker Compose split topology, E2E suite, `SIGTERM` drain). Not independently executed by the agent.
