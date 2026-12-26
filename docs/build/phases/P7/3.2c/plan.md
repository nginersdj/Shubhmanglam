# Task 3.2c — Implementation Plan

**Task:** `3.2c` — conversation-brain TTS Split/Fallback, Paywall/UTR, Callbacks & Delayed Flow Worker
**Phase:** `P7`
**Status:** awaiting approval (covers both `cases.md` and `plan.md`)

---

## 1. Files to Create or Change (by Layer)

### Domain (`src/conversation_brain/domain/`) — pure Python, zero I/O
- **Create `script_splitter.py`:**
  - `split_voice_script(text: str, max_chars: int = 4000) -> list[str]` — splits scripts into self-contained segments `<= max_chars` on paragraph (`\n\n`), newline (`\n`), sentence (`. `, `। `, `! `, `? `), whitespace, or hard boundary fallback without dropping text.
  - `split_text_chunks(text: str, max_chars: int = 4096) -> list[str]` — same deterministic splitting for text delivery.
- **Create `paywall_rules.py`:**
  - `is_simple_acknowledgement(text: str) -> bool` — detects simple acks (`ok`, `okay`, `hmm`, `ji`, `haan`, `thanks`, `thx`, etc.).
  - `is_explicit_payment_request(text: str) -> bool` — detects explicit requests to pay/recharge/buy credits.
  - `evaluate_paywall_cadence(...) -> PaywallDecision` — enforces `paywall_daily_cap=3` (reset at `00:00 IST`), `paywall_min_gap_hours=6`, every-3rd non-ack cadence (`non_ack_turns_since_pitch`), simple-ack suppression, and explicit-request bypass.
  - `is_valid_utr(text: str) -> tuple[bool, str]` — strips spaces/hyphens, uppercases, validates `^[A-Z0-9]{12,22}$` (`D-025`).
  - `is_utr_cancel(text: str) -> bool` — detects cancel/exit commands for the UTR side-flow.

### Ports (`src/conversation_brain/ports/`)
- **Update `repositories.py`:**
  - Add `ProcessedEventRepository` (`exists(event_id)`, `record(event_id, event_type)`).
  - Extend `DelayedFlowJobRepository` with `claim_due_jobs(now, lease_seconds, limit=20)` and `save(job)`.
  - Extend `ChatMessageRepository` with `get_by_gateway_message_id(gateway_message_id)` and `save(message)`.
  - Add `processed_events: ProcessedEventRepository` to `BrainUnitOfWork`.
- **Update `clients.py`:**
  - Extend `OrdersClient` protocol with `get_catalog_offers(...)`, `start_payment(...)`, and `submit_manual_claim(...)`.

### Adapters (`src/conversation_brain/adapters/`)
- **Create `clients/voice_client.py`:**
  - `HttpVoiceSpeechClient` calling `POST /v1/tts` (`185s` timeout via `SharedHttpClient`), sending `text`, `language`, `priority`, `turn_id`, `part_index`, `protected_terms`, and parsing response with `extra="ignore"`.
- **Update `clients/orders_client.py`:**
  - Implement `get_catalog_offers`, `start_payment`, and `submit_manual_claim` against `orders-payments.yaml`.
- **Update `clients/fakes.py`:**
  - Extend fake clients with configurable TTS failure modes, catalog offers, payment start, and manual-claim responses for unit/contract tests.
- **Update `db/repositories.py` & `db/uow.py`:**
  - Implement `SqlAlchemyProcessedEventRepository` (`INSERT ... ON CONFLICT DO NOTHING` / `exists`).
  - Add `claim_due_jobs` (`SELECT ... FOR UPDATE SKIP LOCKED`) and `save` to `SqlAlchemyDelayedFlowJobRepository`.
  - Add `get_by_gateway_message_id` and `save` to `SqlAlchemyChatMessageRepository`.
  - Expose `processed_events` on `SqlAlchemyBrainUnitOfWork`.

### Application (`src/conversation_brain/application/`)
- **Create `delivery_status_use_case.py` (`DeliveryStatusUseCase`):**
  - Dedup by `event_id` in `processed_events`.
  - Monotonic status transition on `chat_messages.delivery_status` (`Accepted -> Delivered -> Read`), ignoring regressions.
  - On `Failed` arriving after `Accepted`, persist `Failed` and emit Ops alert (`AlertSink`) without auto-refunding.
- **Create `payment_confirmed_use_case.py` (`PaymentConfirmedUseCase`):**
  - Dedup by `event_id` in `processed_events`; raise `404` if `user_id` missing.
  - Check `messaging-gateway` `check_reachability`; on `reachable=False`, `is_opted_out=True`, or reachability error, drop notice silently.
  - Otherwise send warm Pandit ji confirmation and enqueue `delayed_flow_jobs(job_type="post_payment_settle", run_at=now + post_payment_settle_sec)`.
- **Create `credits_released_use_case.py` (`CreditsReleasedUseCase`):**
  - Dedup by `event_id` in `processed_events`; raise `404` if `user_id` missing.
  - Accept nullable `hold_id` (`D-020` for `admin_refund`).
  - Suppress duplicate notice when `release_reason == "caller_release"` and `hold_id` exists in `notified_released_holds`.
  - Otherwise check reachability and send 1 warm Pandit ji notice.
- **Create `delayed_flow_use_case.py` (`DelayedFlowUseCase`):**
  - Claims due `delayed_flow_jobs` via `FOR UPDATE SKIP LOCKED`.
  - `post_payment_settle` (`90s`): checks reachability (`skipped_unreachable` if unreachable); if `paid_probe_enabled=True`, sends 1 focused paid probe and enqueues `paid_probe_timeout` (`+120s`, 0 credits held); if `paid_probe_enabled=False`, triggers `ReadingOrchestrator` (precautionary notice unless user confirmed pre-payment).
  - `paid_probe_timeout` (`120s`): triggers `ReadingOrchestrator` (0 credits held during wait) and marks job `completed`.
- **Update `dto.py`:**
  - Add DTOs for `DeliveryStatusCommand`, `PaymentConfirmedCommand`, `CreditsReleasedCommand`, `DelayedFlowBatchResult`.
- **Update `reading_orchestrator.py`:**
  - Wire `script_splitter.py` (`<=4,000` chars voice, `<=4,096` chars text) and parallel `asyncio.gather` TTS (`voice-speech` `POST /v1/tts`, zero Brain retries, auto text fallback on error/timeout, Ops alert on `Budget Exceeded`/`Service Disabled`).
  - Skip TTS when `reply_mode == "text"` or English voice disabled; send both on `reply_mode == "both"`.
  - Add Part 2+ / `SAAR` definite `Failed` retry (max 2 retries with `msg:<turn_id>:p<part>:a<attempt>`), text fallback, Ops alert if text also fails, zero retries on `Uncertain`.
  - Wire `paywall_rules.py` on `eligible=False` (fetch catalog offers / `start_payment` storing `pending_payment_order_id` for Manual UPI when allowed, or warm non-link reply when suppressed).
- **Update `process_turn_use_case.py`:**
  - Handle Manual UPI UTR side-flow (`pending_utr_claim=True` + `pending_payment_order_id`): `"cancel"` exits cleanly; valid UTR calls `orders_client.submit_manual_claim`; clears flags on `Success`; keeps flags for retry on `Duplicate Claim / UTR` or `Invalid Input`.
  - Ensure callback & UTR structured logs omit raw `channel_user_id` and raw UTR strings at `INFO`.

### API (`src/conversation_brain/api/`)
- **Update `schemas.py`:**
  - Add `DeliveryUpdatedSignal`, `PaymentConfirmedSignal`, `CreditsReleasedSignal` matching `docs/tech/contracts/api/conversation-brain.yaml` (with `hold_id: str | None = None`, `verification_source` enum, `release_reason` enum, `ConfigDict(extra="ignore")`).
- **Update `router.py`:**
  - Add `POST /v1/callbacks/delivery-status` (`X-Internal-Api-Key`).
  - Add `POST /v1/callbacks/payment-confirmed` (`X-Internal-Api-Key` + enforce `X-Caller-Service == "orders-payments"` else `403`).
  - Add `POST /v1/callbacks/credits-released` (`X-Internal-Api-Key` + enforce `X-Caller-Service == "orders-payments"` else `403`).

### Worker & Bootstrap (`src/conversation_brain/worker/`, `bootstrap.py`)
- **Update `worker/tasks.py` & `worker/runner.py`:**
  - Add `run_delayed_flow_tick(use_case, limit=20)` and register the `15s` `delayed_flow_jobs` loop in `BrainWorkerRunner`.
- **Update `bootstrap.py`:**
  - Construct `HttpVoiceSpeechClient` (`185s` timeout) when `voice_client` is not injected.
  - Wire `DeliveryStatusUseCase`, `PaymentConfirmedUseCase`, `CreditsReleasedUseCase`, `DelayedFlowUseCase` into `BrainContainer` and `BrainWorkerRunner`.

---

## 2. Contracts, Tables & Migrations

- **Contracts used/produced:** `conversation-brain.yaml` (`/v1/callbacks/delivery-status`, `/v1/callbacks/payment-confirmed`, `/v1/callbacks/credits-released`), `voice-speech.yaml` (`POST /v1/tts`), `messaging-gateway.yaml` (`POST /v1/messages`, `GET /v1/users/{ch}/{id}/reachability`), `orders-payments.yaml` (`GET /v1/catalog/offers`, `POST /v1/payments/start`, `POST /v1/manual-claims`), `events.md` §2–§4.
- **Tables used:** `processed_events`, `delayed_flow_jobs`, `notified_released_holds`, `chat_messages`, `conversation_states`, `user_accounts`.
- **Migrations:** **None** — all required tables and columns already exist in `0001_initial_brain_schema.py` / `models.py`.

---

## 3. Order of Work

1. Pure domain modules: `script_splitter.py`, `paywall_rules.py`.
2. Ports & DTOs: `ports/repositories.py`, `ports/clients.py`, `application/dto.py`.
3. Adapters: `clients/voice_client.py`, `clients/orders_client.py`, `clients/fakes.py`, `db/repositories.py`, `db/uow.py`.
4. Application use cases: `delivery_status_use_case.py`, `payment_confirmed_use_case.py`, `credits_released_use_case.py`, `delayed_flow_use_case.py`.
5. Orchestrator & turn pipeline integration: `reading_orchestrator.py`, `process_turn_use_case.py`.
6. API schemas & routes: `api/schemas.py`, `api/router.py`.
7. Worker & DI wiring: `worker/tasks.py`, `worker/runner.py`, `bootstrap.py`.
8. Run `test-runner` loop (unit, contract, integration against Postgres 18), `ruff`, `mypy --strict`, coverage gate.

---

## 4. Open Questions

None — all requirements and design details are settled by `D-014`, `D-015`, `D-020`, `D-025`, `conversation-brain.md`, and the OpenAPI contracts.

---

## 5. Deliberately Not Doing

- Conversational v2 flow engine, Agent Trial (`Shadow`/`Live`/`Lead`), and `shadow_trial_logs` (Phase `P8`, Task `3.3`).
- WhatsApp webhook ingestion and inbound STT (`messaging-gateway`, Phase `P9`).
- Changes to `libs/shared/`, other services, or locked tests from earlier tasks.
- Database migrations (existing `db_brain` schema already covers all `3.2c` tables/columns).
