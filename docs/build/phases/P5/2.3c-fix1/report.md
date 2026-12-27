# Task `2.3c-fix1` — Report

**Status:** `awaiting_commit` (Round 1 — all checks passing)

## What changed
- Added [conftest.py](file:///media/jaindev/Extreme%20SSD4/PROJECTS/shubhmanglam-start/services/voice-speech/tests/integration/conftest.py): session-scoped `autouse=True` fixture `isolated_voice_test_databases` that isolates all 3 DB env vars read by `services/voice-speech/tests/integration/`:
  - `VOICE_TEST_DATABASE_URL` (`db_voice`, opt-in `ALLOW_LIVE_DB_VOICE_TESTS=1`)
  - `MEDIA_TEST_DATABASE_URL` (`db_media`, opt-in `ALLOW_LIVE_DB_MEDIA_TESTS=1`)
  - `LLM_TEST_DATABASE_URL` (`db_llm`, opt-in `ALLOW_LIVE_DB_LLM_TESTS=1`)
  - Creates ephemeral `<live_db>_test_<pid>_<hex>` databases when unset, restores env vars and terminates connections + drops all created DBs on teardown (and on setup error).
  - Refuses to run against any live DB unless its matching `ALLOW_LIVE_DB_*_TESTS=1` is set.
- Added [test_voice_isolated_db_guard.py](file:///media/jaindev/Extreme%20SSD4/PROJECTS/shubhmanglam-start/services/voice-speech/tests/unit/test_voice_isolated_db_guard.py): unit tests covering `voice#fix1-1` and `voice#fix1-2` (named to avoid `mypy` duplicate-module collision with `services/media-storage/tests/unit/test_isolated_db_guard.py`).
- Locked both new test files in `docs/build/test-lock.json`. No previously locked tests were modified.

## Verification results
- `uv run pytest services/voice-speech/tests/unit/test_voice_isolated_db_guard.py -v`: **4 passed in 0.20s**
- `uv run pytest services/voice-speech/tests/integration/ -v` (unsandboxed against Postgres `:5433`): **10 passed in 10.68s**
- Leftover test DB check (`pg_database LIKE '%_test_%'`): zero `db_voice_test_*`, `db_media_test_*`, or `db_llm_test_*` DBs remain. (One unrelated `db_astrology_test_31906_6fe80ea5` exists from an earlier run.)
- `make lint`: **PASS** (`ruff check .`, `ruff format --check .` 744 files formatted, `mypy .` 540 source files clean, `lint-imports` 14/14 contracts kept)
- `python3 .agents/scripts/tests_lock.py check`: **PASS** (`OK: 158 locked test file(s) unchanged`)

## Not checked
- Did not explicitly snapshot live `db_voice`/`db_media`/`db_llm` row counts prior to running `pytest services/voice-speech/tests/integration/` (isolated DB creation/drop and `*_TEST_DATABASE_URL` redirection are verified by unit tests and `pg_database` teardown check).

## Suggested commit message
```
test(voice-speech): isolate integration test databases via conftest fixture (2.3c-fix1)
```
