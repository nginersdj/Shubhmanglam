# Task 3.2c — Report

## Round 1 (run directly after `test-runner` subagent hit HTTP 429 quota)

- **ruff (`src/`):** PASS (`uv run ruff check services/conversation-brain/src`)
- **mypy --strict (`src/`):** PASS (`Success: no issues found in 62 source files`)
- **tests_lock.py check:** PASS (`OK: 117 locked test file(s) unchanged`)
- **unit + contract tests:** PASS (`106 passed, 1 warning in 1.76s`)
- **full suite + coverage:** `3 failed, 117 passed, 1 warning in 13.75s` (89% coverage)
  - Failures (all in locked test `services/conversation-brain/tests/integration/test_callbacks_delayed_flow_and_utr_integration.py`):
    - `test_3_2c_18_payment_confirmed_dedup_delayed_job_and_cancel`
    - `test_3_2c_19_credits_released_race_suppression_in_db`
    - `test_3_2c_20_delivery_status_monotonic_and_utr_clears_db_flags`
  - **Root cause (test bug, not implementation bug):**
    1. `session.add(UserAccountModel(...))` followed by `session.add(ConversationStateModel(...))` without `await session.flush()` causes SQLAlchemy to insert child rows before `user_accounts` (`ForeignKeyViolationError`).
    2. `PostgresConfigRepository(session_factory)` is called instead of `PostgresConfigRepository(engine)`.

## Fixes Applied Before Round 1 Complete
- `reading_orchestrator.py`: used `split_voice_script` for voice mode and `split_reading_parts(max_part_chars=4096)` for text mode so multi-paragraph text readings split cleanly (`3.2c#05`), and fixed `SIM103` / `E501`.
- `fakes.py`: removed duplicate method definitions (`get_catalog_offers`, `start_payment`, `submit_manual_claim`).
- `delayed_flow_use_case.py`: reset failed delayed jobs to `DelayedJobStatus.PENDING` (`DelayedJobStatus.FAILED` does not exist in `state_machine.py`).
- `api/router.py`, `application/delivery_status_use_case.py`, `domain/paywall_rules.py`: wrapped lines to `<= 88` chars.

## Round 2 (`test-runner` subagent) — FAIL

- **Test lock:** PASS (`OK: 117 locked test file(s) unchanged`)
- **Ruff check (`src/`):** PASS
- **Ruff format (`src/`):** FAIL (2 files: `api/router.py`, `domain/paywall_rules.py`) — fixed via `uv run ruff format services/conversation-brain/src`
- **Ruff check (all `conversation-brain`):** FAIL (35 `E501` line-length errors in the 5 locked 3.2c test files)
- **Mypy `--strict` (`src/`):** PASS (`Success: no issues found in 62 source files`)
- **Import Linter:** PASS (`Contracts: 12 kept, 0 broken.`)
- **Full `conversation-brain` suite + cov:** FAIL (`117 passed, 3 failed`; `89%` total cov, `90.6%` `domain/`+`application/`)
  - All 3 failures are in locked test `services/conversation-brain/tests/integration/test_callbacks_delayed_flow_and_utr_integration.py` (`3.2c#18`, `3.2c#19`, `3.2c#20`):
    - Error: `RuntimeError: ... got Future ... attached to a different loop` / `asyncpg InternalClientError`.
    - Cause: synchronous `fastapi.testclient.TestClient(app)` inside `async def` tests conflicts with pytest-asyncio's event loop used by `create_async_engine`.
    - Fix: replace `TestClient(app)` with `httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")` and `await client.post(...)`.
- **Earlier monorepo suites:** 310 passed, 30 failed solely due to stale `.venv/bin/*` shebangs after SSD1 -> SSD2 remount.

## Round 3 (`test-runner` subagent) — FAIL (tests 120/120 PASS; `mypy --strict` on 3 locked test files FAIL)

- **Test lock:** PASS (`OK: 117 locked test file(s) unchanged`)
- **Ruff check + format (repo):** PASS (`All checks passed!`, `603 files already formatted`)
- **Import Linter:** PASS (`Contracts: 12 kept, 0 broken.`)
- **Mypy `--strict` (`src/`):** PASS (`Success: no issues found in 62 source files`)
- **Full `conversation-brain` suite + cov:** PASS (`120 passed, 1 warning in 12.52s`; `89%` total cov, `91%` `domain/`+`application/`)
  - All 21 `3.2c` tests (`3.2c#01`–`3.2c#21`) passed, including Postgres 18 integration tests (`3.2c#18`–`3.2c#20`).
- **Mypy `--strict` (`services/conversation-brain` & repo):** FAIL (`13 errors in 3 locked 3.2c test files`):
  - `test_script_splitter_and_tts_fallback_unit.py:209`: unused `# type: ignore[call-arg]`
  - `test_callbacks_and_voice_gateway_clients_3_2c_contract.py:42` & `test_callbacks_delayed_flow_and_utr_integration.py:133,250,379`: uppercase `DATABASE_URL`/`INTERNAL_API_KEY`/`ADMIN_API_KEY` kwargs passed to `BrainSettings(...)` instead of lowercase field names.
- **Earlier monorepo suites:** 310 passed, 30 failed due to stale `.venv/bin/*` SSD1 shebangs (environment issue from SSD1 -> SSD2 remount).

## Post-Round-3 Test-Typing Fix (user-approved) — PASS

- Unlocked, fixed 13 `mypy --strict` errors in 3 `3.2c` test files (lowercase `BrainSettings` kwargs and removed unused `# type: ignore[call-arg]`), and re-locked all 3 files.
- `python3 .agents/scripts/tests_lock.py check`: PASS (`OK: 117 locked test file(s) unchanged`)
- `uv run ruff check . && uv run ruff format --check .`: PASS (`603 files already formatted`)
- `.venv/bin/python -m mypy --strict .`: PASS (`Success: no issues found in 449 source files`)
- `unset BRAIN_TEST_DATABASE_URL && .venv/bin/python -m pytest services/conversation-brain/tests -q`: PASS (`120 passed, 1 warning in 11.01s`)

## Quality Review & Post-Quality Verification — PASS

Applied all 10 findings from `quality-reviewer`:
1. `orders_client.py` & `reading_orchestrator.py`: aligned with real `orders-payments` contract (`packs`/`offers`, `id`/`pack_id`, `payment_mode`/`mode`) and extracted `_request_json(...)` helper.
2. `process_turn_use_case.py`: handled `OrdersConflictError` (HTTP `409`) as duplicate-UTR rejection in `_handle_utr_side_flow`.
3. `reading_orchestrator.py`: re-checked `suppress_delivery` after 185s parallel TTS completes (`D-018`) and extracted `_send_both_text_copy(...)`.
4. `payment_confirmed_use_case.py` & `credits_released_use_case.py`: recorded `processed_events` after `send_message` (and atomically with `delayed_flow_jobs.create` for `payment_confirmed`).
5. `api/schemas.py`: added `"Uncertain"` to `DeliveryUpdatedPayloadSchema.status` to match `conversation-brain.yaml`.
6. `delayed_flow_use_case.py`: capped retries at `_MAX_JOB_ATTEMPTS = 3` and typed dependency via `PostPaymentReadingStarter` `Protocol`.
7. `bootstrap.py` & `process_turn_use_case.py`: replaced private `_reading_orchestrator` access with public `reading_orchestrator` property.
8. `application/dto.py`: removed unused `DelayedFlowBatchResult`.
9. `services/conversation-brain/README.md`: updated with `3.2c` scope, `/v1/callbacks/*` routes, `delayed_flow_jobs` worker, and `VOICE_SPEECH_URL`.

### Final Verification (`test-runner` subagent)
- `python3 .agents/scripts/tests_lock.py check`: PASS (`OK: 117 locked test file(s) unchanged`)
- `uv run ruff check . && uv run ruff format --check .`: PASS (`All checks passed!`, `603 files already formatted`)
- `.venv/bin/python -m mypy --strict .`: PASS (`Success: no issues found in 449 source files`)
- `import-linter`: PASS (`Contracts: 12 kept, 0 broken.`)
- `unset BRAIN_TEST_DATABASE_URL && .venv/bin/python -m pytest services/conversation-brain/tests --cov=conversation_brain.domain --cov=conversation_brain.application --cov-fail-under=80 -q`: PASS (`120 passed, 1 warning in 12.23s`, `90.30%` coverage)

## Final Status
- Status: `awaiting_commit`
- Suggested commit message: `feat(conversation-brain): add TTS split/fallback, paywall/UTR, callbacks & delayed flow worker (3.2c)`
