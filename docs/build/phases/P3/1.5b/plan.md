# Task `1.5b` Implementation Plan — `orders-payments` Hold Lifecycle & Family Profile Unlock

*Task `1.5b` (`P3`) — Depends on `1.5a` (`done`). Scope restricted to `services/orders-payments/`.*

---

## 1. Files to Create or Change (by Layer)

### `domain/` (Pure Python, zero I/O)
- **Modify** `services/orders-payments/src/orders_payments/domain/entities.py`
  - Add `CreditHold` dataclass (`id`, `user_id`, `service_order_id`, `action_type`, `profile_id`, `turn_id`, `credits_held`, `lot_allocations_json`, `status`, `release_reason`, `last_heartbeat_at`, `expires_at`, `created_at`, `updated_at`, `closed_at`).
  - Add `OutboxStatus` (`PENDING`, `DELIVERED`, `FAILED_RETRY`, `FAILED_PERMANENT`) and `CallbackOutboxItem` dataclass (`id`, `event_id`, `event_type`, `target_endpoint`, `trace_id`, `turn_id`, `payload_json`, `status`, `attempts`, `run_at`, `locked_until`, `last_error`, `created_at`, `updated_at`).
- **Modify** `services/orders-payments/src/orders_payments/domain/ledger_rules.py`
  - Add pure hold-ceiling / orphan-eligibility helper functions (`is_hold_expired_ceiling`, `is_hold_orphan`, `compute_outbox_backoff_seconds` with schedule `[5, 15, 45, 120, 300, 900, 1800]` capped at `1800s`).
  - Add pure FIFO lot restoration helper (`restore_lot_allocations`) validating `lot_allocations_json` entries.

### `ports/` (Interfaces / Python Protocols)
- **Modify** `services/orders-payments/src/orders_payments/ports/repositories.py`
  - Extend `WalletRepository` with `get_lots_by_ids_for_update(lot_ids: list[str]) -> list[CreditLot]`.
  - Extend `ServiceOrderRepository` with `get_for_update(service_order_id: str) -> ServiceOrder | None` and `save(order: ServiceOrder) -> None`.
  - Add `HoldRepository` Protocol: `add(hold)`, `get_active_for_user(user_id)`, `get_for_update(hold_id)`, `save(hold)`, `list_expired_or_orphan_for_update(*, now, orphan_cutoff, limit)`.
  - Add `OutboxRepository` Protocol: `add(item)`, `claim_due_batch(*, now, lock_until, limit)`, `save(item)`.
  - Expose `holds: HoldRepository` and `outbox: OutboxRepository` on `OrdersUnitOfWork`.
- **Create** `services/orders-payments/src/orders_payments/ports/clients.py`
  - Define `CallbackDeliveryError(status_code: int | None, is_permanent: bool, message: str)` and `ConversationBrainCallbackClient` Protocol (`send_payment_confirmed(envelope)`, `send_credits_released(envelope)`).

### `adapters/` (Concrete Infrastructure)
- **Modify** `services/orders-payments/src/orders_payments/adapters/db/repositories.py`
  - Add `get_lots_by_ids_for_update` to `SqlAlchemyWalletRepository`.
  - Add `get_for_update` and `save` to `SqlAlchemyServiceOrderRepository`.
  - Implement `SqlAlchemyHoldRepository` (catching `uq_credit_holds_single_active` `IntegrityError` cleanly as `HoldAlreadyActiveError`, using `FOR UPDATE SKIP LOCKED` in `list_expired_or_orphan_for_update`).
  - Implement `SqlAlchemyOutboxRepository` (using `FOR UPDATE SKIP LOCKED` in `claim_due_batch` for `status IN ('PENDING', 'FAILED_RETRY') AND run_at <= now AND (locked_until IS NULL OR locked_until <= now)`).
- **Modify** `services/orders-payments/src/orders_payments/adapters/db/uow.py`
  - Wire `holds` and `outbox` repositories into `SqlAlchemyOrdersUnitOfWork`.
- **Modify** `services/orders-payments/src/orders_payments/adapters/db/fake_uow.py`
  - Add in-memory `FakeHoldRepository` (enforcing single active hold per `user_id`), `FakeOutboxRepository`, `get_lots_by_ids_for_update`, and `ServiceOrder.get_for_update`/`save` for unit tests.
- **Create** `services/orders-payments/src/orders_payments/adapters/clients/__init__.py`
- **Create** `services/orders-payments/src/orders_payments/adapters/clients/brain_callback_client.py`
  - `HttpConversationBrainCallbackClient` (`httpx.AsyncClient`, `10s` timeout, sends `X-Internal-Api-Key`, `X-Caller-Service="orders-payments"`, `X-Trace-Id`, `X-Turn-Id`, posts `SignalEnvelope` verbatim to `/v1/callbacks/credits-released` and `/v1/callbacks/payment-confirmed`; classifies `4xx` except `429` as permanent and `429`/`5xx`/network errors as retryable).
  - `FakeConversationBrainCallbackClient` for deterministic unit and integration tests.

### `application/` (Use Cases & Orchestration)
- **Modify** `services/orders-payments/src/orders_payments/application/dto.py`
  - Add commands and results: `ReserveHoldCommand`/`ReserveHoldResult`, `HeartbeatHoldCommand`/`HeartbeatHoldResult`, `CommitHoldCommand`/`CommitHoldResult`, `ReleaseHoldCommand`/`ReleaseHoldResult`, `OrphanReleaseSummary`, `OutboxDispatchSummary`.
- **Create** `services/orders-payments/src/orders_payments/application/hold_use_case.py`
  - `ReserveHoldUseCase`: idempotency replay/hash check (`reserve_hold`, caches `200` only; handles concurrent duplicate `UniqueViolation` cleanly), `service_enabled` check, `profile_id` validation & already-unlocked rejection (`400`) for `profile_unlock_and_reading`, `user_wallets FOR UPDATE`, single-active-hold check (`409 Hold Already Active`), FIFO lot allocation, atomic `ServiceOrder(HELD)` + `CreditHold(ACTIVE, expires_at=now+hold_max_ceiling_minutes)` + `HOLD` ledger + `idempotency_records`.
  - `HeartbeatHoldUseCase`: `service_enabled` check, lock hold (`FOR UPDATE`), reject `404 Hold Expired / Not Found` if missing, not `ACTIVE`, or `now >= expires_at`, update `last_heartbeat_at = now` and transition `ServiceOrder` `HELD -> PREPARING`, return `remaining_ceiling_sec`.
  - `CommitHoldUseCase`: **bypasses `service_enabled=false`**, idempotency replay/hash check (`commit_hold`, caches `200` only), lock hold & wallet (`FOR UPDATE`), reject `404` if missing or not `ACTIVE`, transition hold `ACTIVE -> COMMITTED` (`closed_at=now`), decrement `wallet.held_credits`, transition `ServiceOrder -> DELIVERED`, insert `unlocked_profiles` if `profile_unlock_and_reading`, append `COMMIT` ledger + `idempotency_records`.
  - `ReleaseHoldUseCase`: **bypasses `service_enabled=false`**, idempotency replay/hash check (`release_hold`, caches `200` only), lock hold & wallet (`FOR UPDATE`), reject `404` if missing or not `ACTIVE`, restore FIFO lots from `lot_allocations_json`, return credits to `available_credits`, transition hold `ACTIVE -> RELEASED` (`release_reason="caller_release"`, `closed_at=now`), `ServiceOrder -> RELEASED`, append `RELEASE` ledger, enqueue `credits.released` (`release_reason="caller_release"`, `note=cmd.reason`) in `callback_outbox`, save `idempotency_records`.
  - `ReleaseOrphanHoldsUseCase`: sweeps `ACTIVE` holds where `last_heartbeat_at < now - hold_orphan_timeout_minutes` OR `expires_at <= now`; atomically per hold restores FIFO lots & wallet, transitions hold `ACTIVE -> EXPIRED_RELEASED` (`release_reason="timeout_auto_release"`), `ServiceOrder -> RELEASED`, appends `RELEASE` ledger, enqueues `credits.released` (`release_reason="timeout_auto_release"`, `note=None`) in `callback_outbox`, and emits `orphan_hold_auto_released` alert via `AlertSink`.
- **Create** `services/orders-payments/src/orders_payments/application/outbox_use_case.py`
  - `DispatchOutboxBatchUseCase`: claims due `callback_outbox` rows in a short transaction (marking `locked_until`), delivers each `SignalEnvelope` via `ConversationBrainCallbackClient`, then updates status (`DELIVERED`, `FAILED_RETRY` with exponential backoff + alert on `attempts >= 3`, or `FAILED_PERMANENT` + critical alert on permanent `4xx`).

### `api/` (HTTP Controller Layer)
- **Modify** `services/orders-payments/src/orders_payments/api/schemas.py`
  - Add `ReserveHoldRequest`, `ReserveHoldData`, `HeartbeatHoldData`, `CommitHoldData`, `ReleaseHoldRequest`, `ReleaseHoldData`.
- **Modify** `services/orders-payments/src/orders_payments/api/router.py`
  - Add routes:
    - `POST /v1/holds` (`X-Internal-Api-Key`, `X-Caller-Service`, `X-Idempotency-Key`)
    - `POST /v1/holds/{hold_id}/heartbeat` (`X-Internal-Api-Key`, `X-Caller-Service`)
    - `POST /v1/holds/{hold_id}/commit` (`X-Internal-Api-Key`, `X-Caller-Service`, `X-Idempotency-Key`)
    - `POST /v1/holds/{hold_id}/release` (`X-Internal-Api-Key`, `X-Caller-Service`, `X-Idempotency-Key`, optional JSON body `ReleaseHoldRequest`)
  - Log `hold_id`, `trace_id`, `turn_id`, `user_id`, `latency_ms`, `status` via `structlog` without logging secrets.

### `worker/` & Composition Root
- **Create** `services/orders-payments/src/orders_payments/worker/tasks.py`
  - Thin periodic wrappers `run_orphan_hold_sweep_once` and `run_outbox_dispatch_once`.
- **Create** `services/orders-payments/src/orders_payments/worker/runner.py`
  - `OrdersWorkerRunner` managing in-process `asyncio` periodic loops (30s orphan-hold sweep, 5s outbox dispatch) with clean cancellation on shutdown (disabled when `enable_background_workers=False` in tests).
- **Modify** `services/orders-payments/src/orders_payments/bootstrap.py` and `services/orders-payments/src/orders_payments/main.py`
  - Wire `AlertSink` (`StdoutJsonAlertSink` / `WebhookAlertSink`), `ConversationBrainCallbackClient`, all 5 hold use cases, `DispatchOutboxBatchUseCase`, and optional `OrdersWorkerRunner` lifespan hooks into `OrdersContainer` and `create_app`.

---

## 2. Contracts, Tables & Migrations Involved

- **OpenAPI Contract:** `docs/tech/contracts/api/orders-payments.yaml` (`/v1/holds`, `/v1/holds/{hold_id}/heartbeat`, `/v1/holds/{hold_id}/commit`, `/v1/holds/{hold_id}/release`).
- **Event Contract:** `docs/tech/contracts/events.md` §4 (`credits.released` `SignalEnvelope` → `POST /v1/callbacks/credits-released`).
- **Tables Used (already migrated in `0001_initial_orders_schema.py` — no new migration required):**
  - `credit_holds` (including `uq_credit_holds_single_active`), `service_orders`, `unlocked_profiles`, `user_wallets`, `credit_grants`, `credit_ledger_entries`, `idempotency_records`, `callback_outbox`, `catalog_items`, `service_config`.

---

## 3. Order of Work

1. Add `CreditHold`, `CallbackOutboxItem`, `OutboxStatus`, and pure hold/outbox/restoration rules in `domain/`.
2. Extend `ports/repositories.py` and add `ports/clients.py`.
3. Implement SQLAlchemy + Fake repositories (`HoldRepository`, `OutboxRepository`, `ServiceOrderRepository` updates, `WalletRepository.get_lots_by_ids_for_update`) and `HttpConversationBrainCallbackClient` / `FakeConversationBrainCallbackClient`.
4. Implement `hold_use_case.py` (`Reserve`, `Heartbeat`, `Commit`, `Release`, `ReleaseOrphanHolds`) and `outbox_use_case.py` (`DispatchOutboxBatch`).
5. Add HTTP schemas and routes in `api/schemas.py` and `api/router.py`.
6. Add `worker/tasks.py`, `worker/runner.py`, and wire everything in `bootstrap.py` and `main.py`.
7. Run locked tests (`unit`, `contract`, `integration`), `ruff`, `mypy --strict`, `import-linter`, and coverage gate (`>=80%` on `domain/` & `application/`).

---

## 4. Open Questions

*None — all hold ceilings, orphan timeouts, `service_enabled=false` exemptions, idempotency hash-mismatch rules, `profile_unlock_and_reading` semantics, and outbox retry/backoff rules are settled in `orders-payments.md`, `orders-payments.yaml`, `events.md`, `D-014`, `D-015`, and `D-025`.*

---

## 5. Deliberately Not Done in Task `1.5b`

- Razorpay payment links (`POST /v1/payments/start`), Razorpay webhooks (`POST /v1/webhooks/razorpay`), `webhook_jobs` retry worker, and Razorpay→Manual fallback toggle (Task `1.6a`).
- Manual UPI claims (`POST /v1/manual-claims`), 72h action-bound HMAC approval tokens, admin endpoints (`/v1/admin/*`), daily `ExpireCreditLotsUseCase` sweep, `worker/anonymize.py`, and `Dockerfile` / `docker-compose.yml` service wiring (Task `1.6b`).
- Active discount strategies / stacking / promo rules (deferred post-v1 per `D-021`).
