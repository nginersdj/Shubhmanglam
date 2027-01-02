# Task C4.11 Report — Decompose `application/flush_burst_use_case.py` (+ `burst_notifications.py`)

- **Status:** `awaiting_commit`
- **Base commit:** `662fc188dcfb933a6a8cbd524a541b1ad91c0ca6`
- **Round:** 1

## Files Changed
- Created: `services/messaging-gateway/src/messaging_gateway/application/burst_notifications.py` (`108L`)
- Modified: `services/messaging-gateway/src/messaging_gateway/application/flush_burst_use_case.py` (`376L -> 353L`; decomposed `_process_burst` and `sweep_stuck_voice`)

## Round 1 Test Results
- `python3 .agents/scripts/tests_lock.py check` → PASS (`218 locked test file(s) unchanged`)
- `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` → PASS (`118 passed in 1.73s`)
- `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` → PASS (`19 passed in 0.84s`)
- `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` → PASS (`2 passed in 1.14s`, run outside sandbox)
- `code_health.py --require application/flush_burst_use_case.py` → PASS (`long_function: 20 -> 6`, `complex: 10 -> 2`, `unused: 5 -> 0`)
- `uv run ruff check .` / `ruff format --check .` / `lint-imports` / `mypy services/messaging-gateway/src` → PASS
- Pre-existing finding (from `C4.1`, uncommitted): `uv run mypy .` reports 9 typing errors in locked `_golden_helpers.py` and `test_chg_004_golden_contract.py`.
- Not run: full 21-test integration suite (gated at `C4.14`/`C4.15`).

## Quality Review Summary
- Verdict: `PASSED` — `long_function: 20 -> 6`, `complex: 10 -> 2`, `burst_notifications.py` (`108L`) + `flush_burst_use_case.py` (`353L`), `code_health.py PASSED`, zero new risks or regressions.
- Pre-existing risks carried forward (0 introduced by `C4.11`): (1) unguarded `alert_sink.emit` (`CHG-004` Out-of-scope #4); (2) unentered `bind_log_context(...)`; (3) failed voice-fetch double-write (`CHG-004` Out-of-scope #5); (4) broad `except Exception` in `_transcribe_item`; (5) 9 `mypy .` errors in locked `C4.1` test files.
- Optional cleanups/docs deferred: shared `_resolve_adapter_or_none` / alert helpers, unused `now` param on `_process_burst`, `_complete_burst` headroom (`49L`), `README.md:61,104` (`C4.15`).

## Human Checks
None (`C4.15`).
