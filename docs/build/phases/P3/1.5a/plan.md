# Task `1.5a` Implementation Plan — `orders-payments` Schema, Wallet, Ledger, FIFO Grants, Catalog, Discounts & Direct Spend

*Follows `docs/tech/00-baseline.md`, `docs/tech/01-code-architecture.md`, `docs/tech/02-orchestration.md`, `docs/tech/DECISIONS.md`, `docs/tech/services/orders-payments.md`, and `docs/tech/contracts/api/orders-payments.yaml`.*

---

## 1. Files to Create or Change (by Architecture Layer)

### Workspace & Shared Library (`pyproject.toml`, `uv.lock`, `libs/shared/` — pending Q1)
- `pyproject.toml`: add `orders-payments` to `[dependency-groups] dev`, `[tool.uv.sources]`, `[tool.mypy] mypy_path`, `[tool.importlinter] root_packages`, and add the 2 standard `import-linter` contracts (`orders_payments.domain` pure; `orders_payments.application` no adapters/FastAPI/SQLAlchemy/httpx).
- `uv.lock`: updated via `uv sync` when adding workspace member `services/orders-payments`.
- `libs/shared/src/shared/ids.py` & `libs/shared/tests/unit/test_ids.py`: add `"grt_"`, `"ldg_"`, `"obx_"`, `"dsc_"`, `"whj_"` to `ALLOWED_PREFIXES` (per `orders-payments.md` §3–§4, matching `D-035` / `D-036`).

### Service Scaffold & Migrations (`services/orders-payments/`)
- `services/orders-payments/pyproject.toml`: package `orders-payments` (Python 3.13, `shared` workspace dep, `fastapi`, `uvicorn[standard]`, `pydantic`, `pydantic-settings`, `sqlalchemy[asyncio]`, `asyncpg`, `alembic`, `httpx`, `structlog`).
- `services/orders-payments/alembic.ini`
- `services/orders-payments/alembic/env.py`: async SQLAlchemy migration runner targeting `Base.metadata`.
- `services/orders-payments/alembic/versions/0001_initial_orders_schema.py`: creates all 14 tables, `CHECK` constraints, foreign keys, and partial unique indexes from `orders-payments.md` §4 (`uq_credit_holds_single_active`, `uq_manual_claims_active_utr`, `uq_manual_claims_active_order`, `uq_discount_rules_code`, etc.).

### Domain Layer (`services/orders-payments/src/orders_payments/domain/` — pure Python, zero I/O)
- `domain/__init__.py`
- `domain/errors.py`: typed `DomainError` subclasses mapping all 8 `OrdersStatus` values (`InsufficientCreditsError` 409, `HoldAlreadyActiveError` 409, `HoldExpiredOrNotFoundError` 404, `DuplicateClaimOrUtrError` 409, `InvalidInputError` 400, `PaymentProviderUnavailableError` 503, `ServiceDisabledError` 503).
- `domain/state_machine.py`: explicit enums (`HoldStatus`, `ServiceOrderStatus`, `PaymentOrderStatus`, `ManualClaimStatus`, `LedgerEntryType`, `CreditGrantSource`, `ActionType`, `CatalogItemKind`) and transition validator functions enforcing `orders-payments.md` §7.1–§7.4 (including forbidding `PaymentOrder EXPIRED -> PAID` per `D-021`).
- `domain/entities.py`: pure dataclasses for `CatalogItem`, `DiscountRule`, `UserWallet`, `CreditGrant`, `UnlockedProfile`, `ServiceOrder`, `CreditLedgerEntry`, `IdempotencyRecord`.
- `domain/ledger_rules.py`: pure FIFO lot consumption (`allocate_fifo_lots(lots, credits_needed, now)` ordering non-expired lots by `expires_at ASC NULLS LAST, created_at ASC`, skipping `remaining_credits == 0` or `expires_at <= now`, raising `InsufficientCreditsError` if total < needed) and deterministic `request_hash` helper (SHA-256 over canonical JSON).
- `domain/entitlement_pipeline.py`: `EntitlementStep` Protocol, `EntitlementContext`, `EntitlementDecision`, `DailyPassStubStep` (v1 pass-through), `WalletBalanceStep`, and `EntitlementPipeline` runner (`REQ-PAY-008`).
- `domain/discount_engine.py`: `DiscountEngine` no-op extension point (`D-021`) returning `discount_minor=0`, `discount_credits=0`, `applied_discounts=[]` for packs and actions.

### Ports Layer (`services/orders-payments/src/orders_payments/ports/` — Protocols only)
- `ports/__init__.py`
- `ports/repositories.py`: Protocols for `CatalogRepository`, `WalletRepository`, `CreditGrantRepository`, `UnlockedProfileRepository`, `ServiceOrderRepository`, `LedgerRepository`, `IdempotencyRepository`, `ConfigRepository`, and `OrdersUnitOfWork`.

### Application Layer (`services/orders-payments/src/orders_payments/application/` — Use Cases & UoW)
- `application/__init__.py`
- `application/dto.py`: internal command/result dataclasses for entitlement check, direct spend, catalog offers, and balance history.
- `application/entitlement_use_case.py`: `CheckEntitlementUseCase` — enforces `service_enabled`, validates non-empty `profile_id` for unlock actions, lazily creates wallet + welcome grant (`INSERT ... ON CONFLICT DO NOTHING` + `SELECT ... FOR UPDATE` for concurrency safety), evaluates free edit allowance & `unlocked_profiles`, runs `EntitlementPipeline`.
- `application/spend_use_case.py`: `DirectSpendCreditsUseCase` — enforces `service_enabled`, validates `action_type` & `profile_id`, replays `idempotency_records('direct_spend', key)` (`400` on `request_hash` mismatch; caches `200` only), locks wallet `FOR UPDATE`, handles free 1st `post_confirm_edit` / idempotent already-unlocked `profile_unlock` (`credits_spent=0`) / FIFO lot deduction + `ServiceOrder(DELIVERED)` + `DIRECT_SPEND` ledger + `unlocked_profiles` insert atomically.
- `application/catalog_use_case.py`: `GetPersonalizedOffersUseCase` — enforces `service_enabled`, loads active `catalog_items` ordered by `display_order`, runs `DiscountEngine` no-op, returns structured `packs` & `actions`.
- `application/history_use_case.py`: `GetUserBalanceHistoryUseCase` — returns virtual 0-balance wallet without DB write if user unknown, plus cursor-paginated (`id DESC`, `limit` 1..100) `credit_ledger_entries`.

### Adapters Layer (`services/orders-payments/src/orders_payments/adapters/`)
- `adapters/db/models.py`: SQLAlchemy 2.1 ORM models for all 14 tables matching Alembic `0001_initial_orders_schema.py`.
- `adapters/db/repositories.py`: async SQLAlchemy repository implementations (`FOR UPDATE` wallet lock, atomic lazy wallet init, FIFO lot queries, cursor pagination, idempotency lookup/insert).
- `adapters/db/uow.py`: `SqlAlchemyUnitOfWork` async context manager (`commit`/`rollback`).
- `adapters/db/seed.py`: idempotent `seed_defaults()` seeding the 3 default packs, 5 default billable actions, and default `service_config` keys (`orders-payments.md` §12).

### API / Controller Layer & Composition Root (`services/orders-payments/src/orders_payments/`)
- `settings.py`: `OrdersSettings` (`pydantic-settings`) for `DATABASE_URL`, `PORT`, `INTERNAL_API_KEY`, `ADMIN_API_KEY`, `APPROVAL_TOKEN_SECRET`, `ANONYMIZATION_SALT`, `LOG_LEVEL`, etc.
- `bootstrap.py`: composition root wiring engine, session factory, `RuntimeConfigStore` (30s cache), `SqlAlchemyUnitOfWork`, `DiscountEngine`, `EntitlementPipeline`, and use cases.
- `api/schemas.py`: Pydantic v2 DTOs (`ConfigDict(extra="ignore")`) matching `orders-payments.yaml`.
- `api/router.py`: `/v1/entitlements/check`, `/v1/credits/spend`, `/v1/catalog/offers`, `/v1/users/{user_id}/balance-history` (internal auth via `shared.auth.verify_internal_api_key`, strict non-blank `X-Idempotency-Key` header validation on `/v1/credits/spend`, structured request logging with `trace_id`, `turn_id`, `user_id`, `latency_ms`, `status`).
- `api/health_router.py`: `GET /healthz` and `GET /readyz` (Postgres `SELECT 1` probe returning `503` if unreachable).
- `main.py`: FastAPI app factory, lifespan (runs `seed_defaults()` on startup, disposes engine on shutdown), registers `shared.errors.register_exception_handlers(app)` and routers.

### Tests (`services/orders-payments/tests/`)
- `tests/unit/`: pure unit tests for FIFO allocation (`1.5a#08`), entitlement pipeline (`1.5a#02`, `1.5a#04`, `1.5a#05`), insufficient credits (`1.5a#09`), state machines (`1.5a#16`), and domain errors (`1.5a#15`).
- `tests/contract/`: FastAPI contract tests for `/v1/entitlements/check` 200 schema (`1.5a#03`), auth/validation/service-disabled/8-status mapping (`1.5a#15`), health/readiness & log hygiene (`1.5a#18`).
- `tests/integration/`: real Postgres isolated test DB (`db_orders_test` via `conftest.py`, never touching live `db_orders`) for Alembic+seed idempotency (`1.5a#14`), lazy welcome (`1.5a#01`), free+paid edit (`1.5a#06`), idempotent profile unlock (`1.5a#07`), idempotency replay/conflict/4xx non-caching (`1.5a#10`), catalog offers & no-op discounts (`1.5a#11`), price immutability (`1.5a#12`), balance-history pagination & virtual wallet (`1.5a#13`), and concurrency (`1.5a#17`).

---

## 2. Contracts, Tables & Migrations Involved
- **OpenAPI Contract:** `docs/tech/contracts/api/orders-payments.yaml` (endpoints: `/v1/entitlements/check`, `/v1/credits/spend`, `/v1/catalog/offers`, `/v1/users/{user_id}/balance-history`, `/healthz`, `/readyz`).
- **Database:** `db_orders` (isolated test DB `db_orders_test` during pytest).
- **Alembic Migration `0001_initial_orders_schema.py`:** creates all 14 tables upfront (`catalog_items`, `discount_rules`, `user_wallets`, `unlocked_profiles`, `credit_grants`, `credit_holds`, `service_orders`, `payment_orders`, `manual_payment_claims`, `credit_ledger_entries`, `idempotency_records`, `webhook_jobs`, `callback_outbox`, `service_config`) so `1.5b`, `1.6a`, and `1.6b` build directly on the complete schema with zero churn.

---

## 3. Order of Work
1. Update `libs/shared/src/shared/ids.py` (pending Q1), scaffold `services/orders-payments/pyproject.toml`, wire root `pyproject.toml`, and sync `uv.lock`.
2. Implement `domain/` (`errors.py`, `state_machine.py`, `entities.py`, `ledger_rules.py`, `entitlement_pipeline.py`, `discount_engine.py`) and `ports/repositories.py`.
3. Implement `adapters/db/` (`models.py`, `uow.py`, `repositories.py`, `seed.py`) and Alembic `0001_initial_orders_schema.py`.
4. Implement `application/` use cases (`entitlement_use_case.py`, `spend_use_case.py`, `catalog_use_case.py`, `history_use_case.py`).
5. Implement `settings.py`, `bootstrap.py`, `api/` (`schemas.py`, `router.py`, `health_router.py`), and `main.py`.
6. Run `test-runner` (up to 3 rounds), ensure `>=80%` coverage on `orders_payments.domain` and `orders_payments.application`, plus `ruff`, `mypy --strict`, and `import-linter`.

---

## 4. Resolved Decisions

### Q1 — Expand `1.5a.folders` for `libs/shared` ID prefixes & `uv.lock` — **RESOLVED (`D-039`, Option A)**
- Expanded `1.5a.folders` in `docs/build/dag.json` to `["services/orders-payments/", "libs/shared/", "pyproject.toml", "uv.lock"]`.
- Will add `"grt_"`, `"ldg_"`, `"obx_"`, `"dsc_"`, `"whj_"` to `libs/shared/src/shared/ids.py` `ALLOWED_PREFIXES` (with `test_ids.py` tests).

---

## 5. Deliberately Not Done in `1.5a`
- **Hold lifecycle (`POST /v1/holds`, `/heartbeat`, `/commit`, `/release`, 10m orphan worker, `credits.released` outbox)** — deferred to `1.5b`.
- **Razorpay payments (`POST /v1/payments/start`, `POST /v1/webhooks/razorpay`, `RazorpayAdapter`, `FakeRazorpayAdapter`, `webhook_jobs` retry worker, `payment.confirmed` outbox)** — deferred to `1.6a`.
- **Manual UPI claims, 72h approval tokens, `/v1/admin/*` endpoints (refunds, reversals, credit adjustments, config PATCH, metrics), expiry workers, `worker/anonymize.py`, `Dockerfile`, and `docker-compose.yml` wiring** — deferred to `1.6b`.
- **Active discount rules/stacking/promos** — deferred post-v1 per `D-021` (`DiscountEngine` is a no-op extension point in v1).
