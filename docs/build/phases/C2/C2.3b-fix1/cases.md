# Test Cases — C2.3b-fix1: Fix `goal_guided` Verification Findings (#1–#6)

**Task:** `C2.3b-fix1` — Fix `goal_guided` confirmed-profile guard, geocoding gate, age clarify, buttons, guardrails & `recent_turns`
**Requirements:** `REQ-CONV-030`
**Acceptance Tests:** `CHG-002#5`, `conversation-brain#29`
**Decisions:** `D-019`, `D-022`, `D-063`, `D-082`, `D-083`
**Specs:**
- `docs/build/phases/C2/verify.md` (Findings #1–#6 & Unapproved Choices)
- `docs/tech/services/conversation-brain.md` §6.8
- `docs/build/changes/CHG-002/change.md` (`CHG-002#5`, *Stays the same*)

---

## Cases

| Case | Source | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `C2.3b-fix1#1` | `verify.md` Finding #1, `D-022`, `CHG-002#5` | unit | User routed to `goal_guided` in `POST_OVERVIEW` with an already-`CONFIRMED` `BirthProfile` (`birth_date="1995-04-12"`, `birth_time="08:30:00"`, `raw_birthplace="Jaipur"`) | LLM returns `extracted_slots={"birth_date": "1996-05-10"}` grounded in user text | Existing confirmed `BirthProfile` fields are **not** overwritten; turn routes to the deterministic post-confirm edit flow (`D-022`) instead |
| `C2.3b-fix1#2` | `verify.md` Finding #2, `D-063`, `D-083`, `CHG-002#5` | unit | User routed to `goal_guided` in `COLLECT_BIRTH_DETAILS` with missing `birth_time` or null `latitude`/`longitude` | LLM returns `goal_signal="ready_for_confirm"` | Profile `confirmation_status` does **not** transition to `PENDING_CONFIRM`; remains unconfirmed / requests missing details |
| `C2.3b-fix1#3` | `verify.md` Finding #2, `D-063`, `D-083`, `CHG-002#5` | unit | User routed to `goal_guided` submits a birthplace in `extracted_slots` | `location_resolver.resolve_location` returns `not_found`, `boundary_review`, or raises an exception | LLM draft is discarded and turn falls back cleanly to deterministic `birth_and_city` flow (with no `PENDING_CONFIRM` transition) |
| `C2.3b-fix1#4` | `verify.md` Finding #3, `D-019`, `D-083`, `CHG-002#5` | unit | User routed to `goal_guided` with no child relationship context | LLM extracts `birth_date` making the person `< 10` years old (`evaluate_age_guard(...).needs_clarification == True`) | LLM draft is discarded and turn replies deterministically with `MessageKey.BIRTH_AGE_CLARIFY_CHILD` (`domain/copy/`) |
| `C2.3b-fix1#5` | `verify.md` Finding #4, `domain/copy/buttons.py`, `CHG-002#5` | unit | User routed to `goal_guided` in `confirm_birth_details` / `collect_birth_details` | `TurnBrief.allowed_buttons` is populated and LLM returns a valid button ID from `domain/copy/buttons.py` (e.g., `birth_confirm`, `birth_fix`) | Button IDs match `domain/copy/buttons.py` catalog (no invented IDs like `confirm_birth_yes`/`confirm_birth_edit`/`show_chart`/`ask_deep_question`), and `TurnReply.interactive` carries the built button payload when `selected_buttons` is non-empty |
| `C2.3b-fix1#6` | `verify.md` Finding #5, `CHG-002#5`, `conversation-brain#29` | unit | User routed to `goal_guided` with active profile / `fetched_chart_context_json`, optional catalog prices, and numbers in user text | `GoalGuidedResponder` runs `evaluate_draft` | `evaluate_draft` receives `known_chart_facts`, `listed_prices`, and `allowed_numbers` (built from user text + chart facts + prices), so ungrounded prices/numbers fail the guard |
| `C2.3b-fix1#7` | `verify.md` Finding #6, `CHG-002#5` | unit | Inbound `ChatMessage` for the current `item.turn_id` is already persisted before `_node_goal_guided` loads history | `TurnBrief.recent_turns` is built from `uow.chat_messages.list_for_user(user.user_id)` | The current inbound message (`m.turn_id == item.turn_id`) is excluded from `recent_turns` so it is not duplicated alongside the `user` prompt |
| `C2.3b-fix1#8` | `verify.md` Unapproved Choices, `CHG-002#5` | unit | `GOAL_GUIDED_OUTPUT_SCHEMA` and `VALID_GOAL_SIGNALS` | Schema/signal validation runs for `goal_signal` | `ready_for_reading` is either removed from the accepted schema/signals (so it cannot silently no-op) or cleanly handled in `_node_goal_guided` |
| `C2.3b-fix1#9` | `CHG-002` *Stays the same* | unit | Existing `goal_guided` unit & contract tests (`C2.3b#1`–`C2.3b#15`) and `legacy`/`conv_v2`/`agent_trial` regression checks | Run `uv run pytest services/conversation-brain/tests/unit/test_goal_guided_unit.py services/conversation-brain/tests/contract/test_goal_guided_contract.py` | All pass with no regressions |

---

## Locked Tests Affected

- No existing assertions are loosened. Any updates to `services/conversation-brain/tests/unit/test_goal_guided_unit.py` (if button IDs or `ready_for_reading` expectations change) will be shown explicitly before unlocking.
