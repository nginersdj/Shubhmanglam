# C3.2 Implementation Plan — Deterministic `goal_guided` birth read-back & `PENDING_CONFIRM` interception

Requirements: `REQ-CONV-034` (`CHG-003`, `D-085`)
Acceptance tests: `CHG-003#3`, `CHG-003#4`, `CHG-003#5`, `CHG-003#6`, `CHG-003#10`, `conversation-brain#33`

## Files to create or change (by layer)

### `domain/`
1. `services/conversation-brain/src/conversation_brain/domain/birth_rules.py`
   - Add `is_birth_confirm_intent(text, interactive_reply=None) -> bool` matching `birth_confirm` button tap and explicit Hinglish/Hindi/English confirm phrases (`confirm`, `haan`, `ha`, `ji`, `yes`, `sahi hai`, `theek hai`, `ok`, `done`, etc. — with word boundaries so phrases like `"nahi"`/`"galat"`/`"fix"` do not false-positive).
   - Add `format_guided_readback_summary(profile: BirthProfile, language: str = "hinglish") -> str` showing `display_name`, `birth_date`, 12h AM/PM time (`%I:%M %p`, appending `(approx)` when `time_accuracy == "Approximate"`), and `resolved_city` / `raw_birthplace` (with `resolved_state` when available). Never exposes `boundary_caution`.
   - Keep existing `format_readback_summary(profile)` **unchanged** for non-`goal_guided` flows (`CHG-003#10`).
2. `services/conversation-brain/src/conversation_brain/domain/copy/templates/birth.json` & `services/conversation-brain/src/conversation_brain/domain/copy/catalog.py`
   - Add `BIRTH_GUIDED_READBACK_SUMMARY` (`birth.guided_readback.summary`) template with `{name}`, `{dob}`, `{time}`, `{place}` placeholders and optional `"buttons"` metadata (`birth_confirm` / `birth_fix` — or reuse existing `birth_readback_buttons(language)`).
   - Add `BIRTH_GUIDED_CONFIRM_WORRY_ACK_FALLBACK` (`birth.guided_confirm.worry_ack_fallback`) warm 1-line Hinglish fallback template used when a worry arrives in `PENDING_CONFIRM` and the LLM errors or fails `evaluate_draft`.
3. `services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py`
   - Keep `is_goal_guided_eligible` focused on stage/gate eligibility; add small pure helper `has_complete_guided_birth_slots(profile: BirthProfile | None) -> bool` checking `display_name`, `birth_date`, `birth_time`, `raw_birthplace`, `latitude is not None`, `longitude is not None`.
   - Add helper `is_substantive_worry_text(text: str) -> bool` (or reuse `detect_topic` / non-empty check) to distinguish a real worry from neutral read-back requests inside `PENDING_CONFIRM`.

### `application/`
4. `services/conversation-brain/src/conversation_brain/application/process_turn_use_case.py`
   - Inside `_node_goal_guided` (right at entry, **before** invoking `GoalGuidedResponder`):
     - When `state.stage == FlowStage.BIRTH_COLLECTION` and `active_profile is not None` and `active_profile.confirmation_status == ProfileConfirmStatus.PENDING_CONFIRM.value`:
       1. **Fix precedence first** (`is_birth_fix_intent(text, interactive_reply)`): flip `PENDING_CONFIRM -> COLLECTING`, reset `readback_count = 0`, persist profile, return deterministic `birth.collect.fix_prompt` (0 `live_agent` LLM calls).
       2. **Confirm precedence next** (`is_birth_confirm_intent(text, interactive_reply)`): run existing birth confirmation handler directly on the same turn (age `<18`/`<12` guards discarding confirmation if `<18`, `astrology-kundli` creation with graceful retry/error fallback on failure, best-effort chart image, `PENDING_CONFIRM -> CONFIRMED -> PROBING`). Do **not** repeat read-back. If no worry is saved in `probing_state_json`, ask what topic/worry to discuss; if a worry is already saved, keep it in `probing_state_json` and transition cleanly without re-asking it.
       3. **Real worry / other message while `PENDING_CONFIRM`:** persist detected worry/topic into `probing_state_json` (if substantive), invoke `GoalGuidedResponder` for a warm 1-line tailored acknowledgement (falling back to `BIRTH_GUIDED_CONFIRM_WORRY_ACK_FALLBACK` on error/guardrail rejection), and **deterministically append** `format_guided_readback_summary(active_profile, user.language)` + **both** `[Confirm]` and `[Fix]` buttons via `birth_readback_buttons(user.language)` (never filtered by LLM `selected_buttons`).
   - After multi-slot extraction & out-of-lock city resolution in `_node_goal_guided`:
     - When `state.stage == FlowStage.BIRTH_COLLECTION` and `has_complete_guided_birth_slots(active_profile)` and `active_profile.confirmation_status != CONFIRMED`:
       - Deterministically set `active_profile.confirmation_status = PENDING_CONFIRM` and `active_profile.readback_count = 1`.
       - Build outbound `TurnReply` with `format_guided_readback_summary(active_profile, user.language)` and **both** `birth_readback_buttons(user.language)` (never filtered down to LLM `selected_buttons`).
     - Keep `active_profile` incomplete check intact so missing time/coords never triggers `PENDING_CONFIRM` or `readback_count = 1`.
5. `services/conversation-brain/src/conversation_brain/application/goal_guided_responder.py`
   - Minimal change (if needed): allow returning a concise warm acknowledgement without mutating `PENDING_CONFIRM` buttons; orchestrator owns attaching the full `[Confirm]`/`[Fix]` pair.

## Contracts, tables and migrations involved
- **None.** Existing `birth_profiles` columns (`display_name`, `birth_date`, `birth_time`, `time_accuracy`, `raw_birthplace`, `resolved_city`, `resolved_state`, `latitude`, `longitude`, `confirmation_status`, `readback_count`, `kundli_id`, `boundary_caution`) and `conversation_states.probing_state_json` already exist.
- No changes to sibling services, OpenAPI YAMLs, or `events.md`.

## Order of work
1. Add `is_birth_confirm_intent` and `format_guided_readback_summary` in `domain/birth_rules.py` (leaving `format_readback_summary` untouched).
2. Add `birth.guided_readback.summary` and `birth.guided_confirm.worry_ack_fallback` templates in `domain/copy/templates/birth.json` and `MessageKey` entries in `domain/copy/catalog.py`.
3. Add `has_complete_guided_birth_slots` (and helper if needed) in `domain/flows/goal_guided_flow.py`.
4. Wire deterministic `PENDING_CONFIRM` interception (fix -> confirm -> worry+ack+read-back) and deterministic completion read-back (`readback_count = 1`, unfiltered button pair) into `_node_goal_guided` in `application/process_turn_use_case.py`.
5. Run locked tests + new `C3.2` unit/integration tests + `ruff` + `mypy`.

## Deliberately not doing
- Changing non-`goal_guided` `auto_confirm_readback_count = 2` or legacy `format_readback_summary`.
- Implementing `C3.3` probing cap (`max_free_probes = 2`) or hurry-triggered `initial_overview` reading.
- Implementing `C3.4` `TurnBrief` topic lock (`active_topic`, `current_step`, `must_ask_for`) or dead-end/CTA reply guardrail.
- Reordering `ChartRequestNode` or changing DB schema / sibling services.

## Open questions
None — all design choices are settled by `CHG-003` and `D-085`.
