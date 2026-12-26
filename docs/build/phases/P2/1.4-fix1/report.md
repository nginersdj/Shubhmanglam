# Task 1.4-fix1 — Build Report

## Round 1 - PASS

| Check | Command | Result |
| --- | --- | --- |
| Test lock check | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 52 locked test file(s) unchanged`) |
| Lint, format, types, layer boundaries | `make lint` | PASS (`ruff check`: All checks passed; `ruff format --check`: 192 files already formatted; `mypy .`: 0 issues in 162 files; `lint-imports`: 4/4 kept, 121 files, 523 deps) |
| P2 unit, contract & integration suite (isolated DB, fake providers) | `env -u LLM_TEST_DATABASE_URL LLM_PROVIDER_MODE=fake uv run pytest -v services/llm/tests tools/eval-cli/tests` | PASS (`70 passed in 8.73s`; 0 skipped, 0 failed) |
| `llm` domain + application coverage (`>=80%`) | `env -u LLM_TEST_DATABASE_URL LLM_PROVIDER_MODE=fake uv run pytest --cov=llm_service.domain --cov=llm_service.application --cov-fail-under=80 services/llm/tests/unit services/llm/tests/contract` | PASS (`45 passed in 0.82s`; `95.04%` total coverage: 967 stmts, 48 miss) |
| `eval-cli` coverage (`>=80%`) | `env -u LLM_TEST_DATABASE_URL LLM_PROVIDER_MODE=fake uv run pytest --cov=eval_cli --cov-fail-under=80 tools/eval-cli/tests/unit tools/eval-cli/tests/contract` | PASS (`15 passed in 0.39s`; `86.35%` total coverage: 293 stmts, 40 miss) |
| Full monorepo test suite (regression + P2 w/ unset `LLM_TEST_DATABASE_URL`, isolated `_verify_fix1_media` DB) | `env -u LLM_TEST_DATABASE_URL LLM_PROVIDER_MODE=fake STORAGE_MODE=fake MEDIA_TEST_DATABASE_URL="postgresql+asyncpg://postgres:postgres@localhost:5433/_verify_fix1_media" uv run pytest -v` | PASS (`164 passed in 33.59s`; 0 skipped, 0 failed) |
| `cases.md` row verification (`1.4-fix1#1`–`#8`) | Inspected new locked tests & `conftest.py` fixtures | PASS (all 8 cases directly asserted; 0 skips, 0 `xfail`, 0 commented asserts) |
| Working tree scope | `git status -s` | PASS (only `1.4-fix1` folders + `docs/build/{dag,state}.json` + `docs/tech/DECISIONS.md` modified/added) |

Failures: None.
Missing coverage: None.
Not run: `make test` without `MEDIA_TEST_DATABASE_URL` override (to protect live `db_media` from P1 tests); real external provider calls (`LLM_PROVIDER_MODE=real`).

## Quality Review Applied (`#1, #3, #4, #5, #6, #7`)
- `#1`: Hardened live-DB guard in `services/llm/tests/integration/conftest.py` and `tools/eval-cli/tests/integration/conftest.py` using `urllib.parse.urlsplit` + `unquote` (`_targets_live_db_llm`).
- `#3` & `#4`: Extracted pure `resolve_task_profile` and `resolve_budget_policy_fields` helpers into `services/llm/src/llm_service/domain/rules.py` and simplified `services/llm/src/llm_service/application/admin_config_use_case.py`.
- `#5`: Removed unused `OperatorIdHeader` parameter definition from `docs/tech/contracts/api/llm.yaml`.
- `#6` & `#7`: Updated `tools/eval-cli/README.md`, `services/llm/README.md`, and `docs/tech/services/llm.md` §5.1 (`source_tag`).
- Deferred: `#2` (shared Postgres test-DB helper across `llm`/`eval-cli`/`media-storage`, outside `1.4-fix1` folders), `#8` (adjacent boolean/timeout-ordering validation, out of scope).

## Round 2 - PASS (Post-Quality Cleanup)

| Check | Command | Result |
| --- | --- | --- |
| Test lock check | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 52 locked test file(s) unchanged`) |
| Lint, format, types, layer boundaries | `make lint` | PASS (`ruff check`: All checks passed; `ruff format --check`: 192 files; `mypy .`: 0 issues in 162 files; `lint-imports`: 4/4 kept) |
| `llm` unit + contract + coverage (`>=80%`) | `env -u LLM_TEST_DATABASE_URL LLM_PROVIDER_MODE=fake uv run pytest services/llm/tests/unit services/llm/tests/contract --cov=llm_service.domain --cov=llm_service.application --cov-fail-under=80` | PASS (`45 passed in 0.91s`; `93.06%`) |
| `eval-cli` unit + contract + coverage (`>=80%`) | `env -u LLM_TEST_DATABASE_URL LLM_PROVIDER_MODE=fake uv run pytest tools/eval-cli/tests/unit tools/eval-cli/tests/contract --cov=eval_cli --cov-fail-under=80` | PASS (`15 passed in 0.40s`; `86.35%`) |
| All P2 tests (unit, contract, integration) | `env -u LLM_TEST_DATABASE_URL LLM_PROVIDER_MODE=fake uv run pytest services/llm/tests tools/eval-cli/tests -v` | PASS (`70 passed in 8.76s`) |
| Full monorepo test suite (isolated temp `db_media` DB) | `env -u LLM_TEST_DATABASE_URL LLM_PROVIDER_MODE=fake MEDIA_TEST_DATABASE_URL="postgresql+asyncpg://postgres:postgres@localhost:5433/$TMP_DB" uv run pytest` | PASS (`164 passed in 33.90s`) |

## Task Summary
- **Task:** `1.4-fix1` — `llm` Test-DB Isolation, Cached-Token Cost Math, Contract Alignment & Validation Hygiene
- **Commit message:** `fix(llm): isolate integration test DB, fix cached-token cost math, and align admin contracts`
