# Implementation Plan — C2.3b: Opt-in Goal-Guided Responder (`goal_guided`)

**Task:** `C2.3b` — Opt-in Goal-Guided Responder (`goal_guided`, `TurnBrief`, multi-slot extraction & detour handling)
**Requirements:** `REQ-CONV-030`
**Acceptance Tests:** `CHG-002#5`, `conversation-brain#29`
**Decisions:** `D-082`, `D-083`
**Cases:** [cases.md](./cases.md) (`C2.3b#1`–`C2.3b#18`)

---

## 1. Files to Create or Change (by Architecture Layer)

### Domain Layer (`services/conversation-brain/src/conversation_brain/domain/`)
| Action | File | Responsibility |
| :--- | :--- | :--- |
| **Create** | `domain/prompts/templates/goal_guided_responder.md` | Versioned Markdown template (`task_type: live_agent`, `version: "1.0.0"`, `schema: GOAL_GUIDED_OUTPUT_SCHEMA`) for the opt-in Goal-Guided Pandit ji responder. |
| **Edit** | `domain/prompts/schemas.py` | Add `GOAL_GUIDED_OUTPUT_SCHEMA` requiring `reply_text`, `extracted_slots`, `detour_handled`, `selected_buttons`, and `goal_signal` (`continue` \| `ready_for_confirm` \| `ready_for_reading` \| `escalate_deterministic`). |
| **Edit** | `domain/prompts/registry.py` | Register `PromptKey.GOAL_GUIDED_RESPONDER = "goal_guided_responder"` and `"GOAL_GUIDED_OUTPUT_SCHEMA"` in `_SCHEMA_MAP`. |
| **Create** | `domain/flows/goal_guided_flow.py` | Pure domain types & reducers: `TurnBrief` dataclass (`current_goal`, `collected_slots`, `missing_slots`, `mood`, `language`, `allowed_buttons`, `compacted_summary`, `recent_turns`, `memory_facts`), `GoalGuidedOutput` parsing, `is_goal_guided_eligible(...)`, `derive_user_mood(...)` (deterministic + `current_mood`, 0 LLM calls), `validate_goal_guided_slots(...)` (reusing `conv_v2_flow.verify_extracted_fields`), `validate_selected_buttons(...)`, and `compute_missing_slots(...)`. |
| **Create** | `domain/flows/nodes/goal_guided.py` | `GoalGuidedNode` (`HandlerFlowNode` subclass with `name="goal_guided"`, `label="Goal-Guided Responder (opt-in)"`). |
| **Edit** | `domain/flows/nodes/__init__.py` | Export `GoalGuidedNode`. |
| **Edit** | `domain/flows/graph_default.py` | Insert `GoalGuidedNode()` immediately after `ConvV2Node()` (after deterministic `PriorityGatesNode`, `LanguageNode`, `CompactionNode`, `UtrSideFlowNode`, `BalanceCheckNode`, and before fallback deterministic nodes `SideTalkNode`, `ChartRequestNode`, `PrecautionaryNode`, `BirthAndCityNode`, `RepeatReadingNode`, `ProbingNode`, `ReadingNode`). |
| **Edit** | `domain/config_rules.py` | Add `"goal_guided"` to `VALID_FLOWS` (`frozenset({"legacy", "conv_v2", "agent_trial", "goal_guided"})`). |

### Application Layer (`services/conversation-brain/src/conversation_brain/application/`)
| Action | File | Responsibility |
| :--- | :--- | :--- |
| **Create** | `application/goal_guided_responder.py` | `GoalGuidedResponder` service: builds `TurnBrief` outside DB lock, calls `llm_client.generate` via `render_prompt(PromptKey.GOAL_GUIDED_RESPONDER, ...)` emitting `prompt_id` + `prompt_version` via `structlog`, validates JSON schema + anti-hallucination slots + `selected_buttons` + `evaluate_draft`, handles `goal_signal == "escalate_deterministic"`, runs `<18`/`<12` age gate (discarding LLM reply and returning deterministic `domain/copy/` refusal on `<18`), runs out-of-lock `astrology-kundli` `resolve_location` when `birthplace` is extracted, and returns a typed `GoalGuidedOutcome` (`handled` \| `underage_blocked` \| `fallback`) without mutating DB while holding a lock. |
| **Edit** | `application/process_turn_use_case.py` | Wire `_node_goal_guided` into `FlowRunner` handlers when `state.active_flow == "goal_guided"` and eligible; apply verified slots & stage transitions through `StageTransitionGuard` in a short DB transaction; skip post-commit `shadow` trial overlay when `handled_by_goal_guided` is `True` (same as `handled_by_conv_v2`). |

### API Layer (`services/conversation-brain/src/conversation_brain/api/`)
| Action | File | Responsibility |
| :--- | :--- | :--- |
| **Edit** | `api/schemas.py` | Update `UserRoutingPatchRequest.flow_override` `Literal` to include `"goal_guided"`. |

---

## 2. Contracts, Tables & Migrations

- **OpenAPI Contract:** `docs/tech/contracts/api/conversation-brain.yaml` already includes `goal_guided` in `PATCH /v1/admin/users/{user_id}/routing` (`flow_override` enum). No contract changes needed.
- **Sibling Service Contracts:** Unchanged (`llm` `task_type="live_agent"`, `astrology-kundli` `resolve_location`).
- **Database Tables / Migrations:** None (`user_accounts.flow_override` and `conversation_states.active_flow` are already `VARCHAR(32)`).
- **New Dependencies:** None (pure Python stdlib + existing domain helpers).

---

## 3. Order of Work

1. Add `GOAL_GUIDED_OUTPUT_SCHEMA`, `goal_guided_responder.md`, and `PromptKey.GOAL_GUIDED_RESPONDER` in `domain/prompts/`.
2. Add `"goal_guided"` to `VALID_FLOWS` (`domain/config_rules.py`) and `UserRoutingPatchRequest.flow_override` (`api/schemas.py`).
3. Create `domain/flows/goal_guided_flow.py` (`TurnBrief`, deterministic mood derivation, eligibility check, slot/button validation reusing `verify_extracted_fields`).
4. Add `GoalGuidedNode` in `domain/flows/nodes/goal_guided.py`, export it, and place it in `domain/flows/graph_default.py` after `ConvV2Node()`.
5. Create `application/goal_guided_responder.py` (out-of-lock `TurnBrief` assembly, LLM call with `prompt_id`/`prompt_version` logging, anti-hallucination + `evaluate_draft` + `selected_buttons` validation, `<18`/`<12` age gate, out-of-lock city resolution, clean fallback).
6. Wire `_node_goal_guided` and `handled_by_goal_guided` (skipping `shadow` overlay) into `application/process_turn_use_case.py`.
7. Run tests (`pytest`), `make lint` (`ruff`, `mypy --strict`, `import-linter`), and `test-runner`.

---

## 4. Key Design Rules (No Guessing)

- **Hard gates stay deterministic:** `PriorityGatesNode` (crisis, DV, abuse, opt-out, reply-mode, sexual advance, hard refusal, consent), `UtrSideFlowNode`, `BalanceCheckNode`, `PrecautionaryNode`, `city_disambiguation`, and `paid_probing` never invoke `GoalGuidedResponder`.
- **Short DB locks:** `GoalGuidedResponder` executes `llm_client.generate` and `astrology_client.resolve_location` **outside** any `FOR UPDATE` UoW lock.
- **Reuse, don't duplicate:** Anti-hallucination reuses `conv_v2_flow.verify_extracted_fields`; draft checking reuses `persona_guardrails.evaluate_draft`; stage mutations go through `StageTransitionGuard`; fallback replies come from existing deterministic nodes / `domain/copy/`.
- **Safe fallback:** On `escalate_deterministic`, LLM error/timeout, malformed JSON, fabricated slot, disallowed button, or `evaluate_draft` failure, discard the LLM draft, keep any previously saved slots, and return `NodeOutcome.CONTINUE` so the deterministic node responds.
- **Underage override:** If extracted `birth_date` yields age `<18` for a self profile, discard LLM `reply_text`, set `is_underage_blocked=True`, and respond with the deterministic `domain/copy/` underage refusal.

---

## 5. Open Questions

None — all design choices are settled by `D-082`, `D-083`, `conversation-brain.md` §6.8, and `conversation-brain.yaml`.

---

## 6. Deliberately Not Doing in `C2.3b`

- Adding `InboundEvent`, `outbound_notifications`, `"ntf_"` ID prefix, `worker_main.py`, or Compose/E2E worker split (belongs to `C2.4`).
- Changing the default flow away from `"legacy"`.
- Adding Hindi/English copy translations (Hinglish-first fallback remains).
- Modifying `services/llm/` or any sibling service.
