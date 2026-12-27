# Task `2.3c-fix1` — Test Cases

**Goal:** Add a session-scoped isolated Postgres test-DB `conftest.py` fixture in `services/voice-speech/tests/integration/` (matching `services/media-storage/tests/integration/conftest.py` and the other 5 services) so `make test` never runs `TRUNCATE` against live `db_voice`, `db_media`, or `db_llm`.

| Case | Source | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `voice#fix1-1` | `P10/verify.md` Finding #7, `D-073` | unit | `VOICE_TEST_DATABASE_URL`, `MEDIA_TEST_DATABASE_URL`, `LLM_TEST_DATABASE_URL` | `_targets_live_db()` is checked against `postgresql+asyncpg://.../db_voice`, `.../DB_VOICE/`, `.../db_media`, `.../db_llm`, and `.../db_voice_test_123` | Returns `True` for the live DB name (case-insensitive, trailing slash tolerated) and `False` for `db_voice_test_123` |
| `voice#fix1-2` | `P10/verify.md` Finding #7, `D-073` | unit | One of `VOICE_TEST_DATABASE_URL`, `MEDIA_TEST_DATABASE_URL`, or `LLM_TEST_DATABASE_URL` points to its live DB (`db_voice` / `db_media` / `db_llm`) and the corresponding `ALLOW_LIVE_DB_*_TESTS` env var is not `"1"` | `isolated_voice_test_databases` fixture logic runs | Raises `RuntimeError` refusing to run destructive integration tests against the live DB |
| `voice#fix1-3` | `P10/verify.md` Finding #7, `D-073` | integration | `VOICE_TEST_DATABASE_URL`, `MEDIA_TEST_DATABASE_URL`, and `LLM_TEST_DATABASE_URL` are unset and live `db_voice`, `db_media`, `db_llm` are running with existing rows | `uv run pytest services/voice-speech/tests/integration/` executes | Fixture creates ephemeral `db_voice_test_<pid>_<hex>`, `db_media_test_<pid>_<hex>`, and `db_llm_test_<pid>_<hex>` DBs, sets the 3 `*_TEST_DATABASE_URL` env vars for the session, all integration tests pass against the isolated DBs, all 3 ephemeral DBs are dropped on teardown, and live `db_voice`, `db_media`, and `db_llm` row counts are completely unchanged |
| `voice#fix1-4` | `D-010`, `D-073` | integration | Task `2.3c-fix1` changes are applied | `make lint` and `python3 .agents/scripts/tests_lock.py check` run | Zero ruff/format/mypy/import-linter errors; all previously locked test files remain unchanged |

## Locked tests changed
None — the 5 existing `services/voice-speech/tests/integration/test_*.py` files already read `VOICE_TEST_DATABASE_URL`, `MEDIA_TEST_DATABASE_URL`, and `LLM_TEST_DATABASE_URL` and require no edits.
