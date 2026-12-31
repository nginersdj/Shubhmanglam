# Phase C3: CHG-003 — Goal-Guided Orchestrator Control, Reading Trigger & JSON-Driven Buttons

## Scope
Implement `CHG-003` (`D-085`, `REQ-CONV-033`–`036`) strictly inside `services/conversation-brain/`:
1. **`C3.1`** — JSON-driven interactive button metadata inside `domain/copy/templates/*.json` with load-time validation, plus Hinglish `consent_accept`/`consent_decline` buttons across all flows via `GateDecision.interactive`.
2. **`C3.2`** — Deterministic `goal_guided` birth read-back (Name, DOB, 12h AM/PM time, Place + full `[Confirm]`/`[Fix]` pair, `readback_count = 1`, never filtered by LLM `selected_buttons`) and deterministic `PENDING_CONFIRM` interception (same-turn `CONFIRMED -> PROBING`; real worry gets a warm 1-line LLM ack + persisted worry + exact read-back + both buttons). Non-`goal_guided` flows unchanged.
3. **`C3.3`** — Hard probing cap (`max_free_probes = 2`) and deterministic `initial_overview` reading trigger on hurry/irritation (e.g., *"pandit ji jldi btayiye"*), short affirmative (`"Ji"`/`"haan"`) with worry captured, or detailed worry (`is_hurried_or_detailed()`).
4. **`C3.4`** — Topic lock (`active_topic`, `current_step`, `must_ask_for` in `TurnBrief`; ask 1 next missing item, keep multi-slot extraction, never re-ask answered slots/worry) and dead-end/CTA reply guardrail on input-expecting goals (`post_overview_chat` exempt) with `domain/copy/` fallback.

## Done criteria
- All 4 tasks (`C3.1` → `C3.2` → `C3.3` → `C3.4`) reach `done` with updated locked tests passing.
- `CHG-003#1`–`CHG-003#10` and `conversation-brain#32`–`35` pass with test doubles.
- `phase-verifier` verifies Phase `C3` end to end and `CHG-003/change.md` reaches `Status: verified`.

## Out of scope
- Reordering `ChartRequestNode` / `SideTalkNode` ahead of `GoalGuidedNode`.
- Hot-reloading JSON templates/prompts without service restart.
- Changing non-`goal_guided` `auto_confirm_readback_count` or legacy read-back format.
- Changes to sibling services, external API contracts, or DB schema.
