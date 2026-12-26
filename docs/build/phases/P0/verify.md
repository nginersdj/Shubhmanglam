# Phase P0: VERIFIED

All 43 automated tests, `make lint`, `tests_lock.py check`, `check_dag.py`, `uv lock --check`, and a clean-slate Postgres 18 volume wipe & re-init (`docker compose down -v && docker compose up -d --wait --wait-timeout 90 postgres`) passed. Both P0 fix tasks (`0.2-fix1` and `0.1-fix1`) closed the prior blocking findings (`RequestValidationError` `422→500` regression, `D-030` test gaps, and implicit CI Postgres startup). No files were modified during this verification.

| Requirement / AT | Test | Result |
| :--- | :--- | :--- |
| `infra#1` (Postgres 18 + 7 DBs) | `infra/tests/integration/test_infra_integration.py::test_infra_1_postgres_18_all_7_logical_dbs` + clean-slate `docker compose down -v && docker compose up -d --wait --wait-timeout 90 postgres` | PASS (PostgreSQL 18.7 healthy on `127.0.0.1:5433->5432/tcp` in 5.6s; 7 clean `CREATE DATABASE` lines, 0 errors; all 7 logical DBs return `SELECT 1;` = `1` and are empty) |
| `infra#1b` (Postgres restart persistence) | `infra/tests/integration/test_infra_integration.py::test_infra_1b_postgres_restart_preserves_all_7_dbs` | PASS |
| `infra#1c` (Compose YAML & volumes) | `infra/tests/unit/test_scaffold.py::test_infra_1c_docker_compose_postgres_and_volumes` | PASS |
| `infra#2` (`make lint`) | `infra/tests/integration/test_infra_integration.py::test_infra_2_make_lint_passes` & direct `make lint` | PASS (`ruff check .`, `ruff format --check .` 55 files, `mypy .` 28 source files; `lint-imports` skipped — no contracts configured yet) |
| `infra#3` (`pyproject.toml` pins/config) | `infra/tests/unit/test_scaffold.py::test_infra_3_pyproject_toml_workspace_and_tooling` | PASS (Python `3.13.17`, `fastapi 0.168.4`, `pydantic 2.14.4`, `httpx 0.29.0`, `sqlalchemy 2.1.10`, `asyncpg 0.32.0`, `structlog 26.1.0`, `ruff 0.17.8`, `mypy 2.5.0`, `import-linter 2.18`, `pytest 9.2.0`) |
| `infra#4` (`.env.example` keys, no secrets) | `infra/tests/unit/test_scaffold.py::test_infra_4_env_example_keys_and_no_live_secrets` | PASS |
| `infra#5` (`Makefile` targets) | `infra/tests/unit/test_scaffold.py::test_infra_5_makefile_targets` & direct `make migrate` | PASS (`make migrate` exited 0; no `services/*/alembic.ini` yet) |
| `infra#6` (CI workflow + explicit Postgres 18 start) | `infra/tests/unit/test_scaffold.py::test_infra_6_github_actions_ci_workflow` & `infra/tests/unit/test_ci_postgres.py::test_infra_6_ci_starts_postgres_before_make_test` | PASS (`docker compose up -d --wait --wait-timeout 90 postgres` runs before `make test`; `permissions: contents: read`, `timeout-minutes: 15`, failure log dump) |
| `infra#6b` (CI Postgres cmd enables standalone shared integration) | `infra/tests/integration/test_ci_postgres_integration.py::test_infra_6b_ci_postgres_startup_runs_shared_integration_standalone` | PASS |
| `shared#1` (UUIDv7 + 11 prefixes) | `libs/shared/tests/unit/test_ids.py` (7 tests) | PASS |
| `shared#2` (Envelopes, `Money`, cursor, `extra="ignore"`) | `libs/shared/tests/unit/test_envelope.py` (3 tests) | PASS |
| `shared#2b` (`DomainError`, sanitized 500, `D-030` `404`/`405`/`422`) | `libs/shared/tests/unit/test_errors.py` (2 tests) & `libs/shared/tests/unit/test_errors_d030.py` (3 tests: `0.2-fix1#1`, `#2`, `#3`) + live probes | PASS (409, sanitized 500, 404, 405 preserving `Allow`, 422 on type error and `@field_validator`/`@model_validator` `ValueError`; live probes verified `D-032` strips `"input"`, handles non-UTF-8 `bytes` -> `422`/`400`, and replaces invalid bytes in direct `RequestValidationError`; see LOW test-gap note below) |
| `shared#3` (WhatsApp/Razorpay HMAC) | `libs/shared/tests/unit/test_auth.py::test_shared_3_whatsapp_and_razorpay_hmac_verification` | PASS |
| `shared#3b` (Internal/admin auth deps) | `libs/shared/tests/unit/test_auth.py::test_shared_3b_internal_and_admin_auth_dependencies` | PASS |
| `shared#4` (`KeyValueStore` / `LockStore` unit + `D-030`) | `libs/shared/tests/unit/test_kv_store.py` (2 tests) & `libs/shared/tests/unit/test_stores_d030.py::test_02_fix1_4_in_memory_kv_store_no_ttl_and_delete` | PASS |
| `shared#4b` (Postgres KV & advisory lock + `D-030`) | `libs/shared/tests/integration/test_postgres_stores.py::test_shared_4b_postgres_kv_store_and_advisory_lock_store`, `libs/shared/tests/unit/test_stores_d030.py::test_02_fix1_6_postgres_lock_store_invalidates_on_unlock_error`, `libs/shared/tests/integration/test_postgres_stores_d030.py::test_02_fix1_5_postgres_kv_store_no_ttl_raw_jsonb_and_delete` | PASS |
| `shared#5` (`RuntimeConfigStore` unit + `D-030`) | `libs/shared/tests/unit/test_config_store.py` (1 test) & `libs/shared/tests/unit/test_stores_d030.py::test_02_fix1_7_runtime_config_get_all_invalidate_and_unknown_key` | PASS |
| `shared#5b` (Postgres config restart persistence + `upsert_many`) | `libs/shared/tests/integration/test_postgres_stores.py::test_shared_5b_postgres_runtime_config_persists_across_restart` & `libs/shared/tests/integration/test_postgres_stores_d030.py::test_02_fix1_8_postgres_config_upsert_many_none_and_get_all` | PASS |
| `shared#6` (`AlertSink` stdout/webhook/factory) | `libs/shared/tests/unit/test_alerts.py` (3 tests) | PASS |
| `shared#7` (`structlog` JSON + contextvars) | `libs/shared/tests/unit/test_logging.py` (1 test) | PASS |
| `shared#8` (`SharedHttpClient` header propagation) | `libs/shared/tests/unit/test_http_client.py` (1 test) + live lowercase `x-trace-id` override probe | PASS |
| `shared#9` (workspace `make lint` w/ `libs/shared`) | `libs/shared/tests/integration/test_workspace_lint.py` (1 test) | PASS |

## Regression commands run

- `python3 .agents/scripts/tests_lock.py check` → PASS (`OK: 18 locked test file(s) unchanged`)
- `python3 .agents/scripts/check_dag.py` → PASS (`OK`)
- `uv lock --check` → PASS (`Resolved 42 packages in 1ms`)
- `make lint` → PASS (`ruff check .`, `ruff format --check .` 55 files, `mypy .` 28 source files; `lint-imports` skipped until contracts exist)
- `uv run pytest -v infra/tests/unit libs/shared/tests/unit` → PASS (`34 passed in 0.68s`)
- `uv run pytest -v` (full suite with Docker/Postgres) → PASS (`43 passed in 20.57s`, 0 warnings, 0 skips/xfails)
- `make migrate` → PASS (exit 0)
- Clean-slate DB boot: `docker compose down -v && docker compose up -d --wait --wait-timeout 90 postgres` → PASS (5.6s, healthy on `127.0.0.1:5433->5432/tcp`, 7 `CREATE DATABASE` lines, all 8 DBs empty & PostgreSQL 18.7)

## Integration findings

1. **LOW (non-blocking test gap) — No locked automated test for `D-032` hardening:**
   - Evidence: `libs/shared/src/shared/errors.py:92-104` strips `"input"` and decodes `bytes` via `utf-8` (`errors="replace"`) per `D-032` (approved during `0.2-fix1` quality review, after `test_errors_d030.py` was locked). A grep across `libs/shared/tests/` shows zero assertions for stripped `"input"` or non-UTF-8 `bytes`. All 5 live probes passed (`SUPER_SECRET_123` not leaked & `"input"` absent; raw `b"\xff\xfe\x80invalid"` → `422`; `@field_validator` `ValueError` → `422` without secret leak; malformed `b'{"api_key": "\xff", "count": 1}'` → `400 HTTP_400`; direct `RequestValidationError` with `bytes` in `input` and `ctx` → `422` without leak and replacement chars).
   - Suggested fix: Optional follow-up test (either in a small task `0.2-fix2` or first `libs/shared` touch) asserting `"input"` omission and non-UTF-8 `bytes` handling in `RequestValidationError`.
2. **LOW (repo hygiene) — Uncommitted `docs/build/state.json` & stale `report.md` statuses:**
   - Evidence: `git status` shows `docs/build/state.json` modified/unstaged (`0.1-fix1` marked `done` at commit `a5b1dc254ac67d864b99a293d3ff6f840c979965`, `current_task: null`), and `docs/build/phases/P0/0.1-fix1/report.md` / `0.2/report.md` still show `Status: awaiting_commit`. All 4 P0 tasks (`0.1`, `0.2`, `0.2-fix1`, `0.1-fix1`) are committed in git (`353b4bb`, `496f86b`, `c8edacf`, `a5b1dc2`).
   - Suggested fix: Commit `docs/build/state.json` (plus `P0` phase `verified` transition and saved verification report) when closing P0.
3. **INFO (minor test note) — `test_ci_postgres_integration.py` re-runs `libs/shared/tests/integration`:**
   - Evidence: During `make test`, `test_ci_postgres_integration.py` stops and restarts Postgres and executes `uv run pytest libs/shared/tests/integration` in a subprocess (so those 3 tests run twice, harmlessly using isolated tables dropped in `finally`).
4. **INFO (cross-phase notes for P1–P9, not P0 defects):**
   - `shared.ids.ALLOWED_PREFIXES` strictly matches the 11 baseline prefixes (`D-008`). Service specs reference additional prefixes (e.g., `pol_`, `llg_` in `services/llm.md`, `blk_`, `alw_` in `services/messaging-gateway.md`); decide via a `D-` entry in later phases whether to extend `ALLOWED_PREFIXES` or keep service-local IDs.
   - `PostgresKeyValueStore` matches `services/llm.md` §4.6 (`key`, `value_json JSONB NOT NULL`, `expires_at TIMESTAMPTZ NULL`, `updated_at TIMESTAMPTZ NOT NULL`); `PostgresConfigRepository` matches `service_config` across specs.
   - `media_data` named volume is declared in `docker-compose.yml` and will be mounted/created starting in P1 (`media-storage`).

## Unapproved choices

- None blocking. All P0 code and dependencies in `pyproject.toml`, `libs/shared/pyproject.toml`, and `uv.lock` trace to `D-001`–`D-012` and `D-027`–`D-032`.
- Minor doc deltas (already noted in prior verify): `docker-compose.yml` binds `127.0.0.1:${POSTGRES_PORT:-5433}:5432` (approved in 0.1 quality review #4; safer loopback bind than `D-028`'s wording); `AlertPayload` / `bind_log_context` differ slightly in name from `0.2/plan.md`'s `AlertEvent` / `bind_trace_context`, aligned with locked tests and `libs/shared/README.md`.

## Not checked

- **Remote GitHub Actions CI execution:** Cannot run remotely in this environment; `.github/workflows/ci.yml` was verified via YAML unit tests (`infra#6`) and local replay of its Postgres startup command (`infra#6b`).
- **`import-linter` contracts & `pytest-cov`:** Not applicable yet (no service packages, `[[tool.importlinter.contracts]]`, or `domain/`/`application/` layers exist in P0).
- **Cross-service HTTP flows & service `/healthz`/`/readyz`:** None exist yet (no microservices built in P0; `SharedHttpClient`, auth, envelopes, and exception handlers were verified via `MockTransport` / `ASGITransport`).

## Human checks

1. After committing and pushing P0 (including `.github/workflows/ci.yml` and `docs/build/state.json`), check the repository's **Actions** tab on GitHub and confirm the CI workflow passes green across `make lint`, `Start Postgres 18`, and `make test`.
2. Commit the unstaged `docs/build/state.json` update (along with closing `P0` once approved).
3. No real-provider checks apply to P0.

## Proposed DAG changes

- **Required:** None. Ready to mark phase `P0` `verified` (user approval required) and proceed to `P1`.
- **Optional (user choice):** `0.2-fix2` (`depends_on: ["0.2-fix1"]`, `folders: ["libs/shared/"]`, `acceptance_tests: ["shared#2b"]`) — add unit tests locking `D-032` (`"input"` stripped from `422` responses and non-UTF-8 `bytes` decoded without `500`). Not required to close `P0` since live probes confirm the implementation works.
- **Tasks to mark stale:** None (all P1–P10 tasks are `todo`).
