# Task 3.2b — Test & Build Report

## Round 1 — FAIL

- **Test lock check:** PASS (`OK: 112 locked test file(s) unchanged`)
- **Mypy strict:** PASS (`Success: no issues found in 437 source files`)
- **Import-linter:** PASS (`Contracts: 12 kept, 0 broken.`)
- **Unit & contract (`conversation-brain`):** 82 passed, 1 failed (`test_3_2b_2_followup_cap_unlimited_new_topic_and_repeat_cache` subcase `(c)` — `"update"` matched substring `"date"` in `birth_rules.is_post_confirm_edit_request`). Coverage: 90% on `domain/` + `application/`.
- **Ruff lint & format:** 8 `E501` line-length errors, 3 files needing formatting.
- **Postgres integration (`services/conversation-brain/tests/integration`):** ERROR / NOT RUNNABLE in sandbox (`127.0.0.1:5433` / Docker socket unreachable).

## Round 2 — FAIL (Blocked on Locked Test Fix)

- **Test lock check:** PASS (`112` locked test file(s) unchanged)
- **Ruff check / format / Mypy strict / Import-linter:** PASS
- **Unit & contract (`conversation-brain`):** PASS (`83 passed`, `90%` coverage on `domain/` + `application/`)
- **Postgres 18 integration (`services/conversation-brain/tests/integration`):** 9 passed, 2 failed:
  1. `test_3_2a_17_postgres_language_chart_regen_compaction_and_memory` (code bug): `pending_precautionary_json` intercepted `is_chart_request(text)`. Fixed in `process_turn_use_case.py` by routing confirmed-profile chart requests before `AWAITING_PRECAUTIONARY_CONFIRM`.
  2. `test_3_2b_16_pg_part1_failures_outbox_and_suppress_delivery` (locked test bug): `_seed_db_user()` hardcodes `channel_user_id="919876543210"` across 5 seeded users in the same test run, violating Postgres unique constraint `uq_user_accounts_channel_user`. Requires user approval to update locked test file `test_probing_reading_and_hold_lifecycle_integration.py` and re-lock.

## Round 3 — PASS

- **Test lock check:** PASS (`OK: 112 locked test file(s) unchanged`)
- **Ruff lint / format / Mypy strict / Import-linter:** PASS
- **`conversation-brain` unit + contract + coverage:** PASS (`83 passed`, `90%` coverage on `domain/` + `application/`)
- **`conversation-brain` Postgres 18 integration:** PASS (`11 passed`, including `3.2b#15`, `3.2b#16`, and `3.2a#17`)
- **Monorepo non-DB unit + contract regression:** PASS (`296 passed`)

## Quality Review & Post-Quality Verification — PASS

- Applied findings `#2` (reject blank LLM `result_text` before commit), `#3` (critical alert on permanent immediate hold settlement failure + `except Exception`), `#4` (reset stage on missing-client guard), `#5` (guard `finally:` clear with `active_hold_id == hold_id`), `#7` (shared `precautionary_buttons()` and `parse_precautionary_choice()` in `domain/probing_rules.py`), `#8` (shared `_summarize_and_persist(...)` in `compaction_service.py` using `Sequence[ChatMessage]`), and `#10` (`services/conversation-brain/README.md` updated).
- Deferred `#1` (`message_type="audio"` → TTS wiring) to Task `3.2c`.
- Skipped `#6` / `#9` (splitting `reading_orchestrator.py` / `astrology_client.py`) to avoid churn ahead of `3.2c`.
- **Verification (Round 4 + mypy fix):**
  - `uv run ruff check .` — PASS
  - `uv run ruff format --check .` — PASS (`588 files already formatted`)
  - `uv run mypy .` — PASS (`Success: no issues found in 437 source files`)
  - `uv run lint-imports` — PASS (`Contracts: 12 kept, 0 broken.`)
  - `python3 .agents/scripts/tests_lock.py check` — PASS (`OK: 112 locked test file(s) unchanged`)
  - `uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract --cov=...` — PASS (`83 passed`, `90%` coverage on `domain/` + `application/`)
  - `uv run pytest services/conversation-brain/tests/integration -v` — PASS (`11 passed` against Postgres 18 on `127.0.0.1:5433`)
  - Monorepo non-DB unit & contract regression — PASS (`296 passed`)
