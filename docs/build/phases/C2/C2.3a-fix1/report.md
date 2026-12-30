# Task Report — C2.3a-fix1

**Task:** `C2.3a-fix1` — Close read UoW before slow LLM/HTTP calls inside `_continue_after_gates` & assert no active tx  
**Phase:** `C2`  
**Base commit:** `6e5f6155448f92acf28cf0c846921177631389d5`  

## Round 1 — FAIL (blocked on locked test assertions)

- **Code status:** All production checks passed (`mypy --strict`: 98 files clean, `lint-imports`: 15/15 kept, contract tests: 43/43 passed, `tests_lock.py check`: 180 locked files unchanged).
- **Task unit tests (`test_short_uow_tx_fix1_unit.py` + `test_short_locks_and_reading_split_unit.py`):** 10 passed, 1 failed (`test_c2_3a_fix1_07_compaction_llm_runs_outside_active_uow`).
- **All unit tests:** 211 passed, 1 failed.
- **Unit + contract coverage:** 254 passed, 1 failed (`85%` total coverage).
- **Ruff check:** 2 `E501` line-length errors in locked test `services/conversation-brain/tests/unit/test_short_uow_tx_fix1_unit.py` (lines 345, 552).
- **Ruff format:** 1 pre-existing file would be reformatted: `services/conversation-brain/tests/unit/test_goal_guided_fix1_unit.py` (unrelated, last touched in `6e5f615`).
- **Integration tests:** Not run (Docker daemon not running at `unix:///var/run/docker.sock`).

### Root Cause of Failure
`services/conversation-brain/tests/unit/test_short_uow_tx_fix1_unit.py:606` asserts:
```python
assert store.states[uid].rolling_summary is not None
```
`ConversationState` has no `rolling_summary` attribute. `CompactionService.maybe_compact` persists `CompactedSummary` rows into `store.compacted_summaries` (via `uow.compacted_summaries.create(summary)`). In Round 1, every assertion before line 606 passed (`llm.generate(context_empathy)` ran outside any open UoW/lock, `turn_completed`, and stdout confirmed `context_compacted compacted_count=17 kept_count=4`).

Because `test_short_uow_tx_fix1_unit.py` is locked in `docs/build/test-lock.json`, modifying it requires user approval and re-locking.

## Round 2 — PASS

- **Tests lock:** `python3 .agents/scripts/tests_lock.py check` — PASS (`OK: 180 locked test file(s) unchanged`).
- **Task unit tests:** `uv run pytest services/conversation-brain/tests/unit/test_short_uow_tx_fix1_unit.py services/conversation-brain/tests/unit/test_short_locks_and_reading_split_unit.py -q` — PASS (`11 passed in 0.72s`).
- **All unit tests:** `uv run pytest services/conversation-brain/tests/unit -q` — PASS (`212 passed in 2.68s`).
- **Contract tests:** `uv run pytest services/conversation-brain/tests/contract -q` — PASS (`43 passed, 1 warning in 1.66s`).
- **Ruff lint:** `uv run ruff check services/conversation-brain/` — PASS (`All checks passed!`).
- **Mypy strict:** `uv run mypy --strict services/conversation-brain/src/` — PASS (`Success: no issues found in 98 source files`).
- **Import linter:** `uv run lint-imports` — PASS (`Contracts: 15 kept, 0 broken.`).
- **Note:** Pre-existing unrelated `ruff format` drift in `services/conversation-brain/tests/unit/test_goal_guided_fix1_unit.py:330` (left untouched per user option 1). Integration/E2E tests not run (Docker daemon not running).

## Quality Review & Fixes Applied
Applied findings #1, #2, #3, #5, #6, #7 (documented #4 as-is in `plan.md`):
- Narrow `TurnChatMessageRepository` and `TurnWorkRepos` protocols in `ports/repositories.py`; removed `cast(BrainUnitOfWork, ...)`.
- Extracted `ShortUoWBuffer` and its 4 facades into `application/short_uow_buffer.py` with `pending_profile_creates: dict[str, BirthProfile]` and consistent `user_id` cache guards.
- Extracted `_merge_and_commit_user_state` with lock-first ordering (`states.get_for_update` before `flush()`).
- Removed eager Phase A1 preloads for `compacted_summaries` and full `chat_messages` history (lazy-loaded only when needed).
- Replaced `assert user is not None ...` with explicit guard return.

## Round 3 (Post-Quality) — PASS
- `python3 .agents/scripts/tests_lock.py check` — PASS (`OK: 180 locked test file(s) unchanged`)
- `uv run ruff check services/conversation-brain/` — PASS (`All checks passed!`)
- `uv run ruff format --check services/conversation-brain/src/` — PASS (`111 files already formatted`)
- `uv run mypy --strict services/conversation-brain/src/` — PASS (`Success: no issues found in 99 source files`)
- `uv run lint-imports` — PASS (`Contracts: 15 kept, 0 broken.`)
- `uv run pytest services/conversation-brain/tests/unit/test_short_uow_tx_fix1_unit.py services/conversation-brain/tests/unit/test_short_locks_and_reading_split_unit.py -q` — PASS (`11 passed in 0.67s`)
- `uv run pytest services/conversation-brain/tests/unit -q` — PASS (`212 passed in 2.69s`)
- `uv run pytest services/conversation-brain/tests/contract -q` — PASS (`43 passed, 1 warning in 1.57s`)
