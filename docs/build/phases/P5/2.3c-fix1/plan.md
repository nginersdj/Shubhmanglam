# Task `2.3c-fix1` — Implementation Plan

## Files to Create
1. `services/voice-speech/tests/integration/conftest.py`
   - Mirror `services/media-storage/tests/integration/conftest.py` and extend it to cover all 3 DB env vars read by `services/voice-speech/tests/integration/`:
     - `VOICE_TEST_DATABASE_URL` -> live DB `db_voice` (opt-in `ALLOW_LIVE_DB_VOICE_TESTS=1`)
     - `MEDIA_TEST_DATABASE_URL` -> live DB `db_media` (opt-in `ALLOW_LIVE_DB_MEDIA_TESTS=1`)
     - `LLM_TEST_DATABASE_URL` -> live DB `db_llm` (opt-in `ALLOW_LIVE_DB_LLM_TESTS=1`)
   - Helpers:
     - `_pg_base_url()` reads `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT` (default `5433`).
     - `_targets_live_db(database_url, live_db_name)` parses URL path and returns `True` when DB name (lowercased) equals `live_db_name.lower()`.
     - `_create_test_database(base_url, db_name)` / `_drop_test_database(base_url, db_name)` (AUTOCOMMIT on `/postgres`, terminating active connections before `DROP DATABASE IF EXISTS`).
   - Session-scoped `autouse=True` fixture `isolated_voice_test_databases`:
     - Loops over the 3 `(env_var, live_db, allow_env)` specs.
     - For each unset env var, creates `<live_db>_test_<pid>_<hex>`, stores the previous env value, and sets `env_var` for the session.
     - For each set env var targeting its live DB without `allow_env == "1"`, cleans up any temp DBs already created in this call and raises `RuntimeError`.
     - On teardown, restores all env vars and drops all ephemeral DBs created in this session.
2. `services/voice-speech/tests/unit/test_isolated_db_guard.py`
   - Unit tests for `voice#fix1-1` (`_targets_live_db`) and `voice#fix1-2` (`RuntimeError` guard for `db_voice`, `db_media`, and `db_llm`).

## Locked Files Touched
None.

## Verification
1. `uv run pytest services/voice-speech/tests/unit/test_isolated_db_guard.py -v`
2. `uv run pytest services/voice-speech/tests/integration/ -v` (confirm live `db_voice`, `db_media`, and `db_llm` row counts unchanged before/after and all 3 temp `*_test_*` DBs are dropped)
3. `make lint`
4. `python3 .agents/scripts/tests_lock.py check`
