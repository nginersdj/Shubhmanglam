# Phase C2 — CHG-002: Conversation Brain Maintainability, Flow Orchestration & Scalable Workers

## Scope
Refactor `services/conversation-brain` per [CHG-002](../../changes/CHG-002/change.md), [brain-refactor-blueprint.md](../../../tech/brain-refactor-blueprint.md), `D-082`, and `D-083` (`REQ-CONV-027`–`REQ-CONV-032`), **gated on `C1.2-fix1` (`CHG-001`) finishing first**:
1. Centralize all 10 LLM prompts & structured JSON schemas into `domain/prompts/` with `prompt_id` + `prompt_version` structured logging.
2. Centralize static user-facing copy & interactive buttons from 14 files into `domain/copy/` (Hinglish-first JSON templates with automatic fallback for `hindi`/`english`).
3. Replace the `ProcessTurnUseCase` waterfall with a declarative `FlowNode` graph (`domain/flows/`), `NodeTrace` logs, Mermaid export, centralized `ALLOWED_STAGE_TRANSITIONS` guard (`STRICT_STAGE_TRANSITIONS` toggle), wired `FlowStage.PAID_PROBING`, short DB locks (slow LLM/HTTP outside `FOR UPDATE` UoW), and split reading modules (`followup_service.py`, `entitlement_service.py`, `reading_orchestrator.py`).
4. Add opt-in `goal_guided` Responder flow driven by typed `TurnBrief` (`current_goal`, `collected_slots`, `missing_slots`, `mood`, `language`, `allowed_buttons`), multi-slot extraction, natural detour handling, `<18`/`<12` age gate + out-of-lock city resolution, `evaluate_draft` + `domain/copy/` fallback, deterministic hard gates, and no duplicate `shadow` overlay.
5. Standardize REST intake onto transport-agnostic `InboundEvent`; register `"ntf_"` in `libs/shared/src/shared/ids.py`; close the send-before-record window in `PaymentConfirmedUseCase` and `CreditsReleasedUseCase` (preserving `D-056`/`D-057`) via `outbound_notifications` folded into fresh `0001_initial_brain_schema.py`; split `conversation-brain-worker` (`conversation_brain.worker_main`, `ENABLE_WORKERS=false` on API, `TURN_WORKER_CONCURRENCY=20`, `READING_CONCURRENCY=5`, adaptive `0.1s`–`1.0s` polling, DB pool `20+10`, `30s` `SIGTERM` drain + `40s` Docker `stop_grace_period`).

## Out of Scope
- Editing `services/llm/` or moving prompt templates into `services/llm/`.
- Adding an external message broker (Redis/RabbitMQ/SQS/Kafka), PgBouncer, or external orchestration framework.
- Writing reviewed Hindi/English copy translations (schema & Hinglish fallback are built now).
- Unrelated `2.3c-fix2` (`voice-speech` healthcheck test).

## Tasks in Order (Sequential — No Parallel-Safe Pairs)
1. `C2.1` (`depends_on: ["C1.2-fix1"]`): Centralize prompts & JSON schemas (`domain/prompts/`).
2. `C2.2` (`depends_on: ["C2.1"]`): Centralize static copy & interactive buttons (`domain/copy/`).
3. `C2.3a` (`depends_on: ["C2.2"]`): Declarative `FlowNode` graph, `StageTransitionGuard`, `PAID_PROBING`, short DB locks & `ReadingOrchestrator` split.
4. `C2.3b` (`depends_on: ["C2.3a"]`): Opt-in `goal_guided` Responder (`TurnBrief`, multi-slot extraction, detour handling, guardrails & fallback).
5. `C2.4` (`depends_on: ["C2.3b"]`): `InboundEvent`, `"ntf_"` ID prefix, atomic `outbound_notifications` in `0001_initial_brain_schema.py`, concurrent `conversation-brain-worker` & Compose/E2E split.

## Contracts Used & Produced
- **Updated (additive-only):** `docs/tech/contracts/api/conversation-brain.yaml` (`flow_override` enum adds `goal_guided`).
- **Preserved unchanged:** All sibling HTTP contracts (`messaging-gateway.yaml`, `orders-payments.yaml`, `astrology-kundli.yaml`, `llm.yaml`, `voice-speech.yaml`, `media-storage.yaml`, `events.md`).

## Test Strategy
- **Core Principle:** Shape tests for the clean target architecture — unlock, update, and re-lock affected tests via `tests_lock.py` rather than preserving legacy internals.
- **Unit (`>=80%` coverage on `domain/` & `application/`):** Prompt registry & zero-inline-prompt AST check; copy catalog key/placeholder/fallback/button-limit checks; each `FlowNode`, `StageTransitionGuard` (`strict=True` vs `False`), Mermaid export, `NodeTrace`, split reading modules; `goal_guided` `TurnBrief` multi-slot extraction, anti-hallucination, detour handling, `<18`/`<12` age gate, `evaluate_draft` fallback; `InboundEvent`, atomic `outbound_notifications` enqueue/drain (`Uncertain` 0-retry, `D-056`/`D-057`), `libs/shared` `"ntf_"` prefix.
- **Contract:** OpenAPI contract for `flow_override="goal_guided"`, `.env.example` & Compose split topology (`conversation-brain` `ENABLE_WORKERS=false`, `conversation-brain-worker` `stop_grace_period: 40s`, `depends_on: service_healthy`), `make lint` (`ruff`, `mypy --strict`, `import-linter`).
- **Integration (real Postgres 18):** Fresh `0001_initial_brain_schema.py` migration with `outbound_notifications`; concurrent multi-user turns (`TURN_WORKER_CONCURRENCY`) vs single-user `SKIP LOCKED` serialization; `READING_CONCURRENCY` bulkhead; `SIGTERM` drain & safe lease release; atomic payment/credit callbacks + `PAID_PROBING` delayed flow.
- **E2E (fake mode):** Full Docker Compose E2E suite running split `conversation-brain` + `conversation-brain-worker`.
- **Human Checks:** Fresh local stack startup (`docker compose down -v && docker compose up`) and optional live-provider smoke check on `goal_guided` cohort.

## Integration Points with Earlier Phases
- Depends on `C1` (`C1.2-fix1`) finishing before `C2.1` starts.
- Integrates with `P8` (`conversation-brain`), `P9` (`messaging-gateway` outbound/reachability contracts), `P3` (`orders-payments` callbacks & holds), `P4` (`astrology-kundli` out-of-lock location resolution), `P2` (`llm` `live_agent`/`chat`/`free_reading`/`paid_reading`/`context_empathy`/`quality_judge`/`scripture_remedy_enrichment`), and `P10` (`tests/e2e/`).

## Done Criteria
- `C2.1`, `C2.2`, `C2.3a`, `C2.3b`, `C2.4` all `done` with locked tests updated and verified.
- `make lint` (`ruff`, `mypy --strict`, `import-linter`), `tests_lock.py check`, `check_dag.py`, all `conversation-brain` unit/contract/integration tests, `libs/shared` tests, and fake-mode `tests/e2e/` pass.
- `phase-verifier` approves `C2` and `CHG-002` is set to `Status: verified`.
