# Task Report — C3.4-fix1: Fix C3 Verify Gaps

## Round 1 — FAIL

| Check | Command | Result |
|---|---|---|
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 192 locked test file(s) unchanged`) |
| Task unit tests | `uv run pytest services/conversation-brain/tests/unit/test_c3_4_fix1_verify_gaps_unit.py -v` | FAIL (`4 failed, 16 passed in 0.71s`) |
| Unit + contract + coverage | `uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing -q` | FAIL (`5 failed, 382 passed, 1 warning in 6.13s`; coverage `90%`) |
| Ruff lint | `uv run ruff check services/conversation-brain/` | FAIL (`Found 9 errors`) |
| Ruff format | `uv run ruff format --check services/conversation-brain/` | FAIL (`2 files would be reformatted`) |
| Mypy strict | `uv run mypy services/conversation-brain/src/` | PASS (`Success: no issues found in 99 source files`) |
| Import linter | `uv run lint-imports` | PASS (`Contracts: 15 kept, 0 broken.`) |
| Postgres 18 integration tests | `uv run pytest services/conversation-brain/tests/integration/test_c3_2_goal_guided_readback_integration.py services/conversation-brain/tests/integration/test_c3_3_probing_cap_and_trigger_integration.py services/conversation-brain/tests/integration/test_c3_4_topic_lock_and_dead_end_integration.py services/conversation-brain/tests/integration/test_goal_guided_integration.py -v` | NOT RUN / ERROR (`5 errors` — Postgres 18 unreachable on `localhost:5433`) |

### Round 1 Failures
1. `test_c3_4_fix1_05_legacy_probing_not_affected_by_polite_bataiye` (test bug, locked): `evaluate_probing_turn()` has no `language` kwarg and `ProbingDecision` uses `should_stop` (not `ready_for_reading`).
2. `test_c3_4_fix1_08_birthplace_edit_clears_stale_resolved_state` (test bug, locked): `LocationCandidate` has no `country` kwarg (requires `district`) and `LocationResolveResult` uses `match_type="ambiguous"` (not `status="Ambiguous"`).
3. `test_c3_4_fix1_09_ready_for_confirm_without_readback_keeps_require_cta` (code bug): `guardrail_rejected` fell through to `BirthCollectionService`, which does not require `display_name` and emitted `birth.readback.summary` (no `?`).
4. `test_c2_3b_10_city_resolution_outside_db_lock_and_ambiguity` (code regression): `effective_require_cta` gated on `readback_will_fire` rejected the LLM reply when `location_result.match_type == "ambiguous"`.
5. Ruff lint: `RUF001` in `persona_guardrails.py:48`, plus `E501` and 7× `F841` in locked `test_c3_4_fix1_verify_gaps_unit.py`.
6. Ruff format: `goal_guided_responder.py`, `process_turn_use_case.py`.

## Round 2 — FAIL

| Check | Command | Result |
|---|---|---|
| Task unit tests | `uv run pytest services/conversation-brain/tests/unit/test_c3_4_fix1_verify_gaps_unit.py -v` | PASS (`20 passed in 0.68s`) |
| Unit + contract + coverage | `uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing -q` | FAIL (`2 failed, 385 passed, 1 warning`; coverage `90%`) |
| Ruff lint | `uv run ruff check services/conversation-brain/` | PASS (`All checks passed!`) |
| Ruff format | `uv run ruff format --check services/conversation-brain/` | PASS (`183 files already formatted`) |
| Mypy strict | `uv run mypy services/conversation-brain/src/` | PASS (`Success: no issues found in 99 source files`) |
| Import linter | `uv run lint-imports` | PASS (`Contracts: 15 kept, 0 broken.`) |
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 192 locked test file(s) unchanged`) |
| Postgres 18 integration tests | `pg_isready` / `docker ps` | NOT RUN (Postgres 18 unreachable in sandbox) |

### Round 2 Failures
- `test_c3_4_06_teaser_dead_end_rejected_on_input_expecting_goals` (2 parametrized cases): `goal_guided_guardrail_ask_name_fallback` intercepted empty-profile fallback (`missing_slots` had all 4 slots) instead of only when `missing_slots == ("display_name",)`.
  - Fixed by scoping the intercept to `gg_outcome.turn_brief.missing_slots == ("display_name",)`.

## Round 3 — PASS (unit, contract, static & lock gates)

| Check | Command | Result |
|---|---|---|
| Test lock integrity | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 192 locked test file(s) unchanged`) |
| Task unit tests (`C3.4-fix1`) | `uv run pytest services/conversation-brain/tests/unit/test_c3_4_fix1_verify_gaps_unit.py -v` | PASS (`20 passed in 0.72s`) |
| Unit + contract suite & coverage | `uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing -q` | PASS (`387 passed, 1 warning in 6.69s`; coverage `90%`) |
| Ruff lint | `uv run ruff check services/conversation-brain/` | PASS (`All checks passed!`) |
| Ruff format | `uv run ruff format --check services/conversation-brain/` | PASS (`183 files already formatted`) |
| Mypy strict | `uv run mypy services/conversation-brain/src/` | PASS (`Success: no issues found in 99 source files`) |
| Import linter | `uv run lint-imports` | PASS (`Contracts: 15 kept, 0 broken.`) |
| Postgres 18 C3 integration suite (`C3.4-fix1-12`) | `uv run pytest services/conversation-brain/tests/integration/test_c3_2_goal_guided_readback_integration.py services/conversation-brain/tests/integration/test_c3_3_probing_cap_and_trigger_integration.py services/conversation-brain/tests/integration/test_c3_4_topic_lock_and_dead_end_integration.py services/conversation-brain/tests/integration/test_goal_guided_integration.py -v` | NOT RUNNABLE (`5 fixture setup errors` — Postgres 18 unreachable on `localhost:5433`) |

## Quality Review & Post-Quality Verification — PASS

Applied behaviour-preserving cleanups (`#3` extract `will_guided_readback_fire()`, `#4` update `services/conversation-brain/README.md`, `#5` derive `_GOAL_GUIDED_HURRIED_RE` from `_LEGACY_HURRIED_MARKERS`, `#7` remove `commit_state` flag from `_maybe_trigger_goal_guided_reading()`). Deferred behaviour-changing risk items (`#1`, `#2`, `#6`).

| Check | Command | Result |
|---|---|---|
| Task unit tests | `uv run pytest services/conversation-brain/tests/unit/test_c3_4_fix1_verify_gaps_unit.py -v` | PASS (`20 passed in 0.68s`) |
| Unit + contract + coverage | `uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing -q` | PASS (`387 passed, 1 warning in 6.62s`; coverage `90%`) |
| Ruff lint | `uv run ruff check services/conversation-brain/` | PASS (`All checks passed!`) |
| Ruff format | `uv run ruff format --check services/conversation-brain/` | PASS (`183 files already formatted`) |
| Mypy strict | `uv run mypy services/conversation-brain/src/` | PASS (`Success: no issues found in 99 source files`) |
| Import linter | `uv run lint-imports` | PASS (`Contracts: 15 kept, 0 broken.`) |
| Test lock check | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 192 locked test file(s) unchanged`) |
| Postgres 18 integration suite (`C3.4-fix1-12`) | `uv run pytest services/conversation-brain/tests/integration/test_c3_2_goal_guided_readback_integration.py services/conversation-brain/tests/integration/test_c3_3_probing_cap_and_trigger_integration.py services/conversation-brain/tests/integration/test_c3_4_topic_lock_and_dead_end_integration.py services/conversation-brain/tests/integration/test_goal_guided_integration.py -v` | NOT RUN (Postgres 18 unreachable in sandbox) |

## Final Status
- Status: `awaiting_commit`
- Human checks (`C3.4-fix1-13`) and host Postgres 18 integration gate (`C3.4-fix1-12`) remain to be run by the user before closing Phase `C3`.
- Suggested commit message: `fix(conversation-brain): close C3 verify gaps for confirm-with-worry, hurry markers, and guardrails`
