# CHG-002: Conversation Brain Maintainability, Flow Orchestration & Scalable Workers

Status: verified
Size: Full
Date: 2026-12-29

## Request
> `/change @docs/tech/brain-refactor-blueprint.md Follow the change request and blueprint, test it accurately as this is a major change.`
> `create the documents and update the dag accordingly but wait for CHG-001 to finish then only it can start.`

Refactor `services/conversation-brain` per `docs/tech/brain-refactor-blueprint.md` across four incremental rollout phases—centralized prompts, centralized copy/buttons, declarative flow orchestration + opt-in Goal-Guided Responder + short DB locks/split reading modules, and concurrent dedicated queue-ready workers + atomic callback notifications—while gating the planned `C2` phase on `C1` (`CHG-001`) completing first.

## Why
Today `conversation-brain` is hard to evolve safely and will bottleneck under concurrent traffic:
- All 10 LLM prompts and JSON schemas are scattered inline across 5 Python modules with no prompt versioning or logging.
- User-facing Hinglish (and mixed English) replies and button builders are hardcoded across 14 files, ignoring the user's detected language.
- Turn routing lives in a 1,956-line `ProcessTurnUseCase` `if/elif` waterfall, `ReadingOrchestrator` is 1,831 lines, `state.stage` is mutated in 28 unguarded places (leaving `FlowStage.PAID_PROBING` unused), and several slow LLM/HTTP calls still run while holding a per-user `FOR UPDATE` database lock.
- Users experience a jarring jump between robotic static replies (`legacy`) and warmer LLM responses (`conv_v2` / readings).
- Background turn processing runs as a single sequential polling loop inside the API process (sleeping `1.0s` every tick), so one 15–30s reading stalls other users.
- `PaymentConfirmedUseCase` and `CreditsReleasedUseCase` send WhatsApp notices *before* recording `processed_events`, leaving a crash window for duplicate sends or lost notices.

## Today
- **Prompts & schemas (10 call sites across 5 files; zero templates in `services/llm/`):**
  - `adapters/providers/llm_scripture_adapter.py:14-53` (`scripture_remedy_enrichment`, `_SCRIPTURE_SCHEMA`, inline instructions)
  - `application/compaction_service.py:26-29,137` (`context_empathy`, `_COMPACTION_INSTRUCTIONS`)
  - `application/process_turn_use_case.py:97-105,1594-1599` (`live_agent`, `_CONV_V2_OUTPUT_SCHEMA`, inline instructions)
  - `application/process_turn_use_case.py:1873-1878` (`chat`, inline side-talk instructions)
  - `application/reading_orchestrator.py:1029,1073,1769,1801` (`free_reading`/`paid_reading`, SAAR, `followup_classifier`, `followup_chat` via `domain/reading_rules.py:39-46`)
  - `application/shadow_trial_runner.py:19-42,202-208,245-250` (`live_agent` + `quality_judge` schemas and inline instructions)
  - Zero `prompt_id` or `prompt_version` structured logging anywhere in `conversation-brain`.
- **Copy & buttons (14 files; no i18n catalog):**
  - Inline user-facing copy in 6 `domain/` files (`birth_rules.py`, `crisis_gate.py`, `flows/legacy_flow.py`, `language_rules.py`, `priority_gates.py`, `probing_rules.py`) and 8 `application/` files (`birth_collection_service.py`, `chart_reuse_service.py`, `credits_released_use_case.py`, `delayed_flow_use_case.py`, `payment_confirmed_use_case.py`, `process_turn_use_case.py`, `reading_orchestrator.py`, `receive_turn_use_case.py`).
  - `domain/language_rules.py:181-299` detects `hindi`, `english`, `hinglish`, but static replies ignore `language` (e.g., `legacy_flow.py:194-200` discards `language`).
  - Interactive button builders split across `domain/probing_rules.py:227-247`, `domain/language_rules.py:278-289`, and `application/birth_collection_service.py:868-875`.
- **Flows, stage mutations, locks & reading orchestrator:**
  - `application/process_turn_use_case.py` (1,956 lines): `_route_domain_turn` (`:1239-1579`) routes via an 11-branch `if/elif` waterfall inside `async with self._uow_factory() as uow:` holding `states.get_for_update(item.user_id)` (`:540-598`), so slow LLM/HTTP calls (`_try_conv_v2_turn`, `_handle_utr_side_flow`, `BirthCollectionService`, `ChartReuseService`, `_classify_followup`, `_answer_followup`, `_check_entitlement_and_prompt`, side-talk) hold DB locks and connections.
  - `state.stage` is written in **28 unguarded places** across `birth_collection_service.py` (15), `process_turn_use_case.py` (2), and `reading_orchestrator.py` (11). `FlowStage.PAID_PROBING` (`domain/state_machine.py:28`) is never written despite `conversation-brain.md` §7.3 diagramming `post_overview -> paid_probing -> generating_reading`.
  - `evaluate_draft` (`domain/persona_guardrails.py:48-124`) runs only in `ShadowTrialRunner.run` (`:235-241`), not on live conversational replies.
  - `application/reading_orchestrator.py` (1,831 lines) combines probing, follow-up classification/chat, entitlements/paywall, precautionary confirm, chart reuse, LLM reading + SAAR, TTS synthesis, and post-payment startup.
  - `delayed_flow_use_case.py:146-149` sends a static Hinglish paid-probe message (does not call `llm` `paid_probe` task type listed in `conversation-brain.md` §6.2).
- **Workers, ingress & callback consistency:**
  - `worker/runner.py:27-138` runs 4 `asyncio.Task` loops inside the API container (`docker-compose.yml:216` sets `ENABLE_WORKERS=true`); `turn_queue` processes 1 turn sequentially and unconditionally sleeps `1.0s` (`:134-138`); shutdown cancels tasks immediately with no drain or lease release (`:95-102`).
  - `adapters/db/repositories.py:587-637` already claims with `FOR UPDATE OF cs, t SKIP LOCKED LIMIT 1`. `bootstrap.py:126` uses SQLAlchemy default DB pool (no explicit `pool_size`/`max_overflow`/`pool_pre_ping`).
  - `api/router.py:70-226` builds separate command dataclasses per endpoint with no shared `InboundEvent` boundary.
  - `application/payment_confirmed_use_case.py:113-147` and `application/credits_released_use_case.py:127-143` send WhatsApp notices *before* recording `processed_events` / scheduling follow-up jobs.

## After the change
- **Phase 1 — Centralized Prompts (`domain/prompts/`):**
  - All 10 LLM call sites (12 versioned Markdown templates in `domain/prompts/templates/*.md` + centralized JSON schemas in `domain/prompts/schemas.py` + `PromptKey` enum & `render_prompt(...)` in `domain/prompts/registry.py`) live in one package with zero inline prompt strings elsewhere.
  - Every LLM call emits `prompt_id` and `prompt_version` in structured `structlog` logs (no changes to `services/llm` API or `db_brain` tables).
- **Phase 2 — Centralized Copy & Buttons (`domain/copy/`):**
  - All static user-facing strings across the 14 files move into typed `MessageKey`s + JSON templates (`gates.json`, `birth.json`, `payments.json`, `probing.json`) under `domain/copy/templates/`, and all button builders move into `domain/copy/buttons.py`.
  - Hinglish-first rollout: every key provides the exact reviewed `hinglish` copy; `hindi` and `english` entries are supported by schema and fall back automatically to `hinglish` until reviewed translations are added. Automated tests validate all keys, placeholders, and button limits.
  - Paid probe copy in `delayed_flow_use_case.py` is sourced from `domain/copy/` (spec §6.2 updated to reflect static copy rather than an unused `paid_probe` LLM call).
- **Phase 3 — Declarative Flow Graph, Transition Guard, Opt-In Goal-Guided Responder & Short DB Locks:**
  - `domain/flows/` introduces `engine.py` (`FlowNode` protocol, `TurnContext`, `NodeResult`, `FlowRunner`, `NodeTrace`, Mermaid diagram exporter), `transitions.py` (`ALLOWED_STAGE_TRANSITIONS` guard), `graph_default.py` (~40-line declarative flow sequence), and focused per-step modules under `domain/flows/nodes/`.
  - Every stage mutation goes through `StageTransitionGuard`. Under `STRICT_STAGE_TRANSITIONS=true` (default in tests), invalid transitions raise an error; under `STRICT_STAGE_TRANSITIONS=false` (default in production), invalid transitions emit a structured error log + alert and recover cleanly.
  - `FlowStage.PAID_PROBING` is wired in `delayed_flow_use_case.py` when the paid probe is sent, aligning code with `conversation-brain.md` §7.3.
  - Every processed turn emits a structured `NodeTrace` in `structlog` logs (no DB table changes), and `graph_default.py` exports a valid Mermaid diagram directly from code.
  - **Opt-in Goal-Guided Responder (`goal_guided`):** Available as a new opt-in flow (`flow_override` / config flag) alongside `legacy` and `conv_v2` so today's default flow stays untouched until enabled. Driven by a typed `TurnBrief` (`current_goal`, `collected_slots`, `missing_slots`, `mood`, `language`, `allowed_buttons`) supporting multi-slot extraction in a single turn and natural detour handling without losing `current_goal` or `collected_slots`. Hard safety/money/policy gates (crisis, abuse, opt-out, consent, hard refusals, underage, payment/UTR, precautionary credit notices) remain strictly deterministic from `domain/copy/`; conversational stages (`birth_collection`, `probing`, `post_overview`, side-talk) use the Goal-Guided LLM responder guarded by anti-hallucination slot checks + `evaluate_draft`, falling back cleanly to `domain/copy/` on LLM/guardrail failure, and skipping duplicate `shadow` overlay on Goal-Guided turns.
  - **Short DB locks & split reading modules:** Remaining slow LLM/HTTP calls (`conv_v2`, `BirthCollectionService`, `ChartReuseService`, follow-up classify/answer, entitlement/paywall checks, side-talk) move outside the `FOR UPDATE` UoW lock so DB transactions stay short (<50ms). `ReadingOrchestrator` is split into focused application modules (follow-ups, entitlements/paywall, reading generation & delivery).
- **Phase 4 — Concurrent Dedicated Workers, Queue-Ready Ingress & Atomic Callback Notifications:**
  - **Transport-agnostic ingress (`InboundEvent`):** `/v1/turns`, `/v1/callbacks/delivery-status`, `/v1/callbacks/payment-confirmed`, and `/v1/callbacks/credits-released` deserialize into typed `InboundEvent` objects and call shared intake use cases, so replacing REST with a message broker later only requires a thin consumer adapter.
  - **Atomic callback notifications:** Both `PaymentConfirmedUseCase` and `CreditsReleasedUseCase` record `processed_events` (plus `delayed_flow_jobs` / `notified_released_holds`) and enqueue outbound notices into a new lightweight `outbound_notifications` table atomically in a single DB transaction before any external gateway send. Because there is no live traffic yet, `outbound_notifications` is folded directly into the fresh initial schema (`0001_initial_brain_schema.py`) with no incremental migration needed. A worker loop drains `outbound_notifications` idempotently using existing deterministic `idempotency_key`s.
  - **Dedicated concurrent worker (`conversation_brain.worker_main`):**
    - API process runs with `ENABLE_WORKERS=false`; dedicated worker container (`conversation-brain-worker`) runs `python -m conversation_brain.worker_main` in `docker-compose.yml` and `tests/e2e/docker-compose.e2e.yml`.
    - Bounded async turn pool (`TURN_WORKER_CONCURRENCY=20` via `asyncio.Semaphore`), preserving strict per-user serialization via PostgreSQL `FOR UPDATE OF cs, t SKIP LOCKED`.
    - Separate reading bulkhead (`READING_CONCURRENCY=5`) so bursts of heavy 15–30s readings never starve fast onboarding/button turns.
    - Adaptive zero-delay drain: immediately claims next due turn when busy; sleeps with adaptive backoff (`0.1s` → `1.0s`) only when the queue is empty.
    - Explicit DB connection pool config (`DB_POOL_SIZE=20`, `DB_MAX_OVERFLOW=10`, `pool_pre_ping=True`).
    - Graceful `SIGTERM` shutdown: stops claiming new work, drains in-flight tasks up to `WORKER_SHUTDOWN_DRAIN_SEC=30`, and releases leases cleanly on timeout so no turn is lost or double-charged.
- **Core Testing Principle:** Shape tests for the clean target architecture—never preserve awkward legacy internals just to keep old unit tests untouched.

## Stays the same
- Hexagonal architecture boundaries (`D-011`, `D-012`, `import-linter`, `mypy --strict`) — zero new external orchestration frameworks or message brokers (pure Python stdlib in `domain/`, PostgreSQL `db_brain` remains single source of truth).
- All safety & money guarantees: pre-queue crisis bypass + 30-minute crisis check-in, strict priority gates, underage/child-safe guards, `D-022` (chart resolved before charging credits), credit hold heartbeats and settlement outbox, and deterministic `idempotency_key`s.
- Existing HTTP API contracts with `messaging-gateway`, `orders-payments`, `astrology-kundli`, `llm`, `voice-speech`, and `media-storage`.
- Default user-facing flow (`legacy`/`conv_v2` behaviour) remains unchanged until the new Goal-Guided Responder flow is opted in.

## Acceptance criteria
| ID | Given | When | Then |
|----|-------|------|------|
| CHG-002#1 | `conversation-brain` executes any of its 10 LLM call sites | `llm_client.generate(...)` is invoked | Prompt instructions and structured JSON schema come from `domain/prompts/` (`PromptKey` + `.md` template + `schemas.py`), zero inline prompt strings remain outside `domain/prompts/`, and structured logs emit `prompt_id` and `prompt_version` |
| CHG-002#2 | Static user-facing replies or interactive buttons are built anywhere in `conversation-brain` | `render_reply(key, lang, **vars)` or `domain/copy/buttons.py` is called | All 14 modules resolve copy from `domain/copy/templates/*.json` via `MessageKey`; `hindi`/`english` fall back cleanly to `hinglish` when unpopulated; automated tests validate every key, placeholder, and button limit |
| CHG-002#3 | A user turn is processed by `ProcessTurnUseCase` | `FlowRunner` executes `graph_default.py` | Routing runs through single-responsibility `FlowNode`s in `domain/flows/nodes/` (replacing the 1,956-line `if/elif` waterfall), emits a structured `NodeTrace` in logs, and `graph_default.py` exports a valid Mermaid diagram directly from code |
| CHG-002#4 | Code attempts a stage transition (valid or invalid), or `delayed_flow_use_case` sends a paid probe | `StageTransitionGuard` evaluates the transition | Invalid transitions raise when `STRICT_STAGE_TRANSITIONS=true` (tests) and emit a structured error log + alert when `STRICT_STAGE_TRANSITIONS=false` (prod); `delayed_flow_use_case` transitions to `FlowStage.PAID_PROBING` |
| CHG-002#5 | A user is assigned to the opt-in Goal-Guided Responder flow | User sends crisis/consent/payment input vs conversational onboarding/probing/post-overview input, or LLM/guardrail fails | Hard safety/money/consent/precautionary steps stay strictly deterministic from `domain/copy/`; conversational turns use the LLM responder validated by `evaluate_draft`, fall back cleanly to `domain/copy/` on error/rejection, and skip duplicate `shadow` overlay |
| CHG-002#6 | A turn runs slow LLM/HTTP operations (onboarding, city lookup, follow-ups, entitlement checks) | Pre-commit and post-commit phases execute | Slow LLM/HTTP calls execute outside the `FOR UPDATE` UoW lock (short DB transactions), and reading responsibilities are split cleanly into focused modules (follow-ups, entitlements, reading delivery) |
| CHG-002#7 | Inbound REST calls hit `/v1/turns` or `/v1/callbacks/*` | Requests are handled by `api/router.py` | All endpoints deserialize into transport-agnostic `InboundEvent` models and delegate to shared intake use cases with zero HTTP coupling in `domain/` or `application/` |
| CHG-002#8 | `orders-payments` delivers a `payment-confirmed` or `credits-released` callback | `PaymentConfirmedUseCase` or `CreditsReleasedUseCase` executes and crashes or retries | `processed_events`, job/hold records, and an `outbound_notifications` row are committed atomically before any external gateway send; worker drains `outbound_notifications` idempotently with zero duplicate sends or lost notices |
| CHG-002#9 | `conversation-brain-worker` runs alongside `conversation-brain` (`ENABLE_WORKERS=false`) | Turns from multiple users + bursts of heavy readings arrive, or `SIGTERM` is sent | Up to `TURN_WORKER_CONCURRENCY` (default 20) distinct users process concurrently while a single user's turns stay strictly serialized via `SKIP LOCKED`; heavy readings are capped by `READING_CONCURRENCY` (default 5); empty queue backs off `0.1s`→`1.0s`; `SIGTERM` drains up to `WORKER_SHUTDOWN_DRAIN_SEC` (default 30s) and releases leases on timeout; Compose/E2E topologies run the split worker container |
| CHG-002#10 | All updated and new unit, contract, integration, and E2E tests run with test doubles | Full verification runs after `C1` (`CHG-001`) finishes | All tests pass accurately against the new architecture, `make lint` (`ruff`, `mypy --strict`, `import-linter`) passes with zero violations, and `C2` tasks execute only after `C1.2-fix1` is complete |

## Impact
- **Services and folders:**
  - `services/conversation-brain/`: `domain/prompts/`, `domain/copy/`, `domain/flows/` (`engine.py`, `transitions.py`, `graph_default.py`, `nodes/`), `domain/` rules & `state_machine.py`, `application/` (`process_turn_use_case.py`, split reading modules, `birth_collection_service.py`, `chart_reuse_service.py`, `compaction_service.py`, `credits_released_use_case.py`, `delayed_flow_use_case.py`, `payment_confirmed_use_case.py`, `receive_turn_use_case.py`, `shadow_trial_runner.py`, `delivery_status_use_case.py`, `dto.py`), `adapters/providers/llm_scripture_adapter.py`, `adapters/db/` (`models.py`, `repositories.py`), `alembic/versions/0001_initial_brain_schema.py`, `api/router.py`, `worker/` (`runner.py`, `tasks.py`), `worker_main.py`, `bootstrap.py`, `settings.py`, `Dockerfile`, `README.md`, `pyproject.toml` (template package data if needed).
  - `libs/shared/`: `src/shared/ids.py` (register `"ntf_"` ID prefix for `outbound_notifications`, `D-083`) and `tests/unit/test_ids.py`.
  - Infra & root config: `docker-compose.yml`, `tests/e2e/docker-compose.e2e.yml`, `.env.example`, `pyproject.toml` (`import-linter` verification).
- **Specs and contracts:**
  - `docs/tech/services/conversation-brain.md` (§3a, §3b, §4, §6, §7.3, §12, requirements & acceptance tests)
  - `docs/tech/00-baseline.md` (update `D-015` note for dedicated `conversation-brain-worker` process)
  - `docs/tech/01-code-architecture.md` (document `domain/prompts/`, `domain/copy/`, `domain/flows/nodes/`, `worker_main.py` layout)
  - `docs/tech/02-orchestration.md` (worker concurrency/bulkhead, process split, atomic `outbound_notifications` callback flow)
  - `docs/tech/DECISIONS.md` (new `D-082`+ rows)
  - `docs/tech/contracts/api/conversation-brain.yaml` (additive-only: add `goal_guided` to `PATCH /v1/admin/users/{user_id}/routing` `flow_override` enum). Other external contracts (`events.md`, sibling YAMLs): **unchanged**.
- **Database or stored data:**
  - Adds one lightweight `outbound_notifications` table directly into `services/conversation-brain/alembic/versions/0001_initial_brain_schema.py` (fresh schema; no incremental migration since there is no live traffic). No other schema changes (`prompt_id`/`prompt_version` and `NodeTrace` are structured logs only).
- **Money, safety, personal data:**
  - Touches crisis/abuse/opt-out/underage copy sourcing (`domain/copy/`), payment confirmation & credit release atomic outbox (`outbound_notifications`), precautionary confirmation & credit hold lifecycle (preserved while splitting reading modules), and worker lease/SIGTERM safety (no double-charge or dropped turns).
- **Approved tests that will have to change (currently locked in `docs/build/test-lock.json`, unlocked/re-locked via `tests_lock.py`):**
  - Up to all 41 locked test files under `services/conversation-brain/tests/` (`13 contract/`, `11 integration/`, `17 unit/`) as prompts, copy, flow internals, reading modules, worker concurrency, and atomic callback notifications evolve to the target architecture—specifically including:
    - `unit/test_callbacks_delayed_flow_and_pii_unit.py` (`PaymentConfirmedUseCase` / `CreditsReleasedUseCase` enqueue into `outbound_notifications` instead of inline send)
    - `integration/test_callbacks_delayed_flow_and_utr_integration.py` (verify `outbound_notifications` + `delayed_flow_jobs` + `PAID_PROBING`)
    - `integration/test_3_3_multi_flow_integration.py` (`docker-compose.yml` check with `conversation-brain-worker` + `ENABLE_WORKERS=false`)
    - `integration/test_postgres_schema_crisis_queue_and_workers_integration.py` (`worker.tasks` + new `outbound_notifications` table + concurrent worker)
    - `contract/test_3_3_fix1_contract.py`, `contract/test_3_3_multi_flow_contract.py`, `contract/test_admin_endpoints_contract.py`, `contract/test_turns_and_health_contract.py`, `integration/test_priority_gates_and_admin_integration.py` (`enable_workers`, flow/node assertions)
  - `tests/e2e/` (7 locked files; Compose topology & env alignment for `conversation-brain-worker`).
  - `libs/shared/tests/unit/test_ids.py` (locked test; add `"ntf_"` prefix assertion per `D-083`).

## Risks and undo
- **Behavioural drift across 5 tasks:** Splitting `ProcessTurnUseCase` (1,956 lines) and `ReadingOrchestrator` (1,831 lines) while moving slow I/O outside DB locks could subtly alter edge-case ordering or concurrency races. Mitigation: execute in 5 cleanly bounded DAG tasks (`C2.1` Prompts → `C2.2` Copy → `C2.3a` Flows/Guards/Short DB locks/Reading split → `C2.3b` Opt-in Goal-Guided Responder → `C2.4` Workers/Ingress/Atomic callbacks), with thorough unit, contract, Postgres integration, and E2E tests at every task.
- **Fresh DB schema update (`0001_initial_brain_schema.py`):** Existing local dev Postgres volumes built from the old `0001` revision will need a fresh volume reset (`docker compose down -v`) to pick up `outbound_notifications`.
- **Sequencing with `CHG-001`:** `C2` is gated on `C1.2-fix1` completing and `C1` being verified so gateway and brain changes do not collide.
- **Undo:** Standard git revert of the `C2` commits (plus resetting local dev DB volume if `0001_initial_brain_schema.py` is reverted).

## Questions and answers
| Question | Answer | Decision (`D-`) |
|----------|--------|-----------------|
| How should natural AI replies (Goal-Guided Responder) roll out? | Opt-in new flow alongside existing flows (`legacy`/`conv_v2`); safety/money/consent/precautionary stay strictly deterministic; `evaluate_draft` + `domain/copy/` fallback; skip duplicate `shadow` overlay | D-082 |
| How should Hindi and English pre-written replies be handled? | Hinglish-first with automatic fallback to Hinglish until reviewed Hindi/English translations are added | D-082 |
| How should the payment-confirmed & credits-released send-before-record window be closed? | New `outbound_notifications` table for both callbacks, folded directly into the initial DB schema (`0001_initial_brain_schema.py`) since there is no live traffic | D-082 |
| How should the split worker run in local Docker and E2E tests? | Run a separate `conversation-brain-worker` container alongside `conversation-brain` (`ENABLE_WORKERS=false`) in `docker-compose.yml` and `tests/e2e/docker-compose.e2e.yml` | D-082 |
| What worker concurrency, wakeup, pool, and shutdown defaults? | `TURN_WORKER_CONCURRENCY=20`, `READING_CONCURRENCY=5`, adaptive polling (`0.1s`→`1.0s`), DB pool `20 + 10 overflow` + `pool_pre_ping=True`, `WORKER_SHUTDOWN_DRAIN_SEC=30` with lease release on timeout | D-082 |
| Where should `NodeTrace` and `prompt_id`/`prompt_version` be recorded? | Structured service logs (`structlog`) only; zero changes to `services/llm` or DB tables | D-082 |
| How should invalid stage transitions and unused `FlowStage.PAID_PROBING` behave? | Fail loudly in tests (`STRICT_STAGE_TRANSITIONS=true`), log + alert in prod (`false`); wire up `PAID_PROBING` in `delayed_flow_use_case.py` | D-082 |
| Should Phase 3 also move remaining slow LLM/HTTP calls outside the `FOR UPDATE` lock and split `ReadingOrchestrator`? | Yes — move slow calls outside DB locks and split `ReadingOrchestrator` into focused modules (follow-ups, entitlements, reading delivery) | D-082 |
| When should `CHG-002` start relative to `CHG-001`? | Create docs and update DAG now, but gate `C2` on `CHG-001` (`C1.2-fix1`) finishing before any `C2` task starts | D-082 |

## Out of scope
- Changes to `services/llm/` API or moving prompt templates into `services/llm/`.
- Adding an external message broker (Redis/RabbitMQ/SQS/Kafka), PgBouncer, or external orchestration framework (LangGraph/Temporal/DBOS) — this change only makes the ingress and worker boundaries ready for them.
- Writing reviewed Hindi or English translations for all copy keys (schema & fallback are built now; translations can be filled in independently later).
- Changes to external HTTP API contracts with sibling services.
- Unrelated `2.3c-fix2` (`voice-speech` healthcheck contract test).
