# Task `1.2-fix2` — Implementation Plan

## Files to Create
1. `services/media-storage/tests/integration/conftest.py`
   - Mirror `services/llm/tests/integration/conftest.py` exactly:
     - `_pg_base_url()` reads `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT` (default `5433`).
     - `_targets_live_db_media(database_url)` parses URL path and returns `True` when DB name (lowercased) equals `"db_media"`.
     - Session-scoped `autouse=True` fixture `isolated_media_test_database`:
       - If `MEDIA_TEST_DATABASE_URL` is set and targets `db_media` without `ALLOW_LIVE_DB_MEDIA_TESTS=1`, raise `RuntimeError`.
       - Otherwise create `db_media_test_<pid>_<hex>`, set `MEDIA_TEST_DATABASE_URL` for the session, yield, restore env var, and terminate connections + drop the temp DB on teardown.
2. `services/media-storage/tests/unit/test_isolated_db_guard.py`
   - Unit tests for `media#fix2-1` (`_targets_live_db_media`) and `media#fix2-2` (`RuntimeError` guard when targeting live `db_media`).

## Locked Files Touched
None.

## Verification
1. `uv run pytest services/media-storage/tests/unit/test_isolated_db_guard.py -v`
2. `uv run pytest services/media-storage/tests/integration/ -v` (confirm live `db_media` row counts unchanged before/after and temp `db_media_test_*` DB is dropped)
3. `make lint`
4. `python3 .agents/scripts/tests_lock.py check`
