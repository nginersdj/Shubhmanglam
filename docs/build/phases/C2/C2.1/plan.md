# Implementation Plan — C2.1: Centralize all 10 LLM prompts & JSON schemas into `domain/prompts/` with version logging

**Task:** `C2.1` | **Phase:** `C2` (`CHG-002`)
**Requirements:** `REQ-CONV-027`
**Acceptance Tests:** `CHG-002#1`, `conversation-brain#26`
**Decisions:** `D-011`, `D-012`, `D-082`, `D-083`

## Architecture & Files to Create / Change (by Layer)

### `domain/` (Pure Domain — zero I/O except read-only `importlib.resources` per `D-083`)
1. **Create** `services/conversation-brain/src/conversation_brain/domain/prompts/__init__.py`
   - Re-export `PromptKey`, `PromptSpec`, `render_prompt`, and the centralized schema constants.
2. **Create** `services/conversation-brain/src/conversation_brain/domain/prompts/schemas.py`
   - Centralize all 5 structured JSON output schemas moved verbatim from inline code:
     - `CONV_V2_OUTPUT_SCHEMA` (from `process_turn_use_case.py`)
     - `LIVE_AGENT_OUTPUT_SCHEMA` (from `shadow_trial_runner.py`)
     - `QUALITY_JUDGE_OUTPUT_SCHEMA` (from `shadow_trial_runner.py`)
     - `FOLLOWUP_CLASSIFIER_SCHEMA` (from `domain/reading_rules.py`)
     - `SCRIPTURE_ENRICHMENT_SCHEMA` (from `adapters/providers/llm_scripture_adapter.py`)
3. **Create** `services/conversation-brain/src/conversation_brain/domain/prompts/registry.py`
   - `PromptKey(StrEnum)` with 11 keys matching the 11 Markdown templates:
     - `CONV_V2_AGENT` (`conv_v2_agent.md`, `live_agent`, `CONV_V2_OUTPUT_SCHEMA`)
     - `FREE_READING` (`free_reading.md`, `free_reading`, `None`)
     - `PAID_READING` (`paid_reading.md`, `paid_reading`, `None`)
     - `READING_SAAR` (`reading_saar.md`, `paid_reading`, `None`)
     - `FOLLOWUP_CLASSIFIER` (`followup_classifier.md`, `context_empathy`, `FOLLOWUP_CLASSIFIER_SCHEMA`)
     - `FOLLOWUP_CHAT` (`followup_chat.md`, `chat`, `None`)
     - `PROBING_COMPANION` (`probing_companion.md`, `chat`, `None`)
     - `COMPACTION` (`compaction.md`, `context_empathy`, `None`)
     - `SHADOW_LIVE_AGENT` (`shadow_live_agent.md`, `live_agent`, `LIVE_AGENT_OUTPUT_SCHEMA`)
     - `SHADOW_QUALITY_JUDGE` (`shadow_quality_judge.md`, `quality_judge`, `QUALITY_JUDGE_OUTPUT_SCHEMA`)
     - `SCRIPTURE_REMEDY` (`scripture_remedy.md`, `scripture_remedy_enrichment`, `SCRIPTURE_ENRICHMENT_SCHEMA`)
   - `PromptSpec(dataclass, frozen=True)`: `prompt_id: str`, `version: str`, `task_type: str`, `instructions: str`, `output_schema: dict[str, Any] | None`.
   - Lightweight YAML-like header parser (pure Python stdlib, zero new dependencies) reading `---` header (`task_type`, `version`, optional `schema`) and body from `importlib.resources.files("conversation_brain.domain.prompts").joinpath("templates", filename)`.
   - `render_prompt(key: PromptKey, **variables: str) -> PromptSpec`: validates key, parses metadata & body, formats `{var}` placeholders strictly (raises explicit `KeyError`/`ValueError` on unknown key or missing required variable), returns `PromptSpec`.
   - Keep formatting pure (no logging or env reads inside `domain/prompts/`).
4. **Create** 11 versioned Markdown templates under `services/conversation-brain/src/conversation_brain/domain/prompts/templates/`:
   - `conv_v2_agent.md` (`task_type: live_agent`, `version: "1.0.0"`, `schema: CONV_V2_OUTPUT_SCHEMA`)
   - `free_reading.md` (`task_type: free_reading`, `version: "1.0.0"`, placeholders: `{language}`, `{override_clauses}`)
   - `paid_reading.md` (`task_type: paid_reading`, `version: "1.0.0"`, placeholders: `{language}`, `{override_clauses}`)
   - `reading_saar.md` (`task_type: paid_reading`, `version: "1.0.0"`, placeholder: `{language}`)
   - `followup_classifier.md` (`task_type: context_empathy`, `version: "1.0.0"`, `schema: FOLLOWUP_CLASSIFIER_SCHEMA`)
   - `followup_chat.md` (`task_type: chat`, `version: "1.0.0"`, placeholder: `{language}`)
   - `probing_companion.md` (`task_type: chat`, `version: "1.0.0"`)
   - `compaction.md` (`task_type: context_empathy`, `version: "1.0.0"`)
   - `shadow_live_agent.md` (`task_type: live_agent`, `version: "1.0.0"`, `schema: LIVE_AGENT_OUTPUT_SCHEMA`)
   - `shadow_quality_judge.md` (`task_type: quality_judge`, `version: "1.0.0"`, `schema: QUALITY_JUDGE_OUTPUT_SCHEMA`)
   - `scripture_remedy.md` (`task_type: scripture_remedy_enrichment`, `version: "1.0.0"`, `schema: SCRIPTURE_ENRICHMENT_SCHEMA`, placeholders: `{language}`, `{constraints}`)
5. **Modify** `services/conversation-brain/src/conversation_brain/domain/reading_rules.py`
   - Remove inline `FOLLOWUP_CLASSIFIER_SCHEMA` and inline instruction strings.
   - Update `build_followup_classifier_prompt`, `build_followup_chat_prompt`, `build_reading_prompt`, and `build_saar_prompt` to call `render_prompt(...)` and return `PromptSpec` (or keep input formatting helpers returning `inputs` alongside `PromptSpec` so callers log `prompt_id` and `prompt_version` cleanly).

### `application/` (Use Cases — call `render_prompt(...)` and emit `prompt_id` + `prompt_version` via `structlog`)
6. **Modify** `services/conversation-brain/src/conversation_brain/application/compaction_service.py`
   - Remove `_COMPACTION_INSTRUCTIONS`; call `render_prompt(PromptKey.COMPACTION)`.
   - Emit structured `structlog` event (`llm_prompt_invoked`) with `prompt_id`, `prompt_version`, `task_type`, `trace_id`, `turn_id` (no raw instructions or user PII).
7. **Modify** `services/conversation-brain/src/conversation_brain/application/process_turn_use_case.py`
   - Remove `_CONV_V2_OUTPUT_SCHEMA` and inline instructions in `_try_conv_v2_turn` (`PromptKey.CONV_V2_AGENT`) and side-talk chat (`PromptKey.PROBING_COMPANION`).
   - Emit structured `structlog` event (`llm_prompt_invoked`) with `prompt_id`, `prompt_version`, `task_type`, `trace_id`, `turn_id`.
8. **Modify** `services/conversation-brain/src/conversation_brain/application/reading_orchestrator.py`
   - Update all 4 call sites (`free_reading`/`paid_reading`, `SAAR`, `followup_classifier`, `followup_chat`) to use `PromptSpec` from `domain/prompts/` (via `reading_rules.py`).
   - Emit structured `structlog` event (`llm_prompt_invoked`) with `prompt_id`, `prompt_version`, `task_type`, `trace_id`, `turn_id` for each call.
9. **Modify** `services/conversation-brain/src/conversation_brain/application/shadow_trial_runner.py`
   - Remove `_LIVE_AGENT_OUTPUT_SCHEMA`, `_QUALITY_JUDGE_OUTPUT_SCHEMA`, and both inline instruction literals.
   - Use `render_prompt(PromptKey.SHADOW_LIVE_AGENT)` and `render_prompt(PromptKey.SHADOW_QUALITY_JUDGE)`.
   - Emit structured `structlog` event (`llm_prompt_invoked`) with `prompt_id`, `prompt_version`, `task_type`, `trace_id`, `turn_id` for each call.

### `adapters/` (Infrastructure)
10. **Modify** `services/conversation-brain/src/conversation_brain/adapters/providers/llm_scripture_adapter.py`
    - Remove `_SCRIPTURE_SCHEMA` and inline instruction string.
    - Use `render_prompt(PromptKey.SCRIPTURE_REMEDY, language=language, constraints=constraint_text)`.
    - Emit structured `structlog` event (`llm_prompt_invoked`) with `prompt_id`, `prompt_version`, `task_type`, `trace_id`, `turn_id`.

### Packaging Check
- `services/conversation-brain/pyproject.toml` uses `hatchling` with `packages = ["src/conversation_brain"]`, which bundles non-`.py` files inside `src/conversation_brain/` (`domain/prompts/templates/*.md`) into wheels automatically. No new dependencies or `pyproject.toml` edits are needed.

### Tests (Step 2, after approval)
- `services/conversation-brain/tests/unit/test_prompt_registry_unit.py` (`C2.1#1`–`C2.1#6`)
- `services/conversation-brain/tests/contract/test_prompt_registry_contract.py` (`C2.1#7`–`C2.1#8`)
- Existing locked tests: verified via grep that **zero** locked tests import `_SCRIPTURE_SCHEMA`, `_COMPACTION_INSTRUCTIONS`, `_CONV_V2_OUTPUT_SCHEMA`, `_LIVE_AGENT_OUTPUT_SCHEMA`, `_QUALITY_JUDGE_OUTPUT_SCHEMA`, `FOLLOWUP_CLASSIFIER_SCHEMA`, or `build_*_prompt`.

## Contracts, Tables & Migrations Involved
- **External contracts:** None changed (`services/llm/` API and `llm` `task_type` values remain 100% unchanged).
- **Database tables / migrations:** None changed (`prompt_id` and `prompt_version` are emitted in `structlog` only per `D-082`).
- **Locked tests:** No existing locked tests expected to change.

## Order of Work
1. Create `domain/prompts/schemas.py`, `templates/*.md` (11 files), `registry.py`, and `__init__.py`.
2. Update `domain/reading_rules.py` to render reading/SAAR/follow-up prompts via `render_prompt(...)`.
3. Update the 5 caller modules (`llm_scripture_adapter.py`, `compaction_service.py`, `process_turn_use_case.py`, `reading_orchestrator.py`, `shadow_trial_runner.py`) to remove inline prompt/schema literals and log `prompt_id`, `prompt_version`, `task_type` via `structlog`.
4. Add unit & contract tests (`test_prompt_registry_unit.py`, `test_prompt_registry_contract.py`) after approval, lock them, and run `test-runner` + `make lint`.

## Open Questions
- None. All prompt locations, template names, task types, schemas, and logging fields are settled by `CHG-002`, `brain-refactor-blueprint.md`, `D-082`, and `D-083`.

## Deliberately Not Doing
- No changes to `services/llm/` or moving prompts out of `services/conversation-brain/`.
- No static reply copy or button extraction (`C2.2`).
- No `FlowNode` graph, `StageTransitionGuard`, DB lock movement, or `ReadingOrchestrator` splitting (`C2.3a`).
- No `goal_guided` flow (`C2.3b`).
- No `InboundEvent`, `outbound_notifications`, or worker split (`C2.4`).
- No new dependencies (pure Python stdlib `importlib.resources`, `string.Formatter` / `str.format`).
