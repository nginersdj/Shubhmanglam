# Implementation Plan — C2.3b-fix1

**Task:** `C2.3b-fix1` — Fix `goal_guided` confirmed-profile guard, geocoding gate, age clarify, buttons, guardrails & `recent_turns`
**Depends on:** `C2.4`
**Folders:** `services/conversation-brain/`

## Changes

1. **`domain/flows/goal_guided_flow.py`**
   - Remove `"ready_for_reading"` from `VALID_GOAL_SIGNALS` so unsupported signals cannot silently no-op.
   - Align `allowed_buttons_for_goal`:
     - `"confirm_birth_details"` → `("birth_confirm", "birth_fix")` (matching `domain/copy/buttons.py`).
     - `"post_overview_chat"` → `()` (remove uncatalogued `show_chart`/`ask_deep_question`).

2. **`domain/prompts/schemas.py`** (where `GOAL_GUIDED_OUTPUT_SCHEMA` is defined)
   - Remove `"ready_for_reading"` from `goal_signal` enum to match `VALID_GOAL_SIGNALS`.

3. **`application/goal_guided_responder.py`**
   - Exclude `m.turn_id == item.turn_id` when constructing `recent_turns` from `history` (prevents duplicating the current user message).
   - Extract `known_chart_facts` (from `state.fetched_chart_context_json` / `profile`), `listed_prices` (optional/default empty if no catalog port injected), and `allowed_numbers` (extracted from `text` + chart facts + prices) and pass all three to `evaluate_draft(...)`.
   - Handle `age_result.needs_clarification`: return `GoalGuidedOutcome(status="age_clarification", reply_text=age_result.reply_text or render_reply(MessageKey.BIRTH_AGE_CLARIFY_CHILD, user.language).text, is_under_12=age_result.is_under_12, turn_brief=brief)` (discarding the LLM draft).
   - When `resolve_location` raises an exception or returns `match_type in ("not_found", "boundary_review")`, return `GoalGuidedOutcome(status="fallback", fallback_reason="location_unresolved", turn_brief=brief)` so the turn falls back to deterministic `birth_and_city`.

4. **`application/process_turn_use_case.py` (`_node_goal_guided`)**
   - Guard `POST_OVERVIEW` confirmed-profile mutations: if `active_profile is not None and active_profile.confirmation_status == ProfileConfirmStatus.CONFIRMED.value` and `slot_fields` contains any birth-mutating key (`birth_date`, `birth_time`, `raw_birthplace`, `display_name`), do **not** overwrite `active_profile`; return `NodeResult(outcome=NodeOutcome.CONTINUE)` to hand off to the deterministic post-confirm edit flow (`D-022`).
   - Handle `gg_outcome.status == "age_clarification"` by returning `TurnReply(text=gg_outcome.reply_text or "")` with `handled_by_goal_guided=True`.
   - Gate `PENDING_CONFIRM` on complete required fields (`birth_date`, `birth_time`, `raw_birthplace`, `latitude`, `longitude` all non-null).
   - When `gg_outcome.selected_buttons` is non-empty, filter `birth_readback_buttons(user.language)` to the selected IDs and attach `interactive=wrap_interactive_buttons(gg_outcome.reply_text or "", matched)` on `TurnReply`.

5. **Tests**
   - Unlock, extend, and re-lock `services/conversation-brain/tests/unit/test_goal_guided_unit.py` with cases `C2.3b-fix1#1`–`#9` (updating any old test fixture that referenced `confirm_birth_yes`/`confirm_birth_edit` or `ready_for_reading`).
   - Run `pytest` on `test_goal_guided_unit.py`, `test_goal_guided_contract.py`, `make lint`, and `tests_lock.py check`.

## Risks & Rollback
- Purely scoped to opt-in `goal_guided` flow; `legacy`, `conv_v2`, and `agent_trial` are untouched.
- No schema migrations, no new dependencies, no cross-service contract changes.
