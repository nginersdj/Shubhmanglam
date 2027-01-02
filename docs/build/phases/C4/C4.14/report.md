# Task C4.14 Report — Split `adapters/db/repositories.py` (+ `burst_repository.py`, `outbound_repositories.py`)

- **Status:** `awaiting_commit`
- **Base commit:** `662fc188dcfb933a6a8cbd524a541b1ad91c0ca6`
- **Round:** 1

## Files Changed
- Created: `services/messaging-gateway/src/messaging_gateway/adapters/db/burst_repository.py` (`376L`)
- Created: `services/messaging-gateway/src/messaging_gateway/adapters/db/outbound_repositories.py` (`284L`)
- Modified: `services/messaging-gateway/src/messaging_gateway/adapters/db/repositories.py` (`867L -> 279L`)
- Modified: `services/messaging-gateway/src/messaging_gateway/adapters/db/uow.py` (imports updated)
- Modified: `services/messaging-gateway/src/messaging_gateway/ports/repositories.py` (removed duplicate `outbox` property on `WorkerGatewayUnitOfWork`)

## Round 1 Test Results
- `python3 .agents/scripts/tests_lock.py check` → PASS (`218 locked test file(s) unchanged`)
- `GATEWAY_WHATSAPP__MODE=fake uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` → PASS (`118 passed in 1.93s`; `90%` overall)
- `GATEWAY_WHATSAPP__MODE=fake uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` → PASS (`19 passed in 1.14s`)
- `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` → PASS (`2 passed in 1.15s`, run outside sandbox)
- `GATEWAY_WHATSAPP__MODE=fake uv run pytest services/messaging-gateway/tests/integration -q` → `19 passed, 2 failed` (run outside sandbox):
  - All 19 Postgres `:5433` tests passed (including `test_4_2_20_daily_pruning_worker_idempotent` and both golden integration tests).
  - Pre-existing env failures (identical to `C4.1/report.md`): `test_4_2_fix1_02_real_media_storage_voice_and_image_download` and `test_4_2_fix1_04_real_brain_accepts_all_interactive_reply_envelopes` hit live `:8007`/`:8004` returning `401` (`INTERNAL_API_KEY` mismatch in running services).
- `code_health.py --require adapters/db/repositories.py --require adapters/db/burst_repository.py --require adapters/db/outbound_repositories.py` → PASS (**`big_file: 2 -> 0`, `long_function: 20 -> 0`, `complex: 10 -> 0`, `unused: 5 -> 0`, `test_only: 1 -> 1`**)
- `uv run ruff check .` / `ruff format --check .` / `lint-imports` / `mypy services/messaging-gateway/src` → PASS
- Pre-existing finding (from `C4.1`, uncommitted): `uv run mypy .` reports 9 typing errors in locked `_golden_helpers.py` and `test_chg_004_golden_contract.py`.

## Quality Review Summary
- Verdict: `PASSED` — **all `code_health.py` counters at zero** (`big_file: 2 -> 0`, `long_function: 20 -> 0`, `complex: 10 -> 0`, `unused: 5 -> 0`, `test_only: 1 -> 1`), zero new risks or regressions.
- Pre-existing risks carried forward (0 introduced by `C4.14`): (1) race condition on monotonic delivery status updates; (2) `uow.py` `__aexit__` rollback without `try/finally` around `close()`; (3) failed-fetch `row.locked_until` (`CHG-004` Out-of-scope #5); (4) `update_buffer` silent upsert (`Out-of-scope #6`).
- Optional cleanups/docs deferred: `SqlAlchemyConfigRepository` vs `PostgresConfigRepository`, inline ORM mappers in `repositories.py`, `_rowcount` helper, `add_item` return value, `OutboxRepository.enqueue -> OutboxEvent`, `README.md:61` (applied in `C4.15`).

## Human Checks
None (`C4.15`).
