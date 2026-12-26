# Task `1.6b` Implementation Plan — `orders-payments` Manual UPI Claims, Admin Refunds/Config, Expiry Workers & Anonymizer

*Aligned with `docs/tech/services/orders-payments.md`, `docs/tech/contracts/api/orders-payments.yaml`, `docs/tech/contracts/events.md`, `docs/tech/00-baseline.md`, `docs/tech/01-code-architecture.md`, `docs/tech/02-orchestration.md`, `docs/tech/DECISIONS.md` (`D-006`–`D-012`, `D-015`, `D-020`, `D-025`, `D-032`), and `docs/build/phases/P3/1.6b/cases.md`.*

---

## 1. Files to Create or Change (by Architecture Layer)

### Domain Layer (`services/orders-payments/src/orders_payments/domain/`) — pure Python, zero I/O
- **Create** `domain/approval_token.py`: pure HMAC-SHA256 72h action-bound token sign/verify helper (`sign_approval_token(claim_id, action, exp, secret)` / `verify_approval_token(token, expected_claim_id, expected_action, secret, now)`), using `hmac.compare_digest` and URL-safe base64 JSON payload `{claim_id, action, exp}` (`D-025`, `orders-payments.md` §10).
- **Change** `domain/upi_link.py`: add pure `normalize_and_validate_utr(raw_utr: str) -> str` stripping spaces/hyphens, uppercasing, and enforcing `^[A-Z0-9]{12,22}$` (raising `InvalidInputError` on mismatch).
- **Change** `domain/errors.py`: add typed `DomainError` subclasses needed for `1.6b` admin & auth flows:
  - `ResourceNotFoundError` (`404`, `OrdersStatus.INVALID_INPUT`, `code="NOT_FOUND"`) for missing order / service order / manual claim
  - `RefundIneligibleError` (`409`, `OrdersStatus.INVALID_INPUT`, `code="REFUND_INELIGIBLE"`) for `>3600s`, spent/held credits, or non-`PAID` / non-`DELIVERED` status
  - `InvalidApprovalTokenError` (`401`, `OrdersStatus.INVALID_INPUT`, `code="INVALID_APPROVAL_TOKEN"`) for expired/mismatched/tampered `?token=`
  - `AnonymizationBlockedError` (`409`, `OrdersStatus.INVALID_INPUT`, `code="ANONYMIZATION_BLOCKED"`) for active hold or pending claim when `force=False`

### Ports Layer (`services/orders-payments/src/orders_payments/ports/`) — Protocols only
- **Change** `ports/repositories.py`:
  - Add `ManualClaimRepository` Protocol (`add`, `get`, `get_for_update`, `find_active_by_utr`, `find_active_by_order_id`, `save`, `list_expired_pending_for_update`).
  - Extend `WalletRepository` Protocol with `get_purchase_lot_for_update(user_id, order_id)`, `list_expired_lots_for_update(now, limit)`, `anonymize_user_records(user_id, anon_id)` (inserts shadow `user_wallets(is_anonymized=True)`, updates `user_id` on all 7 child tables, deletes original `user_wallets` row).
  - Extend `PaymentOrderRepository` Protocol with `find_latest_awaiting_manual_upi_for_update(user_id, created_after)` and `list_expired_awaiting_payment_for_update(now, manual_upi_cutoff, limit)`.
  - Extend `ConfigRepository` Protocol with `upsert_many(updates: dict[str, Any], *, updated_by: str)` and `invalidate_cache()`.
  - Add `MetricsRepository` Protocol (`get_operational_metrics() -> OperationalMetricsSnapshot`) and `HousekeepingRepository` Protocol (`prune_expired_idempotency(now)`, `prune_completed_jobs(cutoff)`).
  - Expose `manual_claims`, `metrics`, and `housekeeping` properties on `OrdersUnitOfWork`.

### Application Layer (`services/orders-payments/src/orders_payments/application/`) — Use Cases & UoW orchestration
- **Change** `application/dto.py`: add frozen command/result dataclasses for:
  - `SubmitManualClaimCommand` / `SubmitManualClaimResult`
  - `DecideManualClaimCommand` / `ApproveManualClaimResult` / `RejectManualClaimResult`
  - `ExpireStaleClaimsAndOrdersResult` / `ExpireCreditLotsResult` / `PruneHousekeepingResult`
  - `RefundPaymentOrderCommand` / `RefundPaymentOrderResult`
  - `ReverseServiceOrderCommand` / `ReverseServiceOrderResult`
  - `AdjustCreditsCommand` / `AdjustCreditsResult`
  - `UpdateConfigCommand` / `AdminConfigResult` / `AdminMetricsResult`
  - `AnonymizeUserCommand` / `AnonymizeUserResult`
- **Create** `application/manual_claim_use_case.py`:
  - `SubmitManualClaimUseCase` (UTR normalization, `order_id` resolution, natural idempotency on same-user pending UTR, `409 Duplicate Claim / UTR` + `duplicate_utr_cross_user` alert, single active claim per order, 72h expiry + signed approval/reject URLs in `manual_claim_pending` alert).
  - `ApproveManualClaimUseCase` (locks `payment_orders FOR UPDATE` then `user_wallets FOR UPDATE`, transitions claim `PENDING_VERIFICATION -> APPROVED` and order `PENDING_VERIFICATION -> PAID`, grants purchase lot + `PURCHASE_GRANT` ledger, enqueues `payment.confirmed` with `verification_source="manual_upi"`).
  - `RejectManualClaimUseCase` (transitions claim & order to `REJECTED`, frees UTR in partial unique index, records `operator_id` & `operator_note`).
  - `ExpireStaleClaimsAndOrdersUseCase` (5m sweep expiring past-due `PENDING_VERIFICATION` claims + their orders, and stale `AWAITING_PAYMENT` Razorpay & Manual UPI orders).
- **Create** `application/expiry_use_case.py`:
  - `ExpireCreditLotsUseCase` (daily `00:15 IST` sweep zeroing `credit_grants` where `expires_at <= now() AND remaining_credits > 0`, locking `user_wallets FOR UPDATE`, decrementing `available_credits`, appending `EXPIRY` ledger entry).
  - `PruneHousekeepingUseCase` (prunes `idempotency_records` past 7d and completed `webhook_jobs`/`callback_outbox` past 30d).
- **Create** `application/admin_use_case.py`:
  - `RefundPaymentOrderUseCase` (`D-020`: idempotency replay/hash-check caching `200` only; locks `payment_orders` then `user_wallets` then purchase lot; enforces `status == PAID`, `now - paid_at <= 3600s`, `remaining_credits == initial_credits`; revokes credits, appends `REFUND_REVERSAL` ledger, marks `REFUNDED`).
  - `ReverseServiceOrderUseCase` (`D-020`: idempotency replay/hash-check; requires `DELIVERED`; inserts `admin_refund` lot, increments `available_credits`, marks `REVERSED`, appends `REFUND_REVERSAL` ledger, conditionally enqueues `credits.released` with nullable `hold_id` and `release_reason="admin_refund"`).
  - `AdjustCreditsUseCase` (`D-020`: idempotency replay/hash-check; positive adds `admin_bonus` lot + optional `credits.released`; negative enforces `available_credits >= abs(delta)` [`409 Insufficient Credits`] and decrements FIFO lots; appends `ADMIN_ADJUSTMENT` ledger).
  - `ConfigUseCase` (`get_config` / `patch_config` with immediate 30s cache invalidation).
  - `GetMetricsUseCase` (`total_revenue`, `pending_claims_count`, `active_holds_count`, `credits_granted`, `credits_spent`, `credits_released`, `credits_refunded`).
- **Create** `application/anonymize_use_case.py`:
  - `AnonymizeUserFinancialsUseCase` (single UoW: rejects if `ACTIVE` hold or `PENDING_VERIFICATION` claim exists unless `force=True`; computes `anon_<sha256(f"{ANONYMIZATION_SALT}:{user_id}")[:16]>`; inserts shadow `user_wallets(is_anonymized=True)`, updates all 7 child tables, deletes original wallet).

### Adapters Layer (`services/orders-payments/src/orders_payments/adapters/db/`)
- **Change** `adapters/db/repositories.py`:
  - Implement `SqlAlchemyManualClaimRepository`, `SqlAlchemyMetricsRepository`, `SqlAlchemyHousekeepingRepository`.
  - Add the new methods on `SqlAlchemyWalletRepository` (including shadow-row `anonymize_user_records` and expired-lot queries), `SqlAlchemyPaymentOrderRepository` (latest awaiting manual UPI & stale awaiting-payment sweep), and `SqlAlchemyConfigRepository` (30s in-process TTL cache + `upsert_many` + immediate `invalidate_cache`).
- **Change** `adapters/db/uow.py`: wire `manual_claims`, `metrics`, and `housekeeping` repositories onto `SqlAlchemyOrdersUnitOfWork`, and pass a shared config cache instance so `PATCH /v1/admin/config` invalidates the cache across all subsequent UoWs in the process.

### API Layer (`services/orders-payments/src/orders_payments/api/`) — HTTP controllers only
- **Change** `api/schemas.py`: add Pydantic v2 DTOs (`ConfigDict(extra="ignore")`) matching `orders-payments.yaml`:
  - `SubmitManualClaimRequest`, `ManualClaimDecisionRequest`
  - `AdminRefundOrderRequest`, `AdminReverseServiceOrderRequest`, `AdminAdjustCreditsRequest`, `AdminConfigPatchRequest`
- **Change** `api/router.py`: add `POST /v1/manual-claims` (internal auth: `X-Internal-Api-Key` + `X-Caller-Service`).
- **Create** `api/admin_router.py`:
  - `POST /v1/admin/manual-claims/{claim_id}/approve` & `/reject` (dual auth: `X-Admin-Api-Key` + `X-Operator-Id` OR 72h action-bound `?token=` logging `operator_id="signed_link_operator"`).
  - `POST /v1/admin/orders/{order_id}/refund` (`X-Admin-Api-Key` + `X-Operator-Id` + `X-Idempotency-Key`).
  - `POST /v1/admin/service-orders/{service_order_id}/reverse` (`X-Admin-Api-Key` + `X-Operator-Id` + `X-Idempotency-Key`).
  - `POST /v1/admin/credits/adjust` (`X-Admin-Api-Key` + `X-Operator-Id` + `X-Idempotency-Key`).
  - `GET /v1/admin/config`, `PATCH /v1/admin/config`, `GET /v1/admin/metrics` (`X-Admin-Api-Key` + `X-Operator-Id`).
- **Change** `api/_deps.py`: add admin auth dependency helpers (reusing `shared.auth` `require_admin_auth` plus dual admin-or-signed-token helper for manual claim approve/reject).

### Worker Layer (`services/orders-payments/src/orders_payments/worker/`)
- **Change** `worker/tasks.py`: add thin wrappers `run_stale_claims_and_orders_expiry_once`, `run_credit_lot_expiry_once`, and `run_housekeeping_prune_once`.
- **Change** `worker/runner.py`: register the 5m `stale_claims_and_orders_expiry` loop and daily (`00:15 IST` / configurable interval) `credit_lot_expiry` + `housekeeping_prune` loops alongside existing orphan-hold, outbox, and webhook-retry loops.
- **Create** `worker/anonymize.py`: CLI entrypoint (`python -m orders_payments.worker.anonymize <user_id> [--force]`) invoking `AnonymizeUserFinancialsUseCase`.

### Composition Root, Packaging & Docker
- **Change** `bootstrap.py`: wire all `1.6b` use cases, shared 30s `service_config` cache, and extended `OrdersWorkerRunner` into `OrdersContainer`.
- **Change** `main.py`: include `admin_router`; when `create_app()` builds a default container (`container=None`), enable background workers (`enable_background_workers=True`).
- **Create** `services/orders-payments/Dockerfile`: multi-stage `python:3.13-slim` + `uv:0.7` build matching `services/llm/Dockerfile`, exposing `8006`, running `alembic upgrade head && exec uvicorn --factory orders_payments.main:create_app --host 0.0.0.0 --port 8006`.
- **Change** `docker-compose.yml`: add `orders-payments` service (`:8006`, `db_orders`, `RAZORPAY_MODE=${RAZORPAY_MODE:-real}`, `APPROVAL_TOKEN_SECRET`, `ANONYMIZATION_SALT`, `PUBLIC_ADMIN_BASE_URL`, `depends_on: postgres`, `/readyz` healthcheck).
- **Change** `services/orders-payments/README.md`: document all `1.6b` endpoints, worker schedules, `worker/anonymize.py` CLI command, and Docker Compose run/test commands.

---

## 2. Contracts, Tables & Migrations Involved

- **OpenAPI Contract:** `docs/tech/contracts/api/orders-payments.yaml` (`/v1/manual-claims`, `/v1/admin/manual-claims/{claim_id}/approve|reject`, `/v1/admin/orders/{order_id}/refund`, `/v1/admin/service-orders/{service_order_id}/reverse`, `/v1/admin/credits/adjust`, `/v1/admin/config`, `/v1/admin/metrics`, `OrdersEnvelope`, all 8 `OrdersStatus` codes).
- **Events Contract:** `docs/tech/contracts/events.md` (`payment.confirmed` with `verification_source="manual_upi"`, `credits.released` with nullable `hold_id` and `release_reason="admin_refund"` / `"caller_release"`, `ops.alert.emitted`).
- **Tables (`db_orders`):** `manual_payment_claims` (with `uq_manual_claims_active_utr` & `uq_manual_claims_active_order`), `payment_orders`, `service_orders`, `credit_grants`, `credit_holds`, `unlocked_profiles`, `user_wallets`, `credit_ledger_entries`, `idempotency_records`, `callback_outbox`, `webhook_jobs`, `service_config`.
- **Migrations:** **None required** — all 14 tables and partial unique indexes were created in `0001_initial_orders_schema.py` (`1.5a`).

---

## 3. Order of Work

1. **Domain helpers & errors:** `domain/approval_token.py`, `domain/upi_link.py` (UTR normalization/validation), `domain/errors.py`.
2. **Ports & DB adapters:** extend `ports/repositories.py`, `adapters/db/repositories.py` (manual claims, metrics, housekeeping, 30s config cache + invalidation, expired lots/orders, shadow-row anonymizer), and `adapters/db/uow.py`.
3. **Application use cases:** `application/dto.py`, `manual_claim_use_case.py`, `expiry_use_case.py`, `admin_use_case.py`, `anonymize_use_case.py`.
4. **Workers & CLI:** `worker/tasks.py`, `worker/runner.py`, `worker/anonymize.py`.
5. **API & wiring:** `api/schemas.py`, `api/_deps.py`, `api/router.py` (`/v1/manual-claims`), `api/admin_router.py`, `bootstrap.py`, `main.py`.
6. **Container & docs:** `services/orders-payments/Dockerfile`, `docker-compose.yml`, `services/orders-payments/README.md`.
7. **Verification:** run `test-runner` (unit, contract, integration + `>=80%` coverage on `domain/` & `application/`, `ruff`, `mypy --strict`, `import-linter`), then `quality-reviewer`.

---

## 4. Open Questions

*None — all requirements, schemas, auth rules, refund eligibility (`D-020`), idempotency/anonymization rules (`D-025`), and Docker wiring are fully specified in the approved docs.*

---

## 5. Deliberately Not Being Done

- Active v1 discount strategies (stacking, first-time lock, promo rules — deferred post-v1 per `D-021`).
- Payment QR image generation, screenshot uploads, or OCR / bank-statement auto-matching (`orders-payments.md` §1).
- Admin UI screens or direct user messaging (`orders-payments` signals `conversation-brain` only).
- Adding new Python dependencies or modifying `libs/shared/` (all required libraries and ID prefixes are already in place).
