# Task Report — C2.3b: Opt-in Goal-Guided Responder (`goal_guided`)

## Round 1 — FAIL (locked test bugs + Postgres unreachable)

- **Production code (`services/conversation-brain/src/`):** All checks pass (`ruff check`, `mypy --strict`, `lint-imports` 15/15 kept, `85%` coverage).
- **Contract tests (`test_goal_guided_contract.py`):** PASS (`2 passed`)
- **Regression (`unit/` + `contract/`):** All `196` non-`C2.3b` tests PASS.
- **Unit tests (`test_goal_guided_unit.py`):** `2 failed, 23 passed`
  1. `test_c2_3b_10_city_resolution_runs_outside_db_lock_and_handles_ambiguity`: locked test's `_LockTrackingAstrologyClient.resolve_location` declares `(place_text, country)` instead of `(query, state_hint, trace_id, turn_id)` and uses wrong `LocationResolveResult`/`LocationCandidate` fields (`status="Ambiguous"`, `place_label`).
  2. `test_c2_3b_11_anti_hallucination_rejects_fabricated_slots_and_falls_back`: `GoalGuidedResponder` rejected hallucinated `birth_date` and `birthplace` and fell back cleanly; the deterministic `birth_and_city` node then extracted `display_name="Rohan"` from the real user message `"mera naam Rohan hai"`. The test asserted `profile.display_name == "OldName"`.
- **Integration tests (`test_goal_guided_integration.py`):** `2 errors` — Postgres 18 unreachable at `localhost:5433` (Docker daemon not running). Also has `mypy` errors: `PostgresConfigRepository(session_factory)` instead of `engine`, and `config_store.update(...)` instead of `patch(...)`.
- **Lint/format/mypy on locked test files:** `ruff check` (`55` errors: `41 E501`, `14 F841`), `ruff format --check` (`3` files), `mypy .` (`15` errors in `test_goal_guided_unit.py` & `test_goal_guided_integration.py`). Zero errors in `src/`.
- **Test lock check:** `OK: 175 locked test file(s) unchanged`.

**Status:** `blocked` — waiting for user approval to unlock, fix, format, and re-lock the 3 `C2.3b` test files.

## Round 2 — PASS (unit, contract, lint, format, mypy, import-linter, coverage)

- **Test lock check:** PASS (`OK: 175 locked test file(s) unchanged`)
- **Lint / Format / Type / Import:** `ruff check .` PASS, `ruff format --check .` PASS (`843` files), `mypy .` PASS (`593` files), `lint-imports` PASS (`15` kept, `0` broken)
- **Task tests:** `27 passed` (`test_goal_guided_contract.py` + `test_goal_guided_unit.py`)
- **Full `conversation-brain` unit + contract:** `221 passed`, `85%` total coverage, `90%` domain+application coverage (`goal_guided_responder.py` `96%`, `goal_guided_flow.py` `93%`, `nodes/goal_guided.py` `100%`)
- **Not run:** `test_goal_guided_integration.py` (`C2.3b#16`, `C2.3b#17`) — Postgres 18 unreachable at `localhost:5433`; `C2.3b#18` human check.

## Round 3 (Post-Quality Fix) — PASS (unit, contract, lint, format, mypy, import-linter, coverage)

Applied quality findings:
- **P0 #1:** Changed `goal_guided_responder.py` to read `result_json` (fallback to `structured_output`) instead of `structured_json`, matching `HttpLlmClient.generate()`. Unlocked, updated, and re-locked all 3 `C2.3b` test files to mock `result_json`.
- **P3 #7:** Switched `goal_guided_responder.py` to `shared.logging.get_logger` and emitted `llm_prompt_invoked` before `generate()`.
- **P3 #9:** Updated `services/conversation-brain/README.md` (12 prompt templates, 14 flow nodes, `goal_guided` routing enum).

Results:
- `python3 .agents/scripts/tests_lock.py check` — PASS (`OK: 175 locked test file(s) unchanged`)
- `uv run ruff check .` — PASS
- `uv run ruff format --check .` — PASS (`843 files already formatted`)
- `uv run mypy .` — PASS (`593 source files`)
- `uv run lint-imports` — PASS (`Contracts: 15 kept, 0 broken.`)
- `C2.3b` contract + unit — PASS (`27 passed in 0.79s`)
- Full `conversation-brain` unit + contract — PASS (`221 passed`, `90%` domain+application coverage; `goal_guided_responder.py` `96%`, `goal_guided_flow.py` `93%`, `nodes/goal_guided.py` `100%`)
- `C2.3b` integration (`test_goal_guided_integration.py`) — NOT RUN / ERROR (Postgres 18 unreachable at `localhost:5433`)
- `C2.3b#18` — Human check (optional live-provider smoke test)

Deferred / not done (from `quality-reviewer`):
- P1 #2 (`POST_OVERVIEW` confirmed-profile mutation guard, complete geocoded fields gate for `ready_for_confirm`, `<1900-01-01` / future DOB check)
- P1 #3 (`evaluate_age_guard` `needs_clarification` & `relationship` propagation)
- P2 #4 (align `allowed_buttons_for_goal` IDs with `domain/copy/buttons.py`, attach `interactive` payloads, wire/remove `ready_for_reading`)
- P2 #5 (close read UoW transaction before slow LLM/location calls)
- P2 #6 (pass `known_chart_facts`, `listed_prices`, `allowed_numbers` to `evaluate_draft`)
- P3 #8 (extract `_node_goal_guided` method, reuse ISO-date helper, exclude current `turn_id` from `recent_turns`)

**Status:** `awaiting_commit`

## User Postgres 18 Verification — PASS
- User ran `uv run pytest services/conversation-brain/tests/integration/test_goal_guided_integration.py -v --tb=short` after fixing FK flush ordering (`await session.flush()` after `UserAccountModel` inserts) and adding `and state.active_flow != "goal_guided"` in `process_turn_use_case.py` (preventing fallback turns from scheduling `shadow_trial_logs`). Both tests (`C2.3b#16`, `C2.3b#17`) **PASSED**.
