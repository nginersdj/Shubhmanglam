# Task C4.12 Report — Decompose `application/ingest_webhook_use_case.py` (+ `burst_enqueue.py`)

- **Status:** `awaiting_commit`
- **Base commit:** `662fc188dcfb933a6a8cbd524a541b1ad91c0ca6`
- **Round:** 1

## Files Changed
- Created: `services/messaging-gateway/src/messaging_gateway/application/burst_enqueue.py` (`101L`)
- Modified: `services/messaging-gateway/src/messaging_gateway/application/ingest_webhook_use_case.py` (`385L -> 378L`; decomposed `_handle_delivery_status`, `_enqueue_burst_item`, and `_handle_inbound`)

## Round 1 Test Results
- `python3 .agents/scripts/tests_lock.py check` → PASS (`218 locked test file(s) unchanged`)
- `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` → PASS (`118 passed in 2.54s`; `ingest_webhook_use_case.py` `100%`, `burst_enqueue.py` `100%`, overall `90%`)
- `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` → PASS (`19 passed in 0.81s`)
- `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` → PASS (`2 passed in 1.15s`, run outside sandbox)
- `code_health.py --require application/ingest_webhook_use_case.py` → PASS (`long_function: 20 -> 3`, `complex: 10 -> 1`, `unused: 5 -> 0`)
- `uv run ruff check .` / `ruff format --check .` / `lint-imports` / `mypy services/messaging-gateway/src` → PASS
- Pre-existing finding (from `C4.1`, uncommitted): `uv run mypy .` reports 9 typing errors in locked `_golden_helpers.py` and `test_chg_004_golden_contract.py`.
- Not run: full 21-test integration suite (gated at `C4.14`/`C4.15`).

## Quality Review Summary
- Verdict: `PASSED` — `long_function: 20 -> 3`, `complex: 10 -> 1`, `burst_enqueue.py` (`101L`) + `ingest_webhook_use_case.py` (`378L`), `code_health.py PASSED`, zero `structure` misses or new risks.
- Pre-existing risks carried forward (0 introduced by `C4.12`): (1) unentered `bind_log_context(...)` calls; (2) `notice_category=outcome.log_status` (`CHG-004` Out-of-scope #8); (3) swallowed `ValueError` in `_handle_delivery_status`; (4) `inbound_paused` metric incremented before `uow.commit()`; (5) 9 `mypy .` errors in locked `C4.1` test files.
- Optional cleanups/docs deferred: `_handle_inbound_tx` headroom (`50L`), typed outcome kind on `_InboundOutcome`, `enqueue_burst_item` lock-precondition docstring, `ingest_webhook_use_case.py:1` module docstring, `docs/tech/services/messaging-gateway.md:83`, `README.md:61` (`C4.15`).

## Human Checks
None (`C4.15`).
