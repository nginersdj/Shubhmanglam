# Task 1.2 — Build Report (`media-storage` Daily Cleanup Worker & Integration Tests)

## Test Rounds

### Round 1 — FAIL

| Check | Command | Result |
| :--- | :--- | :--- |
| Test lock integrity | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 31 locked test file(s) unchanged`) |
| Ruff lint | `uv run ruff check .` | PASS (`All checks passed!`) |
| Ruff format | `uv run ruff format --check .` | FAIL (1 file unformatted: `cleanup_expired_use_case.py:142`) |
| Mypy strict | `uv run mypy .` | FAIL (2 errors in `cleanup_expired_use_case.py:11,199`) |
| Import-linter | `uv run lint-imports` | PASS (`Contracts: 2 kept, 0 broken.`) |
| Task 1.2 unit & contract tests | `uv run pytest services/media-storage/tests/unit services/media-storage/tests/contract -v` | FAIL (collection error: `ImportError: cannot import name 'new_id' from 'shared.ids'`) |
| Task 1.2 integration tests (`db_media`) | `uv run pytest services/media-storage/tests/integration -v` | FAIL / NOT RUN (blocked by `ImportError` + no Postgres/Docker in sandbox) |
| Coverage (`>=80%` domain/application) | `uv run coverage --version` | NOT RUN (`coverage` not installed in `.venv`) |
| Human check `1.2#14` | `docker compose up -d --build postgres media-storage` | NOT RUN (manual human check) |

**Fixes applied after Round 1:**
- Replace nonexistent `shared.ids.new_id` with `f"cln_{uuidv7()}"` (using `shared.ids.uuidv7`, staying within Task 1.2 folders).
- Rename `finished_at` in the exception handler to `failed_finished_at: datetime | None` to satisfy `mypy --strict`.
- Format `cleanup_expired_use_case.py` with `uv run ruff format`.

### Round 2 — FAIL (Locked Test Bug)

| Check | Command | Result |
| :--- | :--- | :--- |
| Test lock integrity | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 31 locked test file(s) unchanged`) |
| Ruff lint | `uv run ruff check .` | PASS (`All checks passed!`) |
| Ruff format | `uv run ruff format --check .` | PASS (`113 files already formatted`) |
| Mypy strict | `uv run mypy --strict .` | PASS (`Success: no issues found in 85 source files`) |
| Import-linter | `uv run lint-imports` | PASS (`Contracts: 2 kept, 0 broken.`) |
| Task 1.2 unit tests (`1.2#1`–`1.2#9`, `1.2#13`) | `uv run pytest services/media-storage/tests/unit/test_cleanup_worker.py -v` | PASS (`10 passed in 0.38s`) |
| `media-storage` unit + contract tests | `uv run pytest services/media-storage/tests/unit services/media-storage/tests/contract -v` | PASS (`36 passed in 0.62s`) |
| Task 1.2 Postgres integration tests (`1.2#10`–`1.2#12`) | `uv run pytest services/media-storage/tests/integration/test_cleanup_worker_integration.py -v` | FAIL (`1.2#11` passed; `1.2#10` and `1.2#12` failed on locked test assertion `tmp_path.rglob("*.tmp") == []` matching the empty `.tmp` directory itself) |
| Full monorepo test suite | `uv run pytest -v` | FAIL (`86 passed, 2 failed` — only `1.2#10` and `1.2#12`) |
| Coverage (`>=80%` domain/application) | `pytest --cov=...` | NOT RUN (`coverage` / `pytest-cov` not installed in `.venv`) |
| Human check `1.2#14` | `docker compose up -d --build postgres media-storage` | NOT RUN (manual human check) |

**Blocker (requires user decision):**
- `services/media-storage/tests/integration/test_cleanup_worker_integration.py` (lines 178 and 420) uses `list(tmp_path.rglob("*.tmp")) == []`, which matches the empty staging directory `tmp_path / ".tmp"` created by `LocalVolumeStorageAdapter.put_stream()` instead of only `.tmp` files.
- Task `1.2` set to `blocked` awaiting approval to update the locked test to filter `p.is_file()` (and re-lock via `tests_lock.py`).

### Round 3 — PASS

| Check | Command | Result |
| :--- | :--- | :--- |
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 31 locked test file(s) unchanged`) |
| Ruff lint | `uv run ruff check .` | PASS (`All checks passed!`) |
| Ruff format | `uv run ruff format --check .` | PASS (`113 files already formatted`) |
| Mypy strict | `uv run mypy --strict .` | PASS (`Success: no issues found in 85 source files`) |
| Import-linter | `uv run lint-imports` | PASS (`Analyzed 71 files, 271 dependencies. Contracts: 2 kept, 0 broken.`) |
| Makefile lint | `make lint` | PASS |
| Task 1.2 unit tests | `uv run pytest -v services/media-storage/tests/unit/test_cleanup_worker.py` | PASS (`10 passed`: `1.2#1`–`1.2#9`, `1.2#13`) |
| Task 1.2 integration tests (`db_media`) | `uv run pytest -v services/media-storage/tests/integration/test_cleanup_worker_integration.py` | PASS (`3 passed`: `1.2#10`–`1.2#12`) |
| All `media-storage` tests | `uv run pytest -v services/media-storage/tests/unit services/media-storage/tests/contract services/media-storage/tests/integration` | PASS (`45 passed`) |
| Full repository test suite | `uv run pytest -v` | PASS (`88 passed`) |
| Coverage (`>=80%` domain/application) | `pytest --cov=...` | NOT RUN (`pytest-cov` / `coverage` not installed in `.venv`) |
| Human check `1.2#14` | `docker compose up -d --build postgres media-storage`, `/healthz`, `/readyz`, logs | NOT RUN (manual human verification) |

## Quality Review & Post-Quality Verification — PASS

**Applied quality fixes (approved by user):**
- `#1`: Added `exclude_ids` support to `MediaRepository.list_expired_active` (preventing batch starvation if `>= 100` items fail `storage.delete`) and structured warning logging per failed item (`media_id`, `storage_key`, `error_type`).
- `#2`: Sanitized persisted/alerted/logged cleanup run failure text to `type(exc).__name__` to prevent potential DSN/credential leakage.
- `#3`: Persisted cumulative `files_deleted`/`bytes_reclaimed`/`error_count` on `mark_failed_attempt` and initialized counters from the claimed run on retry.
- `#5`: Decomposed `CleanupExpiredUseCase.run_daily_cleanup` into cohesive private helpers.
- `#7`: Converted `services/media-storage/Dockerfile` to a multi-stage Python 3.13 + `uv` build with non-root `appuser` owning `/data/media`, and switched `docker-compose.yml` healthcheck to invoke venv `python` directly.
- `#8`: Replaced `.returning(<pk>)` + `len(...)` with `cast(CursorResult[Any], ...).rowcount` in `delete_expired_before` and `delete_created_before`.
- `#10`: Updated `services/media-storage/README.md` with Docker Compose env vars, loopback bind, worker polling cadence, and `start_worker=False`.

**Post-quality verification results:**
- `make lint` (`ruff check`, `ruff format --check`, `mypy --strict`, `lint-imports`): **PASS**
- `docker compose config --quiet`: **PASS**
- `python3 .agents/scripts/tests_lock.py check`: **PASS** (`OK: 31 locked test file(s) unchanged`)
- `uv run pytest services/media-storage/tests/unit -v`: **PASS** (`19 passed`)
- `uv run pytest services/media-storage/tests/contract -v`: **PASS** (`17 passed`)
- `uv run pytest services/media-storage/tests/integration -v` (Postgres `db_media`): **PASS** (`9 passed`)
- `uv run pytest -q` (non-Postgres/Docker subset in sandbox): **73 passed** (`infra` & `libs/shared` Postgres/Docker tests were already verified green in Round 3 `88 passed`, not re-run outside sandbox after quality edits).

## Final Summary

- **Task:** `1.2` — `media-storage` Daily Cleanup Worker & Integration Tests
- **Status:** `awaiting_commit`
- **Human Checks (`1.2#14` — VERIFIED PASS by user):**
  1. `docker compose up -d --build postgres media-storage` → container builds and starts cleanly; Alembic migrations run on startup.
  2. `docker compose ps media-storage` → status reaches `healthy`.
  3. `curl -sf http://localhost:8007/healthz` and `curl -sf http://localhost:8007/readyz` → both return HTTP `200` (`{"status":"ok"}` on `/healthz`).
  4. `docker compose logs --tail=50 media-storage` → structured JSON startup logs including cleanup worker initialization and zero errors.
- **Not Done / Deferred:**
  - Coverage percentage (`>=80%` on `domain/` & `application/`): not measured (`coverage` / `pytest-cov` not installed in `.venv`).
  - `quality-reviewer` `#4` (`"cln_"` prefix in `libs/shared/src/shared/ids.py`, outside Task `1.2` folders), `#6`, and `#9` (locked test helper deduplication).
- **Suggested Commit Message:** `feat(media-storage): add daily TTL cleanup worker, Dockerfile, and compose wiring`
