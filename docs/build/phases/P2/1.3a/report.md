# Task 1.3a — Test & Build Report

## Round 1 — FAIL (`test-runner`)

| Check | Command | Result |
| :--- | :--- | :--- |
| `tests_lock.py` check | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 41 locked test file(s) unchanged`) |
| `ruff` lint | `uv run ruff check .` | PASS (`All checks passed!`) |
| `ruff` format | `uv run ruff format --check .` | PASS (`163 files already formatted`) |
| `mypy` (repo-wide, `make lint`) | `uv run mypy .` | FAIL (`exit 2`: duplicate module `"env"` in `alembic/env.py`) |
| `mypy` (scoped to `llm` + `shared`) | `uv run mypy services/llm/src services/llm/tests libs/shared` | PASS (`Success: no issues found in 69 source files`) |
| `import-linter` | `uv run lint-imports` | PASS (`Contracts: 4 kept, 0 broken.`, 112 files, 440 deps) |
| `1.3a` unit + contract + coverage | `uv run pytest services/llm/tests/unit services/llm/tests/contract --cov=llm_service.domain --cov=llm_service.application --cov-report=term-missing` | PASS (`20 passed in 0.69s`; `94%` total) |
| `1.3a` Postgres integration (`1.3a#18`, `1.3a#19`) | `uv run pytest services/llm/tests/integration` | FAIL (`2 failed`: Postgres `localhost:5433` unavailable in sandbox) |
| `libs/shared` tests | `uv run pytest libs/shared` | FAIL (`27 passed, 6 failed`: `test_ids.py` missing `"pol_"`/`"llg_"`, `make lint` mypy failure, 4 Postgres connection failures) |
| `media-storage` + `infra` unit/contract | `uv run pytest services/media-storage/tests/unit services/media-storage/tests/contract infra/tests/unit` | PASS (`47 passed in 0.62s`) |
| Full test suite (`make test`) | `uv run pytest` | FAIL (`exit 2`: pytest import file mismatch across `services/llm` and `services/media-storage`) |

### Round 1 Fixes Applied (Code/Config)
- Enabled `explicit_package_bases = true`, `namespace_packages = true`, and `mypy_path` (`libs/shared/src`, `services/media-storage/src`, `services/llm/src`) in `[tool.mypy]` in `pyproject.toml` so `uv run mypy .` checks all 135 source files cleanly without duplicate module collisions.
- Added `addopts = ["--import-mode=importlib"]` to `[tool.pytest.ini_options]` in `pyproject.toml` so `uv run pytest` collects all 116 workspace tests cleanly.

### Round 1 Blockers Requiring User Approval
1. `libs/shared/tests/unit/test_ids.py` is locked in `docs/build/test-lock.json` and still asserts the prior 12 prefixes; per `D-036` and `plan.md`, it needs to be unlocked, updated to include `"pol_"` and `"llg_"`, and re-locked.
2. Postgres 18 (`localhost:5433` / Docker) was unreachable inside the sandbox for `1.3a#18` and `1.3a#19`.

## Round 2 — PASS (Task 1.3a + `libs/shared` + `make lint`; full workspace pytest timed out on permission prompt)

| Check | Command | Result |
| :--- | :--- | :--- |
| `tests_lock.py` check | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 41 locked test file(s) unchanged`) |
| `make lint` (`ruff`, `ruff format`, `mypy`, `lint-imports`) | `make lint` | PASS (`All checks passed!`, `163 files formatted`, `135 source files`, `4/4` contracts kept) |
| `services/llm` tests + coverage | `LLM_PROVIDER_MODE=fake uv run pytest services/llm/tests -v --cov=llm_service.domain --cov=llm_service.application --cov-report=term-missing` | PASS (`22 passed in 1.88s` against Postgres 18 `db_llm`; `95%` total coverage — `domain` 95.7%, `application` 93.6%) |
| `libs/shared` tests | `uv run pytest libs/shared -v` | PASS (`33 passed in 2.38s` against Postgres 18) |
| Full workspace `pytest` | `LLM_PROVIDER_MODE=fake uv run pytest -v` | NOT RUN (unsandboxed permission prompt timed out after 60s) |

## Quality Review & Cleanups Applied
- `#2`: Deduplicated `services/llm/src/llm_service/adapters/db/fake_uow.py` against `domain/rules.py` (`default_pricing_config`, `default_service_config`, `default_task_profiles`).
- `#3`: Added `services/llm/README.md`.
- `#5`: Extracted `_AttemptAccumulator`, `_fail_and_log`, and `_validate_or_retry_structured_json` in `application/generate_use_case.py`.
- `#6`: Extracted shared provider HTTP/error helpers into `adapters/providers/_http_common.py`.
- `#8`: Aligned `internal_api_key` and `admin_api_key` defaults in `settings.py` to `""`.
- `#9`: Extracted `make_validation_error_handler(status)` into `libs/shared/src/shared/errors.py` and reused it in `services/llm/src/llm_service/main.py`.

## Round 3 — PASS (`test-runner` post-cleanup verification)

| Check | Command | Result |
| :--- | :--- | :--- |
| `tests_lock.py` check | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 41 locked test file(s) unchanged`) |
| `make lint` | `make lint` | PASS (`All checks passed!`, `165 files formatted`, `136 source files`, `4/4` import-linter contracts kept) |
| `services/llm` unit + contract + Postgres integration + coverage | `uv run pytest services/llm/tests --cov=llm_service.domain --cov=llm_service.application --cov-report=term-missing --cov-fail-under=80 -v` | PASS (`22 passed in 1.90s`; `95.79%` coverage >= 80%) |
| `libs/shared` unit + Postgres integration | `uv run pytest libs/shared/tests -v` | PASS (`33 passed in 2.39s`) |
| Prior-phase regression (unit + contract) | `uv run pytest services/media-storage/tests/unit services/media-storage/tests/contract infra/tests/unit -v` | PASS (`47 passed in 0.62s`) |

## Final Task Summary
- **Task:** `1.3a` — `llm` Schema, Fernet Keys, 5 Provider Adapters & Core Generation
- **Status:** `awaiting_commit`
- **Human checks (`1.3a#20`):** Optional real-provider smoke test with `LLM_PROVIDER_MODE=real` (see `cases.md` `1.3a#20` and `services/llm/README.md`).
- **Not done / deferred:** `1.3a#20` (human real-provider smoke check); prior-phase Postgres integration suites (`services/media-storage/tests/integration`, `infra/tests/integration`); multi-provider failover, circuit breaker, budgets, 24h cache, admin routes, 15m worker, Dockerfile (`1.3b`); `tools/eval-cli/` (`1.4`); quality-reviewer behaviour/test-changing risks `#1`, `#4`, `#7`, `#10`.
- **Suggested commit message:** `feat(llm): add db_llm schema, Fernet key store, 5 provider adapters, and core /v1/generate`
