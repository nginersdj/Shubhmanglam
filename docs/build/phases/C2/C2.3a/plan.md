# C2.3a — Implementation Plan: Declarative FlowNode Graph, StageTransitionGuard, PAID_PROBING, Short DB Locks & ReadingOrchestrator Split

**Phase:** C2 (`CHG-002`)
**Requirements:** `REQ-CONV-029`, `REQ-CONV-031`
**Acceptance Tests:** `CHG-002#3`, `CHG-002#4`, `CHG-002#6`, `conversation-brain#28`, `conversation-brain#30`
**Decisions:** `D-011`, `D-012`, `D-014`, `D-018`, `D-022`, `D-025`, `D-082`, `D-083`

## Architecture Note
All new modules stay inside `services/conversation-brain/src/conversation_brain/` with zero new dependencies and strict inward hexagonal boundaries (`import-linter`, `mypy --strict`, `ruff`):
- `domain/flows/` uses pure Python stdlib + `domain/` types (no FastAPI, SQLAlchemy, or `httpx`).
- `application/` coordinates repositories, `StageTransitionGuard`, `FlowRunner`, and split reading collaborators.
- `strict_stage_transitions: bool = False` is added to `BrainSettings` (`settings.py`), wired from `bootstrap.py` into `StageTransitionGuard`.

## Files to Create or Change (by Layer)

### 1. Settings & Composition Root (`settings.py`, `bootstrap.py`)
- **Modify** `settings.py`: add `strict_stage_transitions: bool = False` (env `STRICT_STAGE_TRANSITIONS`).
- **Modify** `bootstrap.py`:
  - Construct `StageTransitionGuard(strict=settings.strict_stage_transitions, alert_sink=alert_sink)` and pass it to `ProcessTurnUseCase`, `BirthCollectionService`, `DelayedFlowUseCase`, `ReadingOrchestrator`, `EntitlementService`.
  - Construct `FollowUpService` and `EntitlementService` and wire them into `ReadingOrchestrator` and `ProcessTurnUseCase`.

### 2. Domain Layer (`domain/errors.py`, `domain/flows/`)
- **Modify** `domain/errors.py`: add `InvalidStageTransitionError(DomainError)` for strict-mode transition failures.
- **Create** `domain/flows/transitions.py`:
  - Define `ALLOWED_STAGE_TRANSITIONS: dict[FlowStage, frozenset[FlowStage]]` matching `conversation-brain.md` §7.3 (including `POST_OVERVIEW -> PAID_PROBING` and all `PAID_PROBING` outbound edges: `AWAITING_PRECAUTIONARY_CONFIRM`, `GENERATING_READING`, `POST_OVERVIEW`).
  - Define `StageTransitionGuard`:
    - Idempotent self-transitions (`current == target`) always succeed with no error/alert.
    - Valid edges apply `state.stage = target`.
    - Disallowed edges: if `strict=True`, raise `InvalidStageTransitionError` leaving `state.stage` unchanged; if `strict=False`, emit `structlog` error event (`stage_transition_invalid`), emit alert via optional callback/sink protocol (injected from `application/`/`bootstrap.py` so `domain/` stays pure), and **apply** `state.stage = target` (`D-083`).
- **Create** `domain/flows/engine.py`:
  - Pure stdlib protocols/dataclasses: `NodeOutcome` (`CONTINUE`, `HANDLED`, `SKIP`), `NodeResult`, `NodeTraceEntry`, `NodeTrace`, `TurnContext`, `FlowNode` protocol (`name`, `label`, `async def run(ctx: TurnContext) -> NodeResult`).
  - `FlowRunner`: executes an ordered sequence of `FlowNode`s, stops on first `HANDLED`, skips remaining nodes, records per-node `NodeTraceEntry(node, outcome, elapsed_ms)` in `NodeTrace`.
  - `export_mermaid(nodes: Sequence[FlowNode]) -> str`: emits valid Mermaid `flowchart TD` diagram with quoted node labels derived directly from the graph sequence.
- **Create** `domain/flows/nodes/`: focused single-responsibility step modules (one file per step):
  - `__init__.py`
  - `priority_gates.py` — Abuse pause, human request, opt-out/auto-resume, reply-mode, abuse 2-strike, sexual advances, hard refusals, consent gate.
  - `language.py` — Explicit language lock & 2-turn non-Hinglish switch button.
  - `precautionary.py` — Pending precautionary confirmation (confirm/cancel for paid readings & post-confirm birth edits).
  - `utr_side_flow.py` — Manual UPI UTR side-flow.
  - `balance_check.py` — Credit balance history lookup.
  - `chart_request.py` — Chart image reuse/regeneration check.
  - `repeat_reading.py` — Resend cached last reading text (0 credits).
  - `compaction.py` — 60% context compaction trigger.
  - `conv_v2.py` — Pre-overview `conv_v2` flow turn with automatic `legacy` fallback.
  - `birth_and_city.py` — Birth collection & city disambiguation (via `BirthCollectionService`).
  - `probing.py` — Durable pre-reading probing (`PROBING` & `PAID_PROBING` continuation).
  - `reading.py` — Follow-up classification/chat, entitlement check, paywall, and reading trigger.
  - `side_talk.py` — Post-overview / general side-talk & Mind Pass fallback.
- **Create** `domain/flows/graph_default.py`: ~40-line declarative `build_default_flow(...)` returning the ordered list of `FlowNode`s (single source of truth for routing order and Mermaid export).
- **Modify** `domain/flows/__init__.py` (if present or create): re-export `FlowNode`, `FlowRunner`, `NodeTrace`, `StageTransitionGuard`, `ALLOWED_STAGE_TRANSITIONS`, `build_default_flow`, `export_mermaid`.

### 3. Application Layer (`application/`)
- **Create** `application/followup_service.py`:
  - Extract in-context follow-up classification (`followup_classifier` prompt) and 0-credit follow-up chat (`followup_chat` prompt) out of `ReadingOrchestrator`.
  - Respect `max_free_followups_per_reading` and update `fetched_chart_context_json.free_followups_used`.
  - All LLM calls execute strictly **outside** DB `FOR UPDATE` locks.
- **Create** `application/entitlement_service.py`:
  - Extract `entitlements/check`, paywall offer lookup + anti-spam cadence / `payments/start`, and precautionary confirm staging (`StageTransitionGuard` -> `AWAITING_PRECAUTIONARY_CONFIRM`) out of `ReadingOrchestrator`.
  - All `orders-payments` HTTP calls execute strictly **outside** DB `FOR UPDATE` locks.
- **Modify** `application/reading_orchestrator.py`:
  - Delegate follow-up and entitlement/paywall/precautionary concerns to `FollowUpService` and `EntitlementService` (keeping public entrypoints clean and backwards-compatible where sensible for callers).
  - Replace all 11 direct `state.stage = ...` writes with `self._stage_guard.transition(state, target, reason=...)`.
  - Preserve `D-014` (hold heartbeat/commit/release), `D-018` (`suppress_delivery`), `D-022` (chart before charging), and `D-025` (`notified_released_holds` before `release` on `Failed`).
- **Modify** `application/birth_collection_service.py`:
  - Replace all 15 direct `state.stage = ...` writes with `self._stage_guard.transition(...)`.
  - Ensure `astrology-kundli` location resolution / chart creation HTTP calls execute outside the `FOR UPDATE` UoW lock.
- **Modify** `application/delayed_flow_use_case.py`:
  - On `post_payment_settle` when `paid_probe_enabled=True` and user is reachable, transition `state.stage` to `FlowStage.PAID_PROBING` via `self._stage_guard.transition(state, FlowStage.PAID_PROBING, reason="post_payment_paid_probe")`.
- **Modify** `application/process_turn_use_case.py`:
  - Replace monolithic `_route_domain_turn` `if/elif` waterfall with `FlowRunner` executing `build_default_flow(...)`.
  - Replace the 2 direct `state.stage = ...` writes with `self._stage_guard.transition(...)`.
  - Restructure turn execution so **no** slow LLM/HTTP call (`conv_v2`, `BirthCollectionService` location/chart calls, `ChartReuseService`, follow-up classify/answer, entitlement/paywall checks, side-talk) runs while holding a `FOR UPDATE` UoW lock:
    1. Short lock/read Phase A1: claim/load user, profile, state, history snapshot (commit/release lock immediately).
    2. Out-of-lock execution: run `FlowRunner` steps that perform LLM/HTTP calls against the snapshot and collect results/mutations.
    3. Short lock/write Phase A2: re-fetch `states.get_for_update(user_id)`, apply validated mutations + `StageTransitionGuard` transitions, append chat messages, commit (releasing lock immediately).
    4. Post-commit Phase B: send gateway messages, reading orchestration, shadow trial, alerts.
  - Emit structured `NodeTrace` via `structlog` (`turn_node_trace`) on every processed turn (no DB writes).

## Contracts, Tables & Migrations
- **Database / Alembic:** None. No new tables or columns (`NodeTrace` is structured logs only).
- **OpenAPI / Sibling Contracts:** None. No HTTP API changes in `C2.3a`.
- **Dependencies:** None. Pure Python stdlib in `domain/flows/`.

## Order of Work
1. Add `InvalidStageTransitionError` to `domain/errors.py` and `strict_stage_transitions` to `settings.py`.
2. Create `domain/flows/transitions.py`, `domain/flows/engine.py`, `domain/flows/nodes/*.py`, and `domain/flows/graph_default.py`.
3. Extract `application/followup_service.py` and `application/entitlement_service.py`; refactor `application/reading_orchestrator.py`.
4. Update `application/birth_collection_service.py` and `application/delayed_flow_use_case.py` (wire `FlowStage.PAID_PROBING`).
5. Refactor `application/process_turn_use_case.py` to execute via `FlowRunner`, emit `NodeTrace`, use `StageTransitionGuard`, and keep all slow LLM/HTTP calls outside `FOR UPDATE` UoW locks.
6. Update `bootstrap.py` wiring.
7. Run `make lint` (`ruff`, `mypy --strict`, `import-linter`) and unit/contract/integration tests via `test-runner`.

## What Is Deliberately Not Done in `C2.3a`
- Opt-in `goal_guided` Responder flow (`TurnBrief`, multi-slot extraction, `flow_override="goal_guided"` OpenAPI update) — **deferred to `C2.3b`**.
- `InboundEvent` REST intake boundary, `outbound_notifications` table, `"ntf_"` ID prefix, `conversation_brain.worker_main`, concurrent worker pool, reading bulkhead, `SIGTERM` drain, Docker/E2E Compose split — **deferred to `C2.4`**.
- Changes to `services/llm/`, external sibling contracts, or `2.3c-fix2`.

## Locked Tests Affected
Matches `cases.md`:
- `services/conversation-brain/tests/unit/test_callbacks_delayed_flow_and_pii_unit.py` (`PAID_PROBING` transition)
- `services/conversation-brain/tests/integration/test_callbacks_delayed_flow_and_utr_integration.py` (`PAID_PROBING` persisted in Postgres)
- `services/conversation-brain/tests/unit/test_probing_followup_and_precautionary_unit.py` (if private methods on `ReadingOrchestrator` are called directly)
- `services/conversation-brain/tests/unit/test_reading_orchestrator_and_hold_lifecycle_unit.py` (if `ReadingOrchestrator` constructor changes)
- `services/conversation-brain/tests/unit/test_receive_turn_and_queue_unit.py` / `test_priority_gates_and_admin_unit.py` (if `_route_domain_turn` or raw stage writes are asserted)

## Open Questions
None.
