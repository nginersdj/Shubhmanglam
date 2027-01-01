# C3.4 Implementation Plan — Topic lock (`must_ask_for`), no-repeat memory & dead-end reply guardrail

Requirements: `REQ-CONV-036` (`CHG-003`, `D-085`)
Cases: [cases.md](file:///media/jaindev/Extreme%20SSD4/PROJECTS/shubhmanglam-start/docs/build/phases/C3/C3.4/cases.md) (`CHG-003#8`, `CHG-003#9`, `conversation-brain#35`)
Scope folder: `services/conversation-brain/` only.

## Files to change (by architecture layer)

### Domain layer
1. `services/conversation-brain/src/conversation_brain/domain/flows/goal_guided_flow.py`
   - Extend `TurnBrief` (frozen dataclass) with:
     - `active_topic: str = "general"`
     - `current_step: str = ""` (matches `current_goal` in `build_turn_brief`)
     - `must_ask_for: str | None = None`
   - Include `active_topic`, `current_step`, and `must_ask_for` in `TurnBrief.to_payload()`.
   - Add pure helpers:
     - `resolve_active_topic(*, state: ConversationState, text: str) -> str`: returns saved non-empty `probing_state_json["topic"]` (when not `"general"`), else `detect_topic(text)` (from `domain/probing_rules.py`), else `"general"`.
     - `compute_must_ask_for(*, current_goal: str, missing_slots: tuple[str, ...], collected_slots: dict[str, Any]) -> str | None`:
       - `collect_birth_details` → `missing_slots[0]` if present else `None`
       - `confirm_birth_details` → `"confirm_birth_details"`
       - `probe_worry` → `"worry"` if no saved worry/topic in `collected_slots` else `None`
       - `post_overview_chat` → `None`
   - Update `collect_known_slots(...)` to also include saved `probing_state_json["topic"]` (if non-empty and not `"general"`).
   - Update `build_turn_brief(...)` to populate `active_topic`, `current_step=current_goal`, and `must_ask_for`.
   - Keep `compute_missing_slots` consistent with `must_ask_for` (`collect_birth_details` returns ordered missing slots; `probe_worry` returns `()` once worry is saved).

2. `services/conversation-brain/src/conversation_brain/domain/persona_guardrails.py`
   - Define `INPUT_EXPECTING_GOALS = frozenset({"collect_birth_details", "confirm_birth_details", "probe_worry"})`.
   - Add narrow Hinglish/Hindi/English regexes:
     - `_TEASER_DEAD_END_RE` catching teaser-only dead ends (e.g., `aaiye charcha shuru karte hain`, `aaiye dekhte hain graho ki sthiti`, `chaliye dekhte hain kundli kya kehti hai`) when no reading is being delivered.
     - `_CTA_PHRASE_RE` matching clear call-to-action phrases (`batayein`, `bataiye`, `batao`, `bata dijiye`, `likh dijiye`, `share karein`, `tap karein`, `click karein`, `confirm karein`, `choose karein`, `chunein`, `tell me`, `please share`, `let me know`, `tap`, `confirm`).
   - Add optional keyword-only parameters to `evaluate_draft(...)` (backwards-compatible defaults so existing callers and non-`goal_guided` flows are unaffected):
     - `current_goal: str | None = None`
     - `require_cta: bool = True`
   - When `current_goal in INPUT_EXPECTING_GOALS` (and NOT `post_overview_chat`):
     - If `text` is empty or matches `_TEASER_DEAD_END_RE` without a trailing question/reading → append `"teaser_dead_end"`.
     - If `require_cta` is `True` and `text` does not contain `?` and does not match `_CTA_PHRASE_RE` → append `"missing_question_or_cta"`.
   - When `current_goal is None` or `current_goal == "post_overview_chat"`, skip both checks so `legacy` flows and closing/reassuring post-reading answers remain unaffected.

3. `services/conversation-brain/src/conversation_brain/domain/prompts/templates/goal_guided_responder.md`
   - Document the new `TurnBrief` fields (`active_topic`, `current_step`, `must_ask_for`).
   - Tighten rules to enforce:
     - Ask ONLY for `must_ask_for` (1 next missing item at a time).
     - Keep multi-slot extraction enabled (extract every detail explicitly stated in the latest message).
     - Never re-ask already-answered slots in `collected_slots` or an already-shared worry, and never switch away from `active_topic`.
     - On `collect_birth_details`, `confirm_birth_details`, and `probe_worry`, avoid teaser-only dead ends and end with a clear `?` or imperative CTA. On `post_overview_chat`, natural closing replies without `?` are allowed.

### Application layer
4. `services/conversation-brain/src/conversation_brain/application/goal_guided_responder.py`
   - Pass `current_goal=brief.current_goal` (and optional `require_cta: bool = True` forwarded from `respond(...)`) into `evaluate_draft(...)`.
   - Preserve existing `goal_guided_guardrail_rejected` structured warning log with `flags=list(guardrail.flags)` and `fallback_reason="guardrail_rejected"` so rejections emit the exact reason while preserving already-saved slots.

5. `services/conversation-brain/src/conversation_brain/application/process_turn_use_case.py`
   - In `_handle_goal_guided_pending_confirm` (the worry-ack call where the orchestrator itself deterministically appends `format_guided_readback_summary` + `[Confirm]`/`[Fix]` buttons right after `ack_line`), pass `require_cta=False` to `self._goal_guided_responder.respond(...)` so a warm 1-line ack isn't needlessly discarded just because the CTA/buttons are appended deterministically below it.
   - `_node_goal_guided` fallback already logs `goal_guided_fallback_to_deterministic` and returns `NodeOutcome.CONTINUE`, allowing `BirthAndCityNode` / `ProbingNode` to render the clean `domain/copy/` JSON template fallback (`birth.json` / `probing.json`) while keeping already-saved slots intact.

### Tests (written in Step 2 after approval, before implementation)
- `services/conversation-brain/tests/unit/test_c3_4_topic_lock_and_guardrail_unit.py` (`C3.4-01`–`C3.4-10`)
- `services/conversation-brain/tests/integration/test_c3_4_topic_lock_and_guardrail_integration.py` (`C3.4-11`)

## Contracts, tables and migrations
- **None.** No OpenAPI YAML, `events.md`, or DB schema/migration changes.

## Order of work
1. Approve `cases.md` + `plan.md`.
2. In a new chat, run `test-design` Step 2 to write & lock `test_c3_4_topic_lock_and_guardrail_unit.py` and `test_c3_4_topic_lock_and_guardrail_integration.py`.
3. In a new chat, run `build-phase` to implement in order: `goal_guided_flow.py` → `persona_guardrails.py` → `goal_guided_responder.md` → `goal_guided_responder.py` → `process_turn_use_case.py`.
4. Run bounded `test-runner` loop + `quality-reviewer`.

## Locked tests
- No locked tests are expected to change (`test_goal_guided_unit.py` `test_c2_3b_04`/`06`/`12` and `test_goal_guided_integration.py` `test_c2_3b_16` are compatible). If any locked test unexpectedly fails during verification, stop and ask before unlocking.

## Open questions
- None.

## Deliberately not doing
- No changes to non-`goal_guided` flows, sibling services, DB schema, or API contracts.
- No `ChartRequestNode` / `SideTalkNode` reordering.
- No hot-reloading of prompts or JSON templates.
- No removal of multi-slot extraction.
