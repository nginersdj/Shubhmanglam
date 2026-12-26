# Task 1.6-fix1 — Implementation Plan

**Task:** `orders-payments` Contract Alignment, Concurrent Idempotency, 72h Cutoff, Client/CLI Tests & Settings Defaults (`P3`, `D-040`)
**Status target:** `cases_drafted` → `approved`

---

## 1. Files to Create or Change (by Layer)

### Docs & Contracts (allowed in `1.6-fix1.folders`)
- `docs/tech/contracts/events.md` — document both `verification_source` enum values (`"automatic_gateway"` | `"manual_admin"`) under §3 `payment.confirmed` (matching `conversation-brain.yaml:385`).
- `docs/tech/services/orders-payments.md` — document `verification_source` values (`"automatic_gateway"` | `"manual_admin"`) in §6.9 / §8.
- `.env.example` — add the missing `orders-payments` environment variables (`ORDERS_PAYMENTS_PORT`, `CONVERSATION_BRAIN_BASE_URL`, `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`, `APPROVAL_TOKEN_SECRET`, `ANONYMIZATION_SALT`, `PUBLIC_ADMIN_BASE_URL`).

### Ports (`services/orders-payments/src/orders_payments/ports/`)
- `ports/repositories.py`:
  - `IdempotencyRepository.get(operation: str, idempotency_key: str, *, now: datetime | None = None) -> IdempotencyRecord | None`
  - `IdempotencyRepository.save(record: IdempotencyRecord) -> bool` (returns `True` if inserted or replaced an expired row, `False` if a live row already existed concurrently).
  - `PaymentOrderRepository.find_latest_awaiting_manual_upi_for_update(user_id: str, *, created_after: datetime | None = None) -> PaymentOrder | None`

### Application (`services/orders-payments/src/orders_payments/application/`)
- `application/manual_claim_use_case.py`:
  - `ApproveManualClaimUseCase.execute`: emit `verification_source="manual_admin"` instead of `"manual_upi"`.
  - `SubmitManualClaimUseCase.execute`: read `manual_claim_expiry_hours` (default `72`) before resolving `order_id=None`, and pass `created_after=now - timedelta(hours=expiry_hours)` to `find_latest_awaiting_manual_upi_for_update`.
- `application/admin_use_case.py`:
  - `RefundPaymentOrderUseCase.execute`: pass `now=now` to `uow.idempotency.get(...)`; re-check `uow.idempotency.get(..., now=now)` + `check_idempotency(...)` **immediately after** acquiring `payment_orders.get_for_update(order_id)` so a concurrent duplicate replays `200` (or `400` on hash mismatch) instead of failing `409`.
  - `ReverseServiceOrderUseCase.execute`: pass `now=now` to `uow.idempotency.get(...)`; re-check **immediately after** acquiring `service_orders.get_for_update(service_order_id)`.
  - `AdjustCreditsUseCase.execute`: pass `now=now` to `uow.idempotency.get(...)`; re-check **immediately after** acquiring `lock_or_create_wallet(uow, user_id, now)` so concurrent duplicates never double-apply credit deltas.
- `application/_helpers.py`:
  - `save_idempotency_200`: check the `bool` returned by `uow.idempotency.save(...)`; if `False` (concurrent live row won on a different resource with the same key), raise `InvalidInputError("Idempotency key already used with a different request payload")` so the transaction rolls back cleanly.
- `application/hold_use_case.py` & `application/spend_use_case.py`:
  - Pass `now=now` to `uow.idempotency.get(...)` so TTL filtering applies uniformly across all idempotent operations.

### Adapters (`services/orders-payments/src/orders_payments/adapters/`)
- `adapters/db/repositories.py`:
  - `SqlAlchemyIdempotencyRepository.get`: filter `IdempotencyRecordModel.expires_at > now` when `now is not None`.
  - `SqlAlchemyIdempotencyRepository.save`: use `on_conflict_do_update` guarded by `where=(IdempotencyRecordModel.expires_at <= record.created_at)` with `returning(IdempotencyRecordModel.operation)` so expired rows are overwritten cleanly and concurrent live conflicts return `False`.
  - `SqlAlchemyPaymentOrderRepository.find_latest_awaiting_manual_upi_for_update`: add `PaymentOrderModel.created_at >= created_after` when `created_after is not None`.
- `adapters/db/fake_uow.py`:
  - Mirror the exact `now` TTL filter, expired-row overwrite / live-conflict `bool` return on `FakeIdempotencyRepository`, and `created_after` filter on `FakePaymentOrderRepository`.

### Worker & Settings (`services/orders-payments/src/orders_payments/`)
- `settings.py`:
  - Default `razorpay_mode: str = "real"` and `""` for `internal_api_key`, `admin_api_key`, `approval_token_secret`, `anonymization_salt` (matching `orders-payments.md` §12 and P1/P2 `settings.py`).
- `worker/anonymize.py`:
  - Catch `DomainError` in `main()`/`_run()`, write sanitized JSON error to `stderr` (no secrets), and return exit code `1` (exit `0` with JSON summary on success).

### Tests (written in `tests_written` step; new files + 1 approved locked-test update)
- **Unlock, update & re-lock** `services/orders-payments/tests/integration/test_postgres_manual_claims_admin_expiry_and_anonymize_integration.py` (`test_1_6b_03_manual_claim_signed_token_approve_and_admin_reject`): update `verification_source` assertion from `"manual_upi"` to `"manual_admin"` per `D-040` / `conversation-brain.yaml:385`.
- **New unit tests:** `services/orders-payments/tests/unit/test_callback_client_anonymize_cli_and_settings.py` (`1.6-fix1#6`, `1.6-fix1#7`, `1.6-fix1#8`).
- **New integration tests:** `services/orders-payments/tests/integration/test_postgres_p3_fix1_concurrency_and_guards.py` (`1.6-fix1#1`–`1.6-fix1#5`).
- Check `services/orders-payments/tests/conftest.py` (unlocked fixture helper) if any existing test relies on `OrdersSettings()` defaults without explicit overrides; supply explicit test settings in test fixtures only, never touching locked test assertions except `1.6-fix1#1`.

---

## 2. Contracts, Tables & Migrations Involved

- **Migrations:** None (zero schema changes; `idempotency_records.expires_at` and `payment_orders.created_at` already exist).
- **Contracts updated:** `docs/tech/contracts/events.md` (document `verification_source` values `"automatic_gateway"` | `"manual_admin"`) and `docs/tech/services/orders-payments.md`. `conversation-brain.yaml` and `orders-payments.yaml` remain unchanged.

---

## 3. Order of Work

1. Update `events.md`, `orders-payments.md`, and `.env.example`.
2. Update `ports/repositories.py`, `adapters/db/repositories.py`, and `adapters/db/fake_uow.py` (idempotency TTL + upsert-on-expired + `created_after` filter).
3. Update `application/_helpers.py`, `application/manual_claim_use_case.py`, `application/admin_use_case.py`, `application/hold_use_case.py`, and `application/spend_use_case.py`.
4. Update `settings.py` and `worker/anonymize.py` (plus test fixture defaults in `conftest.py` if needed).
5. Run `test-runner` loop (unit + Postgres integration + full monorepo regression + `make lint` + coverage gate).

---

## 4. Open Questions

*None — all decisions are settled in `D-040`.*

---

## 5. Deliberately Not Done (Deferred / Accepted in `D-040`)

- `credit_lot_expiry` wall-clock `00:15 IST` cron alignment (kept as `86400s` interval loop for v1).
- `RazorpayAdapter` HTTP `429` retry policy (kept as single retry for v1).
- Per-hold UoW isolation in `ReleaseOrphanHoldsUseCase`.
- Cross-user UTR simultaneous DB-race ops alert.
- Splitting `credits_refunded` metrics aggregation.
- Changing `conversation-brain.yaml` (preserved as-is).
