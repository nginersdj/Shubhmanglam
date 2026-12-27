# Task Report — Task 4.1a: `messaging-gateway` Schema, Webhook Ingest, Blocklist/Allowlist & Global Pause

## Round 1 — FAIL
- `tests_lock.py check`: PASS (`OK: 138 locked test file(s) unchanged`)
- `ruff check services/messaging-gateway/`: FAIL (`F821 Undefined name '_INT_CONFIG_KEYS'` in `domain/rules.py`)
- `ruff format --check services/messaging-gateway/`: FAIL (`whatsapp_adapter.py` unformatted)
- `mypy --strict services/messaging-gateway/src`: FAIL (`BurstItemModel.text` shadowed `sqlalchemy.text`; `_INT_CONFIG_KEYS` undefined; `res.rowcount` attr errors in `repositories.py`)
- `lint-imports`: FAIL (`Module 'messaging_gateway.worker' does not exist.`)
- `libs/shared/tests/unit/test_ids.py`: PASS (7 passed)
- `services/messaging-gateway/tests/unit/`: PASS (10 passed)
- `services/messaging-gateway/tests/contract/`: FAIL (collection error due to `BurstItemModel.text` shadowing)
- `services/messaging-gateway/tests/integration/`: FAIL / NOT RUN (collection error + Postgres not running on port 5433)
- Coverage (`domain/` + `application/`): 64% (below 80% because contract/integration tests did not collect)
- Fixes applied:
  1. Renamed `sqlalchemy.text` import to `sa_text` in `adapters/db/models.py`.
  2. Changed `_INT_CONFIG_KEYS` to `_INT_CONFIG_MIN` in `domain/rules.py`.
  3. Replaced `res.rowcount` with `delete(...).returning(...).scalar_one_or_none() is not None` in `adapters/db/repositories.py`.
  4. Added `src/messaging_gateway/worker/__init__.py` stub for `lint-imports`.
  5. Formatted `services/messaging-gateway/` with `ruff format`.

## Round 2 — FAIL (1 lint fix + sandbox coverage note)
- `tests_lock.py check`: PASS (`OK: 138 locked test file(s) unchanged`)
- `ruff format --check services/messaging-gateway/`: PASS (`36 files already formatted`)
- `mypy --strict services/messaging-gateway/src`: PASS (`Success: no issues found in 30 source files`)
- `lint-imports`: PASS (`Contracts: 14 kept, 0 broken.`)
- `libs/shared/tests/unit/test_ids.py`: PASS (7 passed)
- `services/messaging-gateway/tests/unit/` + `tests/contract/`: PASS (23 passed: 10 unit, 13 contract)
- `services/messaging-gateway/tests/integration/`: PASS when run against host Postgres 18 on `localhost:5433` (4 passed in 2.66s; sandboxed subagent cannot reach host loopback `5433`)
- Earlier-service import-linter tests: PASS (2 passed)
- DB-free monorepo regression suite: PASS (392 passed)
- `ruff check services/messaging-gateway/`: FAIL (`I001` import sorting in `adapters/db/models.py` for `text as sa_text`)
- Coverage (`domain/` + `application/`): 79% on unit+contract only (without `tests/integration/`)
- Fix applied: Split `from sqlalchemy import text as sa_text` onto its own import line in `adapters/db/models.py`.

## Round 3 — PASS
- `tests_lock.py check`: PASS (`OK: 138 locked test file(s) unchanged`)
- `make lint` (`ruff check .`, `ruff format --check .`, `mypy .`, `lint-imports`): PASS (`685 files already formatted`, `Success: no issues found in 505 source files`, `Contracts: 14 kept, 0 broken.`)
- `uv run pytest libs/shared/tests/unit/test_ids.py services/messaging-gateway/tests/unit/ services/messaging-gateway/tests/contract/ -v`: PASS (`30 passed in 0.68s`)
- Full `services/messaging-gateway/tests/` with coverage against host Postgres 18 (`localhost:5433`, unsandboxed): PASS (`27 passed in 3.32s`, **85%** total coverage on `messaging_gateway.domain` + `messaging_gateway.application`)
- DB-free monorepo regression suite: PASS (`385 passed, 1 warning in 5.49s`)
- Not run / deferred: `4.1a#19` (human check: real Meta WhatsApp Cloud API webhook verification)

## Quality Review Fixes Applied (#1–#10)
1. Defaulted `GatewaySettings.whatsapp_mode` to `"real"` (matching §12 / `.env.example`), updated docstring, and raised `ValueError` in `build_channel_adapter()` for invalid modes.
2. Moved `uow.bursts.acquire_user_lock()` before session/cooldown reads & writes in `IngestWebhookUseCase._handle_inbound`, and inspected `send_text()` result to log warnings on non-`Accepted` outcomes.
3. Added `configure_logging("messaging-gateway")` in `main.py` lifespan and `bind_log_context(trace_id=..., turn_id=...)` in `IngestWebhookUseCase`.
4. Guarded `resp.json()` in `WhatsAppAdapter.send_text()` against malformed 2xx bodies and removed redundant `timeout=9.0` on `client.post`.
5. Read `settings.whatsapp_verify_token` directly in `api/router.py` and caught `(json.JSONDecodeError, UnicodeDecodeError)` on webhook JSON parsing.
6. Extracted shared `parse_whatsapp_webhook()` helper used by both `WhatsAppAdapter` and `FakeWhatsAppAdapter`.
7. Refactored `IngestWebhookUseCase._handle_inbound` (merged drop returns, single `compute_burst_run_at`, `BurstStatus.COLLECTING`, helper methods `_prepare_pause_notice` / `_enqueue_burst_item`); used `BurstStatus.COLLECTING` in `repositories.py`.
8. Extracted `resolve_trace_id()` (with `get_trace_id()` fallback) into `api/dependencies.py`.
9. Removed unused `GatewayConfig` (`domain/entities.py`) and `AdminMutationResult` (`application/dto.py`).
10. Added `services/messaging-gateway/README.md`.

## Post-Quality Verification — PASS
- `python3 .agents/scripts/tests_lock.py check`: PASS (`OK: 138 locked test file(s) unchanged`)
- `make lint`: PASS (`All checks passed!`, `687 files already formatted`, `Success: no issues found in 506 source files`, `Contracts: 14 kept, 0 broken.`)
- `uv run pytest libs/shared/tests/unit/test_ids.py services/messaging-gateway/tests/unit/ services/messaging-gateway/tests/contract/ -v`: PASS (`30 passed in 0.68s`)
- `uv run pytest services/messaging-gateway/tests/unit/ services/messaging-gateway/tests/contract/ --cov=messaging_gateway.domain --cov=messaging_gateway.application --cov-report=term-missing`: PASS (`23 passed in 0.99s`, **86%** coverage)
- Full `services/messaging-gateway/tests/` against host Postgres 18 (`localhost:5433`, unsandboxed): PASS (`27 passed in 3.27s`, **90%** coverage on `domain/` + `application/`)
- DB-free monorepo regression suite: PASS (`432 passed, 9 deselected, 1 warning in 8.27s`)
- Not run: `4.1a#19` (human check: real Meta WhatsApp Cloud API webhook verification)
