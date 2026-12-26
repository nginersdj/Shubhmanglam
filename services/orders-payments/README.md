# `orders-payments` Service

Sole authoritative financial, catalog, credit-wallet, ledger, hold, and payment microservice (`:8006`, `db_orders`) for Shubhmanglam v1 (`REQ-PAY-001`, `D-001`, `D-003`). Other services never compute prices, apply discounts, mutate credit balances directly, or select payment providers.

## Scope

### Implemented in Task `1.5a`
- **Alembic schema (`db_orders`, `0001_initial_orders_schema.py`):** creates all 14 tables upfront (`catalog_items`, `discount_rules`, `user_wallets`, `unlocked_profiles`, `credit_grants`, `credit_holds`, `service_orders`, `payment_orders`, `manual_payment_claims`, `credit_ledger_entries`, `idempotency_records`, `webhook_jobs`, `callback_outbox`, `service_config`), `CHECK` constraints, deferred circular FK (`service_orders.hold_id` <-> `credit_holds.id`), and partial unique indexes (`uq_credit_holds_single_active`, `uq_manual_claims_active_utr`, `uq_manual_claims_active_order`, `uq_discount_rules_code`).
- **Idempotent startup seeding (`adapters/db/seed.py`):** seeds the 3 default credit packs (`pack_1_question`, `pack_3_questions`, `pack_10_questions`), 5 default billable actions (`initial_overview`, `deep_question`, `post_confirm_edit`, `profile_unlock`, `profile_unlock_and_reading`), and default `service_config` keys on FastAPI lifespan startup.
- **Pure domain layer (`domain/`):** 8-status `OrdersStatus` vocabulary & typed `DomainError` subclasses, state machine transition guards (including forbidding `PaymentOrder EXPIRED -> PAID` per `D-021`), expiry-aware FIFO lot allocation (`expires_at ASC NULLS LAST, created_at ASC, id ASC`), canonical SHA-256 `request_hash`, pass-ready `EntitlementPipeline` (`[DailyPassStubStep, WalletBalanceStep]`), and `DiscountEngine` no-op extension point returning zero discount in v1 (`D-021`).
- **Wallet, entitlements, direct spend, catalog & history use cases (`application/`):**
  - `CheckEntitlementUseCase`: lazy `user_wallets` creation + `welcome_credits_amount` grant (`WELCOME_GRANT` ledger, concurrency-safe via `INSERT ... ON CONFLICT DO NOTHING` + `SELECT ... FOR UPDATE`), free 1st `post_confirm_edit` allowance, unlocked-profile resolution (`profile_unlock_and_reading` -> `deep_question`), `EntitlementPipeline` evaluation.
  - `DirectSpendCreditsUseCase`: `X-Idempotency-Key` replay (`400 Invalid Input` on payload hash mismatch; caches `200 Success` only), free 1st `post_confirm_edit`, idempotent already-unlocked `profile_unlock` (`credits_spent: 0`), atomic FIFO lot debit + `ServiceOrder(DELIVERED)` + `DIRECT_SPEND` ledger + `unlocked_profiles` insert.
  - `GetPersonalizedOffersUseCase`: active `catalog_items` ordered by `display_order` through `DiscountEngine` no-op.
  - `GetUserBalanceHistoryUseCase`: virtual 0-balance wallet for unknown `user_id` (no DB write) and cursor-paginated (`id DESC`, `limit` `1..100`) `credit_ledger_entries`.
- **Probes & observability:** `/healthz`, `/readyz` (`SELECT 1` on `db_orders`), `structlog` JSON `orders_request_completed` logs (`service`, `endpoint`, `trace_id`, `turn_id`, `user_id`, `latency_ms`, `status`), and `import-linter` contracts protecting `orders_payments.domain` and `orders_payments.application`.

### Deferred to Later P3 Tasks
- **`1.5b`:** Hold lifecycle (`/v1/holds`, heartbeat, commit, release), 10m orphan auto-release worker, `credits.released` outbox.
- **`1.6a`:** Razorpay payments (`/v1/payments/start`, `/v1/webhooks/razorpay`), real/fake adapters, `webhook_jobs` retry worker, `payment.confirmed` outbox.
- **`1.6b`:** Manual UPI claims, 72h signed approval tokens, `/v1/admin/*` endpoints (refunds, reversals, credit adjustments, config PATCH, metrics), expiry workers, `worker/anonymize.py`, `Dockerfile`, and `docker-compose.yml` wiring.

## Endpoints (Implemented in `1.5a`)

Internal `/v1/...` routes require `X-Internal-Api-Key` (`401` on missing/invalid key) and `X-Caller-Service` (`403` on missing caller). `X-Trace-Id` (echoed on envelopes; mints `trc_...` if omitted) and `X-Turn-Id` (bound to structured logs) are optional. Responses use the uniform `ApiResponse` envelope (`schema_version`, `status`, `data`, `error`, `trace_id`) with `extra="ignore"` DTOs.

| Method & Path | Auth | Input / Notes |
| :--- | :--- | :--- |
| `POST /v1/entitlements/check` | Internal | JSON: `user_id`, `action_type` (`initial_overview` \| `deep_question` \| `post_confirm_edit` \| `profile_unlock` \| `profile_unlock_and_reading`), optional `profile_id` (required non-empty for unlock actions). Always returns HTTP `200 Success` for valid inputs even when `eligible: false`; lazily grants welcome credits once. Blocked (`503 Service Disabled`) when `service_enabled=false`. |
| `POST /v1/credits/spend` | Internal + `X-Idempotency-Key` | JSON: `user_id`, `action_type` (`post_confirm_edit` \| `profile_unlock`), optional `profile_id` (required non-empty for `profile_unlock`). Blank/missing `X-Idempotency-Key` returns `422 Invalid Input`. Caches `200` responses only; payload mismatch returns `400 Invalid Input`; insufficient balance returns `409 Insufficient Credits`. Blocked when `service_enabled=false`. |
| `GET /v1/catalog/offers` | Internal | Query: `user_id` (required, `min_length=1`), optional `promo_code`. Returns active `packs` and `actions` with `discount_amount: 0` and `applied_discounts: []` in v1 (`D-021`). Blocked when `service_enabled=false`. |
| `GET /v1/users/{user_id}/balance-history` | Internal | Query: `limit` (`1..100`, default `20`), optional `cursor` (`ldg_...` ID). Returns virtual 0-balance wallet for unknown users without inserting a row. Remains enabled when `service_enabled=false`. |
| `GET /healthz` | None | Liveness probe (`200 {"status": "ok"}`). |
| `GET /readyz` | None | Readiness probe executing `SELECT 1` on `db_orders` (`200 {"status": "ok"}` or `503 {"status": "unavailable"}`). |

## Environment Variables

| Variable | Default (`OrdersSettings`) | Notes |
| :--- | :--- | :--- |
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@localhost:5433/db_orders` | Async Postgres DSN for `db_orders` (also read by `alembic/env.py`) |
| `PORT` | `8006` | HTTP listen port (pass `--port 8006` to `uvicorn`) |
| `INTERNAL_API_KEY` | `"dev-internal-key"` | Shared internal API key (read from `os.environ` by `shared.auth`) |
| `ADMIN_API_KEY` | `"dev-admin-key"` | Separate admin API key (read from `os.environ` by `shared.auth`) |
| `CONVERSATION_BRAIN_BASE_URL` | `http://conversation-brain:8004` | Reserved for callback delivery (`1.5b`+) |
| `RAZORPAY_MODE` | `"fake"` | Reserved for `1.6a` (`real` in Docker, `fake` in tests) |
| `APPROVAL_TOKEN_SECRET` | `"dev-approval-token-secret"` | Reserved for 72h manual-claim tokens (`1.6b`) |
| `ANONYMIZATION_SALT` | `"dev-anonymization-salt"` | Reserved for `worker/anonymize.py` (`1.6b`) |
| `PUBLIC_ADMIN_BASE_URL` | `http://localhost:8006` | Reserved for approval links (`1.6b`) |
| `ALERT_WEBHOOK_URL` | `""` | Optional ops alert webhook |
| `LOG_LEVEL` | `INFO` | `structlog` level |
| `ORDERS_TEST_DATABASE_URL` | *(unset)* | Optional override DSN for integration tests (default creates/drops an isolated `db_orders_test_*` DB; refuses live `db_orders` unless `ALLOW_LIVE_DB_ORDERS_TESTS=1`) |

## Migrate

Requires PostgreSQL 18 with `db_orders` created (e.g. `docker compose up -d postgres`):

```bash
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_orders \
  uv run --directory services/orders-payments alembic upgrade head
```

Or migrate all services from the repo root:

```bash
make migrate
```

## Run (Local `uvicorn`)

```bash
INTERNAL_API_KEY=change-me-internal-api-key \
ADMIN_API_KEY=change-me-admin-api-key \
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_orders \
  uv run uvicorn --factory orders_payments.main:create_app --host 0.0.0.0 --port 8006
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
