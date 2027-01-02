# Task C4.1 Report — Golden Behaviour Baseline for `messaging-gateway`

- **Status:** `awaiting_commit` (recording task; zero edits to `services/messaging-gateway/src/`)
- **Base commit:** `662fc188dcfb933a6a8cbd524a541b1ad91c0ca6`
- **Round:** 1

## Files Created & Locked (24 files)
- Contract (`21` files):
  - `services/messaging-gateway/tests/contract/_golden_helpers.py`
  - `services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py` (19 tests)
  - `services/messaging-gateway/tests/contract/golden/*.json` (19 snapshots)
- Integration (`3` files):
  - `services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py` (2 tests: `C4.1-33`, `C4.1-33b`)
  - `services/messaging-gateway/tests/integration/golden/c4_1_33_prune_records.json`
  - `services/messaging-gateway/tests/integration/golden/c4_1_33b_db_round_trip.json`
- Updated: `docs/build/phases/C4/C4.1/cases.md`, `docs/build/test-lock.json`

## Verification Run
- `RECORD_GOLDEN=1 uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` → `19 passed`
- Contract golden determinism (x2): `19 passed in 0.78s`, `19 passed in 0.80s`
- Full unit + contract branch coverage: `118 passed`, **89%** (`2703 stmts, 294 miss, 534 branch, 18 brpart`; up from 80%)
- `RECORD_GOLDEN=1 uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -v` → `2 passed in 1.17s`
- Integration golden determinism (x2): `2 passed in 1.15s`, `2 passed in 1.14s`
- Existing integration suite note: 3 failures in `test_4_2_fix1_integration.py` (2 tests hit live `:8007`/`:8004` without matching `INTERNAL_API_KEY`) and `test_4_2_outbound_receipts_pruning_integration.py::test_4_2_20_daily_pruning_worker_idempotent` (`GATEWAY_WHATSAPP__MODE=fake` not set in shell). Re-run with env flags during `C4.15`.

## Baseline Discrepancies Observed (kept verbatim per `D-095`)
- `C4.1-13`: `fetch_voice_media_use_case.py:124` sends `X-Idempotency-Key` as `{channel}-voice:{item.provider_message_id}` (not `{provider_media_id}`).
- `C4.1-27(a)`: `SendMessageUseCase.execute` relies on `HttpMediaStorageClient.get_temp_link` catching network errors and returning `Storage Unavailable`.

## Human Checks
None (automated golden baseline only).
