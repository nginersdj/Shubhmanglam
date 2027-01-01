# CHG-003: Goal-Guided Orchestrator Control, Reading Trigger & JSON-Driven Buttons

Status: verified
Size: Full
Date: 2026-12-31

## Request
> `/change Implement the fixes documented in BRAIN_RESPONSE_CHANGES.md (with live evidence in CONVERSATION_WALKTHROUGH.md): make goal_guided follow "Orchestrator = Brain, LLM = Warmth" — deterministic confirm/read-back with full button pairs, hard probing cap & reading trigger, topic lock (must_ask_for), dead-end reply guardrails, and JSON-driven interactive buttons.`

User clarifications during scoping:
1. Guided flow only for the new Name + AM/PM + Place read-back and single-step confirm.
2. Rule-based probing cap of max 2 follow-up questions; jump directly to the free reading if the user hurries/sounds irritated/frustrated (e.g., *"pandit ji jldi btayiye"*), replies `"Ji"`/`"yes"`, or already gave a detailed worry.
3. Send tappable consent buttons in all flows, defined directly inside existing message template JSON files, using Hinglish labels (within WhatsApp's 20-char limit).
4. Enforce no-dead-end replies on input-expecting steps (`collect_birth_details`, `confirm_birth_details`, `probe_worry`), leave post-reading chat natural, and never force users to repeat details or worries they already shared.
5. When a user shares a real worry while birth confirmation is still pending, let the LLM write a warm 1-line tailored acknowledgement, then deterministically append the exact birth summary and both `[Confirm]` and `[Fix]` buttons.
6. Defer `ChartRequestNode` reordering; emphasize that impatient/hurried messages like *"pandit ji jldi btayiye"* must bypass further probing and go straight to the free reading explaining the user's question.
7. Ask for 1 next missing item at a time (`must_ask_for`), while still extracting and saving every detail the user shares in one message.

## Why
Live testing (`CONVERSATION_WALKTHROUGH.md`) showed `goal_guided` leaving users stuck in loops and dead ends:
- The welcome consent prompt sends plain text instead of tappable buttons.
- When birth details finish collecting, the bot omits the parsed details and button pair (or lets the LLM drop one button of a pair).
- When birth confirmation is pending, tapping `[Confirm]` or typing `"Confirm"`/`"Haan"` still goes to the LLM, returning dead-end replies instead of advancing; and because `readback_count` stays `0`, fallback repeats the summary.
- After confirmation, the bot re-asks already-shared worries and keeps sending teasers (*"aaiye dekhte hain graho ki sthiti kya kehti hai"*) instead of triggering the free reading—even when the user says `"Ji"` or urges `"pandit ji jldi btayiye"`.

## Today
- `domain/copy/templates/gates.json:82-111` stores button labels only; `domain/copy/buttons.py:22-69` hardcodes button builders and IDs; `domain/copy/catalog.py:165-184` expects flat `dict[str, str | None]` entries (`@lru_cache`).
- `domain/priority_gates.py:125-150,297-303` handles inbound `consent_accept`/`consent_decline`, but `GateDecision` has no `interactive` field and `process_turn_use_case.py:955-963` sends gate replies hardcoded as `message_type="text"`.
- `domain/flows/goal_guided_flow.py:193-197` returns `allowed_buttons = ()` on `collect_birth_details`, so no buttons attach when all slots complete. `process_turn_use_case.py:1550-1563` sets `PENDING_CONFIRM` without setting `profile.readback_count = 1`, and `:1581-1592` filters `birth_readback_buttons()` down to LLM-chosen `selected_buttons`.
- `domain/birth_rules.py:703-717` (`format_readback_summary`) omits `display_name`, uses 24h `%H:%M` (no AM/PM), and ignores `user.language`. `domain/birth_rules.py` has `is_birth_fix_intent` (`:360-373`) but no `is_birth_confirm_intent`.
- `domain/flows/graph_default.py:29-44` runs `GoalGuidedNode` before `BirthAndCityNode`, `ProbingNode`, and `ReadingNode`; `is_goal_guided_eligible` (`goal_guided_flow.py:107-121`) does not exclude `PENDING_CONFIRM` or button taps (`birth_confirm`/`birth_fix`).
- `goal_guided_flow.py:31-37` keeps `PROBING` and `POST_OVERVIEW` in `_ELIGIBLE_STAGES`; `_node_goal_guided` never increments `probing_state_json["probe_count"]` or calls `ReadingOrchestrator.handle_probing_turn` (`application/reading_orchestrator.py:174-239`).
- `TurnBrief` (`goal_guided_flow.py:61-86`) has no `active_topic`, `current_step`, or `must_ask_for`.
- `domain/persona_guardrails.py:48-124` (`evaluate_draft`) does not check for a trailing `?`/clear CTA or block teaser-only dead ends.
- Spec drift: `docs/tech/services/conversation-brain.md:604` still lists `ready_for_reading` in `goal_signal` though code and `test_goal_guided_fix1_unit.py:487-503` removed it; line `:600` mood values differ from `goal_guided_flow.py:39-56`.

## After the change
1. **JSON-driven interactive buttons (all flows for consent, structured metadata in JSON):**
   - Message template JSON entries (`gates.json`, `birth.json`, `payments.json`, `probing.json`) may include an optional `"buttons"` array defining `id`, semantic `meaning` (closed set: `yes`/`no`/`confirm`/`cancel`/`fix`/`lang_*`), and per-language `title` (`hinglish`/`hindi`/`english`).
   - Load-time validation checks unique IDs, allowed `meaning`, non-empty `hinglish` fallback, and WhatsApp limits (max 3 buttons, title 1..20 chars). Existing button IDs remain compatible.
   - `gates.consent.prompt` sends interactive buttons in all flows using Hinglish labels (e.g., `"Haan, sahmat hoon"` / `"Nahi"`, both ≤20 chars) via `GateDecision.interactive`.
2. **Deterministic birth-details read-back with full button pair (`goal_guided` only):**
   - When required slots (`display_name`, `birth_date`, `birth_time`, `birthplace` + coords) are complete, the orchestrator deterministically sets `PENDING_CONFIRM`, sets `readback_count = 1`, and sends a formatted read-back showing Name, DOB, Time (AM/PM clear), and Place with **both** `[Confirm]` and `[Fix]` buttons.
   - Button pairs attached by the orchestrator are never filtered down to an LLM-chosen `selected_buttons` subset.
3. **Deterministic confirmation & button-tap handling in `PENDING_CONFIRM` (`goal_guided` only):**
   - Before invoking `GoalGuidedNode`, handle `birth_confirm` / `birth_fix` button taps and confirm/fix text (`is_birth_confirm_intent` / `is_birth_fix_intent`) when `confirmation_status == PENDING_CONFIRM`.
   - On Confirm: immediately flip `PENDING_CONFIRM -> CONFIRMED -> PROBING` on that same turn via the existing birth confirmation flow (Kundli creation, `<18`/`<12` age guards, best-effort chart image). If no worry is known yet, ask what topic/worry to discuss; if a worry is already captured and detailed/hurried, proceed directly into `PROBING`/reading evaluation without re-asking.
   - On Fix: transition back to editing the requested field without dead-end replies.
   - On real worry shared while `PENDING_CONFIRM`: invoke LLM for a warm 1-line tailored acknowledgement, then deterministically append the exact birth summary + both `[Confirm]` and `[Fix]` buttons.
4. **Hard probing cap & deterministic free-reading trigger (`goal_guided`):**
   - Track `probing_state_json["probe_count"]` deterministically in `PROBING`.
   - Immediately trigger `ReadingOrchestrator.handle_probing_turn` / `ReadingNode` (`initial_overview` / `free_reading.md`) when any of the following holds:
     - `probe_count >= max_free_probes` (default `2`), OR
     - the user expresses hurry, impatience, or irritation/frustration (e.g., *"pandit ji jldi btayiye"*, *"jaldi batao"*, *"time nahi hai"*), OR
     - a worry is already captured and the user gives a short affirmative (`"Ji"`, `"haan"`, `"ok"`) or already provided a detailed worry.
   - Keep `ready_for_reading` removed from `GOAL_GUIDED_OUTPUT_SCHEMA` and `VALID_GOAL_SIGNALS` (and align `docs/tech/services/conversation-brain.md:604`).
5. **Topic lock & no-repeat memory (`TurnBrief`):**
   - Add `active_topic`, `current_step`, and `must_ask_for` to `TurnBrief`, derived deterministically from `detect_topic()`, `state.stage`, and `missing_slots[0]`.
   - Prompt restricts LLM to warmly acknowledging the latest message + asking only for `must_ask_for` (never re-asking already-answered slots or already-shared worries, never switching topics).
   - Multi-slot extraction remains enabled so details volunteered in one message are all saved.
6. **Reply quality guardrail (no dead-end replies):**
   - In `evaluate_draft` / `goal_guided` post-check for input-expecting goals (`collect_birth_details`, `confirm_birth_details`, `probe_worry`): reject teaser-only dead ends (e.g., *"aaiye charcha shuru karte hain"*, *"aaiye dekhte hain graho ki sthiti"* without a reading and without a question) and require a trailing `?` or clear call to action.
   - On failure, fall back to the clean JSON template from `birth.json` / `probing.json` (plus full button pair when in `confirm_birth_details`).
   - `post_overview_chat` remains exempt so closing/reassuring answers do not have to force a question.

## Stays the same
- Older/non-`goal_guided` flows keep existing `auto_confirm_readback_count = 2` behavior and existing `format_readback_summary` output.
- Deterministic safety, money, consent, precautionary, `city_disambiguation`, and `paid_probing` gates remain unchanged.
- `<18`/`<12` age guards (`D-019`), `boundary_caution` privacy, credit/entitlement checks (`D-014`, `D-022`, `D-023`), and `D-056`/`D-057` dedup remain unchanged.
- No changes to sibling services (`messaging-gateway`, `orders-payments`, `astrology-kundli`, `llm`, `voice-speech`, `media-storage`), external API contracts, or DB schema.
- `ready_for_reading` remains absent from the LLM output schema.

## Acceptance criteria
| ID | Given | When | Then |
|----|-------|------|------|
| CHG-003#1 | New user with pending consent (any flow) | First turn triggers consent prompt | Outbound message is `interactive` with Hinglish `[Haan, sahmat hoon]` / `[Nahi]` buttons (≤20 chars) loaded from JSON template; tapping either resolves consent |
| CHG-003#2 | Message template JSON with invalid button metadata | Catalog loads | Fails fast on duplicate `id`, unknown `meaning`, missing `hinglish` title, >3 buttons, or title >20 chars |
| CHG-003#3 | `goal_guided` user collecting birth details | Final missing slot (e.g., `"Delhi"`) completes all required slots | Orchestrator sets `PENDING_CONFIRM`, `readback_count=1`, and sends read-back with Name, DOB, AM/PM Time, Place + **both** `[Confirm]` and `[Fix]` buttons (LLM cannot drop a button) |
| CHG-003#4 | `goal_guided` user in `PENDING_CONFIRM` | User taps `birth_confirm` or types `"Confirm"` / `"Haan"` / `"Ji theek hai"` | Immediately flips `PENDING_CONFIRM -> CONFIRMED -> PROBING` on that same turn without repeating read-back or calling `GoalGuidedNode` |
| CHG-003#5 | `goal_guided` user in `PENDING_CONFIRM` | User taps `birth_fix` or asks to fix a detail | Enters fix handling deterministically without dead-end reply |
| CHG-003#6 | `goal_guided` user in `PENDING_CONFIRM` | User shares a real worry (e.g., *"Meri job ki problem chal rahi hai"*) | Reply has a warm 1-line LLM acknowledgement followed deterministically by the exact birth summary + both `[Confirm]` and `[Fix]` buttons |
| CHG-003#7 | `goal_guided` user in `PROBING` with worry already captured | User sends hurry/impatience/irritation (e.g., *"pandit ji jldi btayiye"*) or `"Ji"`/`"haan"`, or `probe_count >= 2` | Orchestrator directly triggers `initial_overview` free reading explaining the user's question (no further probing question) |
| CHG-003#8 | `goal_guided` user in `collect_birth_details` or `probe_worry` | `TurnBrief` is assembled | Contains `active_topic`, `current_step`, and `must_ask_for` (`missing_slots[0]` or worry); already-answered slots/worry are not re-asked, while multi-slot replies still save all stated details |
| CHG-003#9 | `goal_guided` input-expecting goal | LLM returns a teaser-only dead end or a reply lacking `?`/CTA | Guardrail rejects it and sends the JSON template fallback; `post_overview_chat` is exempt |
| CHG-003#10 | Non-`goal_guided` flow | Birth collection read-back runs | Existing `auto_confirm_readback_count = 2` and legacy read-back format remain unchanged |

## Impact
- **Services and folders:** `services/conversation-brain/` only (`domain/copy/`, `domain/priority_gates.py`, `domain/birth_rules.py`, `domain/probing_rules.py`, `domain/persona_guardrails.py`, `domain/flows/`, `domain/prompts/`, `application/`, and `services/conversation-brain/tests/`).
- **Specs and contracts:** `docs/tech/services/conversation-brain.md` (§6.8, §7.2/§7.3, `REQ-CONV-028`/`030`, new `REQ-CONV-033+`), `docs/tech/DECISIONS.md` (`D-085`). No changes to `docs/tech/contracts/api/*.yaml` or `events.md`.
- **Database or stored data:** None. Existing `birth_profiles.readback_count`, `confirmation_status`, `display_name`, and `conversation_states.probing_state_json` are sufficient.
- **Money, safety, personal data:**
  - Onboarding consent gate (`gates.consent.prompt`) now renders interactive buttons in all flows (`REQ-CONV-008`).
  - Auto-triggering `initial_overview` invokes reading orchestration (entitlement check / welcome credit, Kundli chart, LLM, TTS); existing age guards and entitlement rules are preserved.
  - Read-back continues hiding `boundary_caution`.
- **Approved tests that will have to change (locked in `docs/build/test-lock.json`):**
  - `services/conversation-brain/tests/unit/test_copy_catalog_unit.py` (`test_c2_2_01_message_keys_map_one_to_one_to_json_templates`, `test_c2_2_04_interactive_button_builders_respect_whatsapp_limits`) — JSON entries gain optional `"buttons"` metadata; builders read from JSON.
  - `services/conversation-brain/tests/unit/test_goal_guided_unit.py` (`test_c2_3b_04`, `test_c2_3b_05`, `test_c2_3b_06`, `test_c2_3b_12`) — `TurnBrief` gains topic-lock fields, `PENDING_CONFIRM` confirm/fix and read-back button pair handled deterministically, detour fixture updated for CTA guardrail, disallowed-button behavior updated.
  - `services/conversation-brain/tests/unit/test_goal_guided_fix1_unit.py` (`test_c2_3b_fix1_5`) — deterministic handler owns `PENDING_CONFIRM` full button pair instead of LLM.
  - `services/conversation-brain/tests/integration/test_goal_guided_integration.py` (`test_c2_3b_16`) — detour fixture and read-back/confirm assertions.
  - `services/conversation-brain/tests/unit/test_priority_gates_and_admin_unit.py` (`test_3_1b_9`) — may add consent button assertions.

## Risks and undo
- **Risk:** Aggressive hurry/dead-end regex could misfire on normal replies or trigger readings slightly early. **Mitigation:** Narrow, unit-tested Hinglish/Hindi/English patterns and clear `structlog` reasons on every trigger/fallback.
- **Risk:** Extra LLM call for warm 1-line acknowledgement when a worry arrives during `PENDING_CONFIRM`. **Mitigation:** Fallback to a fixed warm Hinglish 1-line template if LLM times out or fails guardrails, always appending exact read-back + both buttons.
- **Risk:** Consent button label >20 chars rejected by WhatsApp. **Mitigation:** Load-time catalog validation enforces `1 <= len(title) <= 20`.
- **Undo:** Purely within `services/conversation-brain/` with no DB migrations or external contract changes; revert the phase commits to undo cleanly.

## Questions and answers
| Question | Answer | Decision (`D-`) |
|----------|--------|-----------------|
| Scope of new read-back & single-step confirm | Guided flow only | `D-085` |
| Probing cap & reading trigger | Rule-based max 2 probes; direct to reading on hurry/irritation (e.g., *"pandit ji jldi btayiye"*), `"Ji"`/`"yes"`, or detailed worry; keep `ready_for_reading` removed | `D-085` |
| Consent buttons & storage | All flows; inside existing JSON template files; Hinglish labels | `D-085` |
| Dead-end reply guardrail scope | Input-expecting goals only; post-reading chat exempt; never force users to repeat shared info | `D-085` |
| Worry shared during `PENDING_CONFIRM` | LLM warm 1-line ack + deterministic read-back + both buttons | `D-085` |
| `ChartRequestNode` reordering | Deferred; focus on hurry -> direct reading | `D-085` |
| Topic lock / `must_ask_for` | Ask for 1 next missing item; still extract/save all volunteered details | `D-085` |
| Size | Full | `D-085` |

## Out of scope
- Reordering `ChartRequestNode` / `SideTalkNode` ahead of `GoalGuidedNode`.
- Hot-reloading JSON templates/prompts without service restart.
- Changing `auto_confirm_readback_count` or `format_readback_summary` for non-`goal_guided` flows.
- Changes to `services/llm`, `services/messaging-gateway`, DB schema, or `docs/tech/contracts/`.
