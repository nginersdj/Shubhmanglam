# Phase P3 — `orders-payments` Service

## Scope
- Complete `services/orders-payments/` (`:8006`, `db_orders`): all 14 tables & partial unique indexes, wallet/immutable ledger/FIFO credit grants, lazy welcome credits, 1 free post-confirm edit, catalog + `DiscountEngine` no-op extension point (`D-021`), single-active-hold lifecycle (`Reserve`/`Heartbeat`/`Commit`/`Release`, 15m hard ceiling, 10m orphan auto-release), atomic `profile_unlock_and_reading`, Razorpay payment links (30m reuse) + HMAC webhooks + `webhook_jobs` retry + fallback toggle, Manual UPI deep links + unique-UTR claims + 72h action-bound HMAC tokens, strict 1h/0-spend refund policy (`D-020`), `/v1/admin/*`, `callback_outbox` (`payment.confirmed`, `credits.released`), expiry workers, `worker/anonymize.py`, `Dockerfile` & Docker Compose wiring.

## Out of Scope
- Active v1 discount stacking/promos (`D-021`), direct user messaging, QR images, screenshots/OCR, downloadable reports.

## Tasks (in order)
1. **1.5a** — Schema, Wallet, Ledger, FIFO Grants, Catalog, Discounts & Direct Spend
2. **1.5b** — Hold Lifecycle & Family Profile Unlock
3. **1.6a** — Razorpay Payments, Webhooks, Retry Worker & Fallback Toggle
4. **1.6b** — Manual UPI Claims, Admin Refunds/Config, Expiry Workers & Anonymizer

## Contracts Used & Produced
- **Used:** `libs/shared/` (`P0`).
- **Produced:** `docs/tech/contracts/api/orders-payments.yaml`, `payment.confirmed` and `credits.released` callbacks in `docs/tech/contracts/events.md`.

## Test Strategy
- **Unit:** ≥80% coverage on `domain/` & `application/` — FIFO deduction, idempotency replay/conflict, hold invariants, UTR regex/uniqueness, 1h/0-spend refund guard (`AT-PAY-01`–`AT-PAY-19` using `FakeRazorpayAdapter`).
- **Contract:** All 8 `OrdersStatus` codes and typed `/v1/entitlements/check` (`200`) schema.
- **Integration:** Real Postgres (`db_orders`) concurrency tests for duplicate Razorpay webhooks, single-active-hold partial unique index, and shadow-row anonymization.
- **Human:** Optional Razorpay sandbox webhook verification outside automated CI.

## Integration Points with Earlier Phases
- Uses `P0` Postgres `db_orders` and `libs/shared/` auth, HMAC, envelopes, alerts, and config store.

## Done Criteria
- `1.5a`, `1.5b`, `1.6a`, `1.6b` committed and `done`.
- `AT-PAY-01` through `AT-PAY-19` passing with ≥80% coverage on `domain/` & `application/`.
- `orders-payments` container healthy in Docker Compose.
