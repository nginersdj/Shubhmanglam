# Conversation & Pandit Brain Service (`conversation-brain`)
Status: READY

---

## 1. Purpose, and What Is Explicitly Out of Scope

`conversation-brain` is the channel-neutral central conversation orchestrator and sole user-facing speaker for the Shubhmanglam Pandit Vishnu Dwivedi Ji consultation experience. It owns canonical `user_id` (`usr_*`) mapping, consent/opt-out/abuse state, user preferences, birth profiles (`Kundli ID` + chart `Media ID` references), durable probing and conversation state, per-user turn serialization, lasting memory (~14 facts), sliding + compacted chat history, shadow trial logs, and internal 30-minute self-harm care check-ins (`db_brain`).

It supports four pluggable conversation flows behind one unified orchestration core:
- **Legacy Structured Flow** (full 6-stage + Mind Pass baseline)
- **Conversational v2 Flow** (fluid post-consent, pre-overview birth collection & listening with automatic Legacy fallback)
- **Agent Trial / Shadow Flow** (`Shadow`, `Live`, and `Lead` modes with built-in quality guardrails and Mind Pass fallback)
- **Goal-Guided Responder Flow** (`goal_guided`, opt-in Event-State + `TurnBrief` LLM responder for conversational stages with deterministic safety/money/consent/precautionary gates, `evaluate_draft` guardrails, and `domain/copy/` fallback — `D-082`)

### Explicitly Out of Scope (v1)
- **WhatsApp / channel plumbing:** Blocklist, allowlist, global pause, 3,000-char inbound cap, burst settling, inbound deduplication, 24-hour customer service window tracking, and outbound formatting/delivery (`messaging-gateway`).
- **Inbound STT & stuck-voice timers (`D-013`):** `messaging-gateway` performs parallel STT via `voice-speech` *before* calling `conversation-brain`. Brain always receives already-transcribed text with modality metadata and never calls `voice-speech /v1/stt` or clears Gateway's stuck-voice timer.
- **Audio synthesis & Hinglish→Devanagari rewrite:** Handled by `voice-speech` (Brain only splits scripts into self-contained segments `<=4,000` chars and calls `POST /v1/tts`).
- **AI vendor routing, API keys, circuit breakers & spend budgets:** Handled by `llm`.
- **Planetary math, Indian city gazetteer & chart PNG rendering:** Handled by `astrology-kundli` (two-chart Kundli Milan deferred post-v1).
- **Pricing, catalog, discounts, wallet balances, payment links, Razorpay webhooks, UTR verification & refunds:** Handled by `orders-payments`.
- **Binary file storage & temporary access links:** Handled by `media-storage`.
- **Web Form & Mobile App (`D-NA-01`):** Dropped in v1 (WhatsApp-only; WhatsApp conversational collection and in-chat interactive forms only).
- **Manual payment screenshot/OCR verification & QR image delivery:** Excluded in v1 (clickable Razorpay/UPI links + UTR side-flow only).
- **Dedicated Scripture & Knowledge Service (`F-004`):** Post-v1. Brain defines a clean internal `ScriptureKnowledgePort` protocol fulfilled in v1 by `llm` (`task_type=scripture_remedy_enrichment`).
- **Admin UI & live human-takeover inbox (`F-001`):** Post-v1. Runs standalone with safe defaults, `/v1/admin/...` endpoints, and pluggable `AlertSink` (`D-009`).
- **Post-v1 deferred services:** Abandoned-flow nudges/watchdogs, nightly audits, daily horoscopes/Panchang, PDF/HTML downloadable reports, self-service user deletion.

---

## 2. Requirements Covered

Covers **`REQ-CONV-001` through `REQ-CONV-036`** (from `docs/tech/inventory.md` §3.4, `prds/04-conversation-and-pandit-brain-service.md`, `CHG-002` / `D-082`, and `CHG-003` / `D-085`):

- `REQ-CONV-001`–`REQ-CONV-002`: Channel-neutral orchestration; Legacy Structured, Conversational v2, and pluggable Agent Trial / Shadow flows.
- `REQ-CONV-003`–`REQ-CONV-005`: Full Legacy 6-stage + Mind Pass; Conversational v2 anti-hallucination & automatic Legacy fallback; Agent Trial/Shadow (`Shadow`/`Live`/`Lead` modes, guardrails, Mind Pass fallback).
- `REQ-CONV-006`–`REQ-CONV-007`: Strict priority gates (Human Takeover v1 rules, Opt-Out & Auto-Resume, Reply-Mode command, pre-queue deterministic Crisis/Self-Harm + Tele-MANAS `14416` + 30m check-in, DV `112`/`181`, 2-strike abuse, sexual advances, hard refusals).
- `REQ-CONV-008`–`REQ-CONV-009`: Explicit-yes consent (24h decline cooldown); 18+ self-service block; `<10` child assumption; `<12` child-safe topic filtering.
- `REQ-CONV-010`–`REQ-CONV-012`: Birth-detail collection (chat + WhatsApp in-chat form; Web Form dropped per `D-NA-01`), 5 uncertainty rules, India birthplace disambiguation via `astrology-kundli`, read-back & auto-confirm after 2 read-backs, post-confirm edit entitlement via `orders-payments`, multi-person family profiles with atomic `(profile_unlock + reading)` hold.
- `REQ-CONV-013`–`REQ-CONV-015`: Intent/emotion/urgency & side-talk; sliding chat history compacted at 60% of model context window + ~14-fact long-term memory in `db_brain`; per-user turn serialization queue with pre-queue Crisis bypass (`D-013`).
- `REQ-CONV-016`–`REQ-CONV-018`: Durable pre-reading probing (`D-014`) + configurable post-payment 90s settle & optional 120s paid probe wait (zero credit hold during wait); Free readings (2–3 msgs + chart image); Paid readings (6–7 min / 850–1,000+ words across 8 parts + `SAAR`), strict chart grounding, grief/body/minor overrides.
- `REQ-CONV-019`–`REQ-CONV-021`: Uniform `Check Entitlement → Precautionary Notice (new paid genre) → Reserve Hold (post-probe) → 60s Heartbeat (15m cap) → Commit (Part 1 Accepted/Uncertain) / Release Hold` (`D-014`); clickable payment links & anti-spam paywall (3/day, 6h gap) + UTR side-flow; Sole Speaker rule + `Check Reachability` before async replies.
- `REQ-CONV-022`–`REQ-CONV-026`: Pandit Vishnu Dwivedi Ji persona & smart language switching (Hinglish default; 2 consecutive non-Hinglish msgs switch button); modality & self-contained voice splitting (`<=4,000` chars), 180s voice-to-text fallback; reusable Kundli `Media ID` lifecycle; standalone config + admin-ready APIs + Controller/Caller/Worker layering; complete downstream failure fallback matrix. *(Note: per approved `D-013`, inbound voice STT & stuck-voice timer handling are executed by `messaging-gateway` prior to `POST /v1/turns`.)*
- `REQ-CONV-027` (`CHG-002`, `D-082`): Centralized versioned prompt registry (`domain/prompts/`: `.md` templates, `schemas.py`, `registry.py`) across all 10 LLM call sites, emitting `prompt_id` and `prompt_version` in `structlog` logs.
- `REQ-CONV-028` (`CHG-002`, `D-082`; extended by `REQ-CONV-033`): Centralized static copy & interactive button catalog (`domain/copy/`: `MessageKey`, `buttons.py`, Hinglish-first JSON templates with automatic fallback for `hindi`/`english`, and automated key/placeholder/button validation).
- `REQ-CONV-029` (`CHG-002`, `D-082`): Declarative `FlowNode` graph (`domain/flows/`: `engine.py`, `graph_default.py`, `nodes/`), centralized `ALLOWED_STAGE_TRANSITIONS` guard (`STRICT_STAGE_TRANSITIONS=true` in tests, `false` + log/alert in prod), per-turn `NodeTrace` in `structlog`, Mermaid diagram export, and wired `FlowStage.PAID_PROBING`.
- `REQ-CONV-030` (`CHG-002`, `D-082`; extended by `REQ-CONV-034`–`036`): Opt-in `goal_guided` Responder flow driven by a typed `TurnBrief` (`current_goal`, `collected_slots`, `missing_slots`, `mood`, `language`, `allowed_buttons`) with multi-slot extraction, natural detour handling, deterministic safety/money/consent/precautionary gates, `evaluate_draft` validation, `domain/copy/` fallback, and no duplicate `shadow` overlay.
- `REQ-CONV-031` (`CHG-002`, `D-082`): Short DB transactions (slow LLM/HTTP calls executed outside `FOR UPDATE` UoW locks), split reading modules (follow-ups, entitlements/paywall, reading generation & delivery), and transport-agnostic `InboundEvent` intake boundary.
- `REQ-CONV-032` (`CHG-002`, `D-082`): Dedicated concurrent worker (`conversation_brain.worker_main`, API `ENABLE_WORKERS=false`, `TURN_WORKER_CONCURRENCY=20`, `READING_CONCURRENCY=5`, adaptive `0.1s`–`1.0s` polling, DB pool `20 + 10` with `pool_pre_ping=True`, `30s` `SIGTERM` drain with lease release), split Docker/E2E worker container, and atomic `outbound_notifications` outbox (folded into `0001_initial_brain_schema.py`) for `PaymentConfirmedUseCase` and `CreditsReleasedUseCase`.
- `REQ-CONV-033` (`CHG-003`, `D-085`): JSON-driven interactive button metadata inside `domain/copy/templates/*.json` (optional `"buttons"` list of `{id, meaning, title: {hinglish, hindi, english}}` with closed-set `meaning`: `yes` | `no` | `confirm` | `cancel` | `fix` | `lang_hinglish` | `lang_hindi` | `lang_english`; load-time validation of unique `id`, allowed `meaning`, non-empty `hinglish` fallback, ≤3 buttons, 1..20 char title; legacy `gates.button.*` keys retained for compatibility) and `gates.consent.prompt` sending Hinglish interactive buttons (`consent_accept`: `"Haan, sahmat hoon"`, `consent_decline`: `"Nahi"`) across all flows via `GateDecision.interactive`.
- `REQ-CONV-034` (`CHG-003`, `D-085`): Deterministic `goal_guided` birth read-back (Name, DOB, AM/PM time, Place + **both** `[Confirm]` and `[Fix]` buttons; `readback_count = 1`; never filtered by LLM `selected_buttons`) and deterministic `PENDING_CONFIRM` interception (`birth_confirm`/`birth_fix` taps and confirm/fix text flip `PENDING_CONFIRM -> CONFIRMED -> PROBING` on the same turn; real worry while `PENDING_CONFIRM` receives a warm 1-line LLM acknowledgement followed deterministically by the exact birth summary and both buttons). Non-`goal_guided` flows retain `auto_confirm_readback_count = 2` and legacy format.
- `REQ-CONV-035` (`CHG-003`, `D-085`): Hard probing cap (`max_free_probes = 2`) and deterministic `initial_overview` reading trigger in `goal_guided` when `probe_count >= max_free_probes`, when the user hurries or sounds irritated/frustrated (e.g., *"pandit ji jldi btayiye"*), or when a worry is already captured and the user sends a short affirmative (`"Ji"`/`"haan"`) or already provided a detailed worry; `ready_for_reading` stays removed from `goal_signal`.
- `REQ-CONV-036` (`CHG-003`, `D-085`): Topic lock (`active_topic`, `current_step`, `must_ask_for` in `TurnBrief`; ask for 1 next missing item while still extracting/saving multi-slot input; never re-ask answered slots/worry) and dead-end reply guardrail on input-expecting goals (`collect_birth_details`, `confirm_birth_details`, `probe_worry` reject teaser-only dead ends and require `?`/clear CTA, falling back to `domain/copy/` templates; `post_overview_chat` exempt).

---

## 3. Stack

Follows the approved system baseline (`docs/tech/00-baseline.md`) with zero unapproved exceptions:

- **Runtime & Framework:** Python `3.13.x`, `uv` workspace, FastAPI `>=0.168, <0.169`, Uvicorn (`uvicorn[standard]`), Pydantic `>=2.14, <2.15`, `pydantic-settings` (`D-002`).
- **HTTP Client:** Async `httpx >= 0.28` wrapped via `libs/shared/http_client.py` propagating `X-Trace-Id`, `X-Turn-Id`, `X-Idempotency-Key`, `X-Caller-Service`, `X-Internal-Api-Key` (`D-002`, `D-006`, `D-007`).
- **Database & Migrations:** Dedicated logical database `db_brain` on shared `postgres:18-alpine`, SQLAlchemy `>=2.1, <2.2` (`sqlalchemy[asyncio]`) + `asyncpg` + Alembic `>=1.20` (`D-003`).
- **Locks, Queue & Delayed Jobs:** PostgreSQL-backed per-user advisory/row locks, `turn_queue_items`, `outbound_notifications`, `hold_settlement_outbox`, `crisis_checkin_jobs`, and `delayed_flow_jobs` polled via `SELECT ... FOR UPDATE SKIP LOCKED` by dedicated `conversation-brain-worker` (`worker_main.py`, `D-004`, `D-015`, `D-082`). No Redis or external broker in v1.
- **Observability, Config & Alerts:** `structlog` JSON to `stdout`, `RuntimeConfigStore` (`service_config` table + 30s cache), `AlertSink` (`StdoutJsonAlertSink` + optional `WebhookAlertSink`) (`D-009`, `D-010`).
- **Quality Gates:** `pytest`, `pytest-asyncio`, `ruff`, `mypy --strict`, `import-linter` (`D-010`, `D-012`).

---

## 3a. Internal Architecture

Follows `docs/tech/01-code-architecture.md` (`D-011`, `D-012`) with strict inward dependency direction enforced by `import-linter`:

```text
services/conversation-brain/
├── Dockerfile
├── pyproject.toml
├── alembic.ini
├── alembic/
│   ├── env.py
│   └── versions/
├── src/conversation_brain/
│   ├── main.py                              # FastAPI app factory, lifespan (API runs with ENABLE_WORKERS=false in split topology)
│   ├── worker_main.py                       # Dedicated concurrent worker entrypoint (D-082)
│   ├── bootstrap.py                         # Composition root: wires DB (pool_size/max_overflow/pre_ping), HTTP clients, adapters, use cases
│   ├── settings.py                          # pydantic-settings env vars + safe defaults
│   ├── api/                                 # CONTROLLER LAYER (HTTP only)
│   │   ├── router.py                        # /v1/turns, /v1/callbacks/* -> deserializes into transport-agnostic InboundEvent
│   │   ├── admin_router.py                  # /v1/admin/users/*, /v1/admin/config, /v1/admin/metrics
│   │   ├── health_router.py                 # /healthz, /readyz
│   │   └── schemas.py                       # Pydantic DTOs (ConfigDict(extra="ignore"))
│   ├── application/                         # CALLER / USE CASE LAYER
│   │   ├── receive_turn_use_case.py         # Dedup -> Pre-queue deterministic Crisis Gate -> Lock/Enqueue
│   │   ├── process_turn_use_case.py         # Two-phase turn pipeline: Phase A in-txn FlowRunner + Phase B post-commit effects
│   │   ├── followup_service.py              # In-context follow-up classification & 0-credit follow-up chat (split from ReadingOrchestrator)
│   │   ├── entitlement_service.py           # Entitlement checks, paywall pack selection, precautionary confirm staging
│   │   ├── reading_orchestrator.py          # Hold + 60s Heartbeat -> Chart/LLM/TTS -> Commit/Release (bounded by READING_CONCURRENCY)
│   │   ├── goal_guided_responder.py         # Opt-in Goal-Guided Responder (TurnBrief -> LLM -> anti-hallucination + evaluate_draft -> fallback)
│   │   ├── delivery_status_use_case.py      # Monotonic delivery status updates + post-Accepted failure ops alert
│   │   ├── payment_confirmed_use_case.py    # Atomic txn: Dedup + outbound_notifications + 90s settle delayed_flow_job
│   │   ├── credits_released_use_case.py     # Atomic txn: Dedup + caller_release check + outbound_notifications
│   │   ├── outbound_notification_use_case.py # Drains outbound_notifications (Reachability-gated, idempotent)
│   │   ├── crisis_checkin_use_case.py       # 30m check-in worker handler (Reachability-gated)
│   │   ├── delayed_flow_use_case.py         # 90s post-payment settle (transitions to PAID_PROBING) & 120s paid-probe timeout handler
│   │   ├── admin_user_use_case.py           # Operator resume + routing + manual PII deletion (cascades Media batch-delete)
│   │   ├── shadow_trial_runner.py           # Async/non-blocking Shadow, Live, Lead trial execution + guardrails
│   │   └── dto.py                           # Transport-agnostic InboundEvent types + internal command/result dataclasses
│   ├── domain/                              # PURE DOMAIN LAYER (zero I/O, zero FastAPI/SQLAlchemy)
│   │   ├── entities.py                      # UserAccount, BirthProfile, ConversationState, Memory, Turn
│   │   ├── state_machine.py                 # ConsentStatus, ProfileConfirmStatus, FlowStage (incl. PAID_PROBING), TurnStatus, JobStatus
│   │   ├── crisis_gate.py                   # Pure deterministic regex/keyword/obfuscation Crisis & Safety classifier (0 LLM)
│   │   ├── priority_gates.py                # Abuse 2-strike, Opt-Out/Auto-Resume, Reply-Mode, Hard Refusals
│   │   ├── birth_rules.py                   # 5 uncertainty rules, partial date stitching, dayparts, 18+ / <12 checks
│   │   ├── language_rules.py                # Hinglish/English/Devanagari detection, 2-turn switch button logic
│   │   ├── script_splitter.py               # Self-contained voice segment splitting (<=4,000 chars) & text chunking (<=4,096)
│   │   ├── compaction_rules.py              # 60% context-window trigger & recency-weighted message selection
│   │   ├── paywall_rules.py                 # Anti-spam cadence (3/day, 6h gap), simple-ack suppression
│   │   ├── persona_guardrails.py            # Agent trial & Goal-Guided guardrails, Pandit ji vocabulary/tone checks, topic overrides
│   │   ├── copy/                            # Single home for all static replies & buttons (D-082)
│   │   │   ├── catalog.py                   # MessageKey enum + render_reply(key, lang, **vars) with hinglish fallback
│   │   │   ├── buttons.py                   # Centralized interactive button builders
│   │   │   └── templates/                   # JSON templates (gates.json, birth.json, payments.json, probing.json)
│   │   ├── prompts/                         # Single home for all LLM prompts & JSON schemas (D-082)
│   │   │   ├── registry.py                  # PromptKey enum + render_prompt(key, **vars) -> PromptSpec(prompt_id, version, ...)
│   │   │   ├── schemas.py                   # CONV_V2, GOAL_GUIDED, LIVE_AGENT, QUALITY_JUDGE, FOLLOWUP, SCRIPTURE schemas
│   │   │   └── templates/                   # Versioned Markdown (.md) templates with header metadata
│   │   ├── flows/                           # Declarative FlowNode graph, guards & flow adapters (D-082)
│   │   │   ├── engine.py                    # FlowNode protocol, TurnContext, NodeResult, FlowRunner, NodeTrace, Mermaid export
│   │   │   ├── transitions.py               # ALLOWED_STAGE_TRANSITIONS + StageTransitionGuard
│   │   │   ├── graph_default.py             # ~40-line declarative flow sequence (single source of truth)
│   │   │   ├── nodes/                       # 1 focused file per step (gates, language, utr, conv_v2, goal_guided, birth, city, probing, reading...)
│   │   │   ├── legacy_flow.py
│   │   │   ├── conv_v2_flow.py
│   │   │   ├── goal_guided_flow.py          # TurnBrief & deterministic slot/detour reducer
│   │   │   └── agent_trial_flow.py
│   │   └── errors.py                        # Subclasses of shared.DomainError
│   ├── ports/                               # INTERFACES (Python Protocols)
│   │   ├── repositories.py                  # BrainUnitOfWork & repository protocols
│   │   ├── clients.py                       # MessagingGatewayClient, VoiceSpeechClient, LlmClient, AstrologyClient, OrdersClient, MediaClient
│   │   └── providers.py                     # ScriptureKnowledgePort (v1 backed by LlmScriptureAdapter; post-v1 dedicated service)
│   ├── adapters/                            # CONCRETE INFRASTRUCTURE
│   │   ├── db/
│   │   │   ├── models.py                    # SQLAlchemy 2.1 ORM models for db_brain
│   │   │   ├── repositories.py              # Async repository implementations
│   │   │   └── uow.py                       # Async SqlAlchemyUnitOfWork
│   │   ├── clients/                         # httpx clients + fake_*.py test adapters
│   │   │   ├── gateway_client.py
│   │   │   ├── voice_client.py
│   │   │   ├── llm_client.py
│   │   │   ├── astrology_client.py
│   │   │   ├── orders_client.py
│   │   │   ├── media_client.py
│   │   │   └── fakes.py                     # Deterministic fake clients for unit/contract tests
│   │   └── providers/
│   │       ├── llm_scripture_adapter.py     # Implements ScriptureKnowledgePort via LlmClient(task_type=scripture_remedy_enrichment)
│   │       └── fake_scripture_adapter.py    # Deterministic fake ScriptureKnowledgePort for unit/contract tests
│   └── worker/                              # WORKER LAYER (dedicated concurrent async loops, D-015, D-082)
│       ├── runner.py                        # Bounded turn pool (N=20, adaptive 0.1s-1.0s), reading bulkhead (N=5), 2s outbound_notifications, 5s hold_settlement_outbox, 15s delayed_flow_jobs, 30s crisis_checkin_jobs, 30s SIGTERM drain
│       └── tasks.py                         # Thin wrappers calling application/ use cases
└── tests/
    ├── unit/                                # Pure domain/ + application/ tests with fakes (>=80% coverage)
    ├── contract/                            # OpenAPI schema & envelope contract tests
    └── integration/                         # Real Postgres 18 tests (turn serialization, crisis bypass, jobs)
```

### Key Interfaces (`ports/`)
- `BrainUnitOfWork`: Async context manager exposing `users`, `profiles`, `states`, `turn_queue`, `memories`, `chat_messages`, `compacted_summaries`, `shadow_logs`, `crisis_jobs`, `delayed_jobs`, `processed_events`, `hold_settlement_outbox`, `outbound_notifications`, `notified_released_holds`, and `commit()`/`rollback()`.
- `MessagingGatewayClient`: `send_message(...)`, `show_typing(...)`, `check_reachability(...)`.
- `VoiceSpeechClient`: `generate_tts(...)` (TTS only; STT is Gateway-side per `D-013`).
- `LlmClient`: `generate(task_type, instructions, inputs, expected_output_format, output_schema, ...)`.
- `AstrologyClient`: `resolve_location(...)`, `get_or_create_chart(...)`, `get_chart(...)`, `get_transits(...)`, `generate_or_get_chart_image(...)`.
- `OrdersClient`: `check_entitlement(...)`, `reserve_hold(...)`, `heartbeat_hold(...)`, `commit_hold(...)`, `release_hold(...)`, `spend_credits(...)`, `get_catalog_offers(...)`, `start_payment(...)`, `submit_manual_claim(...)`, `get_balance_history(...)`.
- `MediaClient`: `check_media_info(media_id)` (`GET /v1/media/{id}` to verify `chart_media_id` liveness before resend), `batch_delete(media_ids)` (used by `DELETE /v1/admin/users/{user_id}`; skipped when `len(media_ids) == 0`).
- `ScriptureKnowledgePort`: `enrich_remedies(topic, chart_summary, language, constraints) -> ScriptureEnrichment | None` — clean boundary for post-v1 Scripture & Knowledge Service (`F-004`).

---

## 3b. Orchestration

Follows `docs/tech/02-orchestration.md` and `docs/tech/contracts/flows.md` (`D-013`, `D-014`, `D-015`):

### Flows Coordinated or Joined
1. **Inbound Turn & Pre-Queue Deterministic Crisis Bypass (`D-013`):**
   - `messaging-gateway` finishes burst settling and parallel STT, then calls `POST /v1/turns` with transcribed text + modality metadata.
   - `conversation-brain` deduplicates `turn_id`, immediately runs `domain/crisis_gate.py` (pure local regex/keyword/obfuscation rules — **0 LLM, 0 voice, 0 external calls**).
   - If Self-Harm or Domestic Violence is detected: bypasses the per-user turn queue immediately (explicitly overriding `is_opted_out`, `abuse_paused`, `is_underage_blocked`, and `consent_status`, per `D-018`), sends configured helpline text via `messaging-gateway`, immediately enqueues `release(reason="safety_turn")` for any `active_hold_id` via `hold_settlement_outbox`, sets `suppress_delivery=True` on the active in-flight turn so it finishes quietly without delivering to the user, emits urgent `AlertSink` alert, schedules a 30-minute `crisis_checkin_jobs` row (for self-harm), charges **0 credits**, and returns `disposition="crisis_bypassed"`.
   - Otherwise: persists `turn_queue_items` and either acquires the per-user processing lock via worker or enqueues Turn 2. If Turn 1 is an active paid reading (`active_turn_is_paid=true`), sends at most 1 rate-limited *"Pandit ji is preparing your answer"* notice (`last_wait_notice_at` cooldown = 5 minutes).
2. **Birth Collection & Kundli Generation:**
   - Resolves birthplace via `astrology-kundli` `POST /v1/locations/resolve`, creates chart via `POST /v1/kundlis`, requests image via `POST /v1/kundlis/{knd_id}/chart-image`, and saves `kundli_id` + `chart_media_id` on `birth_profiles`.
3. **Durable Probing, Precautionary Notice & Credit-Deduction Lifecycle (`D-014`):**
   - **Probing** is a durable state in `conversation_states` waiting indefinitely (10s to 24h+) with **zero credit hold**.
   - **In-context follow-ups** answerable from already-fetched chart context call `llm` (`task_type=chat`) and consume **zero credits**.
   - **Astrology-backed answers** (initial overview once probing finishes & chart is ready, or a new astrology topic/genre requiring fresh astrology analysis):
     1. Call `orders-payments` `POST /v1/entitlements/check` (lazily initializes wallet & welcome credits for new users).
     2. If `Insufficient Credits`: fetch offers (`GET /v1/catalog/offers`) + link (`POST /v1/payments/start`), present Pandit ji paywall (respecting anti-spam cadence unless user asked to pay).
     3. If eligible AND this is a **new paid astrology genre** (not the initial welcome overview): persist `pending_precautionary_action` in `conversation_states` and send a **precautionary notice** (*"This will deduct N credit(s) — proceed?"*) with Confirm/Cancel buttons. Do **not** reserve a hold until user confirms.
     4. Once confirmed (or for initial welcome overview): call `POST /v1/holds` (`X-Idempotency-Key: hold:<turn_id>`).
     5. Spawn an async heartbeat coroutine calling `POST /v1/holds/{hold_id}/heartbeat` every **60 seconds** (and renewing `turn_queue_items.locked_until` by `120s` alongside it) while generation is healthy, with a **15-minute (900s) hard ceiling** (`orders-payments` auto-releases orphaned holds after 10 minutes without heartbeat).
     6. Fetch chart/transits (`astrology-kundli`, passing `include_marriage_windows=false` when `profile.is_under_12 == True`), optional scripture enrichment (`ScriptureKnowledgePort` → `llm`), generate reading (+ `SAAR` for paid, non-fatal if `SAAR` fails) via `llm`, split voice script into self-contained parts (`<=4,000` chars), call `voice-speech` `POST /v1/tts` (parallelizable across parts, `<=180s`/part, automatic text fallback per part on TTS failure).
     7. Verify hold is still active (last heartbeat succeeded and elapsed `< 900s`) and `suppress_delivery == False`.
     8. On `initial_overview`, send Kundli chart image first as best-effort (`X-Idempotency-Key: msg:<turn_id>:chart:a1`, `D-023`); if chart image fails, handle gracefully and still proceed. Then dispatch **Part 1** (`X-Idempotency-Key: msg:<turn_id>:p1:a1`) via `messaging-gateway` `POST /v1/messages`.
     9. **Commit or Release:**
        - Part 1 `Accepted` → `POST /v1/holds/{hold_id}/commit` (`X-Idempotency-Key: commit:<turn_id>`). Deliver Part 2+ & `SAAR` best-effort (up to 2 retries on `Failed`, then text fallback; Ops alert if text also fails).
        - Part 1 `Uncertain` → `POST /v1/holds/{hold_id}/commit` optimistically + emit Ops alert (`AlertSink`); never blindly resend Part 1; deliver Part 2+ & `SAAR` best-effort.
        - Pre-send failure, Part 1 `Failed`, `Window Closed`, or `Hold Expired / Not Found` → insert `notified_released_holds` *before* calling `release` on `Failed` (not `Window Closed`), call `POST /v1/holds/{hold_id}/release` (`X-Idempotency-Key: release:<turn_id>`, `reason="caller_release"`), and send warm Pandit ji apology (if window open).
4. **Async Callback & Scheduled Job Coordination (`D-015`, `D-082`, `D-083`):**
   - `POST /v1/callbacks/payment-confirmed`: Atomically dedup by `event_id` in `processed_events`, enqueue `outbound_notifications(notification_type='payment_confirmed')`, and schedule `delayed_flow_jobs(job_type='post_payment_settle', run_at=now+90s)` (zero credit hold) in one DB transaction. `OutboundNotificationUseCase` checks `Check Reachability` & `is_opted_out` and sends idempotently.
   - `POST /v1/callbacks/credits-released`: Atomically dedup by `event_id` in `processed_events`; check `notified_released_holds` for both `caller_release` and `timeout_auto_release` (`D-056`); if not already notified, enqueue `outbound_notifications(notification_type='credits_released')` (and insert `hold_id` into `notified_released_holds` in the same transaction for `timeout_auto_release`, `D-057`). `OutboundNotificationUseCase` checks `Check Reachability` & `is_opted_out` and sends idempotently.
   - 30-minute Crisis Check-In (`crisis_checkin_jobs`): Worker polls every 30s → `Check Reachability` → if reachable & not opted out, send warm human-care check-in text (0 credits).

### Time Budget (Paid Reading Flow)
| Step | Worst-Case Budget |
| :--- | :-: |
| `Reserve Hold` (`orders-payments`) | `3s` |
| `Get Chart` + `Get Transits` (`astrology-kundli`) | `20s` |
| Optional `Scripture / Remedy Enrichment` (soft cap) | `50s` |
| `LLM` Paid Reading + `SAAR` (2 calls × `120s` ceiling) | `240s` |
| **Mandatory parallel** `TTS` across 2–3 self-contained parts (`<=180s`/part + `5s` overhead) | `185s` |
| `Send Message` Part 1 + `Commit Hold` | `15s` |
| **Total worst-case** | **`513s` (well inside `900s` / 15m hard hold ceiling)** |

---

## 4. Data (`db_brain`)

All tables live exclusively in PostgreSQL 18 logical database `db_brain` (`D-003`), managed by Alembic migrations in `services/conversation-brain/alembic/versions/`. All IDs are prefixed UUIDv7 strings (`D-008`); all timestamps are `TIMESTAMPTZ` (UTC).

### 4.1 `user_accounts`
Canonical user identity, channel mapping, consent, opt-out, abuse, and preferences.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `user_id` | `VARCHAR(40)` | `PK` | Prefixed UUIDv7 `usr_*` |
| `channel` | `VARCHAR(32)` | `NOT NULL` | `whatsapp` in v1 |
| `channel_user_id` | `VARCHAR(128)` | `NOT NULL` | Phone / channel external ID |
| `consent_status` | `VARCHAR(24)` | `NOT NULL DEFAULT 'pending'` | `pending`, `accepted`, `declined` |
| `consent_accepted_at` | `TIMESTAMPTZ` | `NULL` | |
| `consent_declined_at` | `TIMESTAMPTZ` | `NULL` | Used for 24h decline cooldown |
| `held_first_message` | `TEXT` | `NULL` | First user text held until explicit consent |
| `is_underage_blocked` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | Set true if self DOB `<18` |
| `is_opted_out` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | Auto-resumed on next normal message |
| `opted_out_at` | `TIMESTAMPTZ` | `NULL` | |
| `abuse_strike_count` | `INTEGER` | `NOT NULL DEFAULT 0` | 2nd strike within 24h pauses automation |
| `abuse_last_strike_at` | `TIMESTAMPTZ` | `NULL` | |
| `abuse_paused` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | Cleared by `POST /v1/admin/users/{user_id}/resume` |
| `language` | `VARCHAR(16)` | `NOT NULL DEFAULT 'hinglish'` | `hinglish`, `english`, `hindi` |
| `language_locked` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | Locked on explicit request or switch-button tap |
| `non_hinglish_streak` | `INTEGER` | `NOT NULL DEFAULT 0` | Triggers switch button at `>=2` |
| `last_detected_non_hinglish` | `VARCHAR(16)` | `NULL` | `english` or `hindi` |
| `reply_mode` | `VARCHAR(16)` | `NOT NULL DEFAULT 'voice'` | `voice`, `text`, `both` |
| `tester_group` | `VARCHAR(64)` | `NULL` | Optional tester cohort for flow/trial routing |
| `flow_override` | `VARCHAR(32)` | `NULL` | `legacy`, `conv_v2`, `agent_trial`, `goal_guided` |
| `active_profile_id` | `VARCHAR(40)` | `NULL` | Soft ref to `birth_profiles.profile_id` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |

- **Indexes:** `UNIQUE (channel, channel_user_id)`, `INDEX (abuse_paused) WHERE abuse_paused = TRUE`.

### 4.2 `birth_profiles`
Self and family birth profiles with opaque `Kundli ID` and chart `Media ID` references.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `profile_id` | `VARCHAR(40)` | `PK` | Prefixed UUIDv7 `prf_*` |
| `user_id` | `VARCHAR(40)` | `NOT NULL FK -> user_accounts.user_id ON DELETE CASCADE` | |
| `relationship` | `VARCHAR(32)` | `NOT NULL DEFAULT 'self'` | `self`, `spouse`, `daughter`, `son`, `child`, `parent`, `sibling`, `partner`, `other` |
| `display_name` | `VARCHAR(120)` | `NULL` | |
| `gender` | `VARCHAR(16)` | `NULL` | Optional |
| `birth_date` | `DATE` | `NULL` | |
| `birth_date_is_estimated` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | Mid-year/mid-month estimate |
| `birth_time` | `TIME` | `NULL` | |
| `time_accuracy` | `VARCHAR(16)` | `NOT NULL DEFAULT 'Exact'` | `Exact`, `Approximate` |
| `raw_birthplace` | `VARCHAR(255)` | `NULL` | |
| `resolved_city` | `VARCHAR(128)` | `NULL` | |
| `resolved_state` | `VARCHAR(128)` | `NULL` | |
| `latitude` | `DOUBLE PRECISION` | `NULL` | India bounds `6.0..38.0` |
| `longitude` | `DOUBLE PRECISION` | `NULL` | India bounds `68.0..98.0` |
| `timezone` | `VARCHAR(32)` | `NOT NULL DEFAULT 'Asia/Kolkata'` | |
| `kundli_id` | `VARCHAR(40)` | `NULL` | Opaque `knd_*` from `astrology-kundli` |
| `chart_media_id` | `VARCHAR(40)` | `NULL` | Opaque `med_*` from `media-storage` |
| `confirmation_status` | `VARCHAR(24)` | `NOT NULL DEFAULT 'collecting'` | `collecting`, `pending_confirm`, `confirmed` |
| `readback_count` | `INTEGER` | `NOT NULL DEFAULT 0` | Auto-confirms after `2` |
| `boundary_caution` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | Logged internally only; never shown to user |
| `is_under_12` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | Enforces child-safe topic filtering |
| `partial_dob_json` | `JSONB` | `NULL` | Stitched partial year/day/month + ask counts |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |

- **Indexes:** `INDEX (user_id, confirmation_status)`, `INDEX (kundli_id)`.

### 4.3 `conversation_states`
Durable per-user workflow state, probing state (`D-014`), precautionary confirmation, paywall counters, and active turn lock metadata.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `user_id` | `VARCHAR(40)` | `PK FK -> user_accounts.user_id ON DELETE CASCADE` | |
| `active_flow` | `VARCHAR(32)` | `NOT NULL DEFAULT 'legacy'` | `legacy`, `conv_v2`, `agent_trial`, `goal_guided` |
| `stage` | `VARCHAR(40)` | `NOT NULL DEFAULT 'onboarding'` | See Section 7 state machine |
| `has_received_free_overview` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | Gates Conversational v2 & post-overview paywall |
| `probing_state_json` | `JSONB` | `NOT NULL DEFAULT '{}'` | Durable probe count, asked questions, worry, topic (`D-014`) |
| `pending_city_candidates_json` | `JSONB` | `NULL` | Disambiguation options + attempt count (max 2) |
| `pending_precautionary_json` | `JSONB` | `NULL` | Pending `{action_type, credits_required, profile_id, question, topic}` awaiting user confirm (`D-014`) |
| `pending_utr_claim` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | Active Manual UPI UTR side-flow flag |
| `pending_payment_order_id` | `VARCHAR(40)` | `NULL` | Active `ord_*` linked to the Manual UPI UTR side-flow |
| `pending_payment_question` | `TEXT` | `NULL` | Pre-payment question used if silent for 90s |
| `fetched_chart_context_json` | `JSONB` | `NULL` | Typed `{kundli_id, topic, chart_facts_summary, reading_summary, free_followups_used}` for 0-credit in-context follow-ups (`D-014`, `D-022`) |
| `last_reading_cache_json` | `JSONB` | `NULL` | Cached last reading text/parts for repeat-request resend without re-charging |
| `live_sheet_json` | `JSONB` | `NULL` | Optional Conversational v2 live context summary |
| `active_turn_id` | `VARCHAR(40)` | `NULL` | `trn_*` currently holding per-user lock |
| `active_turn_locked_until` | `TIMESTAMPTZ` | `NULL` | Stale lock recovery timestamp (`120s` lease renewed every `60s`) |
| `active_turn_is_paid` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | Controls paid-reading wait notice on Turn 2 |
| `active_hold_id` | `VARCHAR(40)` | `NULL` | Current `hld_*` if reading is generating |
| `suppress_delivery` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | Set `TRUE` by pre-queue Crisis bypass (`D-018`) so any in-flight reading finishes quietly without sending to user |
| `last_wait_notice_at` | `TIMESTAMPTZ` | `NULL` | 5m rate-limit for Turn-2 wait notice |
| `paywall_pitches_today` | `INTEGER` | `NOT NULL DEFAULT 0` | Max `3/day` |
| `paywall_pitch_date_ist` | `DATE` | `NULL` | Reset at `00:00 IST` |
| `last_paywall_pitch_at` | `TIMESTAMPTZ` | `NULL` | Min `6h` gap |
| `non_ack_turns_since_pitch` | `INTEGER` | `NOT NULL DEFAULT 0` | Every 3rd message cadence |
| `last_angry_alert_at` | `TIMESTAMPTZ` | `NULL` | 6h cooldown on angry/human-help alerts |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |

### 4.4 `turn_queue_items`
Per-user durable serialized turn queue (`D-013`, `D-015`).

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `turn_id` | `VARCHAR(40)` | `PK` | Inbound `trn_*` from `messaging-gateway` (dedup key) |
| `user_id` | `VARCHAR(40)` | `NOT NULL FK -> user_accounts.user_id ON DELETE CASCADE` | |
| `channel` | `VARCHAR(32)` | `NOT NULL` | |
| `channel_user_id` | `VARCHAR(128)` | `NOT NULL` | |
| `payload_json` | `JSONB` | `NOT NULL` | Full normalized turn items |
| `status` | `VARCHAR(24)` | `NOT NULL DEFAULT 'queued'` | `queued`, `processing`, `completed`, `failed`, `crisis_bypassed` |
| `attempts` | `INTEGER` | `NOT NULL DEFAULT 0` | |
| `locked_until` | `TIMESTAMPTZ` | `NULL` | |
| `trace_id` | `VARCHAR(40)` | `NOT NULL` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |
| `processed_at` | `TIMESTAMPTZ` | `NULL` | |

- **Indexes:** `INDEX (status, created_at) WHERE status IN ('queued', 'processing')`, `INDEX (user_id, created_at)`.

### 4.5 `user_long_term_memories`
Compact ~14-fact memory per user (`REQ-CONV-014`):

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `user_id` | `VARCHAR(40)` | `PK FK -> user_accounts.user_id ON DELETE CASCADE` | |
| `facts_json` | `JSONB` | `NOT NULL DEFAULT '[]'` | Capped at ≤14 concise facts |
| `core_worry` | `TEXT` | `NULL` | |
| `current_mood` | `VARCHAR(32)` | `NULL` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |

### 4.6 `chat_messages` & `compacted_summaries`
Sliding conversation history + 60% context compaction (`REQ-CONV-014`).

**`chat_messages`:**

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `VARCHAR(48)` | `PK` | Prefixed UUIDv7 `cmsg_*` (`D-044`) |
| `user_id` | `VARCHAR(40)` | `NOT NULL FK -> user_accounts.user_id ON DELETE CASCADE` | |
| `turn_id` | `VARCHAR(40)` | `NULL` | `trn_*` |
| `gateway_message_id` | `VARCHAR(64)` | `NULL` | `msg_*` from `messaging-gateway` |
| `direction` | `VARCHAR(16)` | `NOT NULL` | `inbound` \| `outbound` |
| `original_modality` | `VARCHAR(16)` | `NOT NULL DEFAULT 'text'` | `text` \| `voice` \| `interactive` |
| `content_text` | `TEXT` | `NOT NULL` | |
| `audio_media_id` | `VARCHAR(40)` | `NULL` | User-private `med_*` |
| `chart_media_id` | `VARCHAR(40)` | `NULL` | Shared `med_*` (unlinked on delete) |
| `delivery_status` | `VARCHAR(24)` | `NULL` | `Accepted`, `Delivered`, `Read`, `Failed`, `Uncertain` |
| `is_compacted` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | |
| `token_estimate` | `INTEGER` | `NOT NULL DEFAULT 0` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |

- **Indexes:** `INDEX (user_id, created_at DESC)`, `INDEX (gateway_message_id)`, `INDEX (user_id, is_compacted)`.

**`compacted_summaries`:**

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `VARCHAR(48)` | `PK` | Prefixed UUIDv7 `csum_*` (`D-044`) |
| `user_id` | `VARCHAR(40)` | `NOT NULL FK -> user_accounts.user_id ON DELETE CASCADE` | |
| `summary_text` | `TEXT` | `NOT NULL` | |
| `compacted_through_message_id` | `VARCHAR(48)` | `NOT NULL` | High-water `cmsg_*` (`D-044`) |
| `token_estimate` | `INTEGER` | `NOT NULL DEFAULT 0` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |

### 4.7 `shadow_trial_logs`
Side-by-side Live vs. Shadow comparison logs (`REQ-CONV-005`):

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `VARCHAR(40)` | `PK` | Prefixed UUIDv7 `shd_*` |
| `user_id` | `VARCHAR(40)` | `NOT NULL FK -> user_accounts.user_id ON DELETE CASCADE` | |
| `turn_id` | `VARCHAR(40)` | `NOT NULL` | |
| `trial_mode` | `VARCHAR(16)` | `NOT NULL` | `shadow` \| `live` \| `lead` |
| `live_reply_text` | `TEXT` | `NULL` | |
| `shadow_reply_text` | `TEXT` | `NULL` | |
| `shadow_actions_json` | `JSONB` | `NOT NULL DEFAULT '[]'` | |
| `guardrail_flags_json` | `JSONB` | `NOT NULL DEFAULT '[]'` | |
| `reasoning_summary` | `TEXT` | `NULL` | |
| `cost_usd_micros` | `BIGINT` | `NOT NULL DEFAULT 0` | |
| `latency_ms` | `INTEGER` | `NOT NULL DEFAULT 0` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |

### 4.8 `crisis_checkin_jobs` & `delayed_flow_jobs`
Restart-safe scheduled jobs (`D-015`).

**`crisis_checkin_jobs`:**

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `job_id` | `VARCHAR(40)` | `PK` | Prefixed UUIDv7 `job_*` |
| `user_id` | `VARCHAR(40)` | `NOT NULL FK -> user_accounts.user_id ON DELETE CASCADE` | |
| `turn_id` | `VARCHAR(40)` | `NOT NULL` | |
| `channel` | `VARCHAR(32)` | `NOT NULL` | |
| `channel_user_id` | `VARCHAR(128)` | `NOT NULL` | |
| `run_at` | `TIMESTAMPTZ` | `NOT NULL` | `now() + 30 minutes` |
| `status` | `VARCHAR(24)` | `NOT NULL DEFAULT 'pending'` | `pending`, `processing`, `sent`, `skipped_unreachable`, `failed` |
| `attempts` | `INTEGER` | `NOT NULL DEFAULT 0` | |
| `locked_until` | `TIMESTAMPTZ` | `NULL` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |
| `completed_at` | `TIMESTAMPTZ` | `NULL` | |

**`delayed_flow_jobs`:**

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `job_id` | `VARCHAR(48)` | `PK` | Prefixed UUIDv7 `djob_*` (`D-044`) |
| `user_id` | `VARCHAR(40)` | `NOT NULL FK -> user_accounts.user_id ON DELETE CASCADE` | |
| `job_type` | `VARCHAR(32)` | `NOT NULL` | `post_payment_settle` \| `paid_probe_timeout` |
| `payload_json` | `JSONB` | `NOT NULL DEFAULT '{}'` | |
| `run_at` | `TIMESTAMPTZ` | `NOT NULL` | `+90s` settle / `+120s` probe |
| `status` | `VARCHAR(24)` | `NOT NULL DEFAULT 'pending'` | `pending`, `processing`, `completed`, `cancelled`, `skipped_unreachable` |
| `attempts` | `INTEGER` | `NOT NULL DEFAULT 0` | |
| `locked_until` | `TIMESTAMPTZ` | `NULL` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |

- **Indexes:** `INDEX (status, run_at) WHERE status IN ('pending', 'processing')` on both tables.

### 4.9 `processed_events`, `hold_settlement_outbox`, `outbound_notifications`, `notified_released_holds` & `service_config`
- `processed_events`: `event_id VARCHAR(40) PK`, `event_type VARCHAR(64) NOT NULL`, `processed_at TIMESTAMPTZ NOT NULL DEFAULT now()` (90-day callback dedup).
- `hold_settlement_outbox`: `id VARCHAR(40) PK`, `hold_id VARCHAR(40) NOT NULL`, `action VARCHAR(16) NOT NULL` (`commit`|`release`), `idempotency_key VARCHAR(128) NOT NULL UNIQUE`, `reason VARCHAR(64) NULL`, `status VARCHAR(24) NOT NULL DEFAULT 'pending'` (`pending`|`delivered`|`dead_letter`), `attempts INT NOT NULL DEFAULT 0`, `run_at TIMESTAMPTZ NOT NULL DEFAULT now()`, `locked_until TIMESTAMPTZ NULL`, `last_error TEXT NULL`, `created_at TIMESTAMPTZ NOT NULL DEFAULT now()`. Polled every `5s` by `worker/` with exponential backoff (`5s → 10s → 20s → ...`, cap `300s`, **max `20` attempts**); HTTP `404`/`400` from `orders-payments` transitions immediately to `dead_letter` + emits `critical` alert (`D-025`).
- `outbound_notifications` (`D-082`, `D-083`, folded into `0001_initial_brain_schema.py`): `id VARCHAR(40) PK` (`ntf_*`, registered in `libs/shared/src/shared/ids.py`), `user_id VARCHAR(40) NOT NULL FK -> user_accounts.user_id ON DELETE CASCADE`, `channel VARCHAR(32) NOT NULL`, `channel_user_id VARCHAR(128) NOT NULL`, `notification_type VARCHAR(32) NOT NULL` (`payment_confirmed`|`credits_released`), `idempotency_key VARCHAR(128) NOT NULL UNIQUE`, `payload_json JSONB NOT NULL DEFAULT '{}'`, `status VARCHAR(24) NOT NULL DEFAULT 'pending'` (`pending`|`delivered`|`skipped_unreachable`|`dead_letter`), `attempts INT NOT NULL DEFAULT 0`, `run_at TIMESTAMPTZ NOT NULL DEFAULT now()`, `locked_until TIMESTAMPTZ NULL`, `last_error TEXT NULL`, `created_at TIMESTAMPTZ NOT NULL DEFAULT now()`, `completed_at TIMESTAMPTZ NULL`. Index: `INDEX (status, run_at) WHERE status = 'pending'`. Polled every `2s` by `conversation-brain-worker` via `FOR UPDATE SKIP LOCKED` (`60s` lease):
  - Checks `user.is_opted_out` and `messaging-gateway` `Check Reachability`: if `is_opted_out=True` or `Window Closed` / `Blocked` / `Disallowed`, marks `skipped_unreachable`.
  - If `Check Reachability` or `POST /v1/messages` returns a transient network/5xx error or definite `Failed`: retries with exponential backoff (`5s → 10s → 20s → ...`, cap `300s`, max `10` attempts → `dead_letter` + Ops alert).
  - If `POST /v1/messages` returns `Accepted`: marks `delivered`. If `Uncertain`: marks `delivered` + emits Ops alert (**0 retries**, preserving `D-014`/`REQ-MSG-025`).
- `notified_released_holds`: `hold_id VARCHAR(40) PK`, `notified_at TIMESTAMPTZ NOT NULL DEFAULT now()` (30-day retention; lets `CreditsReleasedUseCase` reliably suppress duplicate `caller_release` notices after `active_hold_id` is cleared).
- `service_config`: `key VARCHAR(128) PK`, `value_json JSONB NOT NULL`, `updated_at TIMESTAMPTZ NOT NULL`, `updated_by VARCHAR(128) NOT NULL` (`D-009`).

### Retention & Deletion
- User PII is retained in v1 until manual deletion via `DELETE /v1/admin/users/{user_id}` (`F-023`), which cascades `ON DELETE CASCADE` in `db_brain`, calls `media-storage` `POST /v1/media/batch-delete` (`X-Idempotency-Key: del-user:<user_id>`) **strictly for user-private `audio_media_id`s** (never deleting shared zero-PII `chart_media_id` owned by `astrology-kundli` — only unlinking it in `db_brain`), and requires an operator to run `orders_payments.worker.anonymize` separately to anonymize the financial ledger in `db_orders`.

---

## 5. API

Authoritative OpenAPI 3.1 contract: [`docs/tech/contracts/api/conversation-brain.yaml`](../contracts/api/conversation-brain.yaml).
All responses use the uniform JSON envelope `{schema_version, status, data, error, trace_id}` (`D-006`, `D-008`). All callers use `ConfigDict(extra="ignore")`.

| Endpoint | Auth & Roles | Request (`SignalEnvelope` per `events.md`) | Response (`200`) | Validation & Errors |
| :--- | :--- | :--- | :--- | :--- |
| `POST /v1/turns` | `X-Internal-Api-Key` + `X-Caller-Service` (`messaging-gateway`) | `SignalEnvelope` (`event_type="user.turn.received"`, `payload: {turn_id, channel, channel_user_id, is_burst_combined, received_at, items: [...]}`) | `status: "Success" \| "Duplicate Turn"`, `data: {turn_id, disposition: "processed" \| "queued" \| "crisis_bypassed" \| "deduplicated"}` | `400`/`422` if `items` empty or invalid `channel`; `401`/`403` invalid key. |
| `POST /v1/callbacks/delivery-status` | `X-Internal-Api-Key` (`messaging-gateway`) | `SignalEnvelope` (`event_type="message.delivery.updated"`, `payload: {message_id, turn_id?, channel, channel_user_id, status, failure_reason?, updated_at}`) | `status: "Success"` | Deduped by `event_id`; monotonic status check; `422` invalid enum. |
| `POST /v1/callbacks/payment-confirmed` | `X-Internal-Api-Key` (`orders-payments` ONLY) | `SignalEnvelope` (`event_type="payment.confirmed"`, `payload: {order_id, user_id, pack_id, credits_granted, new_available_balance, verification_source, amount: {amount_minor, currency}}`) | `status: "Success"` | Rejects non-`orders-payments` caller (`403`); deduped by `event_id`; `404` if `user_id` unknown. |
| `POST /v1/callbacks/credits-released` | `X-Internal-Api-Key` (`orders-payments` ONLY) | `SignalEnvelope` (`event_type="credits.released"`, `payload: {hold_id, user_id, credits_released, new_available_balance, release_reason, note?}`) | `status: "Success"` | Rejects non-`orders-payments` caller (`403`); deduped by `event_id`. |
| `POST /v1/admin/users/{user_id}/resume` | `X-Admin-Api-Key` + `X-Operator-Id` | Path `user_id` | `status: "Success"`, `data: {user_id, abuse_paused: false, is_underage_blocked: false}` | `404` if `user_id` not found; `401`/`403` invalid admin key or missing `X-Operator-Id`. |
| `PATCH /v1/admin/users/{user_id}/routing` | `X-Admin-Api-Key` + `X-Operator-Id` | `{tester_group?, flow_override?}` | `status: "Success"`, `data: {user_id, tester_group, flow_override}` | `404` if user not found; `422` invalid `flow_override`; `401`/`403`. Precedence: `user.flow_override > tester_flow_overrides[tester_group] > default_flow` (`D-025`). |
| `DELETE /v1/admin/users/{user_id}` | `X-Admin-Api-Key` + `X-Operator-Id` | Path `user_id` | `status: "Success"`, `data: {user_id, media_deleted_count}` | `404` if not found; cascades `db_brain` + best-effort `media-storage` batch delete (skipped if 0 audio IDs). |
| `GET /v1/admin/config`, `PATCH /v1/admin/config`, `GET /v1/admin/metrics` | `X-Admin-Api-Key` (+ `X-Operator-Id` on PATCH) | Partial config on PATCH | `status: "Success"`, config / metrics | `422` invalid config; immediately invalidates 30s cache (`D-009`). |
| `GET /healthz`, `GET /readyz` | None | — | `{"status": "ok"|"ready"}` | `503` if `db_brain` unreachable. |

---

## 6. Logic (Per Operation)

### 6.1 `POST /v1/turns` (`ReceiveTurnUseCase`)
- **Idempotency:** Primary key `turn_id` on `turn_queue_items`. Duplicate returns `200` with `status="Duplicate Turn"`, `disposition="deduplicated"`.
- **Step 1 (Upsert User & State):** Look up `(channel, channel_user_id)` in `user_accounts`. If missing, mint `usr_*` (UUIDv7) and insert `user_accounts`, `conversation_states`, `user_long_term_memories`.
- **Step 2 (Pre-Queue Deterministic Crisis Gate — `D-013`, `D-018`):** Concatenate `items[*].text`. Run `domain/crisis_gate.py` (pure local regex + obfuscation normalization; **0 LLM, 0 voice, 0 external calls**). Crisis **explicitly overrides** `is_opted_out`, `abuse_paused`, `is_underage_blocked`, and `consent_status`:
  - If `conversation_states.active_hold_id` is non-null: immediately enqueue `(hold_id=active_hold_id, action='release', idempotency_key=f'release:crisis:{turn_id}', reason='safety_turn')` in `hold_settlement_outbox`, clear `active_hold_id`, and set `suppress_delivery = True` so any in-flight reading finishes quietly without being delivered to the user.
  - **Self-Harm / Suicide:** Insert `turn_queue_items(status='crisis_bypassed')`, insert `crisis_checkin_jobs(run_at=now+30m)`, log messages, commit. Send Tele-MANAS `14416` text via `messaging-gateway` (0 credits). Emit `critical` alert. Return `disposition="crisis_bypassed"`.
  - **Domestic Violence:** Insert `turn_queue_items(status='crisis_bypassed')`, commit. Send Emergency `112` / Women's Helpline `181` text (0 credits). Emit urgent alert. Return `disposition="crisis_bypassed"`.
- **Step 3 (Cancel Pending Delayed Flow Jobs):** Cancel any `pending` `delayed_flow_jobs` for `user_id`.
- **Step 4 (Per-User Serialization):** Persist `turn_queue_items(status='queued')`. If `active_turn_id` is active and `active_turn_is_paid == True` (and `last_wait_notice_at` cooldown ≥ 5m), send 1 *"Pandit ji is preparing your answer"* notice. Signal worker immediately and return `200` within `<100ms` so Gateway's 5s forward budget is never breached.

### 6.2 Worker Turn Processing (`ProcessTurnUseCase`)
Worker polls `turn_queue_items` (`status='queued'`) via `SELECT ... FOR UPDATE SKIP LOCKED` ensuring at most 1 active turn per `user_id`, claiming a **`120s` lease** (`locked_until = now() + 120s`, renewed every `60s` alongside the hold heartbeat; **max `3` attempts** before marking `status='failed'` + emitting ops alert, `D-025`). On claim, resets `conversation_states.suppress_delivery = False` for the new turn. On `SIGTERM`, `conversation-brain-worker` stops claiming new work, drains in-flight tasks up to `WORKER_SHUTDOWN_DRAIN_SEC` (`30s`, with Docker `stop_grace_period: 40s`), and on drain timeout resets unfinished `turn_queue_items` to `status='queued'`, `locked_until=NULL` (preserving `attempts`) and clears `active_turn_id`/`active_turn_locked_until`/`active_turn_is_paid` without blindly releasing `active_hold_id` (`D-083`).
1. **Typing Indicator:** Best-effort `messaging-gateway` `POST /v1/activity/typing`.
2. **Priority Gates (`REQ-CONV-006`–`REQ-CONV-009`, `D-019`) — Strict Order & Decision Table:**

| Gate / Condition | Detection | Behaviour & State Mutation |
| :--- | :--- | :--- |
| **Abuse Pause** (`abuse_paused=True`) | DB flag | Silent drop (0 messages) until operator calls `POST /v1/admin/users/{user_id}/resume`. |
| **Polite Human Request** | Deterministic regex | Emit ops alert (6h cooldown) + polite reply without pausing automation. |
| **Opt-Out & Auto-Resume** | Deterministic keywords (`stop`, `unsubscribe`, `band karo`) | On opt-out: set `is_opted_out=True`, send **1 short goodbye**. On any subsequent normal message: set `is_opted_out=False` and **process the returning turn immediately** in the same pass. |
| **Reply-Mode Command** | Deterministic keywords (`text only`, `voice only`, `both`) | Update `user_accounts.reply_mode` (`voice`/`text`/`both`) and confirm briefly. |
| **Abuse 2-Strike** | Deterministic profanity/abuse detector | Strike 1 (within 24h): warm boundary + ops alert (`abuse_strike_count=1`, no auto-decay outside 24h window). Strike 2: set `abuse_paused=True`, send **1 handover goodbye**, then silent drop until operator resume. |
| **Sexual Advances** | Deterministic + tone rules | Firm polite boundary refusal; does not advance reading flow. |
| **Hard Refusals** | Deterministic rules (death prediction, pre-natal sex determination, black magic, gambling/crypto, medical, credentials) | Polite refusal aligned with Indian legal/ethical policy; 0 credits. |
| **Consent Gate** (`consent_status != 'accepted'`) | Explicit yes (button/form/affirmative text) vs decline | Hold first user text in `held_first_message`. On decline: set `consent_status='declined'`, send **1 short goodbye**; if user returns later, show T&C/consent prompt again. On accept: set `consent_status='accepted'` and **immediately replay `held_first_message`**. |
| **Age / Underage Gate** (`D-019`) | Computed from DOB | **DOB `<10`:** if chat context (LLM-understood, e.g., *"mera beta/putr"*) already mentions a child, assume `relationship='child'` (`is_under_12=True`); else gently ask (*"Kya yeh aapke bete/beti ke liye hai?"*). **Self DOB `10..17`:** set `is_underage_blocked=True`, send polite 18+ refusal on this and subsequent turns (clearable by operator `/resume`). **Child `<12`:** set `is_under_12=True` (child-safe topic filter & `include_marriage_windows=false`). |

3. **Smart Language Detection (`REQ-CONV-022`):** Explicit request locks immediately; 2 consecutive non-Hinglish messages append switch button.
4. **Active Side-Flows:**
   - **Pending Precautionary Confirmation (`D-014`):** Handle Confirm/Cancel for pending paid reading or paid post-confirm birth edit.
   - **Manual UPI UTR Side-Flow:** Entered when user selects Manual UPI or submits a 12–22 char UTR while `pending_payment_order_id` is set (`pending_utr_claim=True`). Calls `orders-payments` `POST /v1/manual-claims` with `{order_id: pending_payment_order_id, user_id, utr}`. On `Success`: clear `pending_utr_claim`/`pending_payment_order_id` and confirm submission. On `Duplicate Claim / UTR` or `Invalid Input`: explain politely and allow retry or `"cancel"` to exit side-flow.
   - **Balance Check:** `GET /v1/users/{id}/balance-history`.
   - **Chart Image Request:** Verify `chart_media_id` liveness via `MediaClient.check_media_info(chart_media_id)`; reuse if active, or call `POST /v1/kundlis/{id}/chart-image` (`force_regenerate=true`) once if expired/deleted.
   - **Repeat Last Reading:** Resend `last_reading_cache_json` text, 0 credits.
5. **Context Compaction (`REQ-CONV-014`):** At `>=60%` of context budget, summarize oldest messages via `llm` (`context_empathy`) into `compacted_summaries`.
6. **Flow Routing (`REQ-CONV-002`–`005`, `REQ-CONV-029`–`031`, `D-025`, `D-082`):** Resolve effective flow strictly by precedence **`user.flow_override > tester_flow_overrides[tester_group] > default_flow`**. Turn execution runs through the declarative `FlowRunner` (`domain/flows/graph_default.py` + `nodes/`), enforces `ALLOWED_STAGE_TRANSITIONS` via `StageTransitionGuard`, emits a structured `NodeTrace` in `structlog`, and keeps slow LLM/HTTP calls outside the `FOR UPDATE` UoW lock. Supports `legacy`, `conv_v2` (pre-overview only, auto-fallback to `legacy` on error), opt-in `goal_guided` (§6.8), and `agent_trial` (`Shadow`/`Live`/`Lead` with guardrails & Mind Pass fallback).

#### `llm` `task_type` Mapping Table
All LLM calls load instructions and JSON schemas from `domain/prompts/` (`PromptKey`) and log `prompt_id` + `prompt_version` in `structlog` (`D-082`):

| Brain Step | `llm` `task_type` | `expected_output_format` |
| :--- | :--- | :--- |
| General chat, side-talk, 0-credit follow-up | `chat` | `plain_text` |
| Short notices / paywall / apologies | `short_notice` | `plain_text` |
| Intent/emotion, follow-up vs new-topic classifier, child-context check, compaction | `context_empathy` | `structured_json` (compaction: `plain_text`) |
| Agent Trial (`Shadow`/`Live`/`Lead`), Conv v2 turn, & Goal-Guided Responder (`goal_guided`) | `live_agent` | `structured_json` |
| Initial free overview reading | `free_reading` | `plain_text` |
| Paid pre-reading probe question | *(Static copy from `domain/copy/`, 0 LLM call; `D-082`)* | — |
| Paid 8-part reading & `SAAR` summary | `paid_reading` | `plain_text` |
| Agent Trial quality guardrail judge | `quality_judge` | `structured_json` |
| V1 scripture & remedy enrichment (`LlmScriptureAdapter`) | `scripture_remedy_enrichment` | `structured_json` |

### 6.3 Reading & Credit Hold Orchestration (`ReadingOrchestrator` — `D-014`, `D-022`, `D-023`)
1. **In-Context Follow-Up vs. Paid New Topic Classifier (`D-022`):**
   - If `has_received_free_overview == True` and `fetched_chart_context_json` is populated:
     - Check `fetched_chart_context_json.free_followups_used < max_free_followups_per_reading` (configurable in `service_config`, default `5`; `0` = unlimited).
     - Call `llm` (`task_type="context_empathy"`, `expected_output_format="structured_json"`) returning `{is_in_context_followup: bool, detected_topic: enum}` against `fetched_chart_context_json`.
     - If `is_in_context_followup == True` and under the cap → answer via `llm` (`task_type="chat"`), increment `free_followups_used`, **0 credits**.
2. **Entitlement Check & Paywall Pack Selection:**
   - Call `orders-payments` `POST /v1/entitlements/check` (`initial_overview`, `profile_unlock_and_reading`, or `deep_question`).
   - If `data.eligible == False`: evaluate anti-spam cadence (`3/day`, `6h` gap, skip on simple acknowledgements unless user explicitly asked to pay). If suppressed by anti-spam, send a warm Pandit ji non-link reply without a payment URL. If allowed, fetch `GET /v1/catalog/offers` and show pack selection buttons (or call `POST /v1/payments/start` for the chosen/default pack, storing `pending_payment_order_id` when Manual UPI is selected) with clickable payment link.
3. **Precautionary Notice (`D-014`):** For any non-`initial_overview` reading not yet confirmed, persist `pending_precautionary_json`, send *"This will deduct N credit(s) — proceed?"* with Confirm/Cancel buttons, and stop (0 credits held).
4. **Reserve Hold & 60s Heartbeat:** Call `POST /v1/holds` (`X-Idempotency-Key: hold:<turn_id>`). Handle race outcomes explicitly: on `409 Insufficient Credits` (credits spent during precautionary wait), route cleanly to paywall; on `409 Hold Already Active`, queue/wait politely; on `503 Service Disabled` or `400 Invalid Input`, apologize warmly & emit Ops alert. On `200 Success`, start background coroutine heartbeating every **60s** (and extending `turn_queue_items.locked_until` by `120s`, max **15m / 900s** hard ceiling).
5. **Chart, Transits, Scripture & LLM Generation:**
   - Call `astrology-kundli` `GET /v1/kundlis/{kundli_id}` (if `Not Found`, silently re-submit saved birth details via `POST /v1/kundlis` and update `birth_profiles.kundli_id`) + `GET /v1/kundlis/{kundli_id}/transits` (passing `include_marriage_windows=false` when `profile.is_under_12 == True`).
   - Call `ScriptureKnowledgePort.enrich_remedies(...)` (v1: `llm` `task_type=scripture_remedy_enrichment`; ignore failure and proceed with chart facts alone).
   - Apply special content overrides (`is_under_12` strips marriage/career/money; grief/bereavement tone; body/weight focus).
   - Call `llm` `POST /v1/generate` (`task_type=free_reading` or `paid_reading`). For paid readings, also generate `SAAR` bulleted summary — **`SAAR` failure is non-fatal** (deliver the main reading and emit a `warning` alert).
   - If `llm` returns `Invalid Input / Limit Exceeded`: force-compact chat history and retry **once**. If still failing or `All Providers Failed` / `Formatting Error` (`502`) / `Budget Exceeded` / `Service Disabled`: release hold (`caller_release`), send warm apology, emit Ops alert.
6. **Voice Splitting & TTS (with Automatic Text Fallback):**
   - If `reply_mode in ('voice', 'both')` and language voice-enabled (English TTS disabled by default in Brain config):
     - Split script via `domain/script_splitter.py` into **self-contained segments `<=4,000` chars**.
     - Call `voice-speech` `POST /v1/tts` (`priority='paid'` or `'free'`, `protected_terms=[profile.display_name]`, `turn_id`, `part_index`, timeout `185s`/part, **mandated parallel** across all parts via `asyncio.gather`).
     - Any part returning non-`Success` (`Provider Failed / Retry Exhausted`, `Budget Exceeded`, `Service Disabled`, timeout) automatically falls back to written text for that part.
7. **Verify Hold, Deliver Chart (Best-Effort) + Part 1, Commit or Release (`D-018`, `D-023`, `D-025`):**
   - Re-read `conversation_states.suppress_delivery`: if `True` (Crisis bypass fired while generating), **suppress delivery completely** (hold was already released with `safety_turn`) and exit cleanly.
   - Verify heartbeat task has not exceeded `900s` and hold is not expired (`Hold Expired / Not Found` → abort send, apologize warmly).
   - On `initial_overview`, send Kundli chart image first as **best-effort** (`X-Idempotency-Key: msg:<turn_id>:chart:a1`); if chart image send fails, log warning and still send Part 1 (`D-023`).
   - Send **Part 1** via `messaging-gateway` `POST /v1/messages` with `X-Idempotency-Key: msg:<turn_id>:p1:a1`.
   - If `status == 'Accepted'`: call `POST /v1/holds/{hold_id}/commit` (`X-Idempotency-Key: commit:<turn_id>`). If commit still fails after 2 immediate retries, persist `(hold_id, action='commit', idempotency_key='commit:<turn_id>')` into `hold_settlement_outbox` so the `5s` worker retries with exponential backoff up to 20 attempts (`404`/`400` → immediate `dead_letter` + critical alert). Send Part 2+ and `SAAR` best-effort (up to 2 retries on definite `Failed` using distinct per-attempt keys `msg:<turn_id>:p<part>:a<attempt>`, then text fallback; Ops alert if text also fails). Cache reading in `last_reading_cache_json` and reset `fetched_chart_context_json` (`free_followups_used=0`).
   - If `status == 'Uncertain'`: call `POST /v1/holds/{hold_id}/commit` optimistically (with `hold_settlement_outbox` durability on transient failure) + emit Ops alert (`category="uncertain_delivery_committed"`); never blindly resend Part 1; deliver Part 2+ & `SAAR` best-effort.
   - If `status in ('Failed', 'Window Closed')`: if `status == 'Failed'` (not `Window Closed`), **insert `hold_id` into `notified_released_holds` *before* calling `release`** (preventing race with `orders-payments` `credits-released` callback, `D-025`); then call `POST /v1/holds/{hold_id}/release` (`X-Idempotency-Key: release:<turn_id>`, `reason="caller_release"`, backed by `hold_settlement_outbox`) and send the warm Pandit ji apology (if `Failed`).
8. **Cleanup:** Cancel heartbeat task, clear `active_hold_id`, `active_turn_id`, `active_turn_is_paid`, mark `turn_queue_items.status = 'completed'`.

### 6.4 Callbacks & Admin Operations
- **`DeliveryStatusUseCase`:** Dedup by `event_id` in `processed_events`. Look up `chat_messages` by `gateway_message_id`. Apply monotonic transition (`Accepted -> Delivered -> Read`, or `Failed`/`Uncertain`). If `Failed` arrives *after* `Accepted`, emit Ops alert (do not auto-refund; Admin handles reversals).
- **`PaymentConfirmedUseCase` (`D-082`):** In one atomic DB transaction: dedup by `event_id` in `processed_events`, enqueue `outbound_notifications(notification_type='payment_confirmed', idempotency_key=f'msg:payconfirm:{order_id}:a1')`, and insert `delayed_flow_jobs(job_type='post_payment_settle', run_at=now+90s)` (0 credit hold). No external gateway send happens before DB commit; `OutboundNotificationUseCase` drains the row idempotently after checking `Check Reachability` and `is_opted_out`.
- **`CreditsReleasedUseCase` (`D-056`, `D-057`, `D-082`, `D-083`):** In one atomic DB transaction: dedup by `event_id` in `processed_events`; if `release_reason in ('caller_release', 'timeout_auto_release')` and `hold_id` exists in `notified_released_holds`, skip notice; else enqueue `outbound_notifications(notification_type='credits_released', idempotency_key=f'msg:credrel:{event_id}:a1')` and, when `release_reason == 'timeout_auto_release'`, also insert `hold_id` into `notified_released_holds` in the same transaction. `OutboundNotificationUseCase` drains the row idempotently after checking `Check Reachability` and `is_opted_out`.
- **`AdminUserUseCase`:**
  - `resume(user_id, operator_id)`: Sets `abuse_paused = False`, `abuse_strike_count = 0`, `is_underage_blocked = False`, logs audit event.
  - `update_routing(user_id, tester_group, flow_override, operator_id)`: Updates `user_accounts.tester_group` and/or `flow_override` (`legacy`, `conv_v2`, `agent_trial`, `goal_guided`, or `null`). Effective flow precedence: `user.flow_override > tester_flow_overrides[tester_group] > default_flow`.
  - `delete(user_id, operator_id)`: Collects ONLY user-private non-null `audio_media_id`s from `chat_messages` (never shared `chart_media_id`s owned by `astrology-kundli`), deletes `user_accounts` (cascading all `db_brain` tables and unlinking `chart_media_id` in one txn), then — **only if `len(audio_media_ids) > 0`** (respecting `media-storage` `minItems: 1`) — calls `media-storage` `POST /v1/media/batch-delete` (`X-Idempotency-Key: del-user:<user_id>`, best-effort with Ops alert on failure).

### 6.5 Legacy 6-Stage + Mind Pass, Birth Uncertainty & Post-Confirm Edit (`D-022`, `D-023`)
- **6-Stage Pipeline:** (1) Onboarding/Consent → (2) Birth Collection & India City Disambiguation (max 2 attempts → top match) → (3) Read-back & Confirmation (auto-confirms after `2` read-backs) → (4) Durable Probing (`2–3` probes or immediate stop if hurried/detailed; 0 credits held) → (5) Reading Delivery (Free Overview or Paid 8-part + `SAAR`) → (6) **Mind Pass** (prepends warm empathy on worry/grief, answers side-talk without losing stage, emits 6h-cooldown ops alert on anger/human-help request).
- **5 Birth Uncertainty Rules & Configurable Midpoints (`service_config.birth_uncertainty_defaults`, `D-023`):**
  1. Daypart-only time → `morning: "09:00:00"`, `afternoon: "14:00:00"`, `evening: "19:00:00"`, `night: "22:00:00"` (`time_accuracy="Approximate"`).
  2. Unknown time → `"12:00:00"` (`time_accuracy="Approximate"`).
  3. Month+year only → day `"15"` (`birth_date_is_estimated=True`).
  4. Year only → `"07-01"` (`birth_date_is_estimated=True`).
  5. Partial multi-turn DOB → stitched in `partial_dob_json` across turns until complete or estimated.
- **Post-Confirm Birth Edit Flow (`D-022`):** Collect & confirm updated birth details → call `orders-payments` `POST /v1/entitlements/check` (`action_type="post_confirm_edit"`) → if `credits_required > 0`, persist `pending_precautionary_json` and show precautionary notice (if `eligible == False`, route to paywall) → on user confirmation (or if `credits_required == 0`), call `astrology-kundli` `POST /v1/kundlis` **first**, then (if `credits_required > 0`) call `orders-payments` `POST /v1/credits/spend` (`X-Idempotency-Key: spend:edit:<turn_id>`) and update `birth_profiles` (`kundli_id`, `chart_media_id`, normalized fields).

### 6.6 Conversational v2 Flow (`REQ-CONV-004`)
- Active **only** post-consent and pre-`has_received_free_overview` when routed to `conv_v2`.
- Uses `llm` (`task_type="live_agent"`, `structured_json`) to collect birth details and listen fluidly while maintaining `live_sheet_json`.
- **Anti-Hallucination & Automatic Legacy Fallback:** Validates extracted fields against user turns (never invents DOB/time/city); if an estimate is applied in `conv_v2`, transitions directly to `confirmed`. On any `llm` error, invalid schema, or guardrail breach, seamlessly falls back to `legacy` flow for the current turn without losing collected fields.

### 6.7 Agent Trial (`Shadow` / `Live` / `Lead`) & `delayed_flow_jobs` (`REQ-CONV-005`, `D-015`)
- **Agent Trial Modes:**
  - `Shadow`: Runs `live_agent` asynchronously in parallel with `legacy`, evaluates `quality_judge` + `persona_guardrails`, and writes `shadow_trial_logs` without altering the user-visible Legacy reply.
  - `Live`: Uses `live_agent` reply only if `persona_guardrails` and `quality_judge` pass; otherwise falls back to Legacy + Mind Pass.
  - `Lead`: `live_agent` drives tool/flow decisions with Mind Pass safety fallback on any guardrail violation.
- **`delayed_flow_jobs` (`90s` / `120s`):**
  - `post_payment_settle` (`run_at = now + 90s`, scheduled on `payment.confirmed`): checks `Check Reachability`; if user hasn't replied and `paid_probe_enabled=True`, transitions `conversation_states.stage` to `FlowStage.PAID_PROBING` via `StageTransitionGuard`, asks 1 focused paid probe from `domain/copy/`, and schedules `paid_probe_timeout` (`+120s`, 0 credits held). If user already gave a clear pre-payment question (`pending_payment_question`) and `paid_probe_enabled=False` (or `paid_probe_timeout` fires), initiates `ReadingOrchestrator` **with precautionary notice skipped only if user explicitly confirmed credit deduction before paying**, otherwise sends precautionary notice first.

### 6.8 Goal-Guided Responder Flow (`goal_guided`, opt-in — `REQ-CONV-030`, `REQ-CONV-033`–`036`, `D-082`, `D-085`)
- Activated only when effective flow resolves to `goal_guided` (`user.flow_override > tester_flow_overrides[tester_group] > default_flow`); default flow (`legacy`) remains unchanged until opted in.
- **Strict Deterministic Gates First:** Crisis/Self-Harm, Domestic Violence, Abuse 2-strike / `abuse_paused`, Opt-Out / Auto-Resume, Reply-Mode commands, Sexual Advances, Hard Refusals, Consent Gate (sending Hinglish interactive buttons from `gates.json` across all flows), Underage (`<18`) / Child-Safe (`<12`) guards, Payment/UTR side-flow, Precautionary Credit Notices, `city_disambiguation`, `paid_probing`, and `PENDING_CONFIRM` confirm/fix interception always run deterministically from `domain/copy/` and are never delegated to the LLM (`D-083`, `D-085`).
- **Deterministic Read-Back & `PENDING_CONFIRM` Handling (`goal_guided` only, `REQ-CONV-034`, `D-085`):**
  - When all required birth slots (`display_name`, `birth_date`, `birth_time`, `birthplace` + coords) are complete, the orchestrator deterministically sets `PENDING_CONFIRM`, sets `readback_count = 1`, and sends the read-back containing Name, DOB, 12h AM/PM time (`%I:%M %p`, appending approximate label when time accuracy is approximate), and Place with **both** `[Confirm]` (`birth_confirm`) and `[Fix]` (`birth_fix`) buttons. Orchestrator-attached button pairs are never filtered down to LLM-chosen `selected_buttons`.
  - Before invoking `GoalGuidedNode` when `confirmation_status == PENDING_CONFIRM`, intercept `birth_confirm`/`birth_fix` taps and confirm/fix text (`is_birth_confirm_intent` / `is_birth_fix_intent`). Precedence: explicit confirm/fix button or text wins first. On Confirm, flip `PENDING_CONFIRM -> CONFIRMED -> PROBING` on that same turn via the existing birth confirmation flow (Kundli creation, `<18`/`<12` age guards discarding confirmation if `<18`, best-effort chart image, graceful retry/error fallback if `astrology-kundli` fails). On Fix, transition back to `collecting` (resetting `readback_count = 0`) and ask which field to correct if none was named. If the user shares a real worry (no confirm/fix intent) while `PENDING_CONFIRM`, persist the worry/topic into `probing_state_json` so it is never re-asked after confirmation, invoke the `goal_guided_responder` prompt (`task_type="live_agent"`, fixed warm Hinglish fallback on LLM error/guardrail failure) for a warm 1-line acknowledgement tailored to the worry, and deterministically append the exact read-back summary and both `[Confirm]` and `[Fix]` buttons.
- **Hard Probing Cap & Direct Reading Trigger (`REQ-CONV-035`, `D-085`):**
  - In `PROBING`, `ReadingOrchestrator.handle_probing_turn` / `ProbingNode` tracks `probing_state_json["probe_count"]` deterministically (checked **before** incrementing so `max_free_probes = 2` allows at most 2 probing questions). Trigger `initial_overview` (`free_reading.md`) immediately when: (a) `probe_count >= max_free_probes` (default `2`), (b) the user expresses hurry, impatience, or irritation/frustration (e.g., *"pandit ji jldi btayiye"*, *"jaldi batao"*, *"time nahi hai"* — if a worry is already captured go straight to `initial_overview`, otherwise run a general overview or 1 quick ask if `probe_count == 0`), or (c) a worry is already captured and the user sends a short affirmative (`"Ji"`, `"haan"`, `"ok"`) or already provided a detailed worry (`is_hurried_or_detailed()` in `domain/probing_rules.py`).
- **Structured `TurnBrief` Input (assembled outside DB lock):**
  - `current_goal`: `collect_birth_details` | `confirm_birth_details` | `probe_worry` | `post_overview_chat`
  - `active_topic`: output of `detect_topic()` / saved `probing_state_json["topic"]`, or `"general"` when none
  - `current_step`: matches `current_goal` (`collect_birth_details` | `confirm_birth_details` | `probe_worry` | `post_overview_chat`)
  - `must_ask_for`: `missing_slots[0]` for `collect_birth_details`, `"confirm_birth_details"` for confirmation, `"worry"` for `probe_worry` when none saved, or `null` for `post_overview_chat` — LLM acknowledges the latest message and asks only for `must_ask_for`, never re-asking answered slots or already-shared worries
  - `collected_slots`: typed map of already-collected/confirmed fields (`display_name`, `birth_date`, `birth_time`, `time_accuracy`, `birthplace`, `resolved_city`, `worry`, `topic`, `relationship`)
  - `missing_slots`: ordered list of required fields still needed for `current_goal`
  - `mood`: derived from deterministic mood/emotion rules + `user_long_term_memories.current_mood` (0 extra LLM calls — `anxious`, `sad`, `frustrated`, `hopeful`, `neutral`)
  - `language`: active user language (`hinglish` | `hindi` | `english`)
  - `allowed_buttons`: explicit list of interactive button specs permitted on this turn (empty when no buttons are allowed)
  - Plus compacted summary, recent turns, and long-term memory facts.
- **Structured JSON Output (`GOAL_GUIDED_OUTPUT_SCHEMA` via `goal_guided_responder.md`, `task_type="live_agent"`):**
  - `reply_text`: natural Pandit ji reply in `language`
  - `extracted_slots`: dict of **zero or more** slots extracted from the current user message (**multi-slot extraction** — e.g., DOB + time + city + worry provided in one message)
  - `detour_handled`: boolean indicating side-talk / emotional tangent was acknowledged naturally without losing `current_goal` or `collected_slots`
  - `selected_buttons`: optional list of button IDs strictly restricted to `allowed_buttons` (never used to drop an orchestrator-attached button pair)
  - `goal_signal`: `continue` | `ready_for_confirm` | `escalate_deterministic` *(per `D-085`, `ready_for_reading` is intentionally excluded because reading transition is purely deterministic)*
- **Deterministic Reducer, Guardrails & Fallback:**
  - Anti-hallucination validator verifies every field in `extracted_slots` against the user's message before the deterministic reducer applies it; all stage updates pass through `StageTransitionGuard`.
  - If `extracted_slots` supplies a DOB, the reducer runs the deterministic `<18`/`<12` age gate (if `<18` triggers, discards LLM `reply_text` and responds with the deterministic `domain/copy/` underage refusal). If `extracted_slots` supplies `birthplace`, location resolution (`astrology-kundli`) executes outside the DB lock before advancing to confirmation or `city_disambiguation` (`D-063`, `D-083`).
  - `reply_text` is validated by `evaluate_draft` (`domain/persona_guardrails.py`), and `selected_buttons` are verified against `allowed_buttons`. For input-expecting goals (`collect_birth_details`, `confirm_birth_details`, `probe_worry`), `evaluate_draft` / post-check also rejects teaser-only dead ends (e.g., *"aaiye charcha shuru karte hain"*, *"aaiye dekhte hain graho ki sthiti"* without a reading and without a question) and requires either a trailing `?` or an imperative CTA phrase (e.g., `batayein`, `batao`, `tap karein`, `confirm karein`); `post_overview_chat` is exempt.
  - On `goal_signal == "escalate_deterministic"`, or on any LLM error, invalid JSON schema, disallowed button ID, hallucinated slot, or `evaluate_draft` rejection: discard the LLM draft, preserve already-saved slots, and fall back cleanly to the deterministic `FlowNode` / `domain/copy/` reply for the current stage (`birth.json` for collection/confirmation + full `[Confirm]`/`[Fix]` pair, `probing.json` for probing).
  - `goal_guided` turns skip the post-commit `shadow` trial overlay (same as `conv_v2`).

---

## 7. State Machines

### 7.1 User Consent (`user_accounts.consent_status`)
```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> accepted : Explicit yes (button / form / affirmative text)
    pending --> declined : Explicit decline (24h cooldown)
    declined --> pending : Returns after 24h cooldown
    declined --> accepted : Explicit yes on return
```

### 7.2 Birth Profile Confirmation (`birth_profiles.confirmation_status`)
```mermaid
stateDiagram-v2
    [*] --> collecting
    collecting --> pending_confirm : All fields collected (no estimate applied in conv_v2)
    collecting --> confirmed : Estimate applied in conv_v2 (skips extra read-back)
    pending_confirm --> collecting : User taps Fix / corrects detail
    pending_confirm --> confirmed : User confirms (single-step in goal_guided) OR readback_count >= 2 (auto-confirm in non-goal_guided flows)
    confirmed --> pending_confirm : Post-confirm edit (entitlement checked via orders-payments)
```

### 7.3 Conversation Stage (`conversation_states.stage`)
All stage transitions are guarded by `StageTransitionGuard` (`ALLOWED_STAGE_TRANSITIONS`, `D-082`, `D-083`). Idempotent self-transitions (`stage -> stage`) are always allowed. Under `STRICT_STAGE_TRANSITIONS=true` (pytest), any disallowed edge raises an error; under `STRICT_STAGE_TRANSITIONS=false` (prod), a disallowed edge emits a structured error log + alert and **applies** the transition so live users are never stranded.

```mermaid
stateDiagram-v2
    [*] --> onboarding
    onboarding --> birth_collection : Consent accepted
    birth_collection --> city_disambiguation : Ambiguous city from astrology-kundli
    city_disambiguation --> birth_collection : Picked or max 2 attempts -> top match
    birth_collection --> probing : Profile confirmed
    birth_collection --> post_overview : Returning confirmed edit or family profile completion
    probing --> birth_collection : User corrects birth detail or adds family profile
    probing --> generating_reading : Stop condition met (2-3 probes / hurried / detailed)
    generating_reading --> post_overview : Initial overview delivered
    post_overview --> birth_collection : Post-confirm edit or new family profile
    post_overview --> generating_reading : Direct reading generation (pre-confirmed or free retry)
    post_overview --> awaiting_precautionary_confirm : New paid astrology genre requested
    awaiting_precautionary_confirm --> generating_reading : User confirms credit deduction
    awaiting_precautionary_confirm --> post_overview : User cancels
    post_overview --> paid_probing : Payment confirmed & optional paid probe enabled
    paid_probing --> awaiting_precautionary_confirm : Paid probe finished, needs credit confirm
    paid_probing --> generating_reading : User replies OR 120s timeout fires (pre-confirmed)
    paid_probing --> post_overview : Paid probe cancelled or fallback
    generating_reading --> post_overview : Reading delivered or hold released
```

### 7.4 Turn Queue Item (`turn_queue_items.status`)
`queued` → `processing` → `completed` | `failed`
*(Pre-queue Crisis turns insert directly as `crisis_bypassed` and never enter `queued`.)*

### 7.5 Scheduled Jobs (`crisis_checkin_jobs` & `delayed_flow_jobs`)
`pending` → `processing` → `sent` / `completed` | `skipped_unreachable` | `failed` | `cancelled` (delayed flow jobs cancelled when user replies before `run_at`).

---

## 8. Events Published and Consumed

Follows `docs/tech/contracts/events.md` (`D-006`, `D-008`, `D-009`):

| Signal | Direction | Endpoint / Sink | Duplicate Handling | Failure Handling |
| :--- | :---: | :--- | :--- | :--- |
| `user.turn.received` | Consumed | `POST /v1/turns` (`messaging-gateway`) | Deduped by `turn_id` PK (`Duplicate Turn` / `deduplicated`) | Gateway retries on 5xx/timeout; Brain returns `<100ms` after persisting `turn_queue_items` |
| `message.delivery.updated` | Consumed | `POST /v1/callbacks/delivery-status` (`messaging-gateway`) | Deduped by `event_id` in `processed_events` + monotonic status guard | Gateway retries on 5xx; post-`Accepted` `Failed` emits Ops alert |
| `payment.confirmed` | Consumed | `POST /v1/callbacks/payment-confirmed` (`orders-payments` ONLY) | Deduped by `event_id` in `processed_events` | `orders-payments` outbox retries with backoff; Brain checks reachability before messaging |
| `credits.released` | Consumed | `POST /v1/callbacks/credits-released` (`orders-payments` ONLY) | Deduped by `event_id`; skips dup notice if `caller_release` sent in-turn | `orders-payments` outbox retries with backoff; Brain checks reachability before messaging |
| `operator.resume` | Consumed | `POST /v1/admin/users/{user_id}/resume` | Idempotent (`abuse_paused = false`) | Returns `404` if user missing |
| `ops.alert.emitted` | Published | `libs/shared/alerts.py` (`StdoutJsonAlertSink` + optional `WebhookAlertSink`) | Cooldown-gated (e.g., 6h angry-user alert) | Logged sync to `stdout`; webhook fire-and-forget |

---

## 9. Dependencies, Timeouts, Retries & Fallbacks

Single-layer retry ownership (`D-014`): `conversation-brain` never duplicates vendor retries owned by downstream services.

| Dependency | Endpoints Called | Timeout | Brain Retry Policy | Fallback When Down / Error |
| :--- | :--- | :-: | :--- | :--- |
| `messaging-gateway` (`:8001`) | `POST /v1/messages`, `POST /v1/activity/typing`, `GET /v1/users/{ch}/{id}/reachability` | `15s` / `5s` | **0 retries on `Uncertain`** (`REQ-MSG-025`); Part 2+ `Failed`: max 2 retries then text fallback; `outbound_notifications` `Check Reachability` / send 5xx retries with backoff (max 10 → `dead_letter`) | Part 1 `Failed`/`Window Closed` → `Release Hold`; Part 1 `Uncertain` → optimistic `Commit` + Ops alert; `typing` ignored; `crisis_checkin` / `delayed_flow` reachability error drops safely |
| `voice-speech` (`:8002`) | `POST /v1/tts` *(STT is Gateway-side per `D-013`)* | `185s` | **0 retries** (owned by `voice-speech`) | Auto text fallback for that self-contained part + Ops alert on `Budget Exceeded`/`Service Disabled` |
| `llm` (`:8003`) | `POST /v1/generate` | `50s` interactive / `130s` long-form (above `llm`'s `45s`/`120s` ceilings) | **0 generic retries**; 1 compaction retry ONLY on `Invalid Input / Limit Exceeded` | `Refused / Blocked by Provider` → safe alternative; `All Providers Failed`/`Formatting Error` (`502`)/`Budget Exceeded`/`Service Disabled` → `Release Hold`, warm apology + Ops alert; `scripture_remedy_enrichment` error → chart facts alone; `SAAR` error → non-fatal (deliver main reading + warning alert) |
| `astrology-kundli` (`:8005`) | `POST /v1/locations/resolve`, `POST /v1/kundlis`, `GET /v1/kundlis/{id}`, `GET /v1/kundlis/{id}/transits`, `POST /v1/kundlis/{id}/chart-image` | `25s` / `10s` | **0 retries** (backup owned by `astrology-kundli`) | `Not Found` → silently re-create from saved birth details; `Partial Result`/`Image Storage Failed` → proceed with core reading + Ops alert; `Needs Location / Boundary Review` → ask user (0 credits); `Quota`/`Disabled`/`All Failed` → `Release Hold`, warm pause + Ops alert |
| `orders-payments` (`:8006`) | `entitlements/check`, `holds` + `heartbeat`/`commit`/`release`, `credits/spend`, `catalog/offers`, `payments/start`, `manual-claims`, `balance-history` | `10s` | 2× idempotent backoff on network/5xx for `commit`/`release`/`heartbeat` (same `X-Idempotency-Key`) | `Hold Already Active` → queue/wait; `Hold Expired` → abort send & apologize; `Duplicate Claim / UTR` → inform user; `Payment Provider Unavailable`/`Disabled` → retry shortly + Ops alert |
| `media-storage` (`:8007`) | `GET /v1/media/{id}` (`check_media_info`), `POST /v1/media/batch-delete` (admin delete only, skipped if 0 IDs) | `15s` | 1 retry on 5xx | Log & emit Ops alert; `db_brain` PII deletion still succeeds |
| `db_brain` (Postgres 18) | Local DB | `5s` | Pool reconnect | `/readyz` & `POST /v1/turns` return `503` (Gateway retries) |

---

## 10. Security and Privacy

- **Auth (`D-007`):** `/v1/turns` and `/v1/callbacks/*` require `X-Internal-Api-Key` + `X-Caller-Service` (`libs/shared/auth.py`). Payment/credit callbacks assert `X-Caller-Service == "orders-payments"`. `/v1/admin/*` requires `X-Admin-Api-Key`, plus `X-Operator-Id` on all mutations.
- **PII & Data Minimization (`F-023`):** Sole owner of user PII (`channel_user_id`, names, birth profiles, chat history, memory). Never sends PII to `astrology-kundli` or `media-storage` — only normalized birth coords/timestamps (`astrology-kundli`) and opaque `usr_*` (`orders-payments`). Never requests or exposes temporary media links; stores only opaque `med_*` IDs. `structlog` logs `user_id`/`turn_id`/`trace_id`/`status`, never raw phone numbers or full transcripts at `INFO`.
- **Safety & Legal Compliance (India):** Pre-queue deterministic Crisis Gate (`14416`, `112`, `181`); explicit-yes consent; `<18` self-use block; `<12` child-safe filtering; legal refusal of pre-natal sex determination, medical advice, gambling/investment tips, and black magic.
- **Manual Deletion (`F-023`):** `DELETE /v1/admin/users/{user_id}` hard-deletes all PII in `db_brain` and cascades `media-storage` batch delete while `orders-payments` ledger remains anonymized.

---

## 11. Performance Targets, Caching & Observability

- **Latency (v1 ~10 users / 2–3 concurrent chats):** `POST /v1/turns` ingress `p95 < 100ms` (crisis bypass send `p95 < 1.5s`); plain chat `p95 < 5s`; paid reading `513s` worst-case (`< 900s` hold ceiling).
- **Caching:** `RuntimeConfigStore` (`service_config`) cached 30s in-memory, invalidated immediately on `PATCH /v1/admin/config` (`D-009`). `fetched_chart_context_json` and `last_reading_cache_json` persisted on `conversation_states` for 0-credit follow-ups and repeat-reading resends.
- **Observability (`D-010`):** `structlog` JSON to `stdout` (`service`, `trace_id`, `turn_id`, `user_id`, `stage`, `flow`, `latency_ms`, `status`); `/healthz`, `/readyz`, and `/v1/admin/metrics`.

---

## 12. Configuration and Environment Variables

### Environment Variables (`.env`)
| Variable | Required | Default | Purpose |
| :--- | :-: | :--- | :--- |
| `DATABASE_URL` | Yes | `postgresql+asyncpg://postgres:postgres@postgres:5432/db_brain` | Logical DB `db_brain` |
| `INTERNAL_API_KEY` | Yes | — | Shared internal auth key (`D-007`) |
| `ADMIN_API_KEY` | Yes | — | Separate `/v1/admin/*` key (`D-007`) |
| `MESSAGING_GATEWAY_URL` | Yes | `http://messaging-gateway:8001` | Gateway base URL |
| `VOICE_SPEECH_URL` | Yes | `http://voice-speech:8002` | Voice service base URL |
| `LLM_SERVICE_URL` | Yes | `http://llm:8003` | LLM service base URL |
| `ASTROLOGY_KUNDLI_URL` | Yes | `http://astrology-kundli:8005` | Astrology service base URL |
| `ORDERS_PAYMENTS_URL` | Yes | `http://orders-payments:8006` | Orders/credits base URL |
| `MEDIA_STORAGE_URL` | Yes | `http://media-storage:8007` | Media service base URL |
| `ALERT_WEBHOOK_URL` | No | `""` | Optional `WebhookAlertSink` (`D-009`) |
| `LOG_LEVEL` | No | `INFO` | `structlog` level |
| `ENABLE_WORKERS` | No | `false` | API container runs `false`; dedicated worker uses `conversation_brain.worker_main` (`D-082`) |
| `TURN_WORKER_CONCURRENCY` | No | `20` | Max concurrent user turns per worker process (`asyncio.Semaphore`, `D-082`) |
| `READING_CONCURRENCY` | No | `5` | Max concurrent heavy `ReadingOrchestrator` runs per worker process (`D-082`) |
| `DB_POOL_SIZE` | No | `20` | SQLAlchemy async connection pool size (`D-082`) |
| `DB_MAX_OVERFLOW` | No | `10` | SQLAlchemy async pool max overflow (`pool_pre_ping=True`, `D-082`) |
| `WORKER_SHUTDOWN_DRAIN_SEC` | No | `30` | Graceful `SIGTERM` in-flight drain budget before releasing leases (`D-082`) |
| `STRICT_STAGE_TRANSITIONS` | No | `false` | `true` in pytest (raises on invalid transition); `false` in prod (logs + alerts, `D-082`) |

### Runtime Config (`service_config` Defaults, Hot-Updatable via `PATCH /v1/admin/config`)
`default_flow="legacy"`, `tester_flow_overrides={}`, `agent_trial_mode="off"`, `default_language="hinglish"`, `language_auto_switch_streak=2`, `default_reply_mode="voice"`, `english_voice_enabled=false`, `in_chat_birth_form_enabled=true` (Web Form dropped, `D-NA-01`), `consent_decline_cooldown_hours=24`, `auto_confirm_readback_count=2`, `max_city_disambiguation_attempts=2`, `max_free_probes=2` (max 3), `max_free_followups_per_reading=5` (`D-022`), `paid_probe_enabled=true`, `paid_probe_timeout_sec=120`, `post_payment_settle_sec=90`, `hold_heartbeat_interval_sec=60`, `hold_max_ceiling_sec=900`, `voice_fallback_timeout_sec=180`, `voice_part_max_chars=4000`, `context_compaction_threshold_pct=60`, `paywall_daily_cap=3`, `paywall_min_gap_hours=6`, `abuse_handover_strikes=2` (`abuse_window_hours=24`), `underage_cutoff_years=18`, `child_safe_cutoff_years=12`, `crisis_helplines={"self_harm":"14416","emergency":"112","women":"181"}`, `birth_uncertainty_defaults={"morning":"09:00:00","afternoon":"14:00:00","evening":"19:00:00","night":"22:00:00","unknown":"12:00:00","month_only_day":15,"year_only_month_day":"07-01"}` (`D-023`).

---

## 13. Acceptance Tests

| # | Req(s) | Given | When | Then |
| :-: | :--- | :--- | :--- | :--- |
| 1 | `REQ-CONV-001`–`002` | Identical normalized turns from `whatsapp` vs. test adapter | Processed by `ProcessTurnUseCase` | Identical state transitions, gate outcomes, credit actions, and `llm` inputs with zero channel branching |
| 2 | `REQ-CONV-007`, `015` (`D-013`) | Active paid reading holds user lock and `llm` is down | Obfuscated self-harm turn hits `POST /v1/turns` | Deterministic Crisis Gate bypasses queue (`crisis_bypassed`), sends `14416` text (0 LLM/voice/credits), emits urgent alert, persists 30m `crisis_checkin_jobs` |
| 3 | `REQ-CONV-007`, `021` (`D-015`) | 30m `crisis_checkin_jobs` is due | Worker runs `Check Reachability` | Sends check-in if `Window Open` & not opted out; marks `skipped_unreachable` if `Window Closed` |
| 4 | `REQ-CONV-006`–`007` | User sends 2 abusive turns within 24h | Strikes 1 & 2 processed | Strike 1: boundary + alert; Strike 2: `abuse_paused=true` until `POST /v1/admin/users/{id}/resume` |
| 5 | `REQ-CONV-008` | Unconsented user sends DOB | Turn processed | Holds first message & resends consent prompt; never enters birth collection until explicit yes |
| 6 | `REQ-CONV-009` | Self DOB `<18`; child profile `<12` | Profiles validated | `<18` self-use blocked; `<12` profile sets `is_under_12=true` & strips marriage/career/money topics |
| 7 | `REQ-CONV-010`–`011` | Partial DOB across 2 turns, `"evening"`, ambiguous city | Birth collection runs | Stitches DOB, sets approximate midpoint, shows disambiguation, auto-confirms after 2 read-backs; 2nd post-confirm edit checks `orders-payments` entitlement |
| 8 | `REQ-CONV-012`, `019` | User asks about daughter (new profile) | First reading requested | Collects birth details free, then reserves atomic `profile_unlock_and_reading` hold inline |
| 9 | `REQ-CONV-016`, `019` (`D-014`) | Confirmed user probes over 6h, then asks follow-up, then new genre | Turns processed | 0 credit hold during 6h probe; 0 credits for in-context follow-up; precautionary notice sent before holding credits for new paid genre |
| 10 | `REQ-CONV-019`, `021` (`D-014`) | Paid reading takes 150s; Part 1 returns `Accepted` / `Uncertain` / `Failed` | Reading delivered | 60s heartbeat fires; `Accepted` commits; `Uncertain` commits + Ops alert (no resend); `Failed` releases (`caller_release`) |
| 11 | `REQ-CONV-018`, `020` | Razorpay payment confirmed; user silent 90s | Callback + 90s timer | Sends confirm if reachable; after 90s `delayed_flow_jobs` proceeds with saved pre-payment question |
| 12 | `REQ-CONV-022` | New user sends 2 consecutive English messages | Turns processed | Offers English switch button; tapping locks `language="english"`, `language_locked=true` |
| 13 | `REQ-CONV-023`, `026` | 5,200-char paid script; Part 2 TTS fails | TTS assembly runs | Split into 2 self-contained parts `<=4,000` chars; Part 1 voice, Part 2 auto-falls back to text + `SAAR` |
| 14 | `REQ-CONV-025` | User asks for Kundli chart 3 days later | Chart request runs | Reuses saved `chart_media_id`; regenerates (`force_regenerate=true`) only if expired/deleted |
| 15 | `REQ-CONV-004`–`005` | `conv_v2` throws error; `agent_trial_mode="shadow"` | Turns processed | `conv_v2` falls back to `legacy`; Shadow logs to `shadow_trial_logs` without altering live reply |
| 16 | `REQ-CONV-014` | Uncompacted history hits 60% context budget | Next turn runs | Compacts oldest turns into `compacted_summaries` weighting recent turns higher |
| 17 | `REQ-CONV-003`, `013` | Legacy user expresses worry/anger or asks side-talk mid-birth-collection | Turn processed | Answers side-talk without losing birth stage; Mind Pass prepends empathy on worry, alerts team (6h cooldown) on anger |
| 18 | `REQ-CONV-017`, `024` | Free overview & paid grief/body/minor readings | Readings generated | Free overview sends chart image first best-effort (`msg:<turn_id>:chart:a1`) then Part 1 (`msg:<turn_id>:p1:a1`) committing on Part 1; Paid delivers 8 parts + `SAAR` (non-fatal if `SAAR` fails) with grief/body/minor overrides; `hold_settlement_outbox` retries up to 20 attempts (`404`/`400` → `dead_letter` + critical alert) |
| 19 | `REQ-CONV-007` (`D-018`) | Paid reading is in flight (`active_hold_id` set) AND user is `is_opted_out=true` or `abuse_paused=true` | Domestic violence (`112`/`181`) or self-harm turn arrives | Crisis bypasses all 4 gates, sends helpline immediately, enqueues `release(reason="safety_turn")` via `hold_settlement_outbox`, and sets `suppress_delivery=true` so in-flight reading is not sent |
| 20 | `REQ-CONV-006` (`D-019`) | Active user sends `"STOP"`, then later sends a question; another sends `"text only"` | Turns processed | Opt-out sends 1 short goodbye & sets `is_opted_out=true`; returning turn auto-resumes & processes immediately; reply-mode command updates `reply_mode="text"` |
| 21 | `REQ-CONV-007` (`D-019`) | User sends sexual advance or hard-refusal topic (sex determination / black magic / death) | Turn processed | Firm polite boundary / legal refusal; 0 credits charged; does not advance reading flow |
| 22 | `REQ-CONV-008` (`D-019`) | User declines consent, then returns later and accepts | Turns processed | Decline sends 1 short goodbye; returning turn re-shows T&C/consent prompt; on accept, replays `held_first_message` |
| 23 | `REQ-CONV-015` | Paid reading holds per-user lock (`active_turn_is_paid=true`) | Turn 2 arrives | Queued in `turn_queue_items`; sends 1 rate-limited (5m) wait notice; processed after Turn 1 finishes |
| 24 | `REQ-CONV-020` | User has `pending_payment_order_id` and submits 12-char UTR | Turn processed | Calls `orders-payments` `POST /v1/manual-claims`; clears `pending_utr_claim` on `Success`; handles `Duplicate Claim / UTR` politely |
| 25 | `F-023`, `D-025` | User has 2 voice messages + 1 shared `chart_media_id` (and another user has 0 audio IDs) | `DELETE /v1/admin/users/{id}` called | Cascades `db_brain` PII, calls `media-storage` `batch-delete` ONLY for user-private audio IDs (never `chart_media_id`; skips `batch-delete` when 0 audio IDs) |
| 26 | `REQ-CONV-027` (`D-082`) | Any of the 10 LLM call sites executes | `llm_client.generate(...)` is called | Instructions & JSON schema load from `domain/prompts/` (`PromptKey` + `.md` + `schemas.py`), zero inline prompt strings exist outside `domain/prompts/`, and `structlog` emits `prompt_id` + `prompt_version` |
| 27 | `REQ-CONV-028` (`D-082`) | Static copy or buttons are built in `hinglish`, `hindi`, or `english` | `render_reply(key, lang, **vars)` / `domain/copy/buttons.py` runs | All 14 modules use `MessageKey` + JSON templates; missing `hindi`/`english` entries fall back cleanly to `hinglish`; automated validation checks every key, placeholder, and button limit |
| 28 | `REQ-CONV-029` (`D-082`) | A turn runs through `FlowRunner`, an invalid stage jump is attempted, or paid probe fires | Flow executes under `STRICT_STAGE_TRANSITIONS=true` vs `false` | Declarative `graph_default.py` executes focused `FlowNode`s, emits `NodeTrace` in `structlog`, exports valid Mermaid; invalid transitions raise in strict mode and log+alert in prod; `delayed_flow_use_case` transitions to `FlowStage.PAID_PROBING` |
| 29 | `REQ-CONV-030` (`D-082`) | User is routed to opt-in `goal_guided` flow | User sends multi-slot birth details + tangent, crisis/consent/payment input, or LLM/guardrail fails | `TurnBrief` (`current_goal`, `collected_slots`, `missing_slots`, `mood`, `language`, `allowed_buttons`) drives multi-slot extraction & detour handling; hard gates stay deterministic; `evaluate_draft` + anti-hallucination guard fall back cleanly to `domain/copy/`; skips duplicate `shadow` overlay |
| 30 | `REQ-CONV-031` (`D-082`) | Slow LLM/HTTP calls run during turn processing, and REST turns/callbacks arrive | Turn & callback intake run | Slow LLM/HTTP calls execute outside `FOR UPDATE` UoW locks; reading logic is split into focused modules (follow-ups, entitlements, reading delivery); `/v1/turns` & `/v1/callbacks/*` deserialize into transport-agnostic `InboundEvent` |
| 31 | `REQ-CONV-032` (`D-082`) | `payment-confirmed`/`credits-released` callbacks arrive, or multiple users + heavy readings run on `conversation-brain-worker` | Callbacks crash/retry, concurrent turns run, or `SIGTERM` arrives | Callbacks atomically commit `processed_events` + `outbound_notifications` before external sends; up to `20` distinct users run concurrently while 1 user stays serialized (`SKIP LOCKED`), readings capped at `5`, empty queue backs off `0.1s`→`1.0s`, `SIGTERM` drains up to `30s` and releases leases; Docker/E2E Compose run split worker container |
| 32 | `REQ-CONV-033` (`CHG-003`, `D-085`) | New user triggers consent prompt in any flow, or JSON template contains button metadata | Catalog loads and consent gate sends reply | `domain/copy/templates/*.json` optional `"buttons"` validated at load time (unique `id`, allowed `meaning`, `hinglish` fallback, ≤3 buttons, 1..20 char title); `gates.consent.prompt` sends Hinglish interactive buttons (`"Haan, sahmat hoon"` / `"Nahi"`) via `GateDecision.interactive` |
| 33 | `REQ-CONV-034` (`CHG-003`, `D-085`) | `goal_guided` user finishes birth collection or replies while `PENDING_CONFIRM` | Last slot arrives, user taps `birth_confirm`/`birth_fix`, types confirm/fix, or shares a real worry | Read-back shows Name, DOB, AM/PM time, Place + both `[Confirm]`/`[Fix]` buttons (`readback_count=1`, never filtered); Confirm flips `PENDING_CONFIRM -> CONFIRMED -> PROBING` same turn; worry gets warm 1-line LLM ack + exact read-back + both buttons; non-`goal_guided` flows unchanged |
| 34 | `REQ-CONV-035` (`CHG-003`, `D-085`) | `goal_guided` user is in `PROBING` with worry captured | `probe_count >= 2`, user hurries/sounds irritated (e.g., *"pandit ji jldi btayiye"*), or sends `"Ji"`/`"haan"` / detailed worry | Orchestrator directly triggers `initial_overview` free reading without asking another probing question; `ready_for_reading` stays removed |
| 35 | `REQ-CONV-036` (`CHG-003`, `D-085`) | `goal_guided` builds `TurnBrief` or validates an input-expecting draft | LLM returns a reply on `collect_birth_details`, `confirm_birth_details`, `probe_worry`, or `post_overview_chat` | `TurnBrief` includes `active_topic`, `current_step`, `must_ask_for` (asks 1 item, saves multi-slot, never re-asks answered slots/worry); teaser-only dead ends or replies lacking `?`/CTA fall back to `domain/copy/`; `post_overview_chat` exempt |

---

## 14. Open Questions

None — all decisions are APPROVED (`D-001`–`D-025`, `D-082`, `D-083`, `D-085`, `D-NA-01`–`D-NA-03`) and all cross-service contracts are aligned.
