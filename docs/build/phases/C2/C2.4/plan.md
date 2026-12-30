# C2.4 Implementation Plan — InboundEvent Intake, Atomic `outbound_notifications`, Concurrent `worker_main` & Compose/E2E Split

**Task:** `C2.4` (`phase: C2`, `depends_on: ["C2.3b"]`)
**Requirements:** `REQ-CONV-031`, `REQ-CONV-032`
**Decisions:** `D-014`, `D-015`, `D-025`, `D-056`, `D-057`, `D-082`, `D-083`

---

## Files to Create or Change (by Layer)

### Shared Library (`libs/shared/`)
- **`libs/shared/src/shared/ids.py`** — Add `"ntf_"` to `ALLOWED_PREFIXES` (`D-083`).

### Domain Layer (`services/conversation-brain/src/conversation_brain/domain/`)
- **`domain/entities.py`** — Add `OutboundNotification` frozen/mutable dataclass matching §4.9 (`id`, `user_id`, `channel`, `channel_user_id`, `notification_type`, `idempotency_key`, `payload_json`, `status`, `attempts`, `run_at`, `locked_until`, `last_error`, `created_at`, `completed_at`).
- **`domain/state_machine.py`** — Add `OutboundNotificationStatus` (`StrEnum`: `pending`, `delivered`, `skipped_unreachable`, `dead_letter`) if not already present.

### Ports Layer (`services/conversation-brain/src/conversation_brain/ports/`)
- **`ports/repositories.py`** — Add `OutboundNotificationRepository` protocol (`enqueue`, `claim_due`, `mark_delivered`, `mark_skipped_unreachable`, `schedule_retry`, `mark_dead_letter`) and expose `outbound_notifications: OutboundNotificationRepository` on `BrainUnitOfWork`; add `release_lease(turn_id: str)` (resets `status='queued'`, `locked_until=NULL`, preserves `attempts`, leaves `active_hold_id` untouched per `D-083`) on `TurnQueueRepository`.

### Adapters & Migrations Layer (`services/conversation-brain/src/conversation_brain/adapters/` & `alembic/`)
- **`alembic/versions/0001_initial_brain_schema.py`** — Fold `outbound_notifications` table + partial index `INDEX (status, run_at) WHERE status = 'pending'` directly into the fresh initial schema (`D-082`, `D-083`).
- **`adapters/db/models.py`** — Add `OutboundNotificationModel` ORM class matching §4.9 (`user_id` FK `ON DELETE CASCADE`, `idempotency_key` `UNIQUE`, partial index).
- **`adapters/db/repositories.py`** — Implement `SqlAlchemyOutboundNotificationRepository` (`FOR UPDATE SKIP LOCKED`, `60s` lease) and `SqlAlchemyTurnQueueRepository.release_lease(...)`.
- **`adapters/db/uow.py`** — Wire `self.outbound_notifications = SqlAlchemyOutboundNotificationRepository(session)`.

### Application Layer (`services/conversation-brain/src/conversation_brain/application/`)
- **`application/dto.py`** — Add transport-agnostic `InboundEvent` typed dataclasses (`TurnReceivedEvent`, `DeliveryStatusEvent`, `PaymentConfirmedEvent`, `CreditsReleasedEvent`, union `InboundEvent`) reusable by REST or a future broker consumer (`REQ-CONV-031`).
- **`application/payment_confirmed_use_case.py`** — Refactor to accept `PaymentConfirmedEvent` (keeping backwards-compatible field names/alias if needed internally) and atomically record `processed_events`, enqueue `outbound_notifications(notification_type="payment_confirmed", idempotency_key=f"msg:payconfirm:{order_id}:a1")`, and insert `delayed_flow_jobs(job_type="post_payment_settle", run_at=now+settle_sec)` in **one** DB transaction with **zero** inline gateway sends (`D-082`).
- **`application/credits_released_use_case.py`** — Refactor to accept `CreditsReleasedEvent` and atomically record `processed_events`, check `notified_released_holds` for both `caller_release` and `timeout_auto_release` (`D-056`), enqueue `outbound_notifications(notification_type="credits_released", idempotency_key=f"msg:credrel:{event_id}:a1")`, and insert `hold_id` into `notified_released_holds` in the same transaction when `release_reason == "timeout_auto_release"` (`D-057`, `D-083`). **Zero** inline gateway sends.
- **`application/outbound_notification_use_case.py`** *(new)* — Drains due `outbound_notifications` rows (`60s` lease, `SKIP LOCKED`):
  - Checks `user.is_opted_out` and `gateway_client.check_reachability(...)` → if opted out or unreachable (`Window Closed`/`Blocked`/`Disallowed`), marks `skipped_unreachable`.
  - On `Accepted` → marks `delivered`.
  - On `Uncertain` → marks `delivered` + emits Ops alert with **0 retries** (`D-014`/`REQ-MSG-025`).
  - On transient 5xx / timeout / definite `Failed` → exponential backoff (`5s → 10s → 20s ...`, cap `300s`), up to max `10` attempts → `dead_letter` + Ops alert (sanitized `last_error`, no raw phone PII).
  - Resolves message text from `domain/copy/` using `notification_type` and `payload_json`.
- **`application/receive_turn_use_case.py`** & **`application/delivery_status_use_case.py`** — Accept `TurnReceivedEvent` / `DeliveryStatusEvent` directly (clean `InboundEvent` boundary).

### API Layer (`services/conversation-brain/src/conversation_brain/api/`)
- **`api/router.py`** — Deserialize `/v1/turns`, `/v1/callbacks/delivery-status`, `/v1/callbacks/payment-confirmed`, and `/v1/callbacks/credits-released` into typed `InboundEvent` instances and delegate to the shared intake use cases while preserving exact auth (`verify_internal_api_key`, `_require_caller`) and `ApiResponse` envelopes.

### Settings, Bootstrap & Worker Layer (`services/conversation-brain/src/conversation_brain/`)
- **`settings.py`** — Add env settings: `turn_worker_concurrency: int = 20`, `reading_concurrency: int = 5`, `db_pool_size: int = 20`, `db_max_overflow: int = 10`, `worker_shutdown_drain_sec: float = 30.0` (keep `enable_workers: bool = False`).
- **`bootstrap.py`** — Pass `pool_size=resolved_settings.db_pool_size`, `max_overflow=resolved_settings.db_max_overflow`, `pool_pre_ping=True` to `create_async_engine(...)`; wire `OutboundNotificationUseCase` and pass concurrency/drain settings + `outbound_notification_use_case` to `BrainWorkerRunner`.
- **`worker/tasks.py`** — Add `run_outbound_notification_tick(use_case, limit=20)`.
- **`worker/runner.py`** — Upgrade `BrainWorkerRunner`:
  - Bounded concurrent turn pool (`asyncio.Semaphore(turn_worker_concurrency)`) with active-task tracking.
  - Reading bulkhead (`asyncio.Semaphore(reading_concurrency)`) passed/exposed for heavy `ReadingOrchestrator` executions.
  - Adaptive zero-delay drain: immediately claims next turn when a claim returns work; backs off `0.1s` → `1.0s` (doubling or stepping smoothly, reset to `0.1s` on work) only when queue is empty.
  - New `outbound_notifications` loop polling every `2s`.
  - Graceful `stop()`: stops claiming new work, waits up to `worker_shutdown_drain_sec` for in-flight tasks, cancels any remaining tasks on timeout, and releases their leases (`status='queued'`, `locked_until=NULL`, `attempts` preserved, `active_hold_id` untouched per `D-083`).
- **`worker_main.py`** *(new)* — Dedicated entrypoint (`python -m conversation_brain.worker_main`): builds `BrainContainer`, installs `SIGTERM`/`SIGINT` handlers, runs `config_store.startup_seed()` (no Alembic, no HTTP server), starts `BrainWorkerRunner`, waits for signal, drains cleanly via `stop()`, and disposes resources.

### Infra & Env Config
- **`docker-compose.yml`** — Set `ENABLE_WORKERS: ${ENABLE_WORKERS:-false}` on `conversation-brain`; add `conversation-brain-worker` service (`command: ["python", "-m", "conversation_brain.worker_main"]`, `stop_grace_period: 40s`, `depends_on: conversation-brain (service_healthy)`, worker env vars).
- **`tests/e2e/docker-compose.e2e.yml`** — Same split (`conversation-brain` with `ENABLE_WORKERS: "false"` + `conversation-brain-worker` with `stop_grace_period: 40s`, `depends_on: conversation-brain (service_healthy)`).
- **`.env.example`** — Document `ENABLE_WORKERS=false`, `TURN_WORKER_CONCURRENCY=20`, `READING_CONCURRENCY=5`, `DB_POOL_SIZE=20`, `DB_MAX_OVERFLOW=10`, `WORKER_SHUTDOWN_DRAIN_SEC=30`.

---

## Contracts, Tables & Migrations Involved
- **External HTTP contracts:** Unchanged (`events.md` and all sibling YAMLs untouched).
- **Database schema (`db_brain`):** `outbound_notifications` table + partial index folded directly into `alembic/versions/0001_initial_brain_schema.py` (no incremental migration; fresh local DB volume reset noted in `C2.4-H1`).
- **Shared IDs (`libs/shared`):** Add `"ntf_"` prefix.

---

## Order of Work
1. Add `"ntf_"` prefix to `libs/shared/src/shared/ids.py`.
2. Add `OutboundNotification` entity/status, repository port, `0001_initial_brain_schema.py` table/index, ORM model, repository impl (`SKIP LOCKED` + `release_lease`), and UoW wiring.
3. Add `InboundEvent` DTOs, update `api/router.py`, `receive_turn_use_case.py`, `delivery_status_use_case.py`, `payment_confirmed_use_case.py`, `credits_released_use_case.py`, and add `outbound_notification_use_case.py`.
4. Update `settings.py`, `bootstrap.py` (pool settings + wiring), `worker/tasks.py`, `worker/runner.py` (concurrent pool, reading bulkhead, adaptive drain, `outbound_notifications` loop, `SIGTERM` drain + lease release), and add `worker_main.py`.
5. Update `docker-compose.yml`, `tests/e2e/docker-compose.e2e.yml`, and `.env.example`.
6. *(After user approval & tests written/locked)* Run unit, contract, Postgres integration, fake-mode E2E tests, and `make lint` / `tests_lock.py check` / `check_dag.py`.

---

## Questions
None — all design decisions are settled in `CHG-002`, `D-082`, `D-083`, `D-056`, `D-057`, and `conversation-brain.md`.

---

## Deliberately Not Being Done
- Adding Redis/RabbitMQ/SQS/Kafka or PgBouncer (`CHG-002` out of scope).
- Changing any sibling service or `events.md` contract.
- Running Alembic inside `conversation-brain-worker` (`D-083`).
- Creating an incremental Alembic migration (`0002_*`) — folded into `0001_initial_brain_schema.py` per `D-082`.
