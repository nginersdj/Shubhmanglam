# Shubhmanglam v1 Build Plan

*Services are ordered strictly by dependency topology (leaf services first → mid-tier services → orchestrator → front door → E2E verification). Each task is sized for a single focused coding session.*

**Always read before any task:** `docs/tech/00-baseline.md`, `docs/tech/01-code-architecture.md`, `docs/tech/02-orchestration.md`, and `docs/tech/DECISIONS.md`.

---

## Phase 0 — Monorepo Scaffold & Shared Library (`libs/shared/`)

- [x] **Task 0.1 — Workspace, Docker Compose & Postgres 18 Init**
  - **Read:** `docs/tech/00-baseline.md`, `docs/tech/01-code-architecture.md`
  - **Deliverables:** Root `pyproject.toml` (`uv` workspace, `ruff`, `mypy --strict`, `import-linter`), `docker-compose.yml` (`postgres:18-alpine` + init script creating all 7 DBs: `db_gateway`, `db_voice`, `db_llm`, `db_brain`, `db_astrology`, `db_orders`, `db_media` + `/data/media` volume), `Makefile` (`up`, `down`, `lint`, `test`), `.env.example`, GitHub Actions CI workflow.
  - **Acceptance Tests:** `docker compose up -d postgres` creates all 7 logical databases; `make lint` passes on empty workspace.

- [x] **Task 0.2 — `libs/shared/` Cross-Cutting Utilities**
  - **Read:** `docs/tech/00-baseline.md`, `docs/tech/01-code-architecture.md`, `docs/tech/contracts/events.md`
  - **Deliverables:** `envelope.py` (`ApiResponse`, `Money`, `PaginationCursor`), `ids.py` (prefixed UUIDv7), `errors.py` (`DomainError` + FastAPI handler), `auth.py` (`verify_internal_api_key`, `verify_admin_api_key`, HMAC-SHA256 helper), `logging.py` (`structlog` JSON + `trace_id`/`turn_id`), `alerts.py` (`AlertSink`, `StdoutJsonAlertSink`, `WebhookAlertSink`), `kv_store.py` (Postgres `KeyValueStore` + `LockStore`), `config_store.py` (`RuntimeConfigStore` w/ 30s cache), `http_client.py`.
  - **Acceptance Tests:** Unit tests for UUIDv7 prefixes, envelope serialization, HMAC verification, `KeyValueStore` TTL expiry, `RuntimeConfigStore` invalidation, and `AlertSink`.

---

## Phase 1 — Leaf Services (No Internal Service Dependencies)

### 1A. `media-storage` (`:8007`, `db_media`)
- [x] **Task 1.1 — `media-storage` Core, Local Volume Adapter & API**
  - **Read:** `docs/tech/services/media-storage.md`, `docs/tech/contracts/api/media-storage.yaml`, `docs/tech/contracts/ownership.md`
  - **Deliverables:** Alembic migrations (`media_records`, `temp_access_links`, `idempotency_records`, `cleanup_runs`, `service_config`), `LocalVolumeStorageAdapter` (atomic writes to `/data/media`), `HttpxSourceFetcher` (30s timeout + transient retry), sliding temp-link logic (5m base / +3m extension), all `/v1/media*`, `/v1/internal/download/{token}`, `/v1/admin/*`, `/healthz`, `/readyz`, `Dockerfile`.
  - **Acceptance Tests:** `AT-MEDIA-001` through `AT-MEDIA-008`, `AT-MEDIA-010`, `AT-MEDIA-011`, `AT-MEDIA-012`.

- [x] **Task 1.2 — `media-storage` Daily Cleanup Worker & Integration Tests**
  - **Read:** `docs/tech/services/media-storage.md` (§3b, §6.6)
  - **Deliverables:** `worker/runner.py` (`02:00 IST` daily TTL cleanup + expired temp-link hygiene), Docker Compose wiring.
  - **Acceptance Tests:** `AT-MEDIA-009` + Postgres integration test proving zero orphan files on disk.

### 1B. `llm` (`:8003`, `db_llm`)
- [x] **Task 1.3 — `llm` Core, Fernet Keys, Budgets, Circuit Breaker & Providers**
  - **Read:** `docs/tech/services/llm.md`, `docs/tech/contracts/api/llm.yaml`, `docs/tech/contracts/ownership.md`
  - **Deliverables:** Alembic migrations (`llm_provider_keys`, `llm_task_profiles`, `llm_budget_policies`, `llm_budget_counters`, `llm_usage_logs`, `kv_store`, `service_config`), Fernet cipher, Postgres `KeyValueStore` 24h cache & circuit breaker (3 failures → 60s) + `15m` expired-cache cleanup worker, all 5 provider adapters (`anthropic`, `openai`, `gemini`, `groq`, `cerebras`) + `FakeProviderAdapter`, `POST /v1/generate`, `/v1/admin/*`, `Dockerfile`.
  - **Acceptance Tests:** `AT-LLM-01` through `AT-LLM-13` (including PII-zero log assertion).

- [x] **Task 1.4 — `tools/eval-cli` Offline Evaluation CLI**
  - **Read:** `docs/tech/services/llm.md`, `docs/tech/contracts/api/llm.yaml`
  - **Deliverables:** Minimal Python CLI calling `POST http://llm:8003/v1/generate` with `task_type="evaluation"`, `execution_mode="Offline"`.
  - **Acceptance Tests:** `AT-LLM-03` end-to-end against `llm` container.

### 1C. `orders-payments` (`:8006`, `db_orders`)
- [x] **Task 1.5 — `orders-payments` Wallet, Ledger, Catalog, Discounts & Hold Lifecycle**
  - **Read:** `docs/tech/services/orders-payments.md`, `docs/tech/contracts/api/orders-payments.yaml`, `docs/tech/contracts/ownership.md`
  - **Deliverables:** Alembic migrations (all 14 tables + partial unique indexes for Single Active Hold & unique active UTR), `discount_engine.py`, `entitlement_pipeline.py`, FIFO `credit_grants`, idempotent `CheckEntitlement`, `ReserveHold`, `HeartbeatHold`, `CommitHold`, `ReleaseHold`, `DirectSpend`, `CatalogOffers`, `BalanceHistory`.
  - **Acceptance Tests:** `AT-PAY-01` through `AT-PAY-08` (≥80% coverage on `domain/` & `application/`).

- [x] **Task 1.6 — `orders-payments` Razorpay, Manual UPI Claims, Workers & Outbox**
  - **Read:** `docs/tech/services/orders-payments.md` (§3b, §6.7–6.9, §8), `docs/tech/contracts/events.md`
  - **Deliverables:** `RazorpayAdapter` + `FakeRazorpayAdapter`, UPI deep-link builder, 72h HMAC approval tokens, `/v1/payments/start`, `/v1/webhooks/razorpay`, `/v1/manual-claims`, `/v1/admin/*`, `worker/` (30s orphan hold auto-release, 5m claim expiry, 5s webhook/outbox dispatcher), `worker/anonymize.py`, `Dockerfile`.
  - **Acceptance Tests:** `AT-PAY-09` through `AT-PAY-015`.

---

## Phase 2 — Mid-Tier Services (Depend on `media-storage` / `llm`)

### 2A. `astrology-kundli` (`:8005`, `db_astrology`)
- [x] **Task 2.1 — `astrology-kundli` Gazetteer, `pyswisseph` + Prokerala Engines & Vedic Rules**
  - **Read:** `docs/tech/services/astrology-kundli.md`, `docs/tech/contracts/api/astrology-kundli.yaml`
  - **Deliverables:** Bundled `indian_gazetteer.json` + `ephe/*.se1`, Alembic migrations, `AstrologyCalculationEngine` protocol + `ProkeralaEngine` (15s timeout) + `SwissEphEngine` (`pyswisseph` Lahiri/Mean Node), D1/D9/Vimshottari Dasha/all 24 Yogas & Doshas, `POST /v1/locations/resolve`, `POST /v1/kundlis`, `GET /v1/kundlis/{id}`.
  - **Acceptance Tests:** `AT-ASTRO-01` through `AT-ASTRO-06`, `AT-ASTRO-10` (proving `≤0.01°` longitude & `≤1 day` Dasha parity).

- [x] **Task 2.2 — `astrology-kundli` Transits, `Pillow` Chart Renderer & Worker**
  - **Read:** `docs/tech/services/astrology-kundli.md` (§3b, §6.4–6.5)
  - **Deliverables:** 30m Jupiter/Saturn & 48m top-2 marriage timing windows (`GET /v1/kundlis/{id}/transits`), `Pillow` `1080×1350` parchment North Indian PNG renderer + bundled Devanagari/Latin fonts, `MediaStorageClient` upload (`POST /v1/kundlis/{id}/chart-image`), `00:05 IST` daily transit cache worker, `/v1/admin/*`, `Dockerfile`.
  - **Acceptance Tests:** `AT-ASTRO-07`, `AT-ASTRO-08`, `AT-ASTRO-09`, `AT-ASTRO-11`.

### 2B. `voice-speech` (`:8002`, `db_voice`)
- [x] **Task 2.3 — `voice-speech` Script Prep, Meaning Guard, Budgets & STT/TTS Core**
  - **Read:** `docs/tech/services/voice-speech.md`, `docs/tech/contracts/api/voice-speech.yaml`
  - **Deliverables:** Alembic migrations (`persona_profiles`, `stt_transcript_cache`, `daily_voice_counters`, `voice_usage_logs`, `voice_provider_health`, `service_config`), `script_prep.py`, `meaning_guard.py`, `budget_rules.py` (120k TTS w/ 30% paid reserve, 1k STT min), `ProviderRegistry` + Navana/Bolna/Local/Fake adapters, `AudioProcessor` (`ffmpeg`/`ffprobe` OGG/Opus + pause stitching per `D-017`), `POST /v1/stt`, `POST /v1/tts`, `/v1/admin/*`, daily `02:30 IST` cache/usage cleanup worker, `Dockerfile`.
  - **Acceptance Tests:** Acceptance Tests #1–#15 from `docs/tech/services/voice-speech.md` §13.

---

## Phase 3 — Central Orchestrator (`conversation-brain`, `:8004`, `db_brain`)

- [x] **Task 3.1 — `conversation-brain` Schema, Pre-Queue Crisis Gate, Priority Gates & Turn Queue**
  - **Read:** `docs/tech/services/conversation-brain.md`, `docs/tech/contracts/api/conversation-brain.yaml`, `docs/tech/contracts/flows.md`
  - **Deliverables:** Alembic migrations (all 14 tables), `crisis_gate.py` (pure deterministic 0-LLM pre-queue check per `D-013`), `priority_gates.py` (2-strike abuse, opt-out, reply-mode, hard refusals), `POST /v1/turns`, per-user Postgres turn queue worker (`1s` poll), `hold_settlement_outbox` worker (`5s` poll), 30m crisis check-in worker (`30s` poll), `/v1/admin/*`.
  - **Acceptance Tests:** `conversation-brain.md` §13 Tests #1–#6.

- [x] **Task 3.2 — `conversation-brain` Birth Collection, Probing, Reading & Hold Orchestrator**
  - **Read:** `docs/tech/services/conversation-brain.md` (§3b, §6.2–6.4), `docs/tech/02-orchestration.md`
  - **Deliverables:** `birth_rules.py`, `language_rules.py`, `script_splitter.py` (`<=4,000` chars self-contained segments), `compaction_rules.py` (60% threshold), `paywall_rules.py`, `ReadingOrchestrator` (durable probing with 0 hold, precautionary notice on new paid genres, 60s hold heartbeat w/ 15m ceiling, commit on Part 1 `Accepted`/`Uncertain`, release on failure, TTS-to-text fallback per `D-014`), `ScriptureKnowledgePort` (`LlmScriptureAdapter`), all `/v1/callbacks/*` handlers + `delayed_flow_jobs` worker (`90s` post-payment settle, `120s` paid probe).
  - **Acceptance Tests:** `conversation-brain.md` §13 Tests #7–#14, #16, #18.

- [x] **Task 3.3 — `conversation-brain` Legacy, Conversational v2 & Agent Trial / Shadow Flows**
  - **Read:** `docs/tech/services/conversation-brain.md` (§1, §6.2), `prds/04-conversation-and-pandit-brain-service.md` (§4.1)
  - **Deliverables:** `legacy_flow.py`, `conv_v2_flow.py` (with automatic Legacy fallback), `agent_trial_flow.py` (`Shadow`/`Live`/`Lead` + `persona_guardrails.py`), `Dockerfile`.
  - **Acceptance Tests:** `conversation-brain.md` §13 Tests #15, #17.

---

## Phase 4 — Front Door (`messaging-gateway`, `:8001`, `db_gateway`)

- [x] **Task 4.1 — `messaging-gateway` Webhook Ingest, Gating, Burst Settling & Parallel STT**
  - **Read:** `docs/tech/services/messaging-gateway.md`, `docs/tech/contracts/api/messaging-gateway.yaml`, `docs/tech/contracts/flows.md`
  - **Deliverables:** Alembic migrations (all 10 tables), WhatsApp Cloud API adapter + `FakeWhatsAppAdapter`, HMAC webhook verification, blocklist/allowlist/global pause (15m session), inbound dedup, `Store Media` relay, burst settling worker (`1s` poll) + parallel `POST /v1/stt` (`D-013`) + 6m stuck-voice sweep (`15s` poll), `callback_outbox` worker (`2s` poll), daily `03:00 IST` pruning worker.
  - **Acceptance Tests:** `messaging-gateway.md` §13 Tests #1–#13.

- [x] **Task 4.2 — `messaging-gateway` Outbound Delivery, 24h Window & Delivery Receipts**
  - **Read:** `docs/tech/services/messaging-gateway.md` (§5.3–5.6, §6.5)
  - **Deliverables:** `POST /v1/messages` (verbatim text, ephemeral voice/image relay + voice fallback, interactive prompts, strict 24h window, zero blind retry on `Uncertain`), `POST /v1/activity/typing`, `GET /v1/users/{channel}/{id}/reachability`, `/v1/admin/*`, `Dockerfile`.
  - **Acceptance Tests:** `messaging-gateway.md` §13 Tests #14–#18.

---

## Phase 5 — Full-Stack Docker Compose E2E Verification

- [ ] **Task 5.1 — End-to-End Integration Suite (`docker compose up`)**
  - **Read:** `docs/tech/contracts/flows.md`, `docs/tech/02-orchestration.md`
  - **Deliverables:** Automated E2E test suite spinning up Postgres + all 7 containers and verifying all 4 critical flows:
    1. Inbound voice burst → `media-storage` → parallel `voice-speech` STT → pre-queue Crisis bypass (`14416`) while paid reading is active.
    2. Onboarding consent → birth collection → `astrology-kundli` gazetteer + chart + `1080×1350` PNG → durable probing → lazy welcome credit hold → free overview + chart image delivery.
    3. In-context follow-up (0 credits) → new paid astrology genre → precautionary notice → paywall link → Razorpay webhook / Manual UPI UTR approval → `payment.confirmed` → paid reading + 60s heartbeat + TTS split + `SAAR` + commit on Part 1 `Accepted`.
    4. Restart recovery: kill container mid-burst / mid-30m-crisis-job / mid-active-hold → verify clean recovery & 10m orphan auto-release.
  - **Acceptance Tests:** All 4 E2E flows green + `make lint` (`ruff` + `mypy --strict` + `import-linter`) green across the entire monorepo.

---

## Changes

### CHG-001 — Messaging Gateway Provider Isolation (`C1`, `D-077`, `REQ-MSG-028`)

- [x] **Task C1.1 — Add domain DTOs, `ChannelAdapterRegistry` & `adapters/providers/whatsapp/` subpackage**
  - **Read:** `docs/build/changes/CHG-001/change.md`, `docs/tech/services/messaging-gateway.md`, `docs/tech/contracts/api/messaging-gateway.yaml`
  - **Deliverables:** Add typed `Interactive*Payload`, `SendMessageCommand`, `MediaResolveResult`, and `MediaSourceInfo` in `domain/`; add `ChannelAdapterRegistry` in `adapters/providers/registry.py`; add `adapters/providers/whatsapp/{__init__,adapter,settings,webhook,payloads,media,fake}.py` (`WhatsAppSettings` with `env_prefix="GATEWAY_WHATSAPP__"`, `flow_reply` mapping, `verify_challenge` raising `403`/`405`, structured `MediaResolveResult`, best-effort `mark_read_and_typing`). Purely additive — existing callers keep running until `C1.2`.
  - **Acceptance Tests:** `CHG-001#6`, `CHG-001#7`, `CHG-001#8`.

- [x] **Task C1.2 — Cut over gateway wiring, `/v1/webhooks/{channel}`, `GATEWAY_WHATSAPP__*` env & tests**
  - **Read:** `docs/build/changes/CHG-001/change.md`, `docs/tech/services/messaging-gateway.md`, `docs/tech/contracts/api/messaging-gateway.yaml`
  - **Deliverables:** Update `ports/providers.py` to final `ChannelAdapter` protocol; wire `ChannelAdapterRegistry` and `GatewaySettings.default_channel` (`DEFAULT_CHANNEL`, fail-fast validated at startup, zero `whatsapp_*` fields in `settings.py`) in `bootstrap.py`/`main.py`; cut over `api/router.py` to `/v1/webhooks/{channel}` (`404`/`405`/`403`/`401`); remove WhatsApp logic/fallbacks from `domain/rules.py` and `application/` (`{channel}-voice:` idempotency prefix, optional `channel` hint on admin blocklist/allowlist); remove old `whatsapp_adapter.py` and `fake_whatsapp_adapter.py` (no shims); add `import-linter` rule forbidding `adapters/providers/*` imports outside `bootstrap.py`; update `.env.example`, `docker-compose.yml`, `tests/e2e/docker-compose.e2e.yml`, `tests/e2e/conftest.py:326`, and all 12 locked gateway tests plus a mock second-provider test.
  - **Acceptance Tests:** `CHG-001#1`–`CHG-001#5`, `CHG-001#9`, `CHG-001#10`, `messaging-gateway#19`.

### CHG-002 — Conversation Brain Maintainability, Flow Orchestration & Scalable Workers (`C2`, `D-082`, `D-083`, `REQ-CONV-027`–`032`)

*(Gated on `C1.2-fix1` / `CHG-001` completing first.)*

- [ ] **Task C2.1 — Centralize Prompts & Structured JSON Schemas (`domain/prompts/`)**
  - **Read:** `docs/build/changes/CHG-002/change.md`, `docs/tech/brain-refactor-blueprint.md`, `docs/tech/services/conversation-brain.md`
  - **Deliverables:** Create `domain/prompts/` (`registry.py`, `schemas.py`, versioned `.md` templates loaded via `importlib.resources`); migrate all 10 LLM call sites across 5 files; emit `prompt_id` and `prompt_version` in `structlog`; update/add unit & contract tests validating zero inline prompts outside `domain/prompts/`.
  - **Acceptance Tests:** `CHG-002#1`, `conversation-brain#26`.

- [ ] **Task C2.2 — Centralize Static Copy & Interactive Buttons (`domain/copy/`)**
  - **Read:** `docs/build/changes/CHG-002/change.md`, `docs/tech/brain-refactor-blueprint.md`, `docs/tech/services/conversation-brain.md`
  - **Deliverables:** Create `domain/copy/` (`catalog.py`, `buttons.py`, Hinglish-first JSON templates `gates.json`, `birth.json`, `payments.json`, `probing.json` with automatic fallback for `hindi`/`english`); migrate all 14 `domain/` and `application/` files and 3 button builders; add automated key, placeholder, fallback, and button-limit validation tests.
  - **Acceptance Tests:** `CHG-002#2`, `conversation-brain#27`.

- [ ] **Task C2.3a — Declarative `FlowNode` Graph, `StageTransitionGuard`, `PAID_PROBING`, Short DB Locks & Reading Module Split**
  - **Read:** `docs/build/changes/CHG-002/change.md`, `docs/tech/brain-refactor-blueprint.md`, `docs/tech/services/conversation-brain.md`
  - **Deliverables:** Create `domain/flows/` (`engine.py`, `transitions.py`, `graph_default.py`, `nodes/`) replacing the `ProcessTurnUseCase` waterfall; emit `NodeTrace` in `structlog` and export Mermaid diagram; enforce `ALLOWED_STAGE_TRANSITIONS` (`STRICT_STAGE_TRANSITIONS=true` in tests, `false` logs+alerts and applies in prod); wire `FlowStage.PAID_PROBING` in `delayed_flow_use_case.py`; move remaining slow LLM/HTTP calls outside `FOR UPDATE` UoW locks; split `ReadingOrchestrator` into `followup_service.py`, `entitlement_service.py`, and `reading_orchestrator.py`; update/add unit, contract, and Postgres integration tests.
  - **Acceptance Tests:** `CHG-002#3`, `CHG-002#4`, `CHG-002#6`, `conversation-brain#28`, `conversation-brain#30`.

- [ ] **Task C2.3b — Opt-In Goal-Guided Responder (`goal_guided`, `TurnBrief`, Multi-Slot Extraction & Detour Handling)**
  - **Read:** `docs/build/changes/CHG-002/change.md`, `docs/tech/brain-refactor-blueprint.md`, `docs/tech/services/conversation-brain.md`, `docs/tech/contracts/api/conversation-brain.yaml`
  - **Deliverables:** Implement opt-in `goal_guided` flow (`domain/flows/goal_guided_flow.py`, `application/goal_guided_responder.py`, `goal_guided_responder.md`, `GOAL_GUIDED_OUTPUT_SCHEMA`, `flow_override="goal_guided"`); build typed `TurnBrief` (`current_goal`, `collected_slots`, `missing_slots`, `mood`, `language`, `allowed_buttons`), multi-slot extraction with anti-hallucination check, natural detour handling, `<18`/`<12` age gate & out-of-lock city resolution, `evaluate_draft` + `domain/copy/` fallback, deterministic hard gates (`city_disambiguation`/`paid_probing` included), and skip duplicate `shadow` overlay; add comprehensive unit & contract tests.
  - **Acceptance Tests:** `CHG-002#5`, `conversation-brain#29`.

- [ ] **Task C2.4 — `InboundEvent` Intake, Atomic `outbound_notifications` (`ntf_`), Concurrent `worker_main` & Compose/E2E Split**
  - **Read:** `docs/build/changes/CHG-002/change.md`, `docs/tech/brain-refactor-blueprint.md`, `docs/tech/services/conversation-brain.md`, `docs/tech/contracts/api/conversation-brain.yaml`
  - **Deliverables:** Register `"ntf_"` in `libs/shared/src/shared/ids.py` (+ `test_ids.py`); add `outbound_notifications` directly into fresh `0001_initial_brain_schema.py` and `BrainUnitOfWork`; make `PaymentConfirmedUseCase` and `CreditsReleasedUseCase` (preserving `D-056`/`D-057` bidirectional `notified_released_holds` dedup) atomically enqueue `outbound_notifications` before external sends; add `OutboundNotificationUseCase` (`2s` poll, `60s` lease, `5s`→`300s` backoff, `Uncertain` → `delivered` + Ops alert); standardize `/v1/turns` and `/v1/callbacks/*` onto transport-agnostic `InboundEvent`; add dedicated `conversation_brain.worker_main` with bounded turn pool (`TURN_WORKER_CONCURRENCY=20`), reading bulkhead (`READING_CONCURRENCY=5`), adaptive `0.1s`–`1.0s` polling, DB pool `20+10` (`pool_pre_ping=True`), and `30s` `SIGTERM` drain + safe lease release; update `docker-compose.yml`, `tests/e2e/docker-compose.e2e.yml` (`conversation-brain` `ENABLE_WORKERS=false` + `conversation-brain-worker` with `stop_grace_period: 40s` and `depends_on: service_healthy`), `.env.example`, and all affected unit/contract/integration/E2E tests.
  - **Acceptance Tests:** `CHG-002#7`, `CHG-002#8`, `CHG-002#9`, `CHG-002#10`, `conversation-brain#30`, `conversation-brain#31`.

### CHG-004 — Refactor `messaging-gateway` Service (`C4`, `D-095`)

*(Behaviour-preserving refactor; `requirements: []`. Details in `docs/build/changes/CHG-004/change.md` and `docs/build/phases/C4/card.md`.)*

- [x] **Task C4.1** — Record golden behaviour baseline on untouched code (no source edits).
- [x] **Task C4.2** — Delete approved unused code (Groups A & B; unlock 3 unit test fakes).
- [x] **Task C4.3–C4.14** — One task per hotspot, smallest risk first (`domain/rules.py`, `bootstrap.py`, `adapters/clients/`, `whatsapp/media.py` & `adapter.py`, `whatsapp/payloads.py`, `whatsapp/webhook.py`, `dispatch_outbox_use_case.py`, `fetch_voice_media_use_case.py`, `flush_burst_use_case.py`, `ingest_webhook_use_case.py`, `send_message_use_case.py`, `adapters/db/repositories.py`).
- [x] **Task C4.15** — Final check: `code_health.py --baseline ... --require ...`, golden recordings match, full unit+contract+integration tests (Postgres `:5433`), `make lint`, clean `git diff` on contracts and migrations, and human checks.
  - **Acceptance Tests:** `CHG-004#1`, `CHG-004#2`, `CHG-004#3`, `CHG-004#4`.
