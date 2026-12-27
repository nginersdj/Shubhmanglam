# Task `1.2-fix2` — Test Cases

**Goal:** Add a session-scoped isolated Postgres test-DB `conftest.py` fixture in `services/media-storage/tests/integration/` (matching `services/llm/tests/integration/conftest.py` and the other 5 services) so `make test` never runs `TRUNCATE` against live `db_media`.

| Case | Source | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `media#fix2-1` | `P10/verify.md` Finding #7, `D-073` | unit | `MEDIA_TEST_DATABASE_URL` is unset | `_targets_live_db_media()` is checked against `postgresql+asyncpg://.../db_media`, `.../DB_MEDIA/`, and `.../db_media_test_123` | Returns `True` for `db_media` / `DB_MEDIA/` and `False` for `db_media_test_123` |
| `media#fix2-2` | `P10/verify.md` Finding #7, `D-073` | unit | `MEDIA_TEST_DATABASE_URL` points to `db_media` and `ALLOW_LIVE_DB_MEDIA_TESTS` is not `"1"` | `isolated_media_test_database` fixture logic runs | Raises `RuntimeError` refusing to run destructive integration tests against live `db_media` |
| `media#fix2-3` | `P10/verify.md` Finding #7, `D-073` | integration | `MEDIA_TEST_DATABASE_URL` is unset and live `db_media` is running with existing rows | `uv run pytest services/media-storage/tests/integration/` executes | Fixture creates an ephemeral `db_media_test_<pid>_<hex>` DB, sets `MEDIA_TEST_DATABASE_URL` to it for the session, all integration tests pass against the isolated DB, the ephemeral DB is dropped on teardown, and live `db_media` row counts are completely unchanged |
| `media#fix2-4` | `D-010`, `D-073` | integration | Task `1.2-fix2` changes are applied | `make lint` and `python3 .agents/scripts/tests_lock.py check` run | Zero ruff/format/mypy/import-linter errors; all previously locked test files remain unchanged |

## Locked tests changed
None — the 3 existing `services/media-storage/tests/integration/test_*.py` files already read `MEDIA_TEST_DATABASE_URL` and require no edits.
