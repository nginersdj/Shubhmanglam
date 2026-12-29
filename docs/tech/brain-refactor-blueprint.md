# `conversation-brain` Maintainability & Flow Orchestration Blueprint

> [!NOTE]
> This is a design discussion and handoff document grounded in the current codebase (`services/conversation-brain` and `services/llm`). Before implementing any code changes, start with `/change` per repo rules (`AGENTS.md`) so the formal change PRD is created under `docs/build/changes/CHG-NNN/change.md` and any new architecture decisions are recorded in `docs/tech/DECISIONS.md`.
> This document intentionally contains no requirement IDs so `check_dag.py` remains unaffected.

---

## 1. Current State Diagnosis

| Concern | Current Reality in Code | Why It Hurts Maintenance |
| :--- | :--- | :--- |
| **Flows & Routing** | 1,900-line `process_turn_use_case.py` with an 11-branch `if/elif` waterfall in `_route_domain_turn`; `state.stage` mutated in **28 places** across 3 files with no transition guard (`FlowStage.PAID_PROBING` unused). | Hard to visualize end-to-end flow, risky to insert/reorder steps, no per-turn execution trace. |
| **Responses & Buttons** | Hardcoded Hinglish (and some English) strings scattered inline across **14 files** (6 in `domain/`, 8 in `application/`). No i18n lookup table despite `language_rules.py` detecting `hindi`, `hinglish`, and `english`. | Changing tone/copy or adding Hindi/English requires hunting across 14 Python modules. |
| **Prompts & Schemas** | `services/llm` holds **zero** prompt templates (only `TaskProfile` routing/limits). All **10 `llm_client.generate(...)` calls** construct prompts across 5 files in `conversation-brain` (inline strings, module constants, and `domain/reading_rules.py`). | No single place to read, diff, version, or A/B-test prompts cleanly. |
| **Robotic vs. Human Feel** | `legacy` flow uses static templates, regex prechecks, and rigid stage prompts; `conv_v2` (natural LLM-driven onboarding) only runs post-consent and pre-free-overview, then falls back silently to `legacy`; `agent_trial` runs as a post-hoc candidate/judge overlay. | Users experience a jarring jump between robotic form-filling (`legacy`) and warmer LLM responses (`conv_v2` / readings). |

---

## 2. Target Package Structure (Zero New Dependencies)

Keeps existing hexagonal boundaries (`D-011`, `D-012`, `import-linter`) intact while separating **wiring**, **copy**, and **prompts**:

```text
services/conversation-brain/src/conversation_brain/
└── domain/
    ├── flows/
    │   ├── engine.py            # FlowNode protocol, TurnContext, NodeResult, FlowRunner, NodeTrace, Mermaid export
    │   ├── transitions.py       # ALLOWED_STAGE_TRANSITIONS guard (replaces 28 unguarded writes)
    │   ├── graph_default.py     # ~40-line declarative flow sequence (single source of truth)
    │   └── nodes/               # 1 focused file per step (gates, language, utr, conv_v2, birth, city, probing, reading...)
    │
    ├── copy/                    # Single home for all static replies & buttons
    │   ├── catalog.py           # MessageKey enum + render_reply(key, lang, **vars) -> ReplySpec
    │   ├── buttons.py           # Centralized interactive button builders
    │   └── templates/           # JSON files keyed by MessageKey -> {hinglish, hindi, english}
    │       ├── gates.json
    │       ├── birth.json
    │       ├── payments.json
    │       └── probing.json
    │
    └── prompts/                 # Single home for all 10 LLM prompts + structured JSON schemas
        ├── registry.py          # PromptKey enum + render_prompt(key, **vars) -> PromptSpec(task_type, version, instructions, schema)
        ├── schemas.py           # CONV_V2, LIVE_AGENT, QUALITY_JUDGE, FOLLOWUP, SCRIPTURE schemas
        └── templates/           # Versioned Markdown (.md) files with lightweight header (task_type, version, schema)
            ├── conv_v2_agent.md
            ├── free_reading.md
            ├── paid_reading.md
            ├── reading_saar.md
            ├── followup_classifier.md
            ├── followup_chat.md
            ├── probing_companion.md
            ├── compaction.md
            ├── shadow_live_agent.md
            ├── shadow_quality_judge.md
            └── scripture_remedy.md
```

---

## 3. Target Two-Phase Turn Architecture

```mermaid
flowchart TD
    A["Inbound Turn (DB locked per user)"] --> B["Phase A: In-Transaction FlowRunner"]
    B --> C["Hard Safety & Priority Gates"]
    C -- "blocked / crisis" --> D["Commit State + Exit"]
    C -- "continue" --> E["Event / State Context Assembly"]
    E --> F["Declarative Node Graph (graph_default.py)"]
    F --> G["StageTransitionGuard + NodeTrace"]
    G --> H["Commit User + State + Outbound Messages"]
    H --> I["Phase B: Post-Commit Effects (Idempotent)"]
    I --> J["Payment Resend / Shadow Trial / Alerts / Gateway Send / ReadingOrchestrator"]
```

---

## 4. Agreed Decisions So Far

| Area | Decision | Rationale |
| :--- | :--- | :--- |
| **Flow Orchestration** | In-house **`FlowNode` + Event-State** graph in `domain/flows/` | Zero new deps, fits `D-011`/`D-012`, easy to inspect/reorder/test, auto-exports Mermaid + `NodeTrace`. |
| **Responses & Prompts** | Centralize into `domain/copy/` (JSON templates) and `domain/prompts/` (versioned `.md` + `schemas.py`) | Eliminates 14-file copy scatter and 5-file prompt scatter; enables Hindi/English/Hinglish and prompt versioning. |
| **Human Feel** | Hybrid **Event-State + Goal-Guided Responder** | Deterministic gates & state reducer own *what* happens; LLM responder owns *how* Pandit ji speaks (with `evaluate_draft` guardrails + static fallback). |
| **Scaling & Durability** | Keep PostgreSQL (`db_brain`) for now; fix **internal worker concurrency** and keep ingress **queue-ready** | Easily handles 10k+ users with zero extra cluster; clean seam to swap REST → message broker or plug in DBOS/Temporal later. |

---

## 5. Internal Worker & Queue-Ready Architecture (10k+ Users)

Today `BrainWorkerRunner` runs **1 sequential `asyncio.Task`** polling `turn_queue` every `1.0s` inside FastAPI (`enable_workers`). At scale, a single 15–30s paid reading blocks all other users in that process.

### Target Internal Architecture

```mermaid
flowchart LR
    subgraph Ingress ["Ingress Layer (Swappable)"]
        REST["Today: FastAPI REST (/v1/turns, /v1/callbacks/*)"]
        MQ["Future: Queue Consumer (Redis / RabbitMQ / SQS / Kafka)"]
    end

    REST --> Intake["Typed InboundEvent Intake (Crisis Gate + Dedup by turn_id/event_id)"]
    MQ --> Intake
    Intake --> DBQ[("db_brain: turn_queue_items + event tables")]

    subgraph WorkerPod ["Dedicated Worker Process (Horizontally Scalable)"]
        Pool["Bounded Async Pool (asyncio.Semaphore N=20..50)"]
        Fast["Fast Lane: Turn Processing (FlowRunner)"]
        Slow["Slow Lane: Heavy Readings (ReadingOrchestrator)"]
        Aux["Aux Loops: Outbox, Delayed Jobs, Crisis Check-ins"]
    end

    DBQ -- "FOR UPDATE OF cs, t SKIP LOCKED\n(1 turn/user, N users in parallel)" --> Pool
    Pool --> Fast
    Fast -- "bounded reading semaphore" --> Slow
    DBQ --> Aux
```

### Key Design Mechanics

1. **Transport-Agnostic Ingress (`InboundEvent`):**
   - Both today's REST endpoints (`/v1/turns`, `/v1/callbacks/payment-confirmed`, `credits-released`, `delivery-status`) and a future broker consumer deserialize payloads into the exact same typed `InboundEvent` objects and call the same intake use cases.
   - Switching from REST to a message queue later touches **only** the thin consumer adapter — `FlowNode`s, `copy/`, `prompts/`, and `ReadingOrchestrator` stay 100% untouched.
   - Deduplication (`turn_id`, `processed_events`) stays in `db_brain`, making at-least-once broker delivery automatically idempotent.

2. **Decouple API Pods from Worker Pods:**
   - API process runs with `enable_workers=False` (stays fast, handles intake + admin + health).
   - Dedicated worker entrypoint (`conversation_brain.worker_main`) runs the background loops so API and workers scale independently.

3. **Bounded Concurrent Async Pool (Replacing Sequential 1-at-a-Time Polling):**
   - Each worker process runs up to `TURN_WORKER_CONCURRENCY` (e.g., `20–50`) concurrent `asyncio` tasks gated by an `asyncio.Semaphore`.
   - PostgreSQL's `FOR UPDATE OF cs, t SKIP LOCKED` already guarantees **strict per-user serialization** (at most 1 active turn per user across all tasks and all worker pods) while letting dozens of *different* users run in parallel.
   - **Zero-delay drain when busy:** When a claim returns a turn, immediately claim again; only sleep (adaptive backoff `0.1s → 1.0s`, or optional Postgres `LISTEN/NOTIFY`) when the queue is empty.
   - **Bulkhead for heavy readings:** Gate `ReadingOrchestrator` (15–30s LLM + TTS) with its own `READING_CONCURRENCY` semaphore so a burst of paid readings never starves fast onboarding/button replies.

4. **Short DB Transactions + Graceful Shutdown:**
   - Keep the existing pre-commit (short DB lock, <50ms) / post-commit (LLM, TTS, astrology, gateway HTTP calls outside DB transaction) split so DB connections are never held during slow I/O.
   - On `SIGTERM`, stop claiming new work and drain in-flight tasks cleanly before exit (releasing leases on timeout).
   - Add PgBouncer + retention/archival policy for `turn_queue_items`, `chat_messages`, and `shadow_trial_logs` as volume grows.

5. **Fix Callback Consistency (`PaymentConfirmedUseCase`):**
   - Record `processed_events` + enqueue outbound confirmation/job atomically before sending external messages (closing the current send-before-record window).

---

## 6. Incremental Rollout Plan

1. **Phase 1 — Centralize Prompts (`domain/prompts/`):** Move all 10 LLM call sites to `.md` templates + `schemas.py` + `registry.py`; log `prompt_id` and `prompt_version`.
2. **Phase 2 — Centralize Copy & Buttons (`domain/copy/`):** Extract static strings from all 14 files into typed `MessageKey`s + JSON templates (`hinglish`, `hindi`, `english`) with automated placeholder validation tests.
3. **Phase 3 — Declarative Flow Graph (`domain/flows/`):** Introduce `FlowNode`, `FlowRunner`, `NodeTrace`, Mermaid export, and `ALLOWED_STAGE_TRANSITIONS`; wrap existing `_route_domain_turn` branches without changing behavior, then evolve into the unified Event-State + Goal-Guided Responder.
4. **Phase 4 — Concurrent Dedicated Workers & Queue-Ready Ingress:** Split worker entrypoint, add bounded async worker pool + reading bulkhead + adaptive drain + graceful shutdown, and unify typed `InboundEvent` intake so REST → Queue later is a drop-in swap.

---

## 7. Ready-to-Use `/change` Handoff Instruction

Paste the block below (or point `/change` to this file) when starting the formal change workflow:

> **Change Request: Refactor `conversation-brain` for Maintainable Flows, Copy, Prompts, Human-Like Orchestration, and Scalable Queue-Ready Workers**
>
> **Reference blueprint:** `docs/tech/brain-refactor-blueprint.md`
>
> **Size:** Full (touches `conversation-brain` orchestration, flow structure, worker concurrency, and callback consistency; stays within `conversation-brain` with no changes to `services/llm` or external contracts unless approved).
>
> **Core Engineering Principle (Non-Negotiable):**
> - **Shape the tests for the task — never shape or compromise the task to fit existing tests.** Do not preserve awkward legacy internals, private method shapes, or scattered routing just to keep old unit tests untouched. Design the cleanest target architecture first, then update/add tests to verify the real target behavior.
>
> **What Should Change (4 Phases):**
> 1. **Centralize Prompts (`domain/prompts/`):** Move all 10 LLM prompts and structured JSON schemas out of inline code into versioned `.md` templates + `schemas.py` + `registry.py`, and log `prompt_id` + `prompt_version` on every LLM call.
> 2. **Centralize Responses & Buttons (`domain/copy/`):** Move all hardcoded user-facing strings and button builders out of the 14 `domain/` and `application/` files into typed `MessageKey`s + JSON templates (`hinglish`, `hindi`, `english`) with automated key/placeholder validation.
> 3. **Declarative `FlowNode` + Event-State Orchestration (`domain/flows/`):**
>    - Replace the 1,900-line `if/elif` waterfall in `ProcessTurnUseCase` with explicit, single-responsibility `FlowNode`s, a ~40-line declarative flow definition, centralized `ALLOWED_STAGE_TRANSITIONS` guard, per-turn `NodeTrace`, and auto-generated Mermaid diagram.
>    - Move toward a unified **Event-State + Goal-Guided Responder** model where deterministic gates/reducers own *what* happens and a goal-guided LLM responder handles natural, non-robotic conversation (guarded by `evaluate_draft` with static `domain/copy/` fallback on failure).
> 4. **Concurrent Dedicated Workers & Queue-Ready Ingress:**
>    - Decouple API process (`enable_workers=False`) from a dedicated worker entrypoint (`worker_main`).
>    - Replace single-loop sequential `turn_queue` polling with a bounded concurrent `asyncio.Semaphore` worker pool (preserving per-user serialization via PostgreSQL `FOR UPDATE OF cs, t SKIP LOCKED`), adaptive zero-delay drain when busy, a separate concurrency bulkhead for heavy `ReadingOrchestrator` jobs, and graceful `SIGTERM` drain.
>    - Standardize all inbound REST endpoints (`/v1/turns`, `/v1/callbacks/*`) onto a transport-agnostic `InboundEvent` intake boundary so switching from REST to a message queue/broker later requires only a thin consumer adapter.
>    - Close the send-before-record window in `PaymentConfirmedUseCase` (record event/job atomically before external sends).
>
> **What Must Stay As It Is:**
> - Hexagonal architecture boundaries (`D-011`, `D-012`, `import-linter`, `mypy --strict`) — zero new external orchestration frameworks/brokers in this change (pure Python stdlib in `domain/`, PostgreSQL `db_brain` remains single source of truth).
> - All safety & money guarantees: pre-queue crisis bypass + 30-min check-in, strict priority gates, underage/child-safe guards, D-022 (chart before charging credits), credit hold heartbeats and settlement outbox, and deterministic `idempotency_key`s.
> - Existing HTTP API contracts with `messaging-gateway`, `orders-payments`, `astrology-kundli`, `llm`, `voice-speech`, and `media-storage`.
>
> **Failure Behavior:**
> - LLM/responder failure falls back cleanly to deterministic `domain/copy/` replies.
> - Invalid stage transitions fail loudly in tests and emit structured error logs/alerts in production.
> - Worker crashes or `SIGTERM` never double-charge or lose turns (leases expire/release cleanly; dedup remains idempotent).
>
> **How We Will Know It Works:**
> - Editing a prompt, a user-facing reply, or a flow step requires touching only one obvious file (`domain/prompts/`, `domain/copy/`, or `domain/flows/`).
> - Every turn emits a clear `NodeTrace` and the full flow can be rendered as a Mermaid diagram directly from code.
> - Multiple users' turns and heavy readings process concurrently in the worker without blocking each other, while a single user's turns remain strictly serialized.
> - Updated and new tests verify each node, transition guard, copy/prompt registry, concurrent worker behavior, and end-to-end flows with test doubles.
