# Task `1.2-fix2` — Report

**Status:** `awaiting_commit` (round 1)
**Base commit:** `a686ccd24a181f6da66caf1dfa4ac82755a2b23c`

## What changed
- Added [conftest.py](file:///media/jaindev/Extreme%20SSD4/PROJECTS/shubhmanglam-start/services/media-storage/tests/integration/conftest.py) — session-scoped `autouse=True` fixture `isolated_media_test_database` (mirrors `services/llm/tests/integration/conftest.py`):
  - Refuses destructive runs against live `db_media` with `RuntimeError` unless `ALLOW_LIVE_DB_MEDIA_TESTS=1`.
  - When `MEDIA_TEST_DATABASE_URL` is unset, creates an ephemeral `db_media_test_<pid>_<hex>` database, sets `MEDIA_TEST_DATABASE_URL` for the session, restores the env var on teardown, and drops the temp database.
- Added [test_isolated_db_guard.py](file:///media/jaindev/Extreme%20SSD4/PROJECTS/shubhmanglam-start/services/media-storage/tests/unit/test_isolated_db_guard.py) covering `media#fix2-1` and `media#fix2-2`.
- Locked both new test files with `tests_lock.py lock`. No previously locked test files were modified.

## Verification
- `uv run pytest services/media-storage/tests/unit/test_isolated_db_guard.py -v`: **2 passed** (`0.19s`)
- `uv run pytest services/media-storage/tests/integration/ -v --tb=short` (unsandboxed, `:5433`): **10 passed** (`7.86s`)
- `make lint`: **PASS** (`ruff check .`, `ruff format --check .`, `mypy .`, `lint-imports` 14/14 contracts kept)
- `python3 .agents/scripts/tests_lock.py check`: **PASS**

## Suggested commit message
```
test(media-storage): isolate integration tests on ephemeral db_media_test_* database
```
