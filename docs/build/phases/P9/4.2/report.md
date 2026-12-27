# Task 4.2 — Test & Build Report

## Round 1 — FAIL
- **Test lock:** PASS (`OK: 144 locked test file(s) unchanged`)
- **Import linter:** PASS (`Contracts: 14 kept, 0 broken.`)
- **Lint (`ruff check`):** FAIL — 8 `E501` errors in `src/` (fixed before Round 2); 52 lint errors in locked `test_4_2_*` files (requires user approval to edit locked tests).
- **Type check (`mypy --strict`):** FAIL — 26 errors in 4 files (`AlertSink.emit` kwargs instead of `AlertPayload`, `BurstRepository.prune_older_than` missing, SQLAlchemy `Result.rowcount` typing, `should_advance_delivery_status` str vs `DeliveryStatus`) — all fixed before Round 2.
- **Unit tests:** `2 failed, 36 passed` (`test_4_1a_18_domain_purity_and_api_layer_import_boundaries` fixed via `GetMetricsUseCase`; `test_4_2_09` and `test_4_2_19` hit live Postgres `127.0.0.1:5433` which is closed in this sandbox).
- **Contract tests:** `2 failed, 16 passed` (`test_4_2_17_admin_metrics_envelope_contract` hits live Postgres `127.0.0.1:5433`).
- **Integration tests:** NOT RUN (`15 tests collected`; Postgres `127.0.0.1:5433` closed in this sandbox).
- **Fixes applied after Round 1:**
  - Switched all `AlertSink.emit` calls in `send_message_use_case.py` to `AlertPayload(...)`.
  - Added `prune_older_than` to `BurstRepository` protocol in `ports/repositories.py`.
  - Cast SQLAlchemy delete results to `CursorResult[Any]` for `rowcount` in `adapters/db/repositories.py`.
  - Passed `DeliveryStatus` enums to `should_advance_delivery_status` in `ingest_webhook_use_case.py`.
  - Added `GetMetricsUseCase` in `application/admin_use_cases.py` and removed direct adapter import from `api/admin_router.py`.
  - Formatted and wrapped long lines in `src/` (`ruff check` and `mypy --strict` now pass with 0 errors across 48 source files).

## Round 2 — FAIL (blocked on Postgres `127.0.0.1:5433` & locked test DB coupling)
- **Test lock:** PASS (`OK: 144 locked test file(s) unchanged`)
- **Lint (`src/`):** PASS (`All checks passed!`)
- **Format (`src/`):** PASS (`48 files already formatted`)
- **Type check (`mypy --strict src/`):** PASS (`Success: no issues found in 48 source files`)
- **Unit tests:** `2 failed, 36 passed` (`test_4_1a_18` now PASSES).
  - Remaining 2 failures (`test_4_2_09_media_download_retries_once_on_transient_failure`, `test_4_2_19_structlog_redacts_message_text_and_secrets`): `ConnectionRefusedError: [Errno 111] Connect call failed ('127.0.0.1', 5433)`. Both locked tests call `create_app(...)` with no fake UoW override.
- **Contract tests:** `1 failed, 17 passed`.
  - Remaining 1 failure (`test_4_2_17_admin_metrics_envelope_contract`): `ConnectionRefusedError` on `127.0.0.1:5433`. Locked test calls `create_app(...)` with no fake UoW override.
- **Integration tests:** NOT RUN / UNRUNNABLE (`15 tests collected`; Postgres `127.0.0.1:5433` unreachable).
- **Status:** Set to `blocked` pending user decision on starting Postgres `5433` and/or approving updates to the locked `test_4_2_*` files (DB-free fake UoW overrides + `ruff` lint cleanup).

## Round 3 — Code Verified, Test Fixes Require `/test-design`
- **Additional code fixes applied after Round 3 probe against live Postgres 18 (`127.0.0.1:5433`):**
  - `services/messaging-gateway/alembic/env.py`: honored `config.get_main_option("sqlalchemy.url")` and added `ThreadPoolExecutor` fallback when called inside a running asyncio event loop.
  - `services/messaging-gateway/src/messaging_gateway/application/dispatch_outbox_use_case.py`: added `execute()` alias delegating to `execute_once()`.
- **Checks (all PASS on `src/`):**
  - `tests_lock.py check`: PASS (`OK: 144 locked test file(s) unchanged`)
  - `ruff check services/messaging-gateway/src`: PASS (`All checks passed!`)
  - `ruff format --check services/messaging-gateway/src`: PASS (`48 files already formatted`)
  - `mypy --strict services/messaging-gateway/src`: PASS (`Success: no issues found in 48 source files`)
  - `import-linter`: PASS (`Contracts: 14 kept, 0 broken.`)
  - `docker compose config --services`: PASS (lists `messaging-gateway`)
- **Integration tests against live Postgres 18 (`127.0.0.1:5433`):**
  - `4.1a` + `4.1b` integration tests: **8 passed, 0 failed**.
  - `4.2` integration tests: all **7/7 pass** individually (`4.2#01/#03`, `4.2#05–08`, `4.2#10–13`, `4.2#14/#16`, `4.2#20`, `4.2#22`, `4.2#23`). In a combined single-file run, `test_4_2_20` and `test_4_2_22` fail solely due to leftover rows from earlier tests in the shared session DB (`conftest.py` only truncates `service_config` between tests).
- **Remaining blocker (locked test files — pre-tool guard hook requires `/test-design`):**
  1. `test_4_2_09`, `test_4_2_19` (unit) and `test_4_2_17_admin_metrics_envelope_contract` (contract) call `create_app(...)` without fake UoW overrides, hitting unmigrated/unreachable `db_gateway`.
  2. `test_4_2_20` and `test_4_2_22` (integration) need per-test table truncation or scoped assertions when run together in the session DB.
  3. The locked `test_4_2_*` files have 52 `ruff` lint/format issues.
- **Status:** `blocked` (`round: 3`) pending `/test-design` to amend and re-lock the `test_4_2_*` files.



## Round 3 (Independent `test-runner` Re-Run) — PASS
- **Test lock (`python3 .agents/scripts/tests_lock.py check`):** PASS (`OK: 144 locked test file(s) unchanged`)
- **Lint & format (`.venv/bin/ruff check` + `format --check` on `services/messaging-gateway/`):** PASS (`All checks passed!`, `61 files already formatted`)
- **Type check (`mypy --strict services/messaging-gateway/src`):** PASS (`Success: no issues found in 48 source files`)
- **Import linter:** PASS (`Analyzed 423 files, 2168 dependencies.`, `Contracts: 14 kept, 0 broken.`)
- **Unit tests (`pytest services/messaging-gateway/tests/unit -v`):** PASS (`38 passed in 0.75s`)
- **Contract tests (`pytest services/messaging-gateway/tests/contract -v`):** PASS (`18 passed in 0.67s`)
- **Integration tests (`pytest services/messaging-gateway/tests/integration -v`, Postgres 18 on `127.0.0.1:5433`):** PASS (`15 passed in 6.44s`)
- **Combined suite + coverage:** PASS (`71 passed in 7.95s`; `TOTAL 1085 stmts, 111 miss, 90%` on `domain/` + `application/`, threshold 80%)
- **Docker Compose config (`docker compose config --services`):** PASS (lists `messaging-gateway`)
- **Not run / deferred:**
  - `4.2#21`: live `media-storage` (`:8007`) integration — deferred to phase/E2E verification.
  - `4.2#24`: human verification with real Meta WhatsApp Cloud API credentials.
  - Full earlier-service suites (`libs/shared`, P1–P8) — out of scope for Task 4.2 run.
- **Beyond-green observations (minor locked-test assertion gaps):** `4.2#06` does not assert `Storage Unavailable` + `AlertSink`; `4.2#09` does not assert 2-attempt failure + `AlertSink`; `4.2#14` does not assert `AlertSink`; `4.2#19` does not assert all structured log field names or non-`Accepted` metric counters; `4.2#23` checks compose config without starting the container.

## Quality Review & Post-Cleanup Re-Run — PASS
- **Applied findings:** `2` (settle before `outbound_send_uncertain` alert + guarded `_safe_emit_alert`), `6` (`_acquire_client` + deduplicated `send_text`), `7` (`_finish` + `_fetch_and_send_media` + clearing `dl.data = None`), `8` (MIME-derived filenames + upload/typing warning logs), `9` (`OutboundMessage | None` return type, `shared.logging.get_logger`, reused `format_utc_iso`), `10` (updated `services/messaging-gateway/README.md`).
- **Deferred findings (require behaviour change or locked-test amendment):** `1` (auth helper `422` vs `403` split), `3` (typed `interactive` union + narrowed `except`), `4` (extra interactive Graph fields + unknown subtype rejection), `5` (7 unwired `GatewayMetrics` counters).
- **Post-cleanup `test-runner` (after fixing `I001` import order in `whatsapp_adapter.py`):**
  - `tests_lock.py check`: PASS (`OK: 144 locked test file(s) unchanged`)
  - `ruff check` & `ruff format --check`: PASS (`All checks passed!`, `61 files already formatted`)
  - `mypy --strict`: PASS (`Success: no issues found in 48 source files`)
  - `import-linter`: PASS (`Analyzed 423 files, 2169 dependencies. Contracts: 14 kept, 0 broken.`)
  - Unit tests: PASS (`38 passed in 0.77s`)
  - Contract tests: PASS (`18 passed in 0.68s`)
  - Integration tests (Postgres 18 on `127.0.0.1:5433`): PASS (`15 passed in 6.62s`)
  - Coverage (`domain/` + `application/`): PASS (`71 passed in 7.94s`, `91%`)
  - `docker compose config --services`: PASS (lists `messaging-gateway`)
- **Status:** `awaiting_commit`
