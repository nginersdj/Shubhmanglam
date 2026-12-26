# Task `1.6a` Implementation Plan — `orders-payments` Razorpay Payments, Webhooks, Retry Worker & Fallback Toggle

*Follows `docs/tech/00-baseline.md`, `docs/tech/01-code-architecture.md`, `docs/tech/02-orchestration.md`, `docs/tech/DECISIONS.md` (`D-001`–`D-039`), `docs/tech/services/orders-payments.md`, `docs/tech/contracts/api/orders-payments.yaml`, `docs/tech/contracts/events.md`, `docs/build/phases/P3/card.md`, and `docs/build/phases/P3/1.6a/cases.md`.*

---

## 1. Files to Create or Change (by Layer)

All changes stay strictly within `services/orders-payments/` (matching `dag.json` `folders`).

### `domain/` (Pure Python — zero I/O, zero FastAPI/SQLAlchemy)
- **Modify** `services/orders-payments/src/orders_payments/domain/entities.py`
  - Add `PaymentMode(StrEnum)` (`razorpay`, `manual_upi`), `WebhookJobStatus(StrEnum)` (`PENDING`, `PROCESSING`, `COMPLETED`, `FAILED_RETRY`, `FAILED_PERMANENT`, `NEEDS_REVIEW`), `PaymentOrder` dataclass, and `WebhookJob` dataclass.
- **Create** `services/orders-payments/src/orders_payments/domain/upi_link.py`
  - Pure `format_paise_as_rupees(amount_minor: int) -> str` using integer division/modulo (`amount_minor // 100`, `amount_minor % 100`, zero float arithmetic) and `build_upi_deep_link(*, upi_vpa: str, upi_payee_name: str, amount_minor: int, currency: str, reference_code: str) -> str` returning `upi://pay?pa=...&pn=...&am=...&cu=INR&tn=...&tr=...`.
  - Pure `generate_reference_code(order_id: str) -> str` producing a unique, concise `<= 24`-char payment reference code (e.g. `SHUBH-...`).

### `ports/` (Python `Protocol` interfaces)
- **Create** `services/orders-payments/src/orders_payments/ports/providers.py`
  - Define `PaymentLinkResult` dataclass (`provider_link_id`, `payment_url`, `expires_at`), `PaymentGatewayError(Exception)` (with `is_transient: bool`, `status_code: int | None`), and `PaymentGatewayAdapter(Protocol)` with:
    - `async def create_payment_link(self, *, order_id: str, reference_code: str, amount_minor: int, currency: str, description: str, expire_at: datetime, user_id: str, notes: dict[str, str]) -> PaymentLinkResult`
    - `def verify_webhook_signature(self, *, raw_body: bytes, signature: str) -> bool`
- **Modify** `services/orders-payments/src/orders_payments/ports/repositories.py`
  - Add `PaymentOrderRepository(Protocol)` (`add`, `save`, `get`, `get_for_update`, `find_reusable_link`, `find_by_provider_link_id_for_update`, `find_by_reference_code_for_update`) and `WebhookJobRepository(Protocol)` (`insert_if_absent`, `get_by_provider_event_id`, `claim_due_batch`, `save`).
  - Expose `payment_orders: PaymentOrderRepository` and `webhook_jobs: WebhookJobRepository` on `OrdersUnitOfWork`.

### `application/` (Use Cases & UoW Orchestration)
- **Modify** `services/orders-payments/src/orders_payments/application/dto.py`
  - Add `StartPaymentCommand`, `StartPaymentResult`, `IngestRazorpayWebhookCommand`, `IngestRazorpayWebhookResult`, and `ProcessWebhookJobsResult` dataclasses.
- **Create** `services/orders-payments/src/orders_payments/application/payment_use_case.py`
  - `StartPaymentFlowUseCase`:
    - Checks `service_enabled` (`503 Service Disabled`).
    - Validates `pack_id` is an active `credit_pack` (`400 Invalid Input` otherwise).
    - Lazily initializes `user_wallets` if absent (ensuring FK integrity for `payment_orders.user_id`, without altering welcome-grant eligibility rules).
    - Reads `active_payment_mode`, `razorpay_to_manual_fallback`, `payment_link_reuse_minutes`, `upi_vpa`, `upi_payee_name` from `service_config`.
    - Checks `payment_orders.find_reusable_link(user_id, pack_id, payment_mode, now=now)` for an unexpired `AWAITING_PAYMENT` order; if found, returns it with `reused_existing_link=True` without calling `PaymentGatewayAdapter` (`AT-PAY-09`).
    - Otherwise runs `DiscountEngine` (v1 no-op returning `discount=0`, `applied_discounts=[]` per `D-021`), creates `PaymentOrder(status=CREATED)`.
    - For `manual_upi`: builds UPI deep link via `domain/upi_link.py`, transitions `CREATED -> AWAITING_PAYMENT`, commits and returns.
    - For `razorpay`: commits initial `CREATED` order, calls `PaymentGatewayAdapter.create_payment_link(..., notes={"order_id": order.id, "reference_code": order.reference_code})` outside DB lock; on success transitions `CREATED -> AWAITING_PAYMENT` with `provider_link_id`, `payment_url`, `link_expires_at`; on `PaymentGatewayError`:
      - If `razorpay_to_manual_fallback=False`: transitions `CREATED -> EXPIRED`, emits `razorpay_unavailable` alert, raises `PaymentProviderUnavailableError` (`503`, `AT-PAY-010`).
      - If `razorpay_to_manual_fallback=True`: switches `payment_mode="manual_upi"`, builds UPI deep link, transitions `CREATED -> AWAITING_PAYMENT`, emits `razorpay_fallback_triggered` alert, returns `200` (`AT-PAY-17`).
- **Create** `services/orders-payments/src/orders_payments/application/webhook_use_case.py`
  - `IngestRazorpayWebhookUseCase`:
    - Verifies `X-Razorpay-Signature` via `PaymentGatewayAdapter.verify_webhook_signature(raw_body=..., signature=...)` (`401` on invalid/missing).
    - Parses JSON payload; ignores unknown/unsubscribed event types (anything other than `payment_link.paid` and `payment.captured`) returning `accepted=True` without DB writes.
    - Extracts `provider_event_id` (from `X-Razorpay-Event-Id` header or deterministic fallback from payload event/entity IDs) and persists `webhook_jobs(status=PENDING)` atomically via `insert_if_absent` (duplicate `provider_event_id` returns `accepted=True` immediately).
    - Attempts inline processing of the persisted job via shared `_process_job` logic; if a transient error occurs, marks the job `FAILED_RETRY` with `attempts=1` and backoff `run_at`, and still returns `accepted=True` (`AT-PAY-16`).
  - `ProcessWebhookJobUseCase`:
    - Claims due `PENDING` / `FAILED_RETRY` (and stale-locked `PROCESSING`) `webhook_jobs` with `FOR UPDATE SKIP LOCKED` (`60s` lock lease) and processes each job:
      - Resolves `PaymentOrder` in strict precedence: `provider_link_id` → `reference_id` (`reference_code`) → `notes.order_id`, locking `payment_orders FOR UPDATE` **first**, then `user_wallets FOR UPDATE`.
      - If no matching order found, OR `order.status == EXPIRED`, OR `webhook_amount != order.final_amount_minor` (`D-021`): grants **0 credits**, marks `webhook_jobs.status = NEEDS_REVIEW`, emits `critical` `webhook_needs_manual_review` alert, returns (`AT-PAY-16`).
      - If `order.status == PAID`: idempotent no-op, marks `webhook_jobs.status = COMPLETED` (`AT-PAY-011`).
      - If `order.status == AWAITING_PAYMENT`: inserts `credit_grants(source_type="purchase", source_ref_id=order.id)`, increments `wallet.available_credits += order.credits_to_grant` & `wallet.paid_orders_count += 1`, appends `PURCHASE_GRANT` ledger entry, transitions `PaymentOrder` `AWAITING_PAYMENT -> PAID` (`paid_at=now`, `provider_payment_id`, `verification_source="automatic_gateway"`), enqueues `payment.confirmed` in `callback_outbox` matching `events.md` §3, and marks `webhook_jobs.status = COMPLETED` — all in one `UnitOfWork` transaction (`AT-PAY-011`).
      - On transient error: increments `attempts`, computes exponential backoff via `compute_outbox_backoff_seconds(attempts)` (`5s, 15s, 45s, 2m, 5m, 15m, 30m`, capped at `30m`), sets `status = FAILED_RETRY`, `run_at = now + backoff`, and emits `webhook_credit_retry_failed` alert when `attempts >= 3` (`AT-PAY-16`).

### `adapters/` (Concrete DB & Vendor Implementations)
- **Create** `services/orders-payments/src/orders_payments/adapters/providers/__init__.py`
- **Create** `services/orders-payments/src/orders_payments/adapters/providers/razorpay_adapter.py`
  - Real Razorpay Payment Links API (`POST https://api.razorpay.com/v1/payment_links`, Basic Auth with `key_id`/`key_secret`, `10s` timeout, max `1` retry on transient connect/5xx errors, `0` retries on 4xx, passes `notes`), plus `verify_webhook_signature` using `hmac.new(secret, raw_body, sha256).hexdigest()` + `hmac.compare_digest`. Never logs `key_secret` or `webhook_secret`.
- **Create** `services/orders-payments/src/orders_payments/adapters/providers/fake_razorpay_adapter.py`
  - Deterministic `FakeRazorpayAdapter` for `pytest` and `RAZORPAY_MODE=fake`, supporting configurable failure injection, call recording (including `notes`), and real HMAC-SHA256 verification against the configured `webhook_secret`.
- **Modify** `services/orders-payments/src/orders_payments/adapters/db/repositories.py`
  - Implement `SqlAlchemyPaymentOrderRepository` and `SqlAlchemyWebhookJobRepository` (with `SELECT ... FOR UPDATE`, `ON CONFLICT DO NOTHING` for `provider_event_id`, and `FOR UPDATE SKIP LOCKED` for `claim_due_batch`).
- **Modify** `services/orders-payments/src/orders_payments/adapters/db/uow.py`
  - Wire `payment_orders` and `webhook_jobs` repositories into `SqlAlchemyOrdersUnitOfWork`.
- **Modify** `services/orders-payments/src/orders_payments/adapters/db/fake_uow.py`
  - Add in-memory `FakePaymentOrderRepository` and `FakeWebhookJobRepository` for unit tests.

### `api/` (HTTP Controllers & Schemas)
- **Modify** `services/orders-payments/src/orders_payments/api/schemas.py`
  - Add `StartPaymentRequest`, `StartPaymentData`, and `WebhookAcceptedResponse` (`ConfigDict(extra="ignore")`).
- **Modify** `services/orders-payments/src/orders_payments/api/router.py`
  - Add `POST /v1/payments/start` (internal auth, trace/turn context logging, `ApiResponse[StartPaymentData]`).
- **Create** `services/orders-payments/src/orders_payments/api/webhook_router.py`
  - Add `POST /v1/webhooks/razorpay` (public endpoint, reads raw request bytes + `X-Razorpay-Signature` + optional `X-Razorpay-Event-Id`, calls `IngestRazorpayWebhookUseCase`, returns `200 {"accepted": true}` or `401` on invalid signature).

### `worker/`, `bootstrap.py`, `main.py`, `README.md`
- **Modify** `services/orders-payments/src/orders_payments/worker/tasks.py`
  - Add `run_webhook_retry_once(use_case: ProcessWebhookJobUseCase) -> ProcessWebhookJobsResult`.
- **Modify** `services/orders-payments/src/orders_payments/worker/runner.py`
  - Add `5s` periodic loop for `webhook_retry` calling `run_webhook_retry_once`.
- **Modify** `services/orders-payments/src/orders_payments/bootstrap.py`
  - Wire `PaymentGatewayAdapter` (`RazorpayAdapter` when `razorpay_mode == "real"`, `FakeRazorpayAdapter` when `"fake"`), `StartPaymentFlowUseCase`, `IngestRazorpayWebhookUseCase`, `ProcessWebhookJobUseCase`, and pass `process_webhook_jobs` into `OrdersWorkerRunner`.
- **Modify** `services/orders-payments/src/orders_payments/main.py`
  - Mount `webhook_router` and close `RazorpayAdapter` HTTP client on lifespan shutdown.
- **Modify** `services/orders-payments/README.md`
  - Document `/v1/payments/start`, `/v1/webhooks/razorpay`, `RAZORPAY_MODE=fake|real`, and webhook retry worker.

---

## 2. Contracts, Tables & Migrations Involved

- **OpenAPI Contract (`docs/tech/contracts/api/orders-payments.yaml`):**
  - `POST /v1/payments/start` (Internal auth, `200` / `400` / `401` / `422` / `503`)
  - `POST /v1/webhooks/razorpay` (Public + `X-Razorpay-Signature`, `200` / `401`)
- **Events Contract (`docs/tech/contracts/events.md` §3):**
  - `payment.confirmed` via `callback_outbox` (`order_id`, `user_id`, `pack_id`, `credits_granted`, `new_available_balance`, `verification_source="automatic_gateway"`, `amount={"amount_minor", "currency"}`).
- **Tables (`db_orders`):** `payment_orders`, `webhook_jobs`, `user_wallets`, `credit_grants`, `credit_ledger_entries`, `callback_outbox`, `catalog_items`, `service_config`.
- **Migrations:** **None needed** — all 14 `db_orders` tables and indexes (including `ix_payment_orders_reuse`, `provider_payment_id UNIQUE`, and `webhook_jobs.provider_event_id UNIQUE`) were already created in Task `1.5a`.

---

## 3. Order of Work

1. **Domain & Ports:** Add `PaymentOrder`/`WebhookJob` entities, `domain/upi_link.py`, `ports/providers.py`, and extend `ports/repositories.py`.
2. **Adapters:** Implement `RazorpayAdapter`, `FakeRazorpayAdapter`, `SqlAlchemyPaymentOrderRepository`, `SqlAlchemyWebhookJobRepository`, `uow.py`, and `fake_uow.py`.
3. **Application Use Cases:** Implement `StartPaymentFlowUseCase`, `IngestRazorpayWebhookUseCase`, and `ProcessWebhookJobUseCase`.
4. **API, Worker & Composition Root:** Add `/v1/payments/start`, `api/webhook_router.py`, `worker/tasks.py` + `worker/runner.py` 5s webhook retry loop, and wire `bootstrap.py` + `main.py`.
5. **Verification:** Run locked tests (`1.6a#01`–`1.6a#09`) + full `orders-payments` regression suite + `make lint` (`ruff`, `mypy --strict`, `import-linter`) + coverage gate (`>=80%` on `domain/` & `application/`).

---

## 4. Open Questions

*None — all requirements, edge cases (`D-021`, `D-025`), and schemas are settled in the approved specs.*

---

## 5. Deliberately Not Being Done in Task `1.6a`

- Manual UPI claim submission (`POST /v1/manual-claims`), 72h action-bound approval tokens (`domain/approval_token.py`), and admin approve/reject endpoints → **Task `1.6b`**.
- Admin refunds (`POST /v1/admin/orders/{id}/refund`), service-order reversals, credit adjustments, admin config/metrics endpoints, 5m stale claim/order expiry worker, daily credit-lot expiry worker, `worker/anonymize.py`, and `Dockerfile`/`docker-compose.yml` → **Task `1.6b`**.
- Active discount rules/stacking/promo calculation → deferred post-v1 per `D-021` (`DiscountEngine` remains no-op returning `0`).
- QR image generation, payment screenshots, or OCR → explicitly out of scope for v1 (`REQ-PAY-015`, `REQ-PAY-017`).
