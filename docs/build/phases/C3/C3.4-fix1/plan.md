# Implementation Plan — C3.4-fix1: Fix C3 Verify Gaps

Task: `C3.4-fix1` (Phase `C3`, `CHG-003`, `D-085`)
Scope folder: `services/conversation-brain/` only.

## Files to change (by architecture layer)

### 1. Domain layer (`services/conversation-brain/src/conversation_brain/domain/`)
- **`domain/probing_rules.py`** (MEDIUM — `_HURRIED_MARKERS` false positive & legacy leak):
  - Separate legacy hurry/irritation markers (keep `evaluate_probing_turn()` / `is_hurried_or_detailed()` strictly unaffected by `goal_guided`-specific additions).
  - Tighten `is_hurried_or_irritated()` to use word-boundary regex / impatience framing so polite requests like `"Mere career ke baare mein bataiye"` or `"Shadi ke baare mein bata do"` return `False`, while genuine urgency/impatience (`"jaldi"`, `"jldi"`, `"turant"`, `"urgent"`, `"abhi batao"`, `"seedha batao"`, `"bata bhi do"`, `"time nahi"`, `"fatafat"`, `"quickly"`, `"right now"`, `"hurry"`, `"immediately"`, `"fast"`) returns `True`.
- **`domain/flows/goal_guided_flow.py`** (LOW — `TurnBrief` topic vs worry alignment):
  - Align `compute_must_ask_for()` with `compute_missing_slots()`: in `probe_worry`, return `"worry"` whenever `worry` is empty even if `topic` is set.
- **`domain/persona_guardrails.py`** (LOW — teaser/CTA guardrail coverage):
  - Add Devanagari Hindi and English teaser dead-end phrases to `_TEASER_DEAD_END_RE`.
  - Tighten `_CTA_PHRASE_RE` so bare `"tap"`/`"confirm"` tokens without a phrase/question do not suppress the missing-CTA check.
- **`domain/copy/templates/birth.json`** (MEDIUM — confirm-with-worry dead end):
  - Replace the teaser-only copy in `birth.guided_confirm.confirmed_with_worry` with a clear question/CTA ending in `?` (used only when confirmation succeeds with a worry that does not immediately trigger the free reading).
- **`domain/copy/templates/gates.json`** (LOW — consent copy drift):
  - Update `gates.consent.prompt` Hinglish body copy to reference the buttons instead of instructing the user to reply `'Yes, I agree'` / `'No, I decline'`.

### 2. Application layer (`services/conversation-brain/src/conversation_brain/application/`)
- **`application/process_turn_use_case.py`**:
  - **MEDIUM (confirm-with-worry dead end, ~lines 1497–1522):** After `confirm_profile()` succeeds with `has_worry=True`, run `_maybe_trigger_goal_guided_reading(profile)` (evaluating the already-captured worry text). If it triggers a reading, return that `NodeResult`; otherwise return the non-teaser follow-up/CTA reply (`birth.guided_confirm.confirmed_with_worry`).
  - **MEDIUM (duplicate worry merge on fallback, ~lines 1583–1675):** Do NOT assign `state.probing_state_json = gg_probe.updated_state` unconditionally inside `_maybe_trigger_goal_guided_reading()` before `_goal_guided_responder.respond()`. Return/capture the pending `gg_probe.updated_state` and commit it only when reading triggers or when `gg_outcome.status == "handled"` (leaving `state.probing_state_json` untouched on `NodeOutcome.CONTINUE` fallback so `_node_probing` merges the text once).
  - **LOW (stale `resolved_state`, ~lines 258–266):** In `_apply_verified_conv_v2_fields()`, clear `profile.resolved_state = None` when `raw_birthplace` changes.
- **`application/goal_guided_responder.py`**:
  - **LOW (`effective_require_cta`, ~lines 393–396):** Keep `require_cta=True` unless `ready_for_guided_readback` actually fires (i.e. do not disable `require_cta` solely because `parsed.goal_signal == "ready_for_confirm"` when required slots such as `display_name` are still missing).

### 3. Tests (`services/conversation-brain/tests/`)
- Add unit tests for `C3.4-fix1-01` through `C3.4-fix1-11` (and confirm `confirm_birth_details` dead-end fallback coverage).
- Run existing locked unit/contract suites to confirm zero regressions.
- Note Postgres-backed integration tests (`C3.4-fix1-12`) and human checks (`C3.4-fix1-13`) as host-gated if Postgres 18 / Docker are unreachable in the sandbox.

## Contracts, tables, and migrations
- None. No OpenAPI contract, event contract, or DB schema changes.

## Order of work
1. Update `domain/probing_rules.py`, `domain/flows/goal_guided_flow.py`, `domain/persona_guardrails.py`, `domain/copy/templates/birth.json`, and `domain/copy/templates/gates.json`.
2. Update `application/process_turn_use_case.py` and `application/goal_guided_responder.py`.
3. Write and lock tests for `C3.4-fix1-01`..`C3.4-fix1-11` (separate step after approval: `approved` → `tests_written`).
4. Implement & run `test-runner` loop (max 3 rounds).
5. Run `quality-reviewer` and prepare task report.

## Open questions
None.

## Deliberately not being done
- No changes to sibling services, DB schema, or `docs/tech/contracts/`.
- No cleanup of `mycommands.txt` or `.gitignore` (out of `services/conversation-brain/` scope; left to user decision).
- No changes to non-`goal_guided` `auto_confirm_readback_count = 2` or legacy read-back format.
- No edits to any locked test files.
