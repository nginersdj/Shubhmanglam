# C3.3 Test Cases — Hard probing cap & deterministic free-reading trigger on hurry/affirmative

Requirements: `REQ-CONV-035` (`CHG-003`, `D-085`)
Acceptance tests (`dag.json`): `CHG-003#7`, `conversation-brain#34`

## Cases

| Case | Source (REQ / AT / doc section / decision) | Level | Given | When | Then |
|------|--------------------------------------------|-------|-------|------|------|
| C3.3-01 | `CHG-003#7`, `conversation-brain#34`, `REQ-CONV-035`, `D-085`, `conversation-brain.md` §6.8 | unit | `goal_guided` user in `PROBING` with worry already captured (`"career"`) and `probe_count = 0` | User sends hurry/impatience/irritation text: `"pandit ji jldi btayiye"`, `"jaldi batao"`, `"time nahi hai"`, `"please hurry up"`, or `"ab bata bhi do"` | Orchestrator bypasses further probing (`0` probing questions asked) and directly triggers `ReadingOrchestrator.handle_probing_turn` / `initial_overview` free reading explaining the user's question |
| C3.3-02 | `CHG-003#7`, `REQ-CONV-035`, `D-085`, `conversation-brain.md` §6.8 | unit | `goal_guided` user in `PROBING` with **no** worry captured yet | (a) `probe_count = 0` and user sends `"pandit ji jldi btayiye"`; (b) `probe_count = 1` and user sends `"jaldi batao"` | (a) Allows at most 1 quick ask (incrementing `probe_count` to `1`) OR triggers a general `initial_overview`; (b) immediately triggers `initial_overview` free reading without asking a 2nd probe |
| C3.3-03 | `CHG-003#7`, `conversation-brain#34`, `REQ-CONV-035`, `D-085`, `conversation-brain.md` §6.8 | unit | `goal_guided` user in `PROBING` with worry already captured (`"marriage"` / `"Meri shaadi kab hogi"`) and `probe_count = 0` or `1` | User sends a short affirmative: `"Ji"`, `"haan"`, `"ok"`, `"yes"`, or `"bilkul"` | Orchestrator does NOT re-ask the worry or ask another probing question; directly triggers `initial_overview` free reading |
| C3.3-04 | `CHG-003#7`, `REQ-CONV-035`, `D-085`, `conversation-brain.md` §6.8 | unit | `goal_guided` user in `PROBING` with **no** worry captured yet and `probe_count = 0` | User sends a short affirmative (`"Ji"`, `"haan"`, `"ok"`) | Does NOT prematurely trigger `initial_overview` without a worry; asks for the user's worry/topic and increments `probe_count` to `1` |
| C3.3-05 | `CHG-003#7`, `conversation-brain#34`, `REQ-CONV-035`, `D-085`, `conversation-brain.md` §6.8 | unit | `goal_guided` user in `PROBING` with `probe_count = 0` | User sends a detailed worry (e.g., multi-sentence/detailed job or relationship situation where `is_hurried_or_detailed()` is true) | Saves the worry/topic and immediately triggers `initial_overview` free reading without asking a redundant follow-up probe |
| C3.3-06 | `CHG-003#7`, `conversation-brain#34`, `REQ-CONV-035`, `D-085`, `conversation-brain.md` §6.8 | unit | `goal_guided` user in `PROBING` with `max_free_probes = 2` and non-hurried brief replies | User exchanges 3 consecutive probing turns | Turn 1 (`probe_count` `0 -> 1`) and Turn 2 (`probe_count` `1 -> 2`) may ask probing questions; Turn 3 checks `probe_count >= max_free_probes` (`2 >= 2`) **before** incrementing and deterministically triggers `initial_overview` (at most 2 probes total) |
| C3.3-07 | `REQ-CONV-035`, `D-085`, `conversation-brain.md` §6.8 | unit | `goal_guided` user in `PROBING` with `probe_count = 0` | Probing turns execute without triggering reading, then reading triggers | `probing_state_json["probe_count"]` increments deterministically (`0 -> 1 -> 2`) in `PROBING` and creates `0` credit holds (`active_hold_id` remains `None`) while still probing |
| C3.3-08 | `REQ-CONV-035`, `D-085`, `CHG-003` Stays the same | unit | `GOAL_GUIDED_OUTPUT_SCHEMA` and `VALID_GOAL_SIGNALS` | Schema and signal constants are inspected | `ready_for_reading` remains absent from both `GOAL_GUIDED_OUTPUT_SCHEMA` and `VALID_GOAL_SIGNALS`; reading trigger is purely deterministic |
| C3.3-09 | `REQ-CONV-035`, `CHG-003` Stays the same | unit | `goal_guided` user already in `POST_OVERVIEW` (`has_received_free_overview = True`) OR `legacy` flow user in `PROBING` | User sends `"Ji"` or `"jaldi batao"` | `POST_OVERVIEW` user does NOT re-trigger `initial_overview` free reading; `legacy` flow keeps existing `handle_probing_turn` behavior (`max_free_probes = 2`) |
| C3.3-10 | `CHG-003#7`, `conversation-brain#34`, `REQ-CONV-035`, `D-085` | integration | Real Postgres 18 DB; `goal_guided` user in `PROBING` with confirmed birth profile and captured worry | Scenario A: user sends `"pandit ji jldi btayiye"`. Scenario B: user starts with `probe_count = 2` and sends a normal brief reply | Both scenarios trigger `initial_overview` reading generation (LLM reading call invoked), persist `has_received_free_overview = True` / stage transition, and emit no further probing question |
| C3.3-11 | `CHG-003#7`, `D-085` | human | Fresh WhatsApp test user routed to `goal_guided` on running stack | 1. Complete & confirm birth details.<br>2. Share a worry (e.g., `"Meri job ki problem chal rahi hai"`).<br>3. Send `"pandit ji jldi btayiye"`. | Bot skips further probing teasers and delivers the `initial_overview` free reading directly explaining the user's question |

## Existing locked tests reviewed

| Test file | Test | Impact |
|-----------|------|--------|
| `services/conversation-brain/tests/unit/test_goal_guided_fix1_unit.py` | `test_c2_3b_fix1_8_ready_for_reading_removed_from_schema_and_signals` | `C3.3` keeps `ready_for_reading` removed. Expected to keep passing without unlock. |
| `services/conversation-brain/tests/unit/test_probing_followup_and_precautionary_unit.py` | `test_3_2b_1_durable_probing_zero_hold_and_hurried_stop` | Non-`goal_guided` flow probing test; expected to keep passing without unlock. |
| `services/conversation-brain/tests/unit/test_3_2c_fix2_unit.py` | `test_3_2c_fix2_06_self_profile_probing_still_routes_initial_overview` | Self-profile probing routes to `initial_overview`; expected to keep passing without unlock. |
| `services/conversation-brain/tests/integration/test_probing_reading_and_hold_lifecycle_integration.py` | `test_3_2b_15_pg_probing_overview_followup_and_paid_reading` | Existing PG probing test; expected to keep passing without unlock. |
| `services/conversation-brain/tests/unit/test_c3_2_goal_guided_readback_unit.py` | `test_c3_2_07_pending_confirm_probing_asks_worry_only_when_missing` | Runs on `PENDING_CONFIRM -> CONFIRMED -> PROBING` transition; expected to keep passing without unlock. |

No locked tests are expected to break for `C3.3`. If implementation reveals any assertion mismatch in a locked test, we will stop and request explicit approval before unlocking it.

## Written & locked test files

- [test_c3_3_probing_cap_and_trigger_unit.py](file:///media/jaindev/Extreme%20SSD4/PROJECTS/shubhmanglam-start/services/conversation-brain/tests/unit/test_c3_3_probing_cap_and_trigger_unit.py) (`C3.3-01` through `C3.3-09`)
- [test_c3_3_probing_cap_and_trigger_integration.py](file:///media/jaindev/Extreme%20SSD4/PROJECTS/shubhmanglam-start/services/conversation-brain/tests/integration/test_c3_3_probing_cap_and_trigger_integration.py) (`C3.3-10`)

Initial run (pre-implementation):
- Unit: `uv run pytest services/conversation-brain/tests/unit/test_c3_3_probing_cap_and_trigger_unit.py --tb=short -q` → `21 failed, 3 passed` (failures are `AssertionError` for missing C3.3 behaviour).
  - Already passing:
    - `test_c3_3_05_detailed_worry_saves_worry_and_triggers_overview`: passed because `goal_guided` rejected the `worry` slot as ungrounded and fell back to the deterministic `probing` node, which triggered `initial_overview`.
    - `test_c3_3_08_ready_for_reading_remains_removed_from_schema_and_signals`: invariant already holds.
    - `test_c3_3_09_post_overview_and_legacy_flow_unchanged`: existing regression behaviour already holds.
- Integration: not run yet (`BRAIN_TEST_DATABASE_URL` test run happens in `/test-run` / `/build-phase` verification).
- Human check: `C3.3-11` (manual WhatsApp check after implementation).
