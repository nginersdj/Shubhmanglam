# Task 3.1a — Implementation Plan (`conversation-brain` Schema, Pre-Queue Crisis Gate, Turn Queue, Outbox & 30m Check-In)

**Phase:** P6 (`conversation-brain` Part 1: Safety, Priority Gates & Turn Queue)
**Requirements:** `REQ-CONV-001`, `REQ-CONV-002`, `REQ-CONV-007`, `REQ-CONV-015`, `REQ-CONV-021`
**Acceptance Tests:** `conversation-brain#1`, `conversation-brain#2`, `conversation-brain#3`, `conversation-brain#19`, `conversation-brain#23`

---

## 1. Decisions (Resolved)

### Q1 — Resolved (`D-041`, already applied on `main` and merged)
Option A (`D-041`) is already applied and merged into this branch: all 6 prefixes (`prf_`, `cmsg_`, `csum_`, `shd_`, `job_`, `djob_`) are already in `libs/shared/src/shared/ids.py`, and `uv.lock` is already in `3.1a.folders` in `docs/build/dag.json`. **Do not edit `libs/shared/`, `docs/tech/DECISIONS.md`, or `docs/build/dag.json` in this task.**

---

## 2. Files to Create or Change (By Layer)

### Workspace
- `pyproject.toml` — add `conversation-brain` to `[dependency-groups] dev` and `[tool.uv.sources]`, add `services/conversation-brain/src` to `[tool.mypy] mypy_path`, add `conversation_brain` to `[tool.importlinter] root_packages` with domain-purity and application-isolation contracts.
- `uv.lock` — regenerated workspace lockfile.

### Service Scaffold (`services/conversation-brain/`)
- `pyproject.toml` — package metadata (`conversation-brain`), deps (`alembic>=1.14`, `pydantic-settings>=2.7`, `shared`, `uvicorn>=0.34`), hatchling wheel `src/conversation_brain`.
- `Dockerfile` — multi-stage Python 3.13 + `uv` slim image matching existing services (`services/orders-payments/Dockerfile`).
- `alembic.ini`, `alembic/env.py`, `alembic/script.py.mako`, `alembic/versions/0001_initial_brain_schema.py` — creates all 14 `db_brain` tables, constraints, FK cascades, and indexes.
- `src/conversation_brain/__init__.py`
- `src/conversation_brain/settings.py` — `BrainSettings(BaseSettings)` for `DATABASE_URL`, `INTERNAL_API_KEY`, `ADMIN_API_KEY`, downstream URLs, `ALERT_WEBHOOK_URL`, `LOG_LEVEL`, plus `DEFAULT_RUNTIME_CONFIG` dict (`conversation-brain.md` §12).
- `src/conversation_brain/bootstrap.py` — composition root wiring async SQLAlchemy engine/sessionmaker, `RuntimeConfigStore` (seeded with §12 defaults), `AlertSink`, `HttpMessagingGatewayClient`, `HttpOrdersClient`, use cases, and worker runner.
- `src/conversation_brain/main.py` — FastAPI app factory, `register_exception_handlers`, structured request logging (no raw phone/message PII at `INFO`), lifespan starting/stopping in-process worker loops.

### Domain Layer (`src/conversation_brain/domain/` — pure Python, zero I/O)
- `entities.py` — dataclasses: `UserAccount`, `ConversationState`, `TurnItem`, `TurnPayload`, `TurnQueueItem`, `CrisisCheckInJob`, `DelayedFlowJob`, `HoldSettlementOutboxItem`, `ChatMessage`.
- `state_machine.py` — enums: `ConsentStatus`, `ProfileConfirmStatus`, `FlowStage`, `TurnStatus`, `JobStatus`, `OutboxStatus`, `CrisisType`.
- `crisis_gate.py` — pure deterministic regex/keyword/obfuscation normalizer (strips zero-width/combining chars, collapses spaced letters, normalizes leetspeak/punctuation) & classifier (`self_harm` → `14416`, `domestic_violence` → `112`/`181`, `none`), zero LLM/external calls, plus helpline text builder taking `crisis_helplines` from runtime config.
- `errors.py` — service `DomainError` subclasses (`InvalidTurnInputError`, `DownstreamPermanentError`, `DownstreamTransientError`).

### Ports Layer (`src/conversation_brain/ports/` — Python Protocols)
- `repositories.py` — `BrainUnitOfWork` and repository protocols (`UserRepository`, `ConversationStateRepository`, `TurnQueueRepository`, `CrisisCheckInRepository`, `DelayedFlowJobRepository`, `HoldSettlementOutboxRepository`, `ChatMessageRepository`, `LongTermMemoryRepository`).
- `clients.py` — `MessagingGatewayClient` (`send_message`, `check_reachability`, `show_typing`), `OrdersClient` (`commit_hold`, `release_hold`), `LlmClient` (minimal protocol for DI/testing).

### Application Layer (`src/conversation_brain/application/` — Use Cases)
- `dto.py` — `ReceiveTurnCommand`, `ReceiveTurnResult`, `TurnDisposition`, `ReachabilityResult`, `SendMessageResult`, `HoldSettlementResult`.
- `receive_turn_use_case.py` — idempotent turn ingestion:
  1. Dedup by `turn_id` PK (`Duplicate Turn` / `deduplicated`).
  2. Upsert `user_accounts` (`usr_*`), `conversation_states`, `user_long_term_memories`.
  3. Concatenate `items[*].text` and run `domain/crisis_gate.py` (0 LLM, 0 voice, overriding `is_opted_out`, `abuse_paused`, `is_underage_blocked`, `consent_status`):
     - If `active_hold_id` set: insert `hold_settlement_outbox(action="release", idempotency_key=f"release:crisis:{turn_id}", reason="safety_turn")`, clear `active_hold_id`, set `suppress_delivery=True`.
     - Insert `turn_queue_items(status="crisis_bypassed")`; for `self_harm` also insert `crisis_checkin_jobs(run_at=now+30m, status="pending")`; log inbound/outbound `chat_messages`; commit UoW.
     - Send helpline text via `MessagingGatewayClient` (0 credits); emit `critical` alert via `AlertSink`; return `disposition="crisis_bypassed"`.
  4. Normal turn: cancel any `pending` `delayed_flow_jobs` for `user_id`; insert `turn_queue_items(status="queued")`; if `active_turn_id` is set and `active_turn_is_paid=True` and `last_wait_notice_at` is null or ≥ 5m ago, update `last_wait_notice_at` and send 1 wait notice; commit and return `disposition="queued"`.
- `process_turn_use_case.py` — worker turn processor for `3.1a`: claims next eligible turn per user (`120s` lease, `attempts += 1`, resets `suppress_delivery=False`), runs channel-neutral turn handler hook (extensible for `3.1b` priority gates & `P7`/`P8` flows), marks `completed` and clears `active_turn_id`; on error with `attempts >= 3`, marks `failed`, clears `active_turn_id`, and emits ops alert.
- `crisis_checkin_use_case.py` — claims due `crisis_checkin_jobs` (`run_at <= now`), checks `user.is_opted_out` and `MessagingGatewayClient.check_reachability`; sends warm human-care check-in text (0 credits) and marks `sent` (`completed_at`), or marks `skipped_unreachable` if unreachable/opted-out/error.
- `hold_settlement_outbox_use_case.py` — claims pending `hold_settlement_outbox` rows (`run_at <= now`), calls `OrdersClient.commit_hold` or `release_hold` with stored `idempotency_key` & `reason`: `200` → `delivered`; HTTP `404`/`400` → immediate `dead_letter` + `critical` alert; transient error → exponential backoff (`5s * 2^(attempts-1)`, capped at `300s`), at `attempts >= 20` → `dead_letter` + `critical` alert.

### Adapters Layer (`src/conversation_brain/adapters/`)
- `db/models.py` — SQLAlchemy 2.1 ORM models for all 14 `db_brain` tables.
- `db/repositories.py` — async repository implementations using `SELECT ... FOR UPDATE SKIP LOCKED` for per-user turn queue serialization (excluding `user_id`s with a live `processing` turn whose `locked_until > now()`), stale lease recovery (`locked_until <= now()`), outbox polling, and crisis check-in polling.
- `db/uow.py` — `SqlAlchemyBrainUnitOfWork`.
- `clients/gateway_client.py` — `HttpMessagingGatewayClient` (`POST /v1/messages`, `GET /v1/users/{channel}/{channel_user_id}/reachability`, `POST /v1/activity/typing`) via `shared.http_client`.
- `clients/orders_client.py` — `HttpOrdersClient` (`POST /v1/holds/{hold_id}/commit`, `POST /v1/holds/{hold_id}/release`) via `shared.http_client`, mapping `404`/`400` to `DownstreamPermanentError` and `5xx`/timeout to `DownstreamTransientError`.
- `clients/fakes.py` — deterministic `FakeMessagingGatewayClient`, `FakeOrdersClient`, `FakeLlmClient` for unit/contract/integration tests.

### API Layer (`src/conversation_brain/api/`)
- `schemas.py` — Pydantic v2 DTOs (`ConfigDict(extra="ignore")`) matching `conversation-brain.yaml` (`TurnReceivedSignal`, `TurnPayloadSchema`, `TurnItemSchema`, `InteractiveReply`, `ReceiveTurnData`).
- `router.py` — `POST /v1/turns` (`Depends(verify_internal_api_key)`, `X-Trace-Id` propagation, uniform `ApiResponse`).
- `health_router.py` — `GET /healthz`, `GET /readyz` (DB connectivity check returning `503` on failure).

### Worker Layer (`src/conversation_brain/worker/`)
- `tasks.py` — thin tick functions calling `ProcessTurnUseCase`, `HoldSettlementOutboxUseCase`, `CrisisCheckInUseCase`.
- `runner.py` — in-process async loops (`1s` turn queue, `5s` hold settlement outbox, `30s` crisis check-in) with graceful `asyncio.Event` shutdown.

### Tests (`services/conversation-brain/tests/`)
- `conftest.py` — isolated `db_brain_test` database fixture (matching `D-038` so `make test` never truncates live `db_brain`).
- `unit/test_crisis_gate.py`, `unit/test_receive_turn.py`, `unit/test_workers.py`
- `contract/test_turns_api.py`, `contract/test_orders_client.py`
- `integration/test_brain_postgres.py`

---

## 3. Contracts, Tables & Migrations Involved

- **Contracts Produced:** `POST /v1/turns`, `GET /healthz`, `GET /readyz` in `docs/tech/contracts/api/conversation-brain.yaml`.
- **Contracts Consumed:** `POST /v1/holds/{hold_id}/release` & `POST /v1/holds/{hold_id}/commit` (`orders-payments.yaml`), `POST /v1/messages` & `GET /v1/users/{channel}/{channel_user_id}/reachability` (`messaging-gateway.yaml`).
- **Database (`db_brain`) — 14 Tables in `0001_initial_brain_schema.py`:**
  1. `user_accounts` (`UNIQUE (channel, channel_user_id)`, partial index on `abuse_paused = TRUE`)
  2. `birth_profiles` (FK `user_id ON DELETE CASCADE`, indexes on `(user_id, confirmation_status)` and `(kundli_id)`)
  3. `conversation_states` (PK/FK `user_id ON DELETE CASCADE`)
  4. `turn_queue_items` (PK `turn_id`, FK `user_id ON DELETE CASCADE`, partial index on `(status, created_at) WHERE status IN ('queued', 'processing')`, index on `(user_id, created_at)`)
  5. `user_long_term_memories` (PK/FK `user_id ON DELETE CASCADE`)
  6. `chat_messages` (FK `user_id ON DELETE CASCADE`, indexes on `(user_id, created_at DESC)`, `(gateway_message_id)`, `(user_id, is_compacted)`)
  7. `compacted_summaries` (FK `user_id ON DELETE CASCADE`)
  8. `shadow_trial_logs` (FK `user_id ON DELETE CASCADE`)
  9. `crisis_checkin_jobs` (FK `user_id ON DELETE CASCADE`, partial index on `(status, run_at) WHERE status IN ('pending', 'processing')`)
  10. `delayed_flow_jobs` (FK `user_id ON DELETE CASCADE`, partial index on `(status, run_at) WHERE status IN ('pending', 'processing')`)
  11. `processed_events` (PK `event_id`)
  12. `hold_settlement_outbox` (`idempotency_key UNIQUE`, partial index on `(status, run_at) WHERE status = 'pending'`)
  13. `notified_released_holds` (PK `hold_id`)
  14. `service_config` (PK `key`, seeded via `RuntimeConfigStore`)

---

## 4. Order of Work

1. Update root `pyproject.toml` + `services/conversation-brain/pyproject.toml` and sync workspace (`uv.lock`) (do not modify `libs/shared/`).
2. Implement `domain/` (`entities.py`, `state_machine.py`, `errors.py`, `crisis_gate.py`) and `ports/` (`repositories.py`, `clients.py`).
3. Implement `adapters/db/` (`models.py`, `repositories.py`, `uow.py`) and Alembic migration `0001_initial_brain_schema.py`.
4. Implement `adapters/clients/` (`gateway_client.py`, `orders_client.py`, `fakes.py`).
5. Implement `application/` (`dto.py`, `receive_turn_use_case.py`, `process_turn_use_case.py`, `crisis_checkin_use_case.py`, `hold_settlement_outbox_use_case.py`).
6. Implement `api/` (`schemas.py`, `router.py`, `health_router.py`), `worker/` (`tasks.py`, `runner.py`), `settings.py`, `bootstrap.py`, `main.py`, and `Dockerfile`.
7. Run test-design locked suite (`pytest`, `ruff`, `mypy --strict`, `lint-imports`, `>=80%` coverage on `domain/` and `application/`).

---

## 5. Deliberately Not Done in Task 3.1a

- **Priority gates, consent, age guards & `/v1/admin/*` endpoints** (`abuse_paused` 2-strike, opt-out/auto-resume, reply-mode command, sexual advances, hard refusals, consent decline/replay, `<18`/`<12` guards, `/v1/admin/users/*`, `/v1/admin/config`, `/v1/admin/metrics`) — deferred to **Task `3.1b`**.
- **Birth collection, family profiles, language detection, chart reuse, context compaction** — deferred to **Task `3.2a`**.
- **Durable probing, reading orchestrator & 60s hold heartbeat** — deferred to **Task `3.2b`**.
- **TTS splitting/fallback, paywall/UTR, `/v1/callbacks/*`, `delayed_flow_jobs` worker execution** — deferred to **Task `3.2c`**.
- **Legacy / Conv v2 / Agent Trial flows & `docker-compose.yml` service entry** — deferred to **Task `3.3`**.
