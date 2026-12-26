# Task 3.2a — Build Report (`conversation-brain` Birth Collection, Family Profiles, Language, Chart Reuse & Compaction)

## Round 1 — FAIL
- **Test-lock check:** PASS (`OK: 108 locked test file(s) unchanged`)
- **Import-linter:** PASS (12 contracts kept, 0 broken)
- **Ruff lint:** FAIL (23 `E501` line-too-long errors)
- **Ruff format:** FAIL (5 files need formatting)
- **Mypy strict:** FAIL (1 error in `process_turn_use_case.py:435`)
- **Unit + contract tests:** FAIL (`1 failed, 68 passed` — `test_3_2a_8_smart_language_switching_and_locking` failed because `"me"` was in `_HINGLISH_MARKERS`)
- **Postgres integration tests:** ERROR / NOT RUN (`localhost:5433` unreachable from sandbox)
- **Coverage (`domain/` + `application/`):** 91%

### Fixes Applied Before Round 2
1. Removed `"me"` from `_HINGLISH_MARKERS` in `domain/language_rules.py`.
2. Annotated `reply: TurnReply | None` in `application/process_turn_use_case.py`.
3. Wrapped all `E501` lines and ran `uv run ruff format` across `services/conversation-brain/src/`.

### Blocked — Locked Test Setup Defect (`3.2a#17`)
- After the fixes above, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, and **77/78** tests in `services/conversation-brain/tests/` pass (including all 69 unit/contract tests and `test_3_2a_16` against real Postgres 18).
- `test_3_2a_17_postgres_language_chart_regen_compaction_and_memory` in locked file `services/conversation-brain/tests/integration/test_birth_profiles_language_compaction_integration.py` fails during its own seed setup (before `ProcessTurnUseCase` runs) with `ForeignKeyViolationError` on `birth_profiles_user_id_fkey`: it adds `UserAccountModel` and child models (`ConversationStateModel`, `BirthProfileModel`, `UserLongTermMemoryModel`, `ChatMessageModel`) in a single `seed_sess.commit()` without calling `await seed_sess.flush()` after `UserAccountModel`. Because our ORM models intentionally omit `relationship()` declarations, SQLAlchemy flushes `birth_profiles` before `user_accounts`.
- Marked `3.2a` as `blocked` and awaiting user approval to add `await seed_sess.flush()` in `test_3_2a_17` and re-lock `test-lock.json`.


## Round 2 — PASS
- **Test-lock check:** PASS (`OK: 108 locked test file(s) unchanged`)
- **Ruff lint & format:** PASS (`All checks passed!`, `574 files already formatted`)
- **Mypy strict:** PASS (`Success: no issues found in 426 source files`)
- **Import-linter:** PASS (`12 kept, 0 broken`)
- **`conversation-brain` unit + contract:** PASS (`69 passed in 0.42s`)
- **`conversation-brain` Postgres integration:** PASS (`9 passed in 3.44s`)
- **Coverage (`domain/` + `application/`):** PASS (`91.93%`, >= 80%)
- **Full workspace regression sweep:** PASS (`418 passed in 45.98s`)

## Quality Review & Post-Quality Verification — PASS
- **Applied findings:** `#3` (catch `OrdersConflictError`/`OrdersTransientError`/`OrdersPermanentError` in `BirthCollectionService`), `#5` (remove silent Jaipur coordinate fallback), `#6` (clear/re-resolve location on read-back birthplace fix), `#7` (persist image-only chart replies to `chat_messages`), `#8` (shared `build_correlation_headers`/`extract_error_code` + deduplicate `HttpOrdersClient._post_settlement`), `#9` (deduplicate `_precautionary_buttons` & chart creation helper, remove unused `self._llm_client`, expose `llm_client` on `BrainContainer`), `#10` (update `services/conversation-brain/README.md`).
- **Deferred to `3.2b`:** `#1` (`HttpLlmClient` alignment to `llm.yaml` `inputs` list / `result_text` & `result_json`), `#2` (split DB lock around long-running HTTP calls), `#4` (`SpendCreditsResult.service_order_id` alignment with `DirectSpendData`).
- **Post-quality `test-runner` verdict:** PASS
  - `python3 .agents/scripts/tests_lock.py check` → `OK: 108 locked test file(s) unchanged`
  - `uv run ruff check .` → `All checks passed!`
  - `uv run ruff format --check .` → `574 files already formatted`
  - `uv run mypy --strict .` → `Success: no issues found in 426 source files`
  - `uv run lint-imports` → `Contracts: 12 kept, 0 broken.`
  - `services/conversation-brain/tests/unit` + `tests/contract` → `69 passed` (`90.11%` coverage on `domain/` + `application/`)
  - `services/conversation-brain/tests/integration` (Postgres 18) → `9 passed`
  - Full non-infra workspace sweep (`libs services tools`) → `418 passed`

## Final Summary
- **Task:** `3.2a` — `conversation-brain` Birth Collection, Family Profiles, Language, Chart Reuse & Compaction
- **Status:** `awaiting_commit`
- **Commit message:** `feat(conversation-brain): implement birth collection, family profiles, language switching, chart reuse, and compaction`
