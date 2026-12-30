# Task Report — C2.3b-fix1

**Status:** `awaiting_commit` (round 1)
**Task:** Fix `goal_guided` confirmed-profile guard, geocoding gate, age clarify, buttons, guardrails & `recent_turns`
**Suggested commit message:** `fix(conversation-brain): address C2.3b goal_guided verification findings`

## Summary of Changes
1. **`domain/flows/goal_guided_flow.py`**
   - Removed unwired `"ready_for_reading"` from `VALID_GOAL_SIGNALS`.
   - Aligned `allowed_buttons_for_goal("confirm_birth_details")` to `("birth_confirm", "birth_fix")` (matching `domain/copy/buttons.py`) and cleared `post_overview_chat` (`()`).
2. **`domain/prompts/schemas.py` & `domain/prompts/templates/goal_guided_responder.md`**
   - Removed `"ready_for_reading"` from `GOAL_GUIDED_OUTPUT_SCHEMA` and template instructions.
3. **`application/goal_guided_responder.py`**
   - Excluded current `item.turn_id` from `TurnBrief.recent_turns` so the inbound message is not duplicated.
   - Extracted `known_chart_facts`, `listed_prices`, and `allowed_numbers` and passed them to `evaluate_draft`.
   - Handled `age_result.needs_clarification` deterministically with `MessageKey.BIRTH_AGE_CLARIFY_CHILD` (discarding the LLM draft).
   - Returned `status="fallback", fallback_reason="location_unresolved"` when `resolve_location` raises or returns `not_found` / `boundary_review`.
4. **`application/process_turn_use_case.py`**
   - Handled `gg_outcome.status == "age_clarification"`.
   - Guarded `POST_OVERVIEW` confirmed-profile birth-field mutations so they hand off to the deterministic post-confirm edit flow (`D-022`).
   - Gated `PENDING_CONFIRM` transition on non-null `birth_date`, `birth_time`, `raw_birthplace`, `latitude`, and `longitude`.
   - Attached `interactive=wrap_interactive_buttons(...)` from `birth_readback_buttons(user.language)` when `gg_outcome.selected_buttons` is non-empty.
5. **Tests**
   - Added and locked `services/conversation-brain/tests/unit/test_goal_guided_fix1_unit.py` covering `C2.3b-fix1#1`–`#8`.

## Verification
- `uv run pytest services/conversation-brain/tests/unit/test_goal_guided_fix1_unit.py services/conversation-brain/tests/unit/test_goal_guided_unit.py services/conversation-brain/tests/contract/test_goal_guided_contract.py -q` — **37 passed in 0.84s**
- `python3 .agents/scripts/tests_lock.py lock services/conversation-brain/tests/unit/test_goal_guided_fix1_unit.py` — **locked 1 file(s)**
- `uv run ruff check services/conversation-brain` — **All checks passed!**
- `uv run mypy services/conversation-brain` — **Success: no issues found in 153 source files**

## Not Run
- Postgres 18 integration tests (`services/conversation-brain/tests/integration/`) — Postgres unavailable in this environment.
