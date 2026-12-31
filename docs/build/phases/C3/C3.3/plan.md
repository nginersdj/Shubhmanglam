# C3.3 Plan — Hard probing cap & deterministic free-reading trigger on hurry/affirmative

Requirements: `REQ-CONV-035` (`CHG-003`, `D-085`)
Acceptance tests: `CHG-003#7`, `conversation-brain#34`

## Files to change (by layer)

### 1. Domain layer (`services/conversation-brain/src/conversation_brain/domain/`)
- **`domain/probing_rules.py`**:
  - Expand `_HURRIED_MARKERS` with Hinglish/Hindi/English hurry, impatience, and irritation phrases (e.g., `"jldi"`, `"btayiye"`, `"bataiye"`, `"bata do"`, `"ab bata bhi do"`, `"time nahi"`, `"seedha batao"`, `"please hurry"`, `"hurry up"`).
  - Add pure helpers:
    - `is_hurried_or_irritated(text: str) -> bool`
    - `is_detailed_worry(text: str) -> bool` (reusing the `>= 15` words or `>= 100` chars threshold so `is_hurried_or_detailed(text)` remains `is_hurried_or_irritated(text) or is_detailed_worry(text)`).
    - `is_short_affirmative(text: str) -> bool` (closed normalized set: `"ji"`, `"haan"`, `"ha"`, `"han"`, `"ok"`, `"okay"`, `"yes"`, `"yep"`, `"yup"`, `"bilkul"`, `"ji haan"`, `"haan ji"`, `"theek hai"`, `"thik hai"`, `"sure"`, `"go ahead"`).
    - `GoalGuidedProbingDecision` frozen dataclass (`should_trigger_reading`, `reason`, `updated_state`, `topic`, `worry`).
    - `evaluate_goal_guided_probing_turn(probing_state, *, text, max_free_probes=2) -> GoalGuidedProbingDecision`:
      - Reads `probe_count = int(state.get("probe_count") or 0)`, `existing_worry`, `existing_topic`.
      - Checks `has_existing_worry` (non-empty saved `worry` or non-`"general"` saved `topic`), `detected_topic = detect_topic(text)`, `has_any_worry = has_existing_worry or detected_topic != "general"`.
      - Checks `effective_max = max(0, min(max_free_probes, 3))`.
      - **Checks `probe_count >= effective_max` BEFORE incrementing** so `max_free_probes = 2` allows at most 2 probing questions (`0 -> 1`, `1 -> 2`, then Turn 3 triggers).
      - Trigger rules (`should_trigger_reading=True`):
        1. `probe_count >= effective_max` (`reason="probe_cap_reached"`)
        2. `is_hurried_or_irritated(text)` and (`has_any_worry` or `probe_count >= 1`) (`reason="hurried_or_irritated"`)
        3. `has_existing_worry` and `is_short_affirmative(text)` (`reason="affirmative_with_worry"`)
        4. `is_detailed_worry(text)` (`reason="detailed_worry"`)
      - When not triggering: preserves/updates `topic` and `worry` (if meaningful non-affirmative/non-hurry text) and returns `should_trigger_reading=False` without modifying legacy `evaluate_probing_turn`.

### 2. Application layer (`services/conversation-brain/src/conversation_brain/application/`)
- **`application/reading_orchestrator.py`**:
  - Add optional keyword-only `force_reading: bool = False`, `topic_override: str | None = None`, `worry_override: str | None = None`, and `trigger_reason: str = "probing_completed"` parameters to `handle_probing_turn(...)`.
  - When `force_reading=True`: skip `evaluate_probing_turn` (no extra probe increment, no clobbering existing worry with `"Ji"` or `"pandit ji jldi btayiye"`), reuse the existing non-self `_check_entitlement_and_prompt(...)` branch, transition `PROBING -> GENERATING_READING` via `self._stage_guard`, log `probing_completed` with `reason=trigger_reason`, and return `(None, ReadingExecutionRequest(..., action_type="initial_overview", ...))`.
  - Legacy callers (`force_reading=False`) remain 100% unchanged.
- **`application/process_turn_use_case.py`**:
  - Inside `_node_goal_guided`, immediately after the `C3.2` `PENDING_CONFIRM` interception:
    - When `state.stage == FlowStage.PROBING` and `active_profile is not None` and `profile_is_confirmed`:
      - Run `evaluate_goal_guided_probing_turn(state.probing_state_json, text=text, max_free_probes=max_free_probes)`.
      - Persist `decision.updated_state` on `state.probing_state_json`.
      - If `decision.should_trigger_reading`:
        - Call `self._reading_orchestrator.handle_probing_turn(..., force_reading=True, topic_override=decision.topic, worry_override=decision.worry, trigger_reason=decision.reason)`.
        - Set `outcome_box["reply"]` and `outcome_box["reading_req"]`, set `outcome_box["handled_by_goal_guided"] = True`, and return `NodeResult(outcome=NodeOutcome.HANDLED, detail=f"goal_guided_reading_trigger:{decision.reason}")`.
      - Otherwise (still probing):
        - Run `self._goal_guided_responder.respond(...)` as before; when returning a probing reply (not fallback), deterministically increment `probing_state_json["probe_count"]` by 1 and save any extracted `worry`/`topic`. (If `GoalGuidedResponder` falls back to `_node_probing`, `_node_probing` handles incrementing so there is no double-increment.)

### 3. Tests (`services/conversation-brain/tests/`)
- Unit tests: `services/conversation-brain/tests/unit/test_c3_3_goal_guided_probing_cap_unit.py` (`C3.3-01`..`C3.3-09`).
- Integration tests: `services/conversation-brain/tests/integration/test_c3_3_goal_guided_probing_cap_integration.py` (`C3.3-10`).

## Contracts, tables, and migrations
- **DB migrations:** None (reuses existing `conversation_states.probing_state_json["probe_count"]`).
- **External API contracts / events:** None.
- **Sibling services:** None.
- **LLM schema:** `ready_for_reading` stays absent from `GOAL_GUIDED_OUTPUT_SCHEMA` and `VALID_GOAL_SIGNALS`.

## Order of work
1. Write & lock `C3.3` unit and integration tests (confirming failures are missing behaviour).
2. Implement `domain/probing_rules.py` helpers (`is_hurried_or_irritated`, `is_detailed_worry`, `is_short_affirmative`, `GoalGuidedProbingDecision`, `evaluate_goal_guided_probing_turn`).
3. Extend `ReadingOrchestrator.handle_probing_turn` with optional `force_reading` path.
4. Wire deterministic `PROBING` cap & reading trigger in `process_turn_use_case.py` (`_node_goal_guided`).
5. Run test loop via `test-runner`, then `quality-reviewer`.

## Open questions
None.

## Deliberately not doing
- Changing legacy `evaluate_probing_turn` behavior (`max_free_probes` semantics for non-`goal_guided` flows stay identical).
- Adding `ready_for_reading` back to `GOAL_GUIDED_OUTPUT_SCHEMA` or `VALID_GOAL_SIGNALS`.
- Implementing `C3.4` (`TurnBrief` topic lock `active_topic`/`current_step`/`must_ask_for` and dead-end/CTA guardrail).
- Reordering `ChartRequestNode` ahead of `GoalGuidedNode`.
