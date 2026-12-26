# `orders-payments` Service

Sole authoritative financial, catalog, credit-wallet, ledger, hold, and payment microservice (`:8006`, `db_orders`) for Shubhmanglam v1 (`REQ-PAY-001`, `D-001`, `D-003`). Other services never compute prices, apply discounts, mutate credit balances directly, or select payment providers.

## Scope

### Implemented (`1.5a`, `1.5b`, `1.6a`, `1.6b`, `1.6-fix1` — Phase P3)
- **Alembic schema (`db_orders`, `0001_initial_orders_schema.py`):** creates all 14 tables upfront (`catalog_items`, `discount_rules`, `user_wallets`, `unlocked_profiles`, `credit_grants`, `credit_holds`, `service_orders`, `payment_orders`, `manual_payment_claims`, `credit_ledger_entries`, `idempotency_records`, `webhook_jobs`, `callback_outbox`, `service_config`), `CHECK` constraints, deferred circular FK (`service_orders.hold_id` <-> `credit_holds.id`), and partial unique indexes (`uq_credit_holds_single_active`, `uq_manual_claims_active_utr`, `uq_manual_claims_active_order`, `uq_discount_rules_code`).
- **Idempotent startup seeding (`adapters/db/seed.py`):** seeds the 3 default credit packs (`pack_1_question`, `pack_3_questions`, `pack_10_questions`), 5 default billable actions (`initial_overview`, `deep_question`, `post_confirm_edit`, `profile_unlock`, `profile_unlock_and_reading`), and default `service_config` keys on FastAPI lifespan startup.
- **Pure domain layer (`domain/`):** 8-status `OrdersStatus` vocabulary & typed `DomainError` subclasses, state machine transition guards (including forbidding `PaymentOrder EXPIRED -> PAID` per `D-021`), expiry-aware FIFO lot allocation (`expires_at ASC NULLS LAST, created_at ASC, id ASC`), hold-ceiling / lot-allocation validation rules, outbox exponential backoff schedule (`5s, 15s, 45s, 2m, 5m, 15m, 30m` cap), canonical SHA-256 `request_hash`, pure integer-paise UPI deep-link builder, reference code generator & UTR validator (`domain/upi_link.py`), 72h action-bound HMAC-SHA256 token signer/verifier (`domain/approval_token.py`), pass-ready `EntitlementPipeline` (`[DailyPassStubStep, WalletBalanceStep]`), and `DiscountEngine` no-op extension point returning zero discount in v1 (`D-021`).
- **Wallet, entitlements, direct spend, catalog & history use cases (`1.5a`, `application/`):**
  - `CheckEntitlementUseCase`: lazy `user_wallets` creation + `welcome_credits_amount` grant (`WELCOME_GRANT` ledger, concurrency-safe via `INSERT ... ON CONFLICT DO NOTHING` + `SELECT ... FOR UPDATE`), free 1st `post_confirm_edit` allowance, unlocked-profile resolution (`profile_unlock_and_reading` -> `deep_question`), `EntitlementPipeline` evaluation.
  - `DirectSpendCreditsUseCase`: `X-Idempotency-Key` replay (`400 Invalid Input` on payload hash mismatch; caches `200 Success` only; 7d TTL enforced on read/overwrite), free 1st `post_confirm_edit`, idempotent already-unlocked `profile_unlock` (`credits_spent: 0`), atomic FIFO lot debit + `ServiceOrder(DELIVERED)` + `DIRECT_SPEND` ledger + `unlocked_profiles` insert.
  - `GetPersonalizedOffersUseCase`: active `catalog_items` ordered by `display_order` through `DiscountEngine` no-op.
  - `GetUserBalanceHistoryUseCase`: virtual 0-balance wallet for unknown `user_id` (no DB write) and cursor-paginated (`id DESC`, `limit` `1..100`) `credit_ledger_entries`.
- **Hold lifecycle & durable callback outbox (`1.5b`, `application/hold_use_case.py`, `application/outbox_use_case.py`, `adapters/clients/`, `worker/`):**
  - `ReserveHoldUseCase`: single active hold per user (`409 Hold Already Active`), `profile_id` validation & already-unlocked rejection (`400`) for `profile_unlock_and_reading`, FIFO lot allocation, `ServiceOrder(HELD)` + `CreditHold(ACTIVE, expires_at = now + 15m)` + `HOLD` ledger + `idempotency_records`.
  - `HeartbeatHoldUseCase`: extends orphan timer while respecting the 15m hard ceiling (`404 Hold Expired / Not Found` once exceeded or terminal) and transitions `ServiceOrder` `HELD -> PREPARING`.
  - `CommitHoldUseCase` & `ReleaseHoldUseCase`: remain enabled when `service_enabled=false`; `Commit` transitions hold -> `COMMITTED`, `ServiceOrder` -> `DELIVERED`, unlocks `profile_id` for `profile_unlock_and_reading`, and appends `COMMIT` ledger; `Release` restores FIFO lots & `available_credits`, transitions hold -> `RELEASED`, `ServiceOrder` -> `RELEASED`, appends `RELEASE` ledger, and enqueues `credits.released` (`release_reason="caller_release"`, request `reason` mapped to `note`) in `callback_outbox`.
  - `ReleaseOrphanHoldsUseCase` & `DispatchOutboxBatchUseCase`: `FOR UPDATE SKIP LOCKED` sweeps releasing `ACTIVE` holds past the 10m orphan timeout or 15m ceiling (`EXPIRED_RELEASED`, `timeout_auto_release`, `orphan_hold_auto_released` alert) and delivering `SignalEnvelope` callbacks strictly to `conversation-brain` (`HttpConversationBrainCallbackClient`) with exponential backoff (`3+` transient failures alert warning; permanent `4xx` except `429` marks `FAILED_PERMANENT` with critical alert).
  - `OrdersWorkerRunner` (`worker/runner.py`, `worker/tasks.py`): in-process periodic loops (30s orphan sweep, 5s outbox dispatch, 5s webhook retry, 5m stale manual-claim/order expiry, and 24h-interval credit-lot expiry & housekeeping prune — currently runs immediately at startup and every 24h from boot, not anchored to `00:15 IST`). Enabled automatically when `create_app()` builds the default container.
- **Razorpay checkout, webhooks, retry worker & fallback (`1.6a`, `domain/upi_link.py`, `adapters/providers/`, `application/payment_use_case.py`, `application/webhook_use_case.py`, `api/webhook_router.py`):**
  - `StartPaymentFlowUseCase`: 30-minute link reuse per `(user_id, pack_id, payment_mode)` preserving the original price snapshot, `DiscountEngine` no-op snapshot (`D-021`), Razorpay Payment Links API (`RazorpayAdapter`: 10s timeout, 1 retry on transient 429/5xx/connect, 0 retries on other 4xx, passes `notes={"order_id", "reference_code"}`) or `FakeRazorpayAdapter` when `RAZORPAY_MODE=fake`, pure integer-paise UPI deep links (`upi://pay?...`), and `razorpay_to_manual_fallback` toggle (`False` -> `503` + `EXPIRED` + `razorpay_unavailable` alert; `True` -> Manual UPI + `razorpay_fallback_triggered` alert).
  - `IngestRazorpayWebhookUseCase` & `ProcessWebhookJobUseCase`: public `POST /v1/webhooks/razorpay` with HMAC-SHA256 verification via `shared.auth.verify_razorpay_signature` (`401` on invalid/missing), ignores unsubscribed events (`200`), deduplicates by `provider_event_id` (`ON CONFLICT DO NOTHING`) with an inline `PROCESSING` lease so the 5s retry worker cannot race, resolves orders in strict precedence (`provider_link_id` -> `reference_id` -> `notes.order_id`) locking `payment_orders FOR UPDATE` before `user_wallets FOR UPDATE`, flags `EXPIRED`/mismatched-amount/mismatched-currency/unknown/distinct-second-charge orders as `NEEDS_REVIEW` (`0` credits + critical `webhook_needs_manual_review` alert per `D-021`), atomically grants credits + `PURCHASE_GRANT` ledger + `payment.confirmed` (`verification_source="automatic_gateway"`) outbox on valid `AWAITING_PAYMENT` orders, and retries transient failures on a 5s worker loop with `5s..30m` exponential backoff (`webhook_credit_retry_failed` alert at 3+ attempts).
- **Manual UPI claims, admin operations, expiry workers & anonymizer (`1.6b`, `1.6-fix1`, `domain/approval_token.py`, `application/manual_claim_use_case.py`, `application/admin_use_case.py`, `application/expiry_use_case.py`, `application/anonymize_use_case.py`, `api/admin_router.py`, `worker/anonymize.py`):**
  - `POST /v1/manual-claims`: UTR normalization (`^[A-Z0-9]{12,22}$`), automatic resolution of the user's latest `AWAITING_PAYMENT` `manual_upi` order within `manual_claim_expiry_hours` (72h default) when `order_id` is omitted, natural idempotent replay for same-user pending UTR, `409 Duplicate Claim / UTR` + critical `duplicate_utr_cross_user` alert on cross-user reuse, single active claim per order, and `manual_claim_pending` ops alert with 72h action-bound HMAC-SHA256 approve/reject URLs (`approve_url`/`reject_url` are `null` when `APPROVAL_TOKEN_SECRET` is empty).
  - `POST /v1/admin/manual-claims/{claim_id}/approve` & `/reject`: dual auth (`X-Admin-Api-Key` + `X-Operator-Id` OR 72h action-bound `?token=` logged as `signed_link_operator`), single-use state guards, atomic credit grant + `PURCHASE_GRANT` ledger + `payment.confirmed` (`verification_source="manual_admin"`, matching `conversation-brain.yaml` / `D-040`) on approve, and UTR release on reject.
  - `POST /v1/admin/orders/{order_id}/refund`, `POST /v1/admin/service-orders/{service_order_id}/reverse`, `POST /v1/admin/credits/adjust`: strict `D-020` 1h/0-spend refund policy (`409` otherwise, `200`-only idempotency with post-lock re-check, 7d TTL filtering, and conflict-safe expired-row replacement under `refund_payment_order`, `reverse_service_order`, and `adjust_credits`), `DELIVERED -> REVERSED` service-order reversal with optional `credits.released` (nullable `hold_id`, `release_reason="admin_refund"`), and positive/negative FIFO credit adjustments (`409 Insufficient Credits` on over-deduct).
  - `GET /v1/admin/config`, `PATCH /v1/admin/config`, `GET /v1/admin/metrics`: 30s in-process `service_config` TTL cache with version-guarded invalidation on `PATCH`, runtime kill-switch (`service_enabled=false` blocks new check/spend/start/claim calls with `503` while allowing hold commit/release), and aggregated operational metrics.
  - `ExpireStaleClaimsAndOrdersUseCase`, `ExpireCreditLotsUseCase`, `PruneHousekeepingUseCase`, and `worker/anonymize.py` CLI (`python -m orders_payments.worker.anonymize <user_id> [--force]`) implementing shadow-row anonymization across all 8 financial tables (`D-025`), emitting sanitized JSON errors to `stderr` with exit code `1` on `DomainError`.
  - `services/orders-payments/Dockerfile` (runs `alembic upgrade head` automatically before starting `uvicorn`) and `orders-payments` entry in `docker-compose.yml` (`:8006`, `db_orders`, `/readyz` healthcheck).
- **Probes & observability:** `/healthz`, `/readyz` (`SELECT 1` on `db_orders`), `structlog` JSON `orders_request_completed` / `orders_webhook_completed` logs (`service`, `endpoint`, `trace_id`, `turn_id`, optional `user_id`, `hold_id`, `order_id`, `claim_id` & `provider_event_id`, `latency_ms`, `status`), and `import-linter` contracts protecting `orders_payments.domain` and `orders_payments.application`.

## Endpoints

- **Internal** `/v1/...` routes require `X-Internal-Api-Key` (`401` on missing/invalid key) and `X-Caller-Service` (`403` on missing caller).
- **Admin** `/v1/admin/...` routes require `X-Admin-Api-Key` (`401` on missing/invalid key) and `X-Operator-Id` (`403` on missing/blank operator ID). On manual claim approve/reject, a valid 72h action-bound `?token=` may be passed instead (`operator_id="signed_link_operator"`).
- `X-Trace-Id` (echoed on envelopes; mints `trc_...` if omitted) and `X-Turn-Id` (bound to structured logs) are optional. Responses use the uniform `ApiResponse` envelope (`schema_version`, `status`, `data`, `error`, `trace_id`) with `extra="ignore"` DTOs.

| Method & Path | Auth | Input / Notes |
| :--- | :--- | :--- |
| `POST /v1/entitlements/check` | Internal | JSON: `user_id`, `action_type` (`initial_overview` \| `deep_question` \| `post_confirm_edit` \| `profile_unlock` \| `profile_unlock_and_reading`), optional `profile_id` (required non-empty for unlock actions). Always returns HTTP `200 Success` for valid inputs even when `eligible: false`; lazily grants welcome credits once. Blocked (`503 Service Disabled`) when `service_enabled=false`. |
| `POST /v1/holds` | Internal + `X-Idempotency-Key` | JSON: `user_id`, `action_type` (`initial_overview` \| `deep_question` \| `profile_unlock_and_reading`), optional `profile_id` (required non-empty for `profile_unlock_and_reading`; `400` if already unlocked), optional `turn_id`. Enforces single active hold (`409 Hold Already Active`); caches `200` only (`400` on hash mismatch). Blocked when `service_enabled=false`. |
| `POST /v1/holds/{hold_id}/heartbeat` | Internal | Extends orphan timer (10m default) subject to 15m absolute ceiling; transitions `ServiceOrder` `HELD -> PREPARING`. Returns `404 Hold Expired / Not Found` if missing, terminal, or past ceiling. Blocked when `service_enabled=false`. |
| `POST /v1/holds/{hold_id}/commit` | Internal + `X-Idempotency-Key` | Commits an `ACTIVE` hold (`COMMITTED`, `ServiceOrder` -> `DELIVERED`, inserts `unlocked_profiles` if `profile_unlock_and_reading`). Caches `200` only (`400` on hash mismatch). **Remains enabled when `service_enabled=false`.** |
| `POST /v1/holds/{hold_id}/release` | Internal + `X-Idempotency-Key` | Optional JSON: `{"reason": "..."}` (mapped to `credits.released.payload.note`). Releases hold (`RELEASED`), restores FIFO lots, and enqueues `credits.released` (`release_reason="caller_release"`). Caches `200` only (`400` on hash mismatch). **Remains enabled when `service_enabled=false`.** |
| `POST /v1/credits/spend` | Internal + `X-Idempotency-Key` | JSON: `user_id`, `action_type` (`post_confirm_edit` \| `profile_unlock`), optional `profile_id` (required non-empty for `profile_unlock`). Blank/missing `X-Idempotency-Key` returns `422 Invalid Input`. Caches `200` responses only; payload mismatch returns `400 Invalid Input`; insufficient balance returns `409 Insufficient Credits`. Blocked when `service_enabled=false`. |
| `GET /v1/catalog/offers` | Internal | Query: `user_id` (required, `min_length=1`), optional `promo_code`. Returns active `packs` and `actions` with `discount_amount: 0` and `applied_discounts: []` in v1 (`D-021`). Blocked when `service_enabled=false`. |
| `POST /v1/payments/start` | Internal | JSON: `user_id`, `pack_id`, optional `channel` (`"whatsapp"`), `promo_code`. Reuses unexpired `AWAITING_PAYMENT` order within `payment_link_reuse_minutes` (30m) preserving its original price snapshot (`reused_existing_link=true`); creates Razorpay payment link or `upi://pay?...` deep link; supports `razorpay_to_manual_fallback`. Returns `400 Invalid Input` for unknown/inactive pack or non-pack item, `422 Invalid Input` on schema validation failure, `503 Payment Provider Unavailable` on gateway failure with fallback disabled, and `503 Service Disabled` when `service_enabled=false`. |
| `POST /v1/webhooks/razorpay` | Public + `X-Razorpay-Signature` | Raw JSON body verified via HMAC-SHA256 (`401` if invalid/missing). Optional `X-Razorpay-Event-Id` header (falls back to `rzp_<sha256(raw_body)[:32]>`). Subscribes to `payment_link.paid` and `payment.captured`; ignores unsubscribed events with `200 {"accepted": true}` without creating a job; returns `400 Invalid Input` on malformed/non-object JSON. Deduplicates via `webhook_jobs.provider_event_id`, grants credits atomically, enqueues `payment.confirmed` (`verification_source="automatic_gateway"`), retries transient errors, and flags `EXPIRED`/mismatched/unknown orders `NEEDS_REVIEW`. |
| `POST /v1/manual-claims` | Internal | JSON: `user_id`, `utr` (12-22 alphanumeric after stripping spaces/hyphens), optional `order_id` (resolves latest `AWAITING_PAYMENT` `manual_upi` order created within `manual_claim_expiry_hours` (72h) if omitted). Natural idempotent replay for same-user pending UTR; `409 Duplicate Claim / UTR` + alert on cross-user reuse; emits `manual_claim_pending` alert with 72h action-bound signed URLs (when `APPROVAL_TOKEN_SECRET` is configured). Blocked when `service_enabled=false`. |
| `POST /v1/admin/manual-claims/{claim_id}/approve` | Admin OR `?token=` | Dual auth: `X-Admin-Api-Key` + `X-Operator-Id` OR 72h signed `?token=` (`action="approve"`, logged as `signed_link_operator`). Optional JSON `{"note": "..."}`. Grants credits atomically, marks order `PAID` (`verification_source="manual_admin"`), enqueues `payment.confirmed` (`verification_source="manual_admin"`). |
| `POST /v1/admin/manual-claims/{claim_id}/reject` | Admin OR `?token=` | Dual auth (`action="reject"`). Optional JSON `{"note": "..."}`. Marks claim & order `REJECTED` and frees UTR in `uq_manual_claims_active_utr`. |
| `POST /v1/admin/orders/{order_id}/refund` | Admin + `X-Idempotency-Key` | JSON: `{"reason": "..."}`. Strict `D-020` rule: allowed only for `PAID` orders within `<= 3600s` of `paid_at` with `remaining_credits == initial_credits` (`409` otherwise, not cached). Post-lock idempotency re-check (`operation="refund_payment_order"`). |
| `POST /v1/admin/service-orders/{service_order_id}/reverse` | Admin + `X-Idempotency-Key` | JSON: `{"reason": "...", "emit_released_signal": true}`. Reverses `DELIVERED` service order, restores credits (`admin_refund` lot), optionally enqueues `credits.released` (nullable `hold_id`). Post-lock idempotency re-check (`operation="reverse_service_order"`). |
| `POST /v1/admin/credits/adjust` | Admin + `X-Idempotency-Key` | JSON: `{"user_id": "...", "credits_delta": <non-zero int>, "reason": "...", "reference_id": null, "emit_released_signal": false}`. Positive adds `admin_bonus` lot; negative deducts FIFO (`409 Insufficient Credits` if balance < `abs(delta)`). Post-lock idempotency re-check (`operation="adjust_credits"`). |
| `GET /v1/admin/config` | Admin | Returns current runtime `service_config` key/value map. |
| `PATCH /v1/admin/config` | Admin | Updates one or more runtime config keys, records `updated_by`, and immediately invalidates the 30s config cache. |
| `GET /v1/admin/metrics` | Admin | Returns `total_revenue`, `pending_claims_count`, `active_holds_count`, `credits_granted`, `credits_spent`, `credits_released`, `credits_refunded`. |
| `GET /v1/users/{user_id}/balance-history` | Internal | Query: `limit` (`1..100`, default `20`), optional `cursor` (`ldg_...` ID). Returns virtual 0-balance wallet for unknown users without inserting a row. Remains enabled when `service_enabled=false`. |
| `GET /healthz` | None | Liveness probe (`200 {"status": "ok"}`). |
| `GET /readyz` | None | Readiness probe executing `SELECT 1` on `db_orders` (`200 {"status": "ok"}` or `503 {"status": "unavailable"}`). |

## Environment Variables

| Variable | Default (`OrdersSettings`) | Notes |
| :--- | :--- | :--- |
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@localhost:5433/db_orders` | Async Postgres DSN for `db_orders` (also read by `alembic/env.py`) |
| `PORT` | `8006` | HTTP listen port (pass `--port 8006` to `uvicorn`) |
| `ORDERS_PAYMENTS_PORT` | `8006` *(Compose only)* | Host port binding in `docker-compose.yml` (`127.0.0.1:${ORDERS_PAYMENTS_PORT:-8006}:8006`) |
| `INTERNAL_API_KEY` | `""` | Shared internal API key (read from `os.environ` by `shared.auth`; fails closed with `401` when empty; also sent on Brain callbacks) |
| `ADMIN_API_KEY` | `""` | Separate admin API key (read from `os.environ` by `shared.auth`; fails closed with `401` when empty) |
| `CONVERSATION_BRAIN_BASE_URL` | `http://conversation-brain:8004` | Target base URL for `HttpConversationBrainCallbackClient` (`/v1/callbacks/credits-released`, `/v1/callbacks/payment-confirmed`) |
| `RAZORPAY_MODE` | `"real"` | Must be `"real"` (live/sandbox Razorpay API; default in both `OrdersSettings` and Compose) or `"fake"` (deterministic fake adapter for tests/offline dev); unknown values fail fast on startup |
| `RAZORPAY_KEY_ID` | `""` | Razorpay API key ID (used when `RAZORPAY_MODE=real`) |
| `RAZORPAY_KEY_SECRET` | `""` | Razorpay API key secret (never logged) |
| `RAZORPAY_WEBHOOK_SECRET` | `""` | Razorpay webhook HMAC-SHA256 secret (never logged; in `"fake"` mode defaults to `"test-razorpay-webhook-secret"` when unset) |
| `APPROVAL_TOKEN_SECRET` | `""` | HMAC-SHA256 secret for 72h action-bound manual-claim approval/rejection tokens (never logged; when empty, `approve_url`/`reject_url` are `null` and token verification returns `401`; Compose falls back to `change-me-approval-token-secret` if unset/empty) |
| `ANONYMIZATION_SALT` | `""` | Secret salt used by `worker/anonymize.py` to derive deterministic `anon_<sha256[:16]>` IDs (required when running the anonymizer; exits `1` if empty; Compose falls back to `change-me-anonymization-salt` if unset/empty) |
| `PUBLIC_ADMIN_BASE_URL` | `http://localhost:8006` | Base URL used when formatting 72h approval/reject links in `manual_claim_pending` alerts (`http://127.0.0.1:8006` in Compose) |
| `ALERT_WEBHOOK_URL` | `""` | Optional ops alert webhook (`StdoutJsonAlertSink` is always enabled) |
| `LOG_LEVEL` | `INFO` | `structlog` level |
| `ORDERS_TEST_DATABASE_URL` | *(unset)* | Optional override DSN for integration tests (default creates/drops an isolated `db_orders_test_*` DB; refuses live `db_orders` unless `ALLOW_LIVE_DB_ORDERS_TESTS=1`) |

## Migrate

Requires PostgreSQL 18 with `db_orders` created (e.g., `docker compose up -d postgres`). In Docker Compose, `services/orders-payments/Dockerfile` runs `alembic upgrade head` automatically on container start.

```bash
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_orders \
  uv run --directory services/orders-payments alembic upgrade head
```

Or migrate all services from the repo root:

```bash
make migrate
```

## Run (Local `uvicorn` & Docker Compose)

Runs the API locally with `RAZORPAY_MODE=fake` and background workers enabled (`create_app()` enables `OrdersWorkerRunner` when building the default container):

```bash
INTERNAL_API_KEY=change-me-internal-api-key \
ADMIN_API_KEY=change-me-admin-api-key \
APPROVAL_TOKEN_SECRET=change-me-approval-token-secret \
ANONYMIZATION_SALT=change-me-anonymization-salt \
RAZORPAY_MODE=fake \
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_orders \
  uv run uvicorn --factory orders_payments.main:create_app --host 0.0.0.0 --port 8006
```

To use the real Razorpay adapter locally, set `RAZORPAY_MODE=real` (or omit it), `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, and `RAZORPAY_WEBHOOK_SECRET`.

To run with Docker Compose (defaults to `RAZORPAY_MODE=real`; set `RAZORPAY_MODE=fake` in `.env` for offline dev):

```bash
docker compose up -d --build postgres orders-payments
```

To anonymize a deleted user's financial records across all 8 tables (`D-025`):

```bash
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_orders \
ANONYMIZATION_SALT=change-me-anonymization-salt \
  uv run python -m orders_payments.worker.anonymize <user_id> [--force]
```

## Test & Lint

Run from the monorepo root:

```bash
# Unit & contract tests with >=80% coverage gate on domain/ and application/
uv run pytest services/orders-payments/tests/unit services/orders-payments/tests/contract -v \
  --cov=orders_payments.domain --cov=orders_payments.application --cov-fail-under=80

# Postgres integration tests (requires Postgres 18 on port 5433)
uv run pytest services/orders-payments/tests/integration -v

# Shared ID prefix tests
uv run pytest libs/shared/tests/unit/test_ids.py -v

# Ruff lint/format, mypy --strict, and import-linter boundary checks
make lint
```
