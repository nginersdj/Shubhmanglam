# `orders-payments` Service

Sole authoritative financial, catalog, credit-wallet, ledger, hold, and payment microservice (`:8006`, `db_orders`) for Shubhmanglam v1 (`REQ-PAY-001`, `D-001`, `D-003`). Other services never compute prices, apply discounts, mutate credit balances directly, or select payment providers.

## Scope

### Implemented (`1.5a`, `1.5b`, `1.6a`)
- **Alembic schema (`db_orders`, `0001_initial_orders_schema.py`):** creates all 14 tables upfront (`catalog_items`, `discount_rules`, `user_wallets`, `unlocked_profiles`, `credit_grants`, `credit_holds`, `service_orders`, `payment_orders`, `manual_payment_claims`, `credit_ledger_entries`, `idempotency_records`, `webhook_jobs`, `callback_outbox`, `service_config`), `CHECK` constraints, deferred circular FK (`service_orders.hold_id` <-> `credit_holds.id`), and partial unique indexes (`uq_credit_holds_single_active`, `uq_manual_claims_active_utr`, `uq_manual_claims_active_order`, `uq_discount_rules_code`).
- **Idempotent startup seeding (`adapters/db/seed.py`):** seeds the 3 default credit packs (`pack_1_question`, `pack_3_questions`, `pack_10_questions`), 5 default billable actions (`initial_overview`, `deep_question`, `post_confirm_edit`, `profile_unlock`, `profile_unlock_and_reading`), and default `service_config` keys on FastAPI lifespan startup.
- **Pure domain layer (`domain/`):** 8-status `OrdersStatus` vocabulary & typed `DomainError` subclasses, state machine transition guards (including forbidding `PaymentOrder EXPIRED -> PAID` per `D-021`), expiry-aware FIFO lot allocation (`expires_at ASC NULLS LAST, created_at ASC, id ASC`), hold-ceiling / lot-allocation validation rules, outbox exponential backoff schedule (`5s, 15s, 45s, 2m, 5m, 15m, 30m` cap), canonical SHA-256 `request_hash`, pure integer-paise UPI deep-link builder & reference code generator (`domain/upi_link.py`), pass-ready `EntitlementPipeline` (`[DailyPassStubStep, WalletBalanceStep]`), and `DiscountEngine` no-op extension point returning zero discount in v1 (`D-021`).
- **Wallet, entitlements, direct spend, catalog & history use cases (`application/`):**
  - `CheckEntitlementUseCase`: lazy `user_wallets` creation + `welcome_credits_amount` grant (`WELCOME_GRANT` ledger, concurrency-safe via `INSERT ... ON CONFLICT DO NOTHING` + `SELECT ... FOR UPDATE`), free 1st `post_confirm_edit` allowance, unlocked-profile resolution (`profile_unlock_and_reading` -> `deep_question`), `EntitlementPipeline` evaluation.
  - `DirectSpendCreditsUseCase`: `X-Idempotency-Key` replay (`400 Invalid Input` on payload hash mismatch; caches `200 Success` only), free 1st `post_confirm_edit`, idempotent already-unlocked `profile_unlock` (`credits_spent: 0`), atomic FIFO lot debit + `ServiceOrder(DELIVERED)` + `DIRECT_SPEND` ledger + `unlocked_profiles` insert.
  - `GetPersonalizedOffersUseCase`: active `catalog_items` ordered by `display_order` through `DiscountEngine` no-op.
  - `GetUserBalanceHistoryUseCase`: virtual 0-balance wallet for unknown `user_id` (no DB write) and cursor-paginated (`id DESC`, `limit` `1..100`) `credit_ledger_entries`.
- **Hold lifecycle & durable callback outbox (`1.5b`, `application/hold_use_case.py`, `application/outbox_use_case.py`, `adapters/clients/`, `worker/`):**
  - `ReserveHoldUseCase`: single active hold per user (`409 Hold Already Active`), `profile_id` validation & already-unlocked rejection (`400`) for `profile_unlock_and_reading`, FIFO lot allocation, `ServiceOrder(HELD)` + `CreditHold(ACTIVE, expires_at = now + 15m)` + `HOLD` ledger + `idempotency_records`.
  - `HeartbeatHoldUseCase`: extends orphan timer while respecting the 15m hard ceiling (`404 Hold Expired / Not Found` once exceeded or terminal) and transitions `ServiceOrder` `HELD -> PREPARING`.
  - `CommitHoldUseCase` & `ReleaseHoldUseCase`: remain enabled when `service_enabled=false`; `Commit` transitions hold -> `COMMITTED`, `ServiceOrder` -> `DELIVERED`, unlocks `profile_id` for `profile_unlock_and_reading`, and appends `COMMIT` ledger; `Release` restores FIFO lots & `available_credits`, transitions hold -> `RELEASED`, `ServiceOrder` -> `RELEASED`, appends `RELEASE` ledger, and enqueues `credits.released` (`release_reason="caller_release"`, request `reason` mapped to `note`) in `callback_outbox`.
  - `ReleaseOrphanHoldsUseCase` & `DispatchOutboxBatchUseCase`: `FOR UPDATE SKIP LOCKED` sweeps releasing `ACTIVE` holds past the 10m orphan timeout or 15m ceiling (`EXPIRED_RELEASED`, `timeout_auto_release`, `orphan_hold_auto_released` alert) and delivering `SignalEnvelope` callbacks strictly to `conversation-brain` (`HttpConversationBrainCallbackClient`) with exponential backoff (`3+` transient failures alert warning; permanent `4xx` except `429` marks `FAILED_PERMANENT` with critical alert).
  - `OrdersWorkerRunner` (`worker/runner.py`, `worker/tasks.py`): in-process periodic loops (30s orphan sweep, 5s outbox dispatch, 5s webhook retry). Note: `build_container()` currently defaults `enable_background_workers=False`, so pass `enable_background_workers=True` when running workers in-process.
- **Razorpay checkout, webhooks, retry worker & fallback (`1.6a`, `domain/upi_link.py`, `adapters/providers/`, `application/payment_use_case.py`, `application/webhook_use_case.py`, `api/webhook_router.py`):**
  - `StartPaymentFlowUseCase`: 30-minute link reuse per `(user_id, pack_id, payment_mode)` preserving the original price snapshot, `DiscountEngine` no-op snapshot (`D-021`), Razorpay Payment Links API (`RazorpayAdapter`: 10s timeout, 1 retry on transient 429/5xx/connect, 0 retries on other 4xx, passes `notes={"order_id", "reference_code"}`) or `FakeRazorpayAdapter` when `RAZORPAY_MODE=fake`, pure integer-paise UPI deep links (`upi://pay?...`), and `razorpay_to_manual_fallback` toggle (`False` -> `503` + `EXPIRED` + `razorpay_unavailable` alert; `True` -> Manual UPI + `razorpay_fallback_triggered` alert).
  - `IngestRazorpayWebhookUseCase` & `ProcessWebhookJobUseCase`: public `POST /v1/webhooks/razorpay` with HMAC-SHA256 verification via `shared.auth.verify_razorpay_signature` (`401` on invalid/missing), ignores unsubscribed events (`200`), deduplicates by `provider_event_id` (`ON CONFLICT DO NOTHING`) with an inline `PROCESSING` lease so the 5s retry worker cannot race, resolves orders in strict precedence (`provider_link_id` -> `reference_id` -> `notes.order_id`) locking `payment_orders FOR UPDATE` before `user_wallets FOR UPDATE`, flags `EXPIRED`/mismatched-amount/mismatched-currency/unknown/distinct-second-charge orders as `NEEDS_REVIEW` (`0` credits + critical `webhook_needs_manual_review` alert per `D-021`), atomically grants credits + `PURCHASE_GRANT` ledger + `payment.confirmed` outbox on valid `AWAITING_PAYMENT` orders, and retries transient failures on a 5s worker loop with `5s..30m` exponential backoff (`webhook_credit_retry_failed` alert at 3+ attempts).
- **Probes & observability:** `/healthz`, `/readyz` (`SELECT 1` on `db_orders`), `structlog` JSON `orders_request_completed` / `orders_webhook_completed` logs (`service`, `endpoint`, `trace_id`, `turn_id`, optional `user_id`, `hold_id`, `order_id` & `provider_event_id`, `latency_ms`, `status`), and `import-linter` contracts protecting `orders_payments.domain` and `orders_payments.application`.

### Deferred to Later P3 Tasks
- **`1.6b`:** Manual UPI claims, 72h signed approval tokens, `/v1/admin/*` endpoints (refunds, reversals, credit adjustments, config PATCH, metrics), expiry workers, `worker/anonymize.py`, `Dockerfile`, and `docker-compose.yml` wiring.

## Endpoints

Internal `/v1/...` routes require `X-Internal-Api-Key` (`401` on missing/invalid key) and `X-Caller-Service` (`403` on missing caller). `X-Trace-Id` (echoed on envelopes; mints `trc_...` if omitted) and `X-Turn-Id` (bound to structured logs) are optional. Responses use the uniform `ApiResponse` envelope (`schema_version`, `status`, `data`, `error`, `trace_id`) with `extra="ignore"` DTOs.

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
| `POST /v1/webhooks/razorpay` | Public + `X-Razorpay-Signature` | Raw JSON body verified via HMAC-SHA256 (`401` if invalid/missing). Optional `X-Razorpay-Event-Id` header (falls back to `rzp_<sha256(raw_body)[:32]>`). Subscribes to `payment_link.paid` and `payment.captured`; ignores unsubscribed events with `200 {"accepted": true}` without creating a job; returns `400 Invalid Input` on malformed/non-object JSON. Deduplicates via `webhook_jobs.provider_event_id`, grants credits atomically, enqueues `payment.confirmed`, retries transient errors, and flags `EXPIRED`/mismatched/unknown orders `NEEDS_REVIEW`. |
| `GET /v1/users/{user_id}/balance-history` | Internal | Query: `limit` (`1..100`, default `20`), optional `cursor` (`ldg_...` ID). Returns virtual 0-balance wallet for unknown users without inserting a row. Remains enabled when `service_enabled=false`. |
| `GET /healthz` | None | Liveness probe (`200 {"status": "ok"}`). |
| `GET /readyz` | None | Readiness probe executing `SELECT 1` on `db_orders` (`200 {"status": "ok"}` or `503 {"status": "unavailable"}`). |

## Environment Variables

| Variable | Default (`OrdersSettings`) | Notes |
| :--- | :--- | :--- |
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@localhost:5433/db_orders` | Async Postgres DSN for `db_orders` (also read by `alembic/env.py`) |
| `PORT` | `8006` | HTTP listen port (pass `--port 8006` to `uvicorn`) |
| `INTERNAL_API_KEY` | `"dev-internal-key"` | Shared internal API key (read from `os.environ` by `shared.auth`; also sent on Brain callbacks) |
| `ADMIN_API_KEY` | `"dev-admin-key"` | Separate admin API key (read from `os.environ` by `shared.auth`) |
| `CONVERSATION_BRAIN_BASE_URL` | `http://conversation-brain:8004` | Target base URL for `HttpConversationBrainCallbackClient` (`/v1/callbacks/credits-released`, `/v1/callbacks/payment-confirmed`) |
| `RAZORPAY_MODE` | `"fake"` | Must be `"real"` (live/sandbox Razorpay API) or `"fake"` (deterministic fake adapter for tests/local dev); unknown values fail fast on startup *(note: `docs/tech/services/orders-payments.md` §12 specifies default `real` for production Docker)* |
| `RAZORPAY_KEY_ID` | `""` | Razorpay API key ID (used when `RAZORPAY_MODE=real`) |
| `RAZORPAY_KEY_SECRET` | `""` | Razorpay API key secret (never logged) |
| `RAZORPAY_WEBHOOK_SECRET` | `""` | Razorpay webhook HMAC-SHA256 secret (never logged; in `"fake"` mode defaults to `"test-razorpay-webhook-secret"` when unset) |
| `APPROVAL_TOKEN_SECRET` | `"dev-approval-token-secret"` | Reserved for 72h manual-claim tokens (`1.6b`) |
| `ANONYMIZATION_SALT` | `"dev-anonymization-salt"` | Reserved for `worker/anonymize.py` (`1.6b`) |
| `PUBLIC_ADMIN_BASE_URL` | `http://localhost:8006` | Reserved for approval links (`1.6b`) |
| `ALERT_WEBHOOK_URL` | `""` | Optional ops alert webhook (`StdoutJsonAlertSink` is always enabled) |
| `LOG_LEVEL` | `INFO` | `structlog` level |
| `ORDERS_TEST_DATABASE_URL` | *(unset)* | Optional override DSN for integration tests (default creates/drops an isolated `db_orders_test_*` DB; refuses live `db_orders` unless `ALLOW_LIVE_DB_ORDERS_TESTS=1`) |

## Migrate

Requires PostgreSQL 18 with `db_orders` created (e.g., `docker compose up -d postgres`):

```bash
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_orders \
  uv run --directory services/orders-payments alembic upgrade head
```

Or migrate all services from the repo root:

```bash
make migrate
```

## Run (Local `uvicorn`)

Runs the API with `RAZORPAY_MODE=fake` by default. Note that `create_app()` calls `build_container()` with `enable_background_workers=False`, so background loops (orphan hold sweep, outbox dispatch, and webhook retry) do **not** start under this command:

```bash
INTERNAL_API_KEY=change-me-internal-api-key \
ADMIN_API_KEY=change-me-admin-api-key \
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_orders \
  uv run uvicorn --factory orders_payments.main:create_app --host 0.0.0.0 --port 8006
```

To use the real Razorpay adapter, also set `RAZORPAY_MODE=real`, `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, and `RAZORPAY_WEBHOOK_SECRET`.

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
