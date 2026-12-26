# Task `1.2-fix1` — Build Report

## Round 1 - FAIL

| Check | Command | Result |
| --- | --- | --- |
| Test lock integrity | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 34 locked test file(s) unchanged`) |
| Lint: ruff check | `uv run ruff check .` (via `make lint`) | PASS (`All checks passed!`) |
| Lint: ruff format | `uv run ruff format --check .` (via `make lint`) | PASS (`116 files already formatted`) |
| Type check: mypy | `uv run mypy .` (via `make lint`) | PASS (`Success: no issues found in 88 source files`) |
| Architecture: import-linter | `uv run lint-imports` (via `make lint`) | PASS (`Analyzed 71 files, 274 dependencies.`, `Contracts: 2 kept, 0 broken.`) |
| Task `1.2-fix1` tests | `uv run pytest -v libs/shared/tests/unit/test_ids.py services/media-storage/tests/unit/test_fix1_hygiene.py services/media-storage/tests/contract/test_fix1_logging_and_idempotency_contract.py services/media-storage/tests/integration/test_fix1_coverage_gate.py` | FAIL (11 passed, 2 failed) |
| Coverage (`>=80%` domain & application) | `uv run pytest --cov=media_storage.domain --cov=media_storage.application --cov-fail-under=80 --cov-report=term-missing services/media-storage/tests/unit services/media-storage/tests/contract` | FAIL (`rc=1` due to 1 failed contract test out of 41; coverage reached `93.01%`, 1016 stmts / 71 miss) |
| Full test suite | `make test` (`uv run pytest`) | FAIL (77 passed, 17 failed: 2 from `1.2-fix1` above, 15 Docker/Postgres integration tests blocked by sandbox) |
| Beyond green (skips/xfail/git status) | `grep` & `git status` | PASS (0 skips/xfail/test-detection) |

### Failures
- `test_fix1_logging_and_idempotency_contract.py:181`: `KeyError: 'temporary_access_url'` — locked test uses `temporary_access_url`, while OpenAPI contract `docs/tech/contracts/api/media-storage.yaml` and `TempLinkData` schema define `download_url`. Kind: `test`.
- `test_fix1_coverage_gate.py`: Cascade failure (`rc=1`) from the failed contract test above (coverage itself reached `93.01%`). Kind: `test`.
- 15 Docker/Postgres integration tests in `make test`: blocked by sandbox restrictions on `/var/run/docker.sock` and `127.0.0.1:5433`. Kind: `environment`.

## Round 2 - PASS (task `1.2-fix1` tests, lint, test-lock & coverage gate; 15 Docker/Postgres integration tests deferred to host human check `1.2-fix1#6`)

| Check | Command | Result |
| --- | --- | --- |
| Test lock integrity | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 34 locked test file(s) unchanged`) |
| Lint: ruff check | `uv run ruff check .` (via `make lint`) | PASS (`All checks passed!`) |
| Lint: ruff format | `uv run ruff format --check .` (via `make lint`) | PASS (`116 files already formatted`) |
| Type check: mypy | `uv run mypy .` (via `make lint`) | PASS (`Success: no issues found in 88 source files`) |
| Architecture: import-linter | `uv run lint-imports` (via `make lint`) | PASS (`Analyzed 71 files, 274 dependencies.`, `Contracts: 2 kept, 0 broken.`) |
| Task `1.2-fix1` tests (`#1`–`#5`) | `uv run pytest -v libs/shared/tests/unit/test_ids.py services/media-storage/tests/unit/test_fix1_hygiene.py services/media-storage/tests/contract/test_fix1_logging_and_idempotency_contract.py services/media-storage/tests/integration/test_fix1_coverage_gate.py` | PASS (`13 passed in 1.69s`) |
| Coverage gate (`>=80%` domain & application) | `uv run pytest --cov=media_storage.domain --cov=media_storage.application --cov-fail-under=80 --cov-report=term-missing services/media-storage/tests/unit services/media-storage/tests/contract` | PASS (`41 passed in 0.92s`, `Total coverage: 93.01%` — `domain/` 89–100%, `application/` 85–100%) |
| Full test suite (sandbox) | `make test` (`uv run pytest`) | 79 passed; 15 Docker/Postgres integration tests blocked by sandbox (`/var/run/docker.sock` & `127.0.0.1:5433`) — covered by human check `1.2-fix1#6` |
| Beyond green | Case assertions, skip/xfail grep, `git status` | PASS |

## Post-Quality Verification (After Cleanups #1, #2, #4) - PASS

- Applied behaviour-preserving cleanups in `services/media-storage/src/media_storage/api/router.py` (extracted `_observe_request`, `_parse_multipart_store_command`, `_parse_json_store_command`, `_build_store_command`) and updated `services/media-storage/README.md`.
- `python3 .agents/scripts/tests_lock.py check` → `OK: 34 locked test file(s) unchanged`
- `make lint` (`ruff check`, `ruff format --check`, `mypy`, `lint-imports`) → PASS (116 files formatted, 88 source files clean, 2/2 import-linter contracts kept)
- `uv run pytest -v libs/shared/tests/unit/test_ids.py services/media-storage/tests/unit/test_fix1_hygiene.py services/media-storage/tests/contract/test_fix1_logging_and_idempotency_contract.py services/media-storage/tests/integration/test_fix1_coverage_gate.py` → PASS (`13 passed in 1.62s`)
- `uv run pytest --cov=media_storage.domain --cov=media_storage.application --cov-fail-under=80 --cov-report=term-missing services/media-storage/tests/unit services/media-storage/tests/contract` → PASS (`41 passed in 0.96s`, `Total coverage: 93.01%`)

## Final Summary

- **Task:** `1.2-fix1` — `media-storage` Coverage Gate, Request Log Context & Hygiene Fixes
- **Status:** `awaiting_commit`
- **Human checks (`1.2-fix1#6`):**
  1. Run `make lint` → exits `0` (`ruff`, `ruff format --check`, `mypy`, `lint-imports`).
  2. Run `make test` (with Docker + Postgres 18 running on `POSTGRES_PORT`, default `5433`) → all 94 tests pass (including the 15 Docker/Postgres integration tests blocked in sandbox).
- **Commit message:** `fix(media-storage): add coverage gate, request log context, and hygiene fixes`
