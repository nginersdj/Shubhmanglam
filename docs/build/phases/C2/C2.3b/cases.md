# Test Cases — C2.3b: Opt-in Goal-Guided Responder (`goal_guided`)

**Task:** `C2.3b` — Opt-in Goal-Guided Responder (`goal_guided`, `TurnBrief`, multi-slot extraction & detour handling)
**Requirements:** `REQ-CONV-030`
**Acceptance Tests:** `CHG-002#5`, `conversation-brain#29`
**Decisions:** `D-082`, `D-083`
**Specs:**
- `docs/tech/services/conversation-brain.md` §6.2, §6.8, §7.3, §13 #29
- `docs/tech/contracts/api/conversation-brain.yaml` (`PATCH /v1/admin/users/{user_id}/routing`)
- `docs/build/changes/CHG-002/change.md` (`CHG-002#5`, *Stays the same*)
- `docs/tech/brain-refactor-blueprint.md` §2, §4

---

## Cases

| Case | Source | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `C2.3b#1` | `REQ-CONV-030`, `conversation-brain.md` §6.8, `D-082` | unit | Default `service_config.default_flow="legacy"` and a user with optional `tester_group` / `flow_override` | Flow resolution runs across combinations of `user.flow_override`, `tester_flow_overrides[tester_group]`, and `default_flow` | Default remains `"legacy"` until opted in; precedence is strictly `user.flow_override > tester_flow_overrides[tester_group] > default_flow` and resolves `"goal_guided"` when set via user override or tester group |
| `C2.3b#2` | `REQ-CONV-030`, `conversation-brain.yaml` (`PATCH /v1/admin/users/{user_id}/routing`) | contract | Admin client with valid `X-Admin-Api-Key` and `X-Operator-Id`, plus OpenAPI spec `conversation-brain.yaml` | `PATCH /v1/admin/users/{user_id}/routing` sends `{"flow_override": "goal_guided"}`, and invalid `{"flow_override": "unknown_flow"}` | `conversation-brain.yaml` includes `goal_guided` in `flow_override` enum; valid request returns `200` with `data.flow_override == "goal_guided"`; invalid value returns `422` |
| `C2.3b#3` | `REQ-CONV-030`, `conversation-brain.md` §6.2, §6.8, `REQ-CONV-027` | contract | Prompt registry `domain/prompts/` with `goal_guided_responder.md` and `GOAL_GUIDED_OUTPUT_SCHEMA` | `render_prompt(PromptKey.GOAL_GUIDED_RESPONDER, ...)` is called and used by `GoalGuidedResponder` | Template loads via `importlib.resources` (`D-083`), uses `task_type="live_agent"`, schema requires `reply_text`, `extracted_slots`, `detour_handled`, `selected_buttons`, `goal_signal`, and `structlog` emits `prompt_id` and `prompt_version` |
| `C2.3b#4` | `REQ-CONV-030`, `conversation-brain.md` §6.8, `D-082`, `D-083` | unit | User routed to `goal_guided` in `collect_birth_details`, `confirm_birth_details`, `probe_worry`, or `post_overview_chat` with `user_long_term_memories.current_mood` set | `TurnBrief` is assembled | Contains `current_goal`, `collected_slots`, `missing_slots`, `mood` (derived deterministically + `current_mood`, 0 extra LLM calls), `language` (`hinglish`\|`hindi`\|`english`), `allowed_buttons`, compacted summary, recent turns, and memory facts |
| `C2.3b#5` | `CHG-002#5`, `conversation-brain#29`, `conversation-brain.md` §6.8 | unit | User routed to `goal_guided` in `collect_birth_details` with empty slots | User sends one message containing name, DOB, birth time, birthplace, and worry; LLM returns valid `extracted_slots` for all fields | Anti-hallucination check accepts grounded slots; deterministic reducer saves all extracted slots in a single turn and advances stage via `StageTransitionGuard` |
| `C2.3b#6` | `CHG-002#5`, `conversation-brain#29`, `conversation-brain.md` §6.8 | unit | User routed to `goal_guided` with `current_goal="collect_birth_details"` and `collected_slots={"display_name": "Aarav"}` | User sends an emotional tangent / side-talk message; LLM returns `detour_handled=true`, `extracted_slots={}`, `goal_signal="continue"` | Reply acknowledges the tangent naturally without losing `current_goal` or `collected_slots`; stage remains unchanged |
| `C2.3b#7` | `CHG-002#5`, `conversation-brain#29`, `conversation-brain.md` §6.8, `D-083` | unit | User routed to `goal_guided` | User sends Crisis/Self-Harm, Domestic Violence, Abuse strike, Opt-Out (`STOP`), Reply-Mode command (`text only`), Sexual Advance, Hard Refusal, or unconsented input | Deterministic hard gate handles the turn from `domain/copy/` with **0** `goal_guided` (`live_agent`) LLM calls |
| `C2.3b#8` | `CHG-002#5`, `conversation-brain#29`, `conversation-brain.md` §6.8, `D-083` | unit | User routed to `goal_guided` in `payment/UTR side-flow`, `precautionary credit confirmation`, `city_disambiguation`, or `paid_probing` | Turn is processed | Deterministic node handles the turn using `domain/copy/` with **0** `goal_guided` (`live_agent`) LLM calls |
| `C2.3b#9` | `REQ-CONV-030`, `conversation-brain.md` §6.8, `D-083` | unit | User routed to `goal_guided` (self profile) or child profile | Extracted `birth_date` makes self user `<18` years old; separately, child profile `<12` years old | For `<18` self: discards LLM `reply_text`, sets `is_underage_blocked=true`, and replies with deterministic `domain/copy/` underage refusal. For `<12` child: sets `is_under_12=true` and preserves child-safe topic restriction |
| `C2.3b#10` | `REQ-CONV-030`, `conversation-brain.md` §6.8, `D-063`, `D-083` | unit | User routed to `goal_guided` submits `birthplace` in `extracted_slots` | `GoalGuidedResponder` runs with lock-tracking UoW fake and fake `astrology-kundli` location resolver | `resolve_location` executes **outside** the `FOR UPDATE` DB lock; unambiguous city advances toward confirmation, ambiguous city transitions to `city_disambiguation` |
| `C2.3b#11` | `CHG-002#5`, `conversation-brain#29`, `conversation-brain.md` §6.8 | unit | User routed to `goal_guided` sends `"mera naam Rohan hai"` | LLM hallucinates `extracted_slots={"birth_date": "1995-04-12", "birthplace": "Jaipur"}` not present in user text | Anti-hallucination validator rejects fabricated slots, discards LLM draft, preserves any previously saved slots, and falls back cleanly to deterministic `FlowNode` / `domain/copy/` reply |
| `C2.3b#12` | `CHG-002#5`, `conversation-brain#29`, `conversation-brain.md` §6.8 | unit | User routed to `goal_guided` with `allowed_buttons=[btn_a]` | LLM returns `reply_text` that fails `evaluate_draft` (e.g., forbidden claim/tone) OR returns `selected_buttons=["disallowed_btn_id"]` | Draft is discarded, saved slots are preserved, and turn falls back cleanly to deterministic `domain/copy/` reply (with no disallowed button sent) |
| `C2.3b#13` | `CHG-002#5`, `conversation-brain#29`, `conversation-brain.md` §6.8, `D-083` | unit | User routed to `goal_guided` | LLM raises error/timeout, returns malformed JSON, or returns `goal_signal="escalate_deterministic"` | Draft is discarded, saved slots are preserved, and turn falls back cleanly to deterministic `FlowNode` / `domain/copy/` reply |
| `C2.3b#14` | `CHG-002#5`, `conversation-brain#29`, `conversation-brain.md` §6.8, `D-082` | unit | User routed to `goal_guided` with `service_config.agent_trial_mode="shadow"` | Conversational turn succeeds via `GoalGuidedResponder` | Post-commit `shadow` trial overlay is **skipped** (0 `shadow_trial_logs` rows written, 0 extra `quality_judge` LLM calls) |
| `C2.3b#15` | `CHG-002` *Stays the same* | unit | Users with `default_flow="legacy"`, `flow_override="conv_v2"`, and `flow_override="agent_trial"` | Normal onboarding turns processed | Existing `legacy`, `conv_v2`, and `agent_trial` paths continue to execute unchanged with 0 `goal_guided_responder` calls |
| `C2.3b#16` | `CHG-002#5`, `conversation-brain#29`, `D-082`, `D-083` | integration | Real Postgres 18 with user routed to `goal_guided` via `PATCH /v1/admin/users/{user_id}/routing`, fake `llm`, fake `astrology-kundli`, fake `messaging-gateway` | Multi-slot birth turn arrives (DOB + time + city + worry) followed by a detour tangent turn | `birth_profiles` persists extracted slots, city resolves outside DB `FOR UPDATE` lock, `conversation_states.active_flow == "goal_guided"`, `NodeTrace` includes the `goal_guided` node, and detour turn preserves goal & slots |
| `C2.3b#17` | `CHG-002#5`, `conversation-brain#29`, `D-082`, `D-083` | integration | Real Postgres 18 with user routed to `goal_guided` and `agent_trial_mode="shadow"` | Turn 1: LLM returns underage `<18` DOB; Turn 2 (separate user): LLM fails with `RuntimeError` | Underage user gets `is_underage_blocked=true` with deterministic `domain/copy/` refusal; failing-LLM user falls back to `domain/copy/` with saved slots intact; 0 `shadow_trial_logs` rows created |
| `C2.3b#18` | `CHG-002#5`, `C2` phase card | human | Local stack running with real LLM provider (optional smoke check) | 1. Route a test user via `PATCH /v1/admin/users/{id}/routing` with `{"flow_override": "goal_guided"}`. 2. Send a Hinglish message with name, DOB, time, city, and a quick anxious aside. 3. Check response and logs. | Reply reads warmly in Hinglish acknowledging the aside while confirming the extracted birth details; logs show `prompt_id="goal_guided_responder"`, `prompt_version`, and `NodeTrace` with `goal_guided` |

---

## Locked Tests Affected

No existing locked test assertions are expected to break because `goal_guided` is strictly opt-in and additive:
- `services/conversation-brain/tests/unit/test_prompt_registry_unit.py` asserts `len(PromptKey) >= 10` and 1:1 template-to-`PromptKey` matching (satisfied by adding both `PromptKey.GOAL_GUIDED_RESPONDER` and `templates/goal_guided_responder.md`).
- `services/conversation-brain/tests/contract/test_prompt_registry_contract.py` checks `task_type` is documented (`"live_agent"` is already documented).
- `services/conversation-brain/tests/contract/test_3_3_multi_flow_contract.py` checks invalid `flow_override="not_a_flow"` returns `422` (unchanged).

---

## Written Test Files (Locked)

- `services/conversation-brain/tests/contract/test_goal_guided_contract.py` (`C2.3b#2`, `C2.3b#3`)
- `services/conversation-brain/tests/unit/test_goal_guided_unit.py` (`C2.3b#1`, `C2.3b#4`–`C2.3b#15`)
- `services/conversation-brain/tests/integration/test_goal_guided_integration.py` (`C2.3b#16`, `C2.3b#17`)
- Human check (`C2.3b#18`) remains documented above (not automated).

**Pre-implementation run status:** `14 failed, 13 passed, 2 errors`
- **Failed (missing `goal_guided` behaviour):** `C2.3b#1`–`C2.3b#6`, `C2.3b#9`–`C2.3b#14` (14 assertions, zero import/type errors).
- **Already passing (expected):** `C2.3b#7` (6 deterministic hard gates already run before flow routing with 0 `live_agent` calls), `C2.3b#8` (4 deterministic side-flows already make 0 `live_agent` calls), and `C2.3b#15` (3 regression cases for `legacy`, `conv_v2`, `agent_trial`).
- **Setup error (not run):** `C2.3b#16`, `C2.3b#17` (Postgres 18 not reachable at `localhost:5433` in this environment).
