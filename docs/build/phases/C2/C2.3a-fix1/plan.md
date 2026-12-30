# Implementation Plan — C2.3a-fix1: Close Read UoW Before Slow LLM/HTTP Calls

**Phase:** `C2`  
**Task:** `C2.3a-fix1`  
**Title:** Close read UoW before slow LLM/HTTP calls inside `_continue_after_gates` & assert no active tx  
**Requirements:** `REQ-CONV-031`  
**Acceptance tests:** `CHG-002#6`, `conversation-brain#30`  
**Source findings:** `docs/build/phases/C2/verify.md` Finding #8  

## Files to Create or Change (by layer)

### Application layer (`services/conversation-brain/src/conversation_brain/application/`)
- `process_turn_use_case.py`
  - Split the single `async with self._uow_factory() as uow:` around `evaluate_priority_gates` + `_continue_after_gates` (lines ~595–656) into:
    1. **Short Phase A1 read/gate UoW**: load `user`, `state`, active `profile`, `profiles`, `memory`, recent `chat_messages`; evaluate priority gates, apply gate mutations, transition `ONBOARDING -> BIRTH_COLLECTION`, persist inbound `ChatMessage` (with `turn_id`), commit & **close** the UoW before any external LLM/HTTP call.
    2. **External / Orchestration phase (no open UoW)**: run compaction LLM summarization, UTR side-flow HTTP call, and `FlowRunner` nodes (`_node_conv_v2`, `_node_goal_guided`, `_node_side_talk`, `_node_chart_request`, `_node_precautionary`, `_node_birth_and_city`, `_node_probing`, `_node_reading`) without holding an active `uow`. For nodes that currently call a collaborator accepting `uow`, wrap only the short DB read/write steps in brief `async with self._uow_factory() as ...:` blocks **before** and **after** each slow LLM/HTTP call — or pass detached DTOs/snapshots and write back results after the call returns.
    3. **Short Phase A2 write UoW**: re-acquire `locked_state = await uow.states.get_for_update(item.user_id)`, preserve concurrent control fields (`suppress_delivery`, `active_turn_id`, `active_turn_locked_until`, `active_hold_id`, `active_turn_is_paid`), persist `user`, `state`, any modified `profile`(s) / `memory`, and commit.
  - Keep existing node execution order, `NodeTrace` emission, `StageTransitionGuard` checks, and `ReadingExecutionRequest` handoff identical.
- `compaction_service.py` (only if needed for clean separation)
  - Add a short-UoW helper or allow `maybe_compact` to read messages inside a brief UoW, close it before calling `llm_client.generate(...)`, and persist the summary in a second brief UoW (keeping backward-compatible signature if any locked test calls it directly).
- `birth_collection_service.py` / `chart_reuse_service.py` / `reading_orchestrator.py` (only as needed)
  - Keep existing method signatures compatible with locked tests. Where a method performs a slow external call (`astrology.resolve_location`, `media.check_media_info`, `astrology.generate_or_get_chart_image`, `llm.generate`, `orders.check_entitlement`, `orders.get_catalog_offers`) between DB reads and writes, decouple the call in `ProcessTurnUseCase` (calling `followup_service` / `entitlement_service` / `astrology_client` / `media_client` directly outside any open UoW, then applying the resulting state/profile mutations in a short UoW).

### Tests (`services/conversation-brain/tests/unit/`)
- New file (written in the `approved` → `tests_written` step, after approval): `test_short_uow_tx_fix1_unit.py`
  - Uses a `_TxSpyUoW` that tracks **both** `active_uow_depth` (`__aenter__`..`__aexit__`) and `in_for_update_lock` (`states.get_for_update`..`commit`/`rollback`), asserting `active_uow_depth == 0` and `in_for_update_lock is False` on every slow LLM/HTTP call across cases `C2.3a-fix1-01`..`07`, plus state persistence verification `C2.3a-fix1-09`.
- Existing locked test `test_short_locks_and_reading_split_unit.py` remains untouched and passing (`C2.3a-fix1-08`).

## Contracts, Tables, and Migrations
- None. No DB schema, OpenAPI YAML, or cross-service contract changes.

## Order of Work
1. Get user approval for `cases.md` and `plan.md`.
2. In test-design step (`approved` → `tests_written`), write and lock `services/conversation-brain/tests/unit/test_short_uow_tx_fix1_unit.py`. Verify the new assertions fail against current code (because `active_uow_depth == 1` inside `_continue_after_gates`).
3. In implement step (`tests_written` → `testing`):
   - Refactor Phase A1 / external / Phase A2 in `process_turn_use_case.py`.
   - Ensure `compaction_service`, `conv_v2`, `goal_guided`, `birth_and_city`, `chart_request`, `side_talk`, `followup_classify_and_answer`, and `entitlement_paywall` never execute slow LLM/HTTP calls inside any open `async with self._uow_factory()` block.
   - Keep `ReadingOrchestrator`, `BirthCollectionService`, and `ChartReuseService` signatures compatible with existing locked tests.
4. Run unit + contract tests, `ruff`, `mypy`, `lint-imports`, and `tests_lock.py check` via `test-runner`.
5. Run `quality-reviewer` and report back.

## Open Questions
- None. (Using a new test file `test_short_uow_tx_fix1_unit.py` keeps all previously locked tests untouched; if you'd instead like `test_short_locks_and_reading_split_unit.py` updated in place, let me know during approval.)

## Deliberately Not Done
- Extracting all 14 `domain/flows/nodes/*.py` wrapper delegates out of `process_turn_use_case.py` (noted as LOW optional hygiene in `verify.md` — out of scope for keeping `C2.3a-fix1` focused and low-risk).
- Changing `OutboundNotificationUseCase`, `ReadingBulkhead`, `.env.example`, or `docker-compose.yml` (owned by `C2.4-fix1`).
- Changing any locked test file or contract.
- Moving inbound `ChatMessage` creation / `ONBOARDING -> BIRTH_COLLECTION` out of the atomic Phase A2 flush (kept buffered in `ShortUoWBuffer` to preserve pre-`C2.3a-fix1` rollback/retry semantics on downstream turn failures).
