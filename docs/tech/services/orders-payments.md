# Orders, Payments & Credits Service (`orders-payments`)
Status: READY

---

## 1. Purpose, and What Is Explicitly Out of Scope

### Purpose
`orders-payments` is the **sole authoritative financial, pricing, catalog, discount, credit-wallet, and payment-verification microservice** across the Shubhmanglam platform (`REQ-PAY-001`, `D-001`, `D-003`). It acts as a strict black box to `conversation-brain` and all future callers: no other service may compute prices, apply discounts, read/mutate credit balances directly, or select payment providers.

Core responsibilities in v1:
- **Unified Product Catalog & Pricing:** Single source of truth for real-money credit packs and credit-priced billable actions (`initial_overview`, `deep_question`, `post_confirm_edit`, `profile_unlock`, `profile_unlock_and_reading`, config-extensible for post-v1 reports).
- **Configurable Discount Engine (Extension Point — Active Strategies Deferred Post-v1, `D-021`):** Preserves the `discount_rules` schema and `DiscountEngine` no-op extension point returning `discount = 0` (`applied_discounts = []`) in v1, keeping immutable discount snapshot fields on every order so active promo/stacking/first-time strategies can be plugged in post-v1 with zero schema or API changes.
- **Universal Credit Wallet & Immutable Append-Only Ledger:** One wallet per canonical `user_id` (`usr_*`), lazy welcome-credit initialization on first access, expiry-ready FIFO lot consumption (non-expiring default in v1), 1 free post-confirmation birth edit per user, one-time credit unlocks for additional family profiles, and a clean entitlement pipeline hook for future time-based daily passes.
- **Idempotent Single-Active-Hold Lifecycle:** Mandatory `X-Idempotency-Key` on all credit mutations; single active hold per user (`Hold Already Active`); `Reserve → Heartbeat (60s cadence, 15m hard ceiling) → Commit / Release`; 10-minute orphan auto-release safety net; atomic `(profile_unlock + reading)` holds.
- **Payment-Mode Agnostic Checkout & Verification:** Clickable Razorpay payment links (30-minute reuse window) + HMAC-verified idempotent Razorpay webhooks with durable retry on credit-grant failure; Manual UPI deep links + unique-UTR claims with 72-hour auto-expiry and 72-hour signed approval links; Razorpay→Manual auto-fallback toggle (default `OFF`).
- **Dual Order Tracking & Admin-Ready Operations:** Real-money `PaymentOrder` and credit-spent `ServiceOrder` lifecycles, customer balance/history, operator refunds/adjustments with mandatory reason + audit trail, and operational metrics — running standalone without an Admin UI (`D-009`).

### Explicitly Out of Scope (v1)
- **Conversation flow, probing, persona, safety/crisis detection, or direct user messaging** — owned by `conversation-brain` (`orders-payments` signals `conversation-brain` only).
- **WhatsApp message formatting, buttons, or 24-hour window checks** — owned by `messaging-gateway`.
- **Payment QR image generation/sending, inbound payment screenshots, or OCR / automated bank-statement UTR matching** — excluded from v1 (`REQ-PAY-015`, `REQ-PAY-017`).
- **Birth charts, Kundli visuals, or media binary storage** — owned by `astrology-kundli` and `media-storage`.
- **Time-based daily/unlimited passes (active execution)** and **active discount strategies (stacking, first-time lock, promo rules; `D-021`)** — post-v1 (entitlement pipeline and `DiscountEngine` no-op extension points only).
- **Auto-renewing recurring subscriptions, live consultation bookings, downloadable reports, abandoned-payment nudges, and Admin UI screens** — post-v1.

---

## 2. Requirements Covered

Covers **`REQ-PAY-001` through `REQ-PAY-028`** from [inventory.md](../inventory.md) and [11-orders-payments-and-credits-service.md](../../../prds/11-orders-payments-and-credits-service.md):

| Requirement IDs | Scope Summary |
| :--- | :--- |
| `REQ-PAY-001`–`003` | Sole financial authority; channel/payment-mode-agnostic sync REST with Controller/Caller/Worker layering; standalone defaults + pluggable alert sink + admin-ready APIs |
| `REQ-PAY-004`–`005` | Unified catalog (credit packs + billable actions, config-extensible); live price updates never mutate active quotes or completed orders |
| `REQ-PAY-006`–`011` | Universal wallet + immutable append-only ledger; expiry-ready FIFO lot consumption (non-expiring v1); pass-ready entitlement pipeline; lazy welcome credits (1 overview equiv); 1 free post-confirm birth edit; atomic `(profile_unlock + reading)` hold on first family-profile reading |
| `REQ-PAY-012`–`014` | Discount engine extension point (`discount_rules` table + `DiscountEngine` no-op returning `discount = 0` in v1; active stacking/promo strategies deferred post-v1 per `D-021`); immutable discount snapshot on order |
| `REQ-PAY-015`–`019` | Razorpay payment links (30m reuse) + idempotent webhooks w/ failed-credit retry + ops alert; Manual UPI deep links + unique-UTR claims (72h expiry & approval link; cross-user duplicate → `Duplicate Claim / UTR` + alert); Razorpay→Manual fallback toggle (default OFF); atomic credit grant + `payment.confirmed` signal strictly to `conversation-brain` |
| `REQ-PAY-020`–`024` | Mandatory `idempotency_key` on all credit mutations; Single Active Hold Protection (`Hold Already Active`); `Reserve → Heartbeat → Commit / Release` + 10m orphan auto-release; `credits.released` signal (`hold_id`, `release_reason`, `event_id`) to `conversation-brain` only; admin refunds/adjustments with mandatory reason |
| `REQ-PAY-025`–`028` | Dual order lifecycles (real-money & credit-spent), customer balance/history & admin reporting, 8-status vocabulary, anonymized financial ledger retention on manual user deletion |

---

## 3. Stack & Approved Decisions

Follows [00-baseline.md](../00-baseline.md) with **zero exceptions**:

| Layer | Choice | Decision |
| :--- | :--- | :---: |
| Runtime & Packaging | Python `3.13.x`, `uv` workspace, FastAPI `>=0.168,<0.169`, Uvicorn, Pydantic `>=2.14,<2.15`, `httpx >=0.28` | `D-001`, `D-002` |
| Database & Migrations | PostgreSQL 18 (`postgres:18-alpine`), isolated logical DB `db_orders`, SQLAlchemy `>=2.1,<2.2` async + `asyncpg` + Alembic `>=1.20` | `D-003` |
| Ephemeral / Locks | PostgreSQL row locks (`SELECT ... FOR UPDATE`) & `FOR UPDATE SKIP LOCKED` job polling (no Redis in v1) | `D-004`, `D-015` |
| API & Envelope | Sync REST JSON `/v1/...`, OpenAPI 3.1, uniform `ApiResponse` envelope, exact 8-status vocabulary, additive-only DTOs (`extra="ignore"`) | `D-006`, `D-008` |
| Auth & Crypto | Shared `X-Internal-Api-Key` + `X-Caller-Service`, `X-Admin-Api-Key` + `X-Operator-Id`, HMAC-SHA256 for Razorpay webhooks & 72h approval tokens | `D-007` |
| Data Conventions | Prefixed UUIDv7 IDs (`ord_`, `srv_`, `hld_`, `clm_`, `evt_`, `trc_`, `grt_`, `ldg_`, `obx_`), UTC `TIMESTAMPTZ` + `Asia/Kolkata` IST reporting, structured money `{"amount_minor": int, "currency": "INR"}` (paise), integer `credits`, cursor pagination | `D-008` |
| Runtime Config & Alerts | `service_config` table (30s in-memory cache invalidated on `PATCH /v1/admin/config`), `PaymentGatewayAdapter` Protocol (real Razorpay default + fake for tests), `StdoutJsonAlertSink` + optional `WebhookAlertSink` | `D-009` |
| Observability & Quality | `structlog` JSON logs, `/healthz`, `/readyz`, `/v1/admin/metrics`, `pytest`/`pytest-asyncio` (≥80% coverage on `domain/` & `application/`), `ruff`, `mypy --strict`, `import-linter` | `D-010`, `D-012` |
| Architecture & Orchestration | Hexagonal Controller/Caller/Worker layering; single-active-hold + 10m orphan release + 15m hold ceiling; durable Postgres outbox for Brain callbacks & webhook retries | `D-011`, `D-014`, `D-015` |

---

## 3a. Internal Architecture

Follows [01-code-architecture.md](../01-code-architecture.md) strictly (`D-011`, `D-012`).

### Module & Folder Tree
```text
services/orders-payments/
├── Dockerfile
├── pyproject.toml
├── alembic.ini
├── alembic/
│   ├── env.py
│   └── versions/
├── src/orders_payments/
│   ├── main.py                              # FastAPI app factory, lifespan (starts worker), routers
│   ├── bootstrap.py                         # Composition root: wires settings, DB, adapters, use cases
│   ├── settings.py                          # pydantic-settings env vars + safe defaults
│   ├── api/                                 # CONTROLLER LAYER (HTTP only)
│   │   ├── router.py                        # /v1/entitlements, /v1/holds, /v1/credits, /v1/catalog, /v1/payments, /v1/manual-claims, /v1/users/...
│   │   ├── webhook_router.py                # /v1/webhooks/razorpay (raw body HMAC verification)
│   │   ├── admin_router.py                  # /v1/admin/manual-claims, /v1/admin/orders/{id}/refund, /v1/admin/service-orders/{id}/reverse, /v1/admin/credits/adjust, /v1/admin/config, /v1/admin/metrics
│   │   ├── health_router.py                 # /healthz, /readyz
│   │   └── schemas.py                       # Pydantic v2 DTOs (ConfigDict(extra="ignore"))
│   ├── application/                         # CALLER / USE CASE LAYER (orchestration & UoW)
│   │   ├── dto.py                           # Internal command/result dataclasses
│   │   ├── entitlement_use_case.py          # CheckEntitlementUseCase (lazy wallet + welcome grant + pass hook)
│   │   ├── hold_use_case.py                 # ReserveHold, HeartbeatHold, CommitHold, ReleaseHold, ReleaseOrphanHolds
│   │   ├── spend_use_case.py                # DirectSpendCreditsUseCase (post_confirm_edit, profile_unlock)
│   │   ├── catalog_use_case.py              # GetPersonalizedOffersUseCase
│   │   ├── payment_use_case.py              # StartPaymentFlowUseCase (Razorpay 30m reuse / Manual UPI)
│   │   ├── webhook_use_case.py              # IngestRazorpayWebhookUseCase, ProcessWebhookJobUseCase
│   │   ├── manual_claim_use_case.py         # SubmitManualClaim, ApproveManualClaim, RejectManualClaim, ExpireStaleClaimsAndOrders
│   │   ├── admin_use_case.py                # AdjustCreditsUseCase, RefundPaymentOrderUseCase, ReverseServiceOrderUseCase, GetMetricsUseCase, ConfigUseCase
│   │   ├── expiry_use_case.py               # ExpireCreditLotsUseCase (daily 00:15 IST expired-lot sweep)
│   │   ├── history_use_case.py              # GetUserBalanceHistoryUseCase
│   │   ├── outbox_use_case.py               # DispatchOutboxBatchUseCase
│   │   └── anonymize_use_case.py            # AnonymizeUserFinancialsUseCase (manual v1 CLI invocation)
│   ├── domain/                              # PURE DOMAIN LAYER (zero I/O, zero FastAPI/SQLAlchemy)
│   │   ├── entities.py                      # Wallet, CreditLot, CreditHold, PaymentOrder, ManualClaim, ServiceOrder, CatalogItem, DiscountRule
│   │   ├── state_machine.py                 # Explicit enums & allowed transitions (Hold, PaymentOrder, ManualClaim, ServiceOrder)
│   │   ├── discount_engine.py               # No-op extension point in v1 (returns discount=0; active strategies deferred post-v1 per D-021)
│   │   ├── entitlement_pipeline.py          # Ordered check: [PassEligibilityStep (v1 no-op stub), WalletBalanceStep]
│   │   ├── ledger_rules.py                  # FIFO expiry-aware lot consumption, single-active-hold & ceiling checks
│   │   ├── upi_link.py                      # Pure UPI deep-link builder (`upi://pay?...`) & UTR format validator
│   │   ├── approval_token.py                # Pure HMAC-SHA256 72h approval token sign/verify helper
│   │   └── errors.py                        # Subclasses of shared.DomainError mapping to 8 PRD domain statuses
│   ├── ports/                               # INTERFACES (Python Protocols)
│   │   ├── repositories.py                  # UoW + WalletRepo, CatalogRepo, DiscountRepo, HoldRepo, OrderRepo, ClaimRepo, IdempotencyRepo, OutboxRepo, WebhookJobRepo
│   │   ├── clients.py                       # ConversationBrainCallbackClient Protocol
│   │   └── providers.py                     # PaymentGatewayAdapter Protocol
│   ├── adapters/                            # CONCRETE INFRASTRUCTURE
│   │   ├── db/
│   │   │   ├── models.py                    # SQLAlchemy 2.1 ORM models for db_orders
│   │   │   ├── repositories.py              # Async Postgres repository implementations
│   │   │   ├── uow.py                       # SqlAlchemyUnitOfWork
│   │   │   └── seed.py                      # Safe default catalog, action costs, & service_config seeder
│   │   ├── clients/
│   │   │   └── brain_callback_client.py     # httpx client calling conversation-brain /v1/callbacks/*
│   │   └── providers/
│   │       ├── razorpay_adapter.py          # Real Razorpay Payment Links API + HMAC webhook verifier
│   │       └── fake_razorpay_adapter.py     # Deterministic fake adapter for pytest & RAZORPAY_MODE=fake
│   └── worker/                              # WORKER LAYER (in-process async loops)
│       ├── runner.py                        # Starts/stops periodic tasks on FastAPI lifespan
│       ├── tasks.py                         # Thin task wrappers calling application/ use cases
│       └── anonymize.py                     # CLI entrypoint for manual v1 user financial anonymization
└── tests/
    ├── unit/                                # Pure domain/ & application/ tests with fake ports
    ├── contract/                            # OpenAPI schema, envelope, & 8-status contract tests
    └── integration/                         # Tests against real Postgres 18 (concurrency, locks, outbox)
```

### Key Interfaces (`ports/`)
- **`PaymentGatewayAdapter`** (`ports/providers.py`):
  - `async def create_payment_link(self, *, order_id: str, reference_code: str, amount_minor: int, currency: str, description: str, expire_at: datetime, user_id: str, notes: dict[str, str]) -> PaymentLinkResult` *(must pass `notes={"order_id": order_id, "reference_code": reference_code}` to Razorpay)*
  - `def verify_webhook_signature(self, *, raw_body: bytes, signature: str) -> bool`
  - Implementations: `RazorpayAdapter` (real default in Docker, `RAZORPAY_MODE=real`) and `FakeRazorpayAdapter` (`pytest` & `RAZORPAY_MODE=fake`).
- **`ConversationBrainCallbackClient`** (`ports/clients.py`):
  - `async def send_payment_confirmed(self, envelope: SignalEnvelope) -> None`
  - `async def send_credits_released(self, envelope: SignalEnvelope) -> None`
- **`EntitlementStep`** (`domain/entitlement_pipeline.py`):
  - Ordered strategy protocol `evaluate(ctx) -> EntitlementDecision`. In v1, `[DailyPassStubStep (always pass-through), WalletBalanceStep]`, enabling future daily passes with automatic wallet fallback without changing callers (`REQ-PAY-008`).

---

## 3b. Orchestration

Follows [02-orchestration.md](../02-orchestration.md) (`D-013`, `D-014`, `D-015`) and [flows.md](../contracts/flows.md).

### Flows Coordinated or Joined
1. **Reading / Action Billing Flow (Joined — coordinated by `conversation-brain`):**
   - `conversation-brain` calls `POST /v1/entitlements/check` (after probing completes; lazily initializes wallet + welcome credits).
   - After user confirms precautionary notice (for new paid genres), Brain calls `POST /v1/holds` (`X-Idempotency-Key` required).
   - While generating chart/LLM/TTS, Brain calls `POST /v1/holds/{hold_id}/heartbeat` every `60s` (hard ceiling `15m = 900s` from `created_at`).
   - On Part 1 `Accepted` or optimistic `Uncertain`: Brain calls `POST /v1/holds/{hold_id}/commit`.
   - On pre-send failure / `Window Closed` / safety turn: Brain calls `POST /v1/holds/{hold_id}/release`.
2. **Orphan Hold Auto-Release Flow (Coordinated by `orders-payments` `worker/`):**
   - Every `30s`, worker sweeps `ACTIVE` holds where `last_heartbeat_at < now() - orphan_timeout (10m)` OR `expires_at <= now()` (15m hard ceiling).
   - Atomically transitions hold → `EXPIRED_RELEASED`, releases held credits to wallet, appends `RELEASE` ledger entry, transitions `ServiceOrder` → `RELEASED`, and inserts a `credits.released` (`release_reason="timeout_auto_release"`) row into `callback_outbox`.
3. **Razorpay Checkout & Webhook Flow (Coordinated by `orders-payments`):**
   - `POST /v1/payments/start` creates or reuses (30m window) a Razorpay payment link.
   - `POST /v1/webhooks/razorpay` verifies HMAC-SHA256, persists raw event into `webhook_jobs` atomically, and returns HTTP `200` immediately (or processes inline if fast and falls back to worker retry on transient failure).
   - `ProcessWebhookJobUseCase` atomically grants credits once, records ledger + `PaymentOrder` → `PAID`, and enqueues `payment.confirmed` in `callback_outbox`.
4. **Manual UPI Claim & 72h Expiry Flow (Coordinated by `orders-payments`):**
   - `POST /v1/manual-claims` validates unique UTR across all non-rejected claims, sets `PaymentOrder` → `PENDING_VERIFICATION`, creates `ManualPaymentClaim` (`expires_at = now() + 72h`), signs a 72h approval token, and emits an ops alert via `AlertSink`.
   - Operator approves/rejects via `/v1/admin/manual-claims/{claim_id}/approve|reject` (using `X-Admin-Api-Key` + `X-Operator-Id` OR valid 72h signed approval token). Approval atomically grants credits and enqueues `payment.confirmed` in `callback_outbox`.
   - Every `5m`, worker expires stale `PENDING_VERIFICATION` claims past `expires_at` (`72h`) **and** sweeps stale `AWAITING_PAYMENT` `payment_orders` (`link_expires_at <= now()` for Razorpay; `created_at + 72h <= now()` for Manual UPI) → `EXPIRED`.
5. **Daily Credit Lot Expiry Sweep (Coordinated by `orders-payments` `worker/`):**
   - Daily at `00:15 IST`, `ExpireCreditLotsUseCase` sweeps `credit_grants` where `expires_at <= now() AND remaining_credits > 0`, locks each affected `user_wallets FOR UPDATE`, zeroes `remaining_credits`, decrements `available_credits`, and appends an `EXPIRY` ledger entry.

### State Owned
- Wallets, credit lots, immutable ledger, active/historical credit holds, catalog items, discount rules, payment orders, manual UPI claims, service orders, idempotency records, webhook jobs, callback outbox, unlocked family profiles, and `service_config`.

### Time Budgets & Compensation
- **Synchronous REST endpoints (internal):** target `< 150ms` p95 (`Reserve Hold` worst-case budget `3s`; `Commit`/`Release` `< 2s`).
- **Razorpay API call (`POST /v1/payments/start`):** `10s` HTTP timeout, max `1` retry on transient connection error; if still unavailable and `razorpay_to_manual_fallback` is `false` (default), returns `503` (`Payment Provider Unavailable`) + ops alert.
- **Hold ceiling & orphan safety net (`D-014`):** `10m` (`600s`) without heartbeat → auto-release; `15m` (`900s`) absolute ceiling from `created_at` → auto-release even if heartbeated.
- **Outbox & Webhook retry (`D-015`):** `5s` worker poll, exponential backoff (`5s, 15s, 45s, 2m, 5m, 15m, 30m` capped at `30m`), emitting an ops alert after 3 consecutive failures; never drops a paid webhook or callback.

---

## 4. Data (`db_orders`)

Owned exclusively by `orders-payments` (`D-003`, [ownership.md](../contracts/ownership.md)). All timestamps are `TIMESTAMPTZ` (UTC). All money amounts are integer minor units (`BIGINT`, paise) + `currency` (`CHAR(3)`, default `'INR'`). All credit counts are `INTEGER`. Migrations managed via Alembic in `services/orders-payments/alembic/versions/`.

### Tables

1. **`catalog_items`**
   - `id` `VARCHAR(64)` PK (`pack_1_question`, `pack_3_questions`, `pack_10_questions`, `initial_overview`, `deep_question`, `post_confirm_edit`, `profile_unlock`, `profile_unlock_and_reading`)
   - `item_kind` `VARCHAR(16)` NOT NULL (`credit_pack` | `billable_action`)
   - `display_name` `VARCHAR(120)` NOT NULL, `description` `TEXT` NULL, `badge` `VARCHAR(48)` NULL, `display_order` `INTEGER` NOT NULL DEFAULT 0, `is_active` `BOOLEAN` NOT NULL DEFAULT TRUE
   - `price_minor` `BIGINT` NULL (`CHECK >= 0`), `mrp_minor` `BIGINT` NULL, `currency` `CHAR(3)` NOT NULL DEFAULT `'INR'`
   - `credits_amount` `INTEGER` NOT NULL (`CHECK >= 0`), `default_expiry_days` `INTEGER` NULL
   - `metadata_json` `JSONB` NOT NULL DEFAULT `'{}'`, `created_at`, `updated_at` `TIMESTAMPTZ` NOT NULL
   - Index: `(item_kind, is_active, display_order)`

2. **`discount_rules`** *(Schema retained for post-v1 extensibility; active discount evaluation is deferred post-v1 per `D-021`, with `DiscountEngine` acting as a no-op returning `discount = 0`)*
   - `id` `VARCHAR(40)` PK (`dsc_<uuidv7>`), `code` `VARCHAR(48)` UNIQUE NULL, `name` `VARCHAR(120)` NOT NULL
   - `rule_type` `VARCHAR(24)` NOT NULL (`time_based` | `first_time_buyer` | `returning_buyer` | `promo_code` | `pass_holder`)
   - `applies_to_kind` `VARCHAR(16)` NOT NULL (`credit_pack` | `billable_action`), `target_item_ids` `JSONB` NULL
   - `discount_mode` `VARCHAR(16)` NOT NULL (`percentage` | `flat_minor` | `flat_credits`), `discount_value` `INTEGER` NOT NULL (`CHECK > 0`)
   - `is_stackable` `BOOLEAN` NOT NULL DEFAULT FALSE, `allow_stack_with_exclusive` `BOOLEAN` NOT NULL DEFAULT FALSE, `priority` `INTEGER` NOT NULL DEFAULT 100
   - `min_floor_minor` `BIGINT` NOT NULL DEFAULT 0, `min_floor_credits` `INTEGER` NOT NULL DEFAULT 1 (`CHECK (applies_to_kind != 'billable_action' OR min_floor_credits >= 1)`)
   - `starts_at`, `ends_at` `TIMESTAMPTZ` NULL, `is_active` `BOOLEAN` NOT NULL DEFAULT TRUE, `created_at`, `updated_at` `TIMESTAMPTZ` NOT NULL
   - Indexes: `(is_active, applies_to_kind, starts_at, ends_at)`, `UNIQUE (code) WHERE code IS NOT NULL`

3. **`user_wallets`**
   - `user_id` `VARCHAR(48)` PK (`usr_<uuidv7>`)
   - `available_credits` `INTEGER` NOT NULL DEFAULT 0 (`CHECK >= 0`), `held_credits` `INTEGER` NOT NULL DEFAULT 0 (`CHECK >= 0`)
   - `welcome_granted` `BOOLEAN` NOT NULL DEFAULT FALSE, `free_edits_used` `INTEGER` NOT NULL DEFAULT 0 (`CHECK >= 0`), `paid_orders_count` `INTEGER` NOT NULL DEFAULT 0 (`CHECK >= 0`)
   - `locked_first_time_discount_id` `VARCHAR(40)` NULL FK → `discount_rules(id)`, `is_anonymized` `BOOLEAN` NOT NULL DEFAULT FALSE
   - `created_at`, `updated_at` `TIMESTAMPTZ` NOT NULL

4. **`unlocked_profiles`**
   - `user_id` `VARCHAR(48)` NOT NULL FK → `user_wallets(user_id)`, `profile_id` `VARCHAR(64)` NOT NULL, `service_order_id` `VARCHAR(48)` NOT NULL FK → `service_orders(id)`, `unlocked_at` `TIMESTAMPTZ` NOT NULL
   - PK: `(user_id, profile_id)`

5. **`credit_grants`** *(Expiry-ready FIFO lots; `REQ-PAY-007`)*
   - `id` `VARCHAR(48)` PK (`grt_<uuidv7>`), `user_id` `VARCHAR(48)` NOT NULL FK → `user_wallets(user_id)`
   - `source_type` `VARCHAR(24)` NOT NULL (`welcome` | `purchase` | `admin_bonus` | `admin_refund`), `source_ref_id` `VARCHAR(64)` NULL
   - `initial_credits` `INTEGER` NOT NULL (`CHECK > 0`), `remaining_credits` `INTEGER` NOT NULL (`CHECK >= 0 AND <= initial_credits`)
   - `expires_at` `TIMESTAMPTZ` NULL, `created_at` `TIMESTAMPTZ` NOT NULL
   - Index: `(user_id, expires_at NULLS LAST, created_at) WHERE remaining_credits > 0`

6. **`credit_holds`** *(Single Active Hold Protection; `REQ-PAY-021`, `D-014`)*
   - `id` `VARCHAR(48)` PK (`hld_<uuidv7>`), `user_id` `VARCHAR(48)` NOT NULL FK → `user_wallets(user_id)`, `service_order_id` `VARCHAR(48)` NOT NULL UNIQUE
   - `action_type` `VARCHAR(48)` NOT NULL, `profile_id` `VARCHAR(64)` NULL, `turn_id` `VARCHAR(48)` NULL
   - `credits_held` `INTEGER` NOT NULL (`CHECK > 0`), `lot_allocations_json` `JSONB` NOT NULL
   - `status` `VARCHAR(24)` NOT NULL (`ACTIVE` | `COMMITTED` | `RELEASED` | `EXPIRED_RELEASED`), `release_reason` `VARCHAR(32)` NULL
   - `last_heartbeat_at` `TIMESTAMPTZ` NOT NULL, `expires_at` `TIMESTAMPTZ` NOT NULL (`created_at + 15m`), `created_at`, `updated_at`, `closed_at` `TIMESTAMPTZ`
   - Constraints & Indexes: `CREATE UNIQUE INDEX uq_credit_holds_single_active ON credit_holds (user_id) WHERE status = 'ACTIVE';`, `(status, last_heartbeat_at, expires_at) WHERE status = 'ACTIVE'`

7. **`service_orders`** (`REQ-PAY-025`)
   - `id` `VARCHAR(48)` PK (`srv_<uuidv7>`), `user_id` `VARCHAR(48)` NOT NULL FK, `hold_id` `VARCHAR(48)` NULL FK
   - `action_type` `VARCHAR(48)` NOT NULL, `profile_id` `VARCHAR(64)` NULL, `turn_id` `VARCHAR(48)` NULL
   - `status` `VARCHAR(24)` NOT NULL (`HELD` | `PREPARING` | `DELIVERED` | `RELEASED` | `REVERSED`)
   - `original_credits`, `discount_credits`, `final_credits` `INTEGER` NOT NULL, `applied_discounts_json` `JSONB` NOT NULL DEFAULT `'[]'`, `reversal_reason` `TEXT` NULL, `created_at`, `updated_at` `TIMESTAMPTZ` NOT NULL
   - Index: `(user_id, created_at DESC)`

8. **`payment_orders`** (`REQ-PAY-025`)
   - `id` `VARCHAR(48)` PK (`ord_<uuidv7>`), `reference_code` `VARCHAR(24)` UNIQUE NOT NULL, `user_id` `VARCHAR(48)` NOT NULL FK, `channel` `VARCHAR(24)` NOT NULL DEFAULT `'whatsapp'`
   - `pack_id` `VARCHAR(64)` NOT NULL FK → `catalog_items(id)`, `credits_to_grant` `INTEGER` NOT NULL (`CHECK > 0`)
   - `original_amount_minor`, `discount_amount_minor`, `final_amount_minor` `BIGINT` NOT NULL (`CHECK >= 0`), `currency` `CHAR(3)` NOT NULL DEFAULT `'INR'`, `applied_discounts_json` `JSONB` NOT NULL DEFAULT `'[]'`
   - `payment_mode` `VARCHAR(24)` NOT NULL (`razorpay` | `manual_upi`), `status` `VARCHAR(24)` NOT NULL (`CREATED` | `AWAITING_PAYMENT` | `PENDING_VERIFICATION` | `PAID` | `REJECTED` | `EXPIRED` | `REFUNDED`)
   - `provider_link_id` `VARCHAR(128)` NULL, `provider_payment_id` `VARCHAR(128)` UNIQUE NULL, `payment_url` `TEXT` NULL, `link_expires_at` `TIMESTAMPTZ` NULL
   - `verification_source` `VARCHAR(32)` NULL (`automatic_gateway` | `manual_admin`), `verified_by` `VARCHAR(64)` NULL, `refund_note` `TEXT` NULL, `created_at`, `updated_at`, `paid_at` `TIMESTAMPTZ`
   - Indexes: `(user_id, pack_id, payment_mode, status, link_expires_at DESC)`, `(user_id, created_at DESC)`

9. **`manual_payment_claims`** (`REQ-PAY-017`)
   - `id` `VARCHAR(48)` PK (`clm_<uuidv7>`), `order_id` `VARCHAR(48)` NOT NULL FK, `user_id` `VARCHAR(48)` NOT NULL FK
   - `utr_normalized` `VARCHAR(64)` NOT NULL, `status` `VARCHAR(24)` NOT NULL (`PENDING_VERIFICATION` | `APPROVED` | `REJECTED` | `EXPIRED`)
   - `operator_id` `VARCHAR(64)` NULL, `operator_note` `TEXT` NULL, `expires_at` `TIMESTAMPTZ` NOT NULL (`created_at + 72h`), `created_at`, `updated_at`, `decided_at` `TIMESTAMPTZ`
   - Constraints & Indexes:
     - `CREATE UNIQUE INDEX uq_manual_claims_active_utr ON manual_payment_claims (utr_normalized) WHERE status IN ('PENDING_VERIFICATION', 'APPROVED');`
     - `CREATE UNIQUE INDEX uq_manual_claims_active_order ON manual_payment_claims (order_id) WHERE status IN ('PENDING_VERIFICATION', 'APPROVED');`
     - `(status, expires_at) WHERE status = 'PENDING_VERIFICATION'`

10. **`credit_ledger_entries`** *(Immutable append-only; `REQ-PAY-006`, `REQ-PAY-028`)*
    - `id` `VARCHAR(48)` PK (`ldg_<uuidv7>`), `user_id` `VARCHAR(48)` NOT NULL FK
    - `entry_type` `VARCHAR(24)` NOT NULL (`WELCOME_GRANT` | `PURCHASE_GRANT` | `ADMIN_ADJUSTMENT` | `HOLD` | `COMMIT` | `RELEASE` | `DIRECT_SPEND` | `REFUND_REVERSAL` | `EXPIRY`)
    - `credits_delta`, `held_delta`, `balance_available_after`, `balance_held_after` `INTEGER` NOT NULL
    - `hold_id`, `payment_order_id`, `service_order_id` `VARCHAR(48)` NULL, `actor` `VARCHAR(64)` NOT NULL, `reason` `TEXT` NOT NULL, `metadata_json` `JSONB` NOT NULL DEFAULT `'{}'`, `created_at` `TIMESTAMPTZ` NOT NULL
    - Index: `(user_id, id DESC)`

11. **`idempotency_records`**: PK `(operation, idempotency_key)`, `request_hash CHAR(64)`, `http_status INT`, `response_json JSONB`, `created_at`, `expires_at` (7 days). **Caching rule (`D-025`):** Cache `200 Success` responses **only** (never cache `4xx`/`5xx`); on matching `(operation, idempotency_key)` with a differing `request_hash`, return `400 Invalid Input`.
12. **`webhook_jobs`**: `id VARCHAR(48)` PK, `provider`, `provider_event_id UNIQUE`, `event_type`, `payload_json`, `status` (`PENDING` | `PROCESSING` | `COMPLETED` | `FAILED_RETRY` | `FAILED_PERMANENT` | `NEEDS_REVIEW`), `attempts`, `run_at`, `locked_until`, `last_error`, `created_at`, `updated_at`.
13. **`callback_outbox`**: `id VARCHAR(48)` PK, `event_id UNIQUE`, `event_type`, `target_endpoint`, `trace_id`, `turn_id`, `payload_json`, `status` (`PENDING` | `DELIVERED` | `FAILED_RETRY` | `FAILED_PERMANENT`), `attempts`, `run_at`, `locked_until`, `last_error`, `created_at`, `updated_at`.
14. **`service_config`**: `key VARCHAR(128)` PK, `value_json JSONB`, `updated_at`, `updated_by`.

### Retention & Anonymization (`REQ-PAY-028`, `F-023`, `D-025`)
- `credit_ledger_entries`, `payment_orders`, `service_orders`, `manual_payment_claims`: retained indefinitely for accounting integrity. On manual user deletion in v1, `worker/anonymize.py` (`AnonymizeUserFinancialsUseCase`) runs in a **single `UnitOfWork`**:
  1. Rejects if the user has any `ACTIVE` hold in `credit_holds` or `PENDING_VERIFICATION` claim in `manual_payment_claims` (unless invoked with `--force`).
  2. Computes `anon_id = "anon_" + sha256(f"{ANONYMIZATION_SALT}:{user_id}")[:16]`.
  3. Inserts a shadow `user_wallets` row for `anon_id` (`is_anonymized = TRUE`, copying balances/counters).
  4. Updates `user_id = anon_id` across all 7 child tables (`unlocked_profiles`, `credit_grants`, `credit_holds`, `service_orders`, `payment_orders`, `manual_payment_claims`, `credit_ledger_entries`).
  5. Deletes the original `user_wallets` row.
- `idempotency_records`: pruned after 7 days; completed `webhook_jobs`/`callback_outbox`: pruned after 30 days.

---

## 5. API Specification

Authoritative OpenAPI contract: [docs/tech/contracts/api/orders-payments.yaml](../contracts/api/orders-payments.yaml).

### Common Envelope & HTTP Status Mapping (`D-006`, `D-008`)
- `Success` → `200`, `Invalid Input` → `400`/`422`, Auth failure → `401`/`403`, `Hold Expired / Not Found` → `404`, `Insufficient Credits` / `Hold Already Active` / `Duplicate Claim / UTR` → `409`, `Payment Provider Unavailable` / `Service Disabled` → `503`.

### Endpoints

| Method & Path | Auth | Key Request Fields / Headers | Success `data` Payload | Domain Errors |
| :--- | :--- | :--- | :--- | :--- |
| `POST /v1/entitlements/check` | Internal | `user_id`, `action_type`, `profile_id?` *(required non-empty for `profile_unlock` & `profile_unlock_and_reading`)* | `eligible`, `credits_required`, `available_credits`, `held_credits`, `shortfall_credits`, `resolved_action_type`, `is_free_allowance`, `welcome_just_granted`, `profile_already_unlocked` | `Invalid Input`, `Service Disabled` |
| `POST /v1/holds` | Internal + **`X-Idempotency-Key`** | `user_id`, `action_type`, `profile_id?`, `turn_id?` | `hold_id`, `service_order_id`, `credits_held`, `available_credits`, `held_credits`, `expires_at`, `orphan_timeout_sec` | `Insufficient Credits`, `Hold Already Active`, `Invalid Input`, `Service Disabled` |
| `POST /v1/holds/{hold_id}/heartbeat` | Internal | Path: `hold_id` | `hold_id`, `status: "ACTIVE"`, `last_heartbeat_at`, `expires_at`, `remaining_ceiling_sec` | `Hold Expired / Not Found`, `Service Disabled` |
| `POST /v1/holds/{hold_id}/commit` | Internal + **`X-Idempotency-Key`** *(remains enabled when `service_enabled=false`)* | Path: `hold_id` | `hold_id`, `service_order_id`, `status: "COMMITTED"`, `credits_committed`, `available_credits`, `held_credits` | `Hold Expired / Not Found`, `Invalid Input` |
| `POST /v1/holds/{hold_id}/release` | Internal + **`X-Idempotency-Key`** *(remains enabled when `service_enabled=false`)* | Path: `hold_id`; Body: `reason?` *(mapped to `credits.released.payload.note`)* | `hold_id`, `service_order_id`, `status: "RELEASED"`, `credits_released`, `available_credits`, `held_credits` | `Hold Expired / Not Found`, `Invalid Input` |
| `POST /v1/credits/spend` | Internal + **`X-Idempotency-Key`** | `user_id`, `action_type` (`post_confirm_edit`, `profile_unlock`), `profile_id?` *(required non-empty for `profile_unlock`)* | `service_order_id`, `credits_spent`, `is_free_allowance`, `available_credits`, `held_credits` | `Insufficient Credits`, `Invalid Input`, `Service Disabled` |
| `GET /v1/catalog/offers` | Internal | Query: `user_id`, `promo_code?` | `packs: [...]`, `actions: [...]` | `Invalid Input`, `Service Disabled` |
| `POST /v1/payments/start` | Internal *(natural idempotency via 30m link reuse)* | `user_id`, `pack_id`, `channel`, `promo_code?` | `order_id`, `reference_code`, `payment_mode`, `payment_url`, `amount`, `original_amount`, `discount_amount`, `credits_to_grant`, `reused_existing_link`, `link_expires_at` | `Invalid Input`, `Payment Provider Unavailable`, `Service Disabled` |
| `POST /v1/manual-claims` | Internal *(natural idempotency via same-user pending UTR replay)* | `user_id`, `utr`, `order_id?` | `claim_id`, `order_id`, `status: "PENDING_VERIFICATION"`, `utr_normalized`, `expires_at`, `idempotent_replay` | `Duplicate Claim / UTR`, `Invalid Input`, `Service Disabled` |
| `GET /v1/users/{user_id}/balance-history` | Internal | Path: `user_id`; Query: `limit` (`1..100`, default `20`), `cursor?` | `wallet` *(virtual 0-balance wallet if unknown user)*, `items` *(ledger entries)*, `next_cursor`, `has_more` | `Invalid Input` |
| `POST /v1/webhooks/razorpay` | Public + `X-Razorpay-Signature` | Raw JSON body | `{"accepted": true}` | `401` Invalid signature |
| `POST /v1/admin/manual-claims/{claim_id}/approve` | Admin **OR** 72h `?token=` (`action="approve"`) | Body: `note?` | `claim_id`, `order_id`, `status: "APPROVED"`, `credits_granted`, `new_available_balance` | `Invalid Input`, `401/403` |
| `POST /v1/admin/manual-claims/{claim_id}/reject` | Admin **OR** 72h `?token=` (`action="reject"`) | Body: `note?` | `claim_id`, `order_id`, `status: "REJECTED"` | `Invalid Input`, `401/403` |
| `POST /v1/admin/orders/{order_id}/refund` | Admin + `X-Operator-Id` + **`X-Idempotency-Key`** | Path: `order_id`; Body: `reason` *(mandatory)* | `order_id`, `status: "REFUNDED"`, `credits_revoked`, `available_credits`, `ledger_entry_id` | `Invalid Input`, `404`, `409` *(ineligible: `>1h` or credits used)* |
| `POST /v1/admin/service-orders/{service_order_id}/reverse` | Admin + `X-Operator-Id` + **`X-Idempotency-Key`** | Path: `service_order_id`; Body: `reason` *(mandatory)*, `emit_released_signal?` (default `true`) | `service_order_id`, `status: "REVERSED"`, `credits_restored`, `available_credits`, `ledger_entry_id` | `Invalid Input`, `404`, `409` *(not `DELIVERED`)* |
| `POST /v1/admin/credits/adjust` | Admin + `X-Operator-Id` + **`X-Idempotency-Key`** | `user_id`, `credits_delta` (`!= 0`), `reason`, `reference_id?`, `emit_released_signal?` | `ledger_entry_id`, `available_credits`, `held_credits` | `Invalid Input`, `Insufficient Credits` (`409`) |
| `GET/PATCH /v1/admin/config`, `GET /v1/admin/metrics` | Admin + `X-Operator-Id` | Partial config / period query | Config / revenue & credit metrics | `Invalid Input`, `401/403` |
| `GET /healthz`, `GET /readyz` | Public | — | `{"status": "ok"}` | `503` if DB unreachable |

---

## 6. Operation Logic, Transactions & Idempotency

Every write operation runs inside a single `SqlAlchemyUnitOfWork` transaction (`D-012`). Wallet row locking always uses `SELECT ... FROM user_wallets WHERE user_id = :uid FOR UPDATE`.

1. **`CheckEntitlementUseCase`:** Always returns HTTP `200` (`Success`) for valid inputs (even when `eligible: false`). Requires non-empty `profile_id` for `profile_unlock` and `profile_unlock_and_reading` (`400 Invalid Input` otherwise). Lazily initializes `user_wallets` + `welcome_credits_amount` (`1` credit, `WELCOME_GRANT` ledger) on first access; checks `free_edits_used < 1` for `post_confirm_edit`; checks `unlocked_profiles` for `profile_unlock` / `profile_unlock_and_reading` (when already unlocked, sets `profile_already_unlocked=true` and resolves `profile_unlock_and_reading` → `resolved_action_type="deep_question"`, `credits_required` for `deep_question`); runs `[DailyPassStubStep, WalletBalanceStep]`, returning `shortfall_credits = max(0, credits_required - available_credits)`.
2. **`ReserveHoldUseCase`:** Replays `idempotency_records('reserve_hold', key)` if present (`400 Invalid Input` on `request_hash` mismatch; caches `200 Success` only); requires non-empty `profile_id` for `profile_unlock_and_reading` and rejects with `400 Invalid Input` if `profile_id` is already in `unlocked_profiles`; locks wallet (`FOR UPDATE`); enforces single active hold (`409 Hold Already Active`); allocates FIFO `credit_grants` (`expires_at ASC NULLS LAST, created_at ASC`); updates wallet + inserts `service_orders(HELD)`, `credit_holds(ACTIVE, expires_at=now+15m)`, `HOLD` ledger, and `idempotency_records` atomically.
3. **`HeartbeatHoldUseCase`:** Locks hold; rejects if not `ACTIVE` or `now() >= expires_at` (`404 Hold Expired / Not Found`); updates `last_heartbeat_at = now()` and `service_orders.status = 'PREPARING'`.
4. **`CommitHoldUseCase`:** Remains **enabled** even when `service_enabled=false`. Replays `idempotency_records('commit_hold', key)` (`400` on hash mismatch; caches `200` only); locks hold & wallet; transitions hold → `COMMITTED`, `wallet.held_credits -= N`, `service_orders` → `DELIVERED`; inserts `unlocked_profiles` if `profile_unlock_and_reading`; appends `COMMIT` ledger atomically.
5. **`ReleaseHoldUseCase` & `ReleaseOrphanHoldsUseCase`:** `ReleaseHoldUseCase` remains **enabled** even when `service_enabled=false`. Restores FIFO `credit_grants` from `lot_allocations_json`, returns credits to `available_credits`, sets hold → `RELEASED`/`EXPIRED_RELEASED`, `service_orders` → `RELEASED`, appends `RELEASE` ledger, and enqueues `credits.released` in `callback_outbox` atomically. For caller releases (`POST /v1/holds/{id}/release`), always emits `release_reason="caller_release"` and maps the request's free-form `reason` into `credits.released.payload.note`.
6. **`DirectSpendCreditsUseCase`:** Replays `idempotency_records('direct_spend', key)` (`400` on hash mismatch; caches `200` only); requires non-empty `profile_id` for `profile_unlock` (`400 Invalid Input` if missing). Handles free 1st post-confirm edit (`free_edits_used`), idempotent `profile_unlock` (if `profile_id` is already in `unlocked_profiles`, returns `200 Success` with `credits_spent: 0` and the existing `service_order_id` without debiting), or FIFO balance deduction + `DIRECT_SPEND` ledger.
7. **`StartPaymentFlowUseCase`:** Naturally idempotent via 30m reuse of an existing unexpired `AWAITING_PAYMENT` order/link for `(user_id, pack_id, payment_mode)`. Otherwise calls `DiscountEngine` (v1 no-op returning `discount = 0`, `applied_discounts = []` per `D-021`), creates `PaymentOrder`, calls `RazorpayAdapter.create_payment_link(..., notes={"order_id": order.id, "reference_code": order.reference_code})` (10s timeout; falls back to Manual UPI only if `razorpay_to_manual_fallback=True`) or formats `upi://pay?...` deep link with integer paise.
8. **`IngestRazorpayWebhookUseCase` & `ProcessWebhookJobUseCase`:** Verifies HMAC-SHA256; ignores unknown/unsubscribed event types with HTTP `200`; deduplicates via `webhook_jobs.provider_event_id`. Resolves order in strict precedence: `provider_link_id` → `reference_id` (matching `reference_code`) → `notes.order_id`. Locks **`payment_orders FOR UPDATE` first, then `user_wallets FOR UPDATE`** to prevent deadlocks and concurrent duplicate races. Enforces `D-021`: `EXPIRED → PAID` is **forbidden** in automated code — if the order is `EXPIRED` or the webhook amount mismatches `order.final_amount_minor`, does **NOT** grant credits, marks `webhook_jobs.status = 'NEEDS_REVIEW'` (terminal for automated worker / `FAILED_PERMANENT`), emits a `critical` ops alert (`webhook_needs_manual_review`) for manual admin verification against Razorpay, and returns HTTP `200`. For valid `AWAITING_PAYMENT` orders, atomically grants credits, updates `PaymentOrder` → `PAID` (`paid_at = now()`), appends `PURCHASE_GRANT` ledger, and enqueues `payment.confirmed` in `callback_outbox`; leaves job in `FAILED_RETRY` on transient failure so worker retries cleanly.
9. **`SubmitManualClaimUseCase` / `Approve` / `Reject`:** Normalizes UTR by stripping spaces and hyphens, uppercasing, and validating regex `^[A-Z0-9]{12,22}$` (`400 Invalid Input` if invalid). Enforces single active claim per order (`uq_manual_claims_active_order`) and per UTR (`uq_manual_claims_active_utr`). Same-user pending resubmit returns existing claim idempotently (`idempotent_replay=true`); cross-user or already-approved UTR raises `409 Duplicate Claim / UTR` + ops alert. When `order_id` is omitted (`null`), resolves the user's most recent `AWAITING_PAYMENT` `manual_upi` order within 72h (`400 Invalid Input` if none exists). Approval/rejection (via Admin key or 72h action-bound HMAC token `{claim_id, action, exp}`) locks `payment_orders FOR UPDATE` before `user_wallets FOR UPDATE`, records `operator_id` (`X-Operator-Id` or `"signed_link_operator"` for signed-link actions), atomically grants credits and enqueues `payment.confirmed` (`verification_source="manual_admin"`) on approve, or frees UTR in partial unique index on reject.
10. **`RefundPaymentOrderUseCase` (`D-020`):** Replays `idempotency_records('refund_payment_order', key)` (`200` only; `400` on hash mismatch). Locks `payment_orders FOR UPDATE` then `user_wallets FOR UPDATE` and the purchase `credit_grants` lot (`source_type='purchase', source_ref_id=order_id`). Enforces strict eligibility: ONLY allowed if `order.status == 'PAID'`, `now() - order.paid_at <= 3600s` (within last 1 hour), AND `grant.remaining_credits == grant.initial_credits` (0 credits used); rejects with `409` otherwise. Zeroes `grant.remaining_credits`, decrements `wallet.available_credits`, transitions `PaymentOrder` `PAID → REFUNDED` with `refund_note`, and appends `REFUND_REVERSAL` ledger entry.
11. **`ReverseServiceOrderUseCase` (`D-020`):** Replays `idempotency_records('reverse_service_order', key)`. Locks `service_orders FOR UPDATE` then `user_wallets FOR UPDATE`. Requires `service_orders.status == 'DELIVERED'` (`409` otherwise). Inserts a new `credit_grants` lot (`source_type='admin_refund'`, `source_ref_id=service_order_id`, `initial_credits=final_credits`), increments `available_credits`, transitions `ServiceOrder` `DELIVERED → REVERSED` with `reversal_reason`, appends `REFUND_REVERSAL` ledger entry, and if `emit_released_signal=true` (default), enqueues `credits.released` (`hold_id=service_order.hold_id` — nullable for direct spend — and `release_reason="admin_refund"`).
12. **`AdjustCreditsUseCase` (`D-020`):** Requires `X-Idempotency-Key` (`idempotency_records('adjust_credits', key)`). Locks `user_wallets FOR UPDATE`. For `credits_delta > 0`: inserts `credit_grants` (`source_type='admin_bonus'`), increments `available_credits`, appends `ADMIN_ADJUSTMENT` ledger. For `credits_delta < 0`: rejects with `409 Insufficient Credits` if `available_credits < abs(credits_delta)`; otherwise decrements `credit_grants` in FIFO order (`expires_at ASC NULLS LAST, created_at ASC`), decrements `available_credits`, and appends `ADMIN_ADJUSTMENT` ledger.
13. **`GetUserBalanceHistoryUseCase` & `ExpireCreditLotsUseCase`:** `GET /balance-history` returns a virtual 0-balance wallet (`available_credits=0, held_credits=0, welcome_granted=false`) for an unknown `user_id` without creating a wallet row, with `items` containing cursor-paginated `credit_ledger_entries` (`limit` `1..100`, default `20`). Daily `ExpireCreditLotsUseCase` (`00:15 IST`) zeroes expired `credit_grants` (`expires_at <= now() AND remaining_credits > 0`), decrements `available_credits`, and appends `EXPIRY` ledger entries.

---

## 7. State Machines

### 7.1 `CreditHold.status`
```mermaid
stateDiagram-v2
    [*] --> ACTIVE : Reserve Hold
    ACTIVE --> ACTIVE : Heartbeat (<= 15m ceiling)
    ACTIVE --> COMMITTED : Commit Hold
    ACTIVE --> RELEASED : Caller Release
    ACTIVE --> EXPIRED_RELEASED : 10m Orphan / 15m Ceiling Worker
    COMMITTED --> [*]
    RELEASED --> [*]
    EXPIRED_RELEASED --> [*]
```

### 7.2 `ServiceOrder.status`
```mermaid
stateDiagram-v2
    [*] --> HELD : Reserve Hold
    [*] --> DELIVERED : Direct Spend (edit / unlock)
    HELD --> PREPARING : First Heartbeat
    HELD --> DELIVERED : Commit Hold
    PREPARING --> DELIVERED : Commit Hold
    HELD --> RELEASED : Caller Release / Orphan Timeout
    PREPARING --> RELEASED : Caller Release / Orphan Timeout
    DELIVERED --> REVERSED : Admin Credit Reversal
```

### 7.3 `PaymentOrder.status`
```mermaid
stateDiagram-v2
    [*] --> CREATED : Start Payment
    CREATED --> AWAITING_PAYMENT : Link / UPI Generated
    CREATED --> EXPIRED : Provider Error (no fallback)
    AWAITING_PAYMENT --> PAID : Razorpay Webhook Verified
    AWAITING_PAYMENT --> PENDING_VERIFICATION : Manual Claim Submitted
    AWAITING_PAYMENT --> EXPIRED : Link Expired Unpaid
    PENDING_VERIFICATION --> PAID : Admin Approved
    PENDING_VERIFICATION --> REJECTED : Admin Rejected
    PENDING_VERIFICATION --> EXPIRED : 72h Claim Auto-Expiry
    PAID --> REFUNDED : Admin Refund Recorded
```

### 7.4 `ManualPaymentClaim.status`
```mermaid
stateDiagram-v2
    [*] --> PENDING_VERIFICATION : Submit Claim (Unique UTR)
    PENDING_VERIFICATION --> APPROVED : Operator Approve (<=72h)
    PENDING_VERIFICATION --> REJECTED : Operator Reject
    PENDING_VERIFICATION --> EXPIRED : 72h Expiry Worker
```

---

## 8. Events Published & Consumed

Authoritative contract: [docs/tech/contracts/events.md](../contracts/events.md).

### Events Published (Strictly to `conversation-brain` via `callback_outbox`)
1. **`payment.confirmed`** → `POST http://conversation-brain:8004/v1/callbacks/payment-confirmed`
   - Enqueued in the same DB transaction as the atomic credit grant (Razorpay webhook or Manual UPI approval).
   - Payload: `{order_id, user_id, pack_id, credits_granted, new_available_balance, verification_source ("automatic_gateway" | "manual_admin"), amount: {amount_minor, currency}}`.
2. **`credits.released`** → `POST http://conversation-brain:8004/v1/callbacks/credits-released`
   - Enqueued in the same DB transaction on `caller_release`, `timeout_auto_release`, or `admin_refund` (when `emit_released_signal=true`).
   - Payload: `{hold_id (nullable for non-hold reversals/refunds), user_id, credits_released, new_available_balance, release_reason, note}`.
3. **`ops.alert.emitted`** → Pluggable `AlertSink` (`StdoutJsonAlertSink` + optional `WebhookAlertSink`).
   - Categories: `duplicate_utr_cross_user`, `manual_claim_pending`, `razorpay_unavailable`, `razorpay_fallback_triggered`, `webhook_credit_retry_failed`, `webhook_needs_manual_review`, `outbox_callback_retry_failed`, `orphan_hold_auto_released`.

### Events Consumed
- **External Razorpay Webhooks** (`POST /v1/webhooks/razorpay`): `payment_link.paid`, `payment.captured`.

### Duplicate & Failure Handling
- **Duplicate Razorpay webhook:** Deduplicated by `webhook_jobs.provider_event_id` unique constraint AND `payment_orders.status == 'PAID'` guard → grants credits **at most once**, returns `200`.
- **Failed credit grant after webhook:** `webhook_jobs` stays `FAILED_RETRY`; worker retries every `5s` with exponential backoff (cap `30m`) + ops alert after 3 attempts.
- **Failed Brain callback (`4xx` vs `5xx`/timeout):** Permanent `4xx` (except `429`) transitions `callback_outbox` immediately to `FAILED_PERMANENT` + critical ops alert (never retries indefinitely); `429`/`5xx`/timeout stays `FAILED_RETRY` with exponential backoff (`5s` → `30m` cap) + ops alert after 3 attempts. `conversation-brain` deduplicates by `event_id`.

---

## 9. Dependencies, Timeouts, Retries & Fallbacks

| Dependency | Direction | Timeout | Retry Policy | Fallback When Down |
| :--- | :--- | :-: | :--- | :--- |
| PostgreSQL (`db_orders`) | Local DB | `5s` query / `5s` connect | None on write (caller retries with `X-Idempotency-Key`); worker retries jobs | `/readyz` returns `503`; API returns `503` |
| Razorpay API (`api.razorpay.com`) | Outbound | `10s` | `1` retry on connect/5xx (never on 4xx) | If `razorpay_to_manual_fallback=false` (default): return `503 Payment Provider Unavailable` + ops alert. If `true`: generate Manual UPI deep link + ops alert |
| `conversation-brain` (`/v1/callbacks/*`) | Outbound (Worker) | `10s` | Durable `callback_outbox` exponential backoff (`5s` → `30m` cap) | Credits remain accurately granted/released in `db_orders`; callback delivers automatically when Brain recovers |
| `AlertSink` webhook (optional) | Outbound | `3s` | Fire-and-forget (0 retries) | Always logged synchronously to `stdout` via `StdoutJsonAlertSink` |

---

## 10. Security & Privacy

- **Boundary Auth (`D-007`):**
  - Internal endpoints (`/v1/...`): validated via shared `libs/shared/auth.py` requiring `X-Internal-Api-Key` (constant-time compare) + `X-Caller-Service`.
  - Admin endpoints (`/v1/admin/...`): separate `X-Admin-Api-Key` + mandatory `X-Operator-Id` recorded on every config change, refund, adjustment, and claim decision.
  - 72h Manual Approval Links: HMAC-SHA256 signed payload `{claim_id, action, exp}` (`action` in `"approve"` | `"reject"`) using `APPROVAL_TOKEN_SECRET`, bound to `claim.expires_at`, single-use (rejected once claim leaves `PENDING_VERIFICATION`), and logged with `operator_id="signed_link_operator"`.
  - Razorpay Webhooks: `X-Razorpay-Signature` verified with `hmac.compare_digest` against raw bytes using `RAZORPAY_WEBHOOK_SECRET`.
- **Financial Integrity:**
  - Zero float arithmetic for money or percentage discounts (basis points + integer floor/half-up rounding in paise).
  - Append-only `credit_ledger_entries` (no updates/deletes in application code).
  - `SELECT ... FOR UPDATE` on `user_wallets` + partial unique indexes for single active hold and unique active UTR.
- **Privacy & PII (`F-023`, `REQ-PAY-028`):**
  - Stores only opaque `usr_*` IDs (no phone numbers, names, birth details, or chat text).
  - Never logs `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`, or `APPROVAL_TOKEN_SECRET`.
  - Manual user deletion runs `orders_payments.worker.anonymize` to replace `user_id` with salted `anon_<hash>` while preserving accounting ledger totals.

---

## 11. Performance Targets, Caching & Observability

- **Latency Targets (v1 scale ~10 users / 2–3 concurrent chats):**
  - `POST /v1/entitlements/check`, `POST /v1/holds`, `/heartbeat`, `/commit`, `/release`, `/credits/spend`: p95 `< 150ms`, p99 `< 500ms`.
  - `POST /v1/payments/start` (Razorpay cache hit / Manual UPI): p95 `< 150ms`; Razorpay cold create: p95 `< 2s`.
  - `POST /v1/webhooks/razorpay`: p95 `< 250ms`.
- **Caching (`D-009`):**
  - `service_config` cached in-process for `30s`, invalidated immediately on `PATCH /v1/admin/config`.
  - No balance or hold caching (always authoritative Postgres reads).
- **Observability (`D-010`):**
  - `structlog` JSON logs to `stdout` with `service="orders-payments"`, `trace_id`, `turn_id`, `user_id`, `hold_id`/`order_id`, `latency_ms`, `status`.
  - `/healthz` (liveness), `/readyz` (Postgres connectivity), `/v1/admin/metrics` (revenue in minor units, pending claims count, active holds count, credits granted/spent/released/refunded, top packs).

---

## 12. Configuration & Environment Variables

### Environment Variables (`.env`)
| Variable | Required | Default | Description |
| :--- | :-: | :--- | :--- |
| `DATABASE_URL` | Yes | `postgresql+asyncpg://postgres:postgres@postgres:5432/db_orders` | Logical DB connection string |
| `PORT` | No | `8006` | HTTP listen port |
| `INTERNAL_API_KEY` | Yes | — | Shared internal service key (`X-Internal-Api-Key`) |
| `ADMIN_API_KEY` | Yes | — | Admin endpoint key (`X-Admin-Api-Key`) |
| `CONVERSATION_BRAIN_BASE_URL` | No | `http://conversation-brain:8004` | Callback target for `payment.confirmed` & `credits.released` |
| `RAZORPAY_MODE` | No | `real` | `real` (Docker default) or `fake` (tests/offline dev) |
| `RAZORPAY_KEY_ID` | If `real` | `""` | Razorpay API Key ID |
| `RAZORPAY_KEY_SECRET` | If `real` | `""` | Razorpay API Key Secret |
| `RAZORPAY_WEBHOOK_SECRET` | If `real` | `""` | Razorpay webhook HMAC secret |
| `APPROVAL_TOKEN_SECRET` | Yes | — | HMAC secret for 72h action-bound manual claim approval/rejection tokens |
| `ANONYMIZATION_SALT` | Yes | — | Secret salt used by `worker/anonymize.py` to derive deterministic `anon_<sha256[:16]>` IDs |
| `PUBLIC_ADMIN_BASE_URL` | No | `http://localhost:8006` | Base URL used when formatting 72h approval links in alerts |
| `ALERT_WEBHOOK_URL` | No | `""` | Optional ops alert webhook (disabled when empty) |
| `LOG_LEVEL` | No | `INFO` | `structlog` level |

### Seeded `service_config` & Default Catalog (`D-009`, hot-editable via `PATCH /v1/admin/config`)
- `service_enabled`: `true`, `active_payment_mode`: `"razorpay"`, `razorpay_to_manual_fallback`: `false` (`REQ-PAY-018`)
- `upi_vpa`: `"shubhmanglam@upi"`, `upi_payee_name`: `"Shubhmanglam"`
- `payment_link_reuse_minutes`: `30`, `manual_claim_expiry_hours`: `72`, `hold_orphan_timeout_minutes`: `10`, `hold_max_ceiling_minutes`: `15`
- `welcome_credits_amount`: `1`, `free_post_confirm_edits_limit`: `1`
- Default seeded `catalog_items`:
  - Packs: `pack_1_question` (`1` credit, `4900` paise), `pack_3_questions` (`3` credits, `9900` paise, badge `"Most Popular"`), `pack_10_questions` (`10` credits, `29900` paise).
  - Actions: `initial_overview` (`1` credit), `deep_question` (`1` credit), `post_confirm_edit` (`1` credit), `profile_unlock` (`1` credit), `profile_unlock_and_reading` (`2` credits).

---

## 13. Acceptance Tests (Given / When / Then)

| Test ID | Req ID | Scenario (Given / When / Then) |
| :--- | :--- | :--- |
| `AT-PAY-01` | `REQ-PAY-009`, `REQ-PAY-006` | **Given** a brand-new `user_id` with no wallet, **When** `POST /v1/entitlements/check` is called for `initial_overview`, **Then** the wallet is lazily created with `1` welcome credit (`WELCOME_GRANT` ledger entry), `welcome_just_granted=true`, `eligible=true`, and a second call does not grant welcome credits again. |
| `AT-PAY-02` | `REQ-PAY-020`, `REQ-PAY-021` | **Given** a user with `3` credits, **When** `POST /v1/holds` is called twice with the *same* `X-Idempotency-Key`, **Then** both return the exact same `hold_id` and only `1` credit is held; **When** a second call arrives with a *different* `X-Idempotency-Key` while the first hold is `ACTIVE`, **Then** it returns `409` with `status="Hold Already Active"`. |
| `AT-PAY-03` | `REQ-PAY-022`, `D-014` | **Given** an `ACTIVE` hold with `last_heartbeat_at` 11 minutes ago, **When** the orphan-release worker runs, **Then** the hold transitions to `EXPIRED_RELEASED`, credits return to `available_credits` with a `RELEASE` ledger entry, and a `credits.released` (`release_reason="timeout_auto_release"`) row is enqueued in `callback_outbox`. |
| `AT-PAY-04` | `REQ-PAY-022`, `D-014` | **Given** an `ACTIVE` hold created 16 minutes ago that was heartbeated 30 seconds ago, **When** `POST /v1/holds/{hold_id}/heartbeat` is called, **Then** it returns `404` (`Hold Expired / Not Found`) because the 15-minute hard ceiling was exceeded. |
| `AT-PAY-05` | `REQ-PAY-010`, `REQ-PAY-011` | **Given** a user with `2` credits and `free_edits_used=0`, **When** `POST /v1/credits/spend` is called for `post_confirm_edit` twice (with distinct idempotency keys), **Then** the 1st edit costs `0` credits (`is_free_allowance=true`) and the 2nd edit deducts `1` credit. |
| `AT-PAY-06` | `REQ-PAY-011` | **Given** a user with `2` credits and an unlocked-check miss for `profile_id="prof_mom"`, **When** `POST /v1/holds` is called for `profile_unlock_and_reading` and then committed, **Then** `2` credits (`profile_unlock + deep_question`) are held and committed atomically, `prof_mom` is recorded in `unlocked_profiles`, and the next reading on `prof_mom` requires only `1` credit. |
| `AT-PAY-07` | `REQ-PAY-007` | **Given** a user with two credit grants (Lot A: `1` credit expiring tomorrow; Lot B: `2` credits non-expiring), **When** `1` credit is held and committed, **Then** Lot A's `remaining_credits` becomes `0` and Lot B remains `2` (FIFO oldest-expiring first). |
| `AT-PAY-08` | `REQ-PAY-012`–`014`, `D-021` | **Given** active discount strategies are deferred post-v1 (`D-021`), **When** `GET /v1/catalog/offers` and `POST /v1/payments/start` run through the `DiscountEngine` no-op extension point, **Then** `discount_amount = 0`, `applied_discounts = []`, base catalog prices are returned unchanged, and the empty discount snapshot is persisted on `payment_orders`. |
| `AT-PAY-09` | `REQ-PAY-005`, `REQ-PAY-015` | **Given** an active Razorpay link created 10 minutes ago for `pack_3_questions` at `9900` paise, **When** admin updates the pack price to `14900` paise and the user calls `POST /v1/payments/start` within the 30-minute reuse window, **Then** the existing link at `9900` paise is returned (`reused_existing_link=true`). |
| `AT-PAY-010` | `REQ-PAY-018` | **Given** `active_payment_mode="razorpay"` and `razorpay_to_manual_fallback=false`, **When** `RazorpayAdapter` fails, **Then** `POST /v1/payments/start` returns `503` (`Payment Provider Unavailable`) and emits an ops alert without creating a Manual UPI order. |
| `AT-PAY-011` | `REQ-PAY-016`, `REQ-PAY-019` | **Given** a valid HMAC-signed Razorpay `payment_link.paid` webhook delivered twice concurrently, **When** `POST /v1/webhooks/razorpay` processes both, **Then** credits are granted exactly once, `payment_orders.status="PAID"`, and exactly one `payment.confirmed` event is enqueued in `callback_outbox`. |
| `AT-PAY-012` | `REQ-PAY-017` | **Given** User A submits UTR `UTR123456789`, **When** User A resubmits `UTR123456789` while pending, **Then** it returns the existing pending claim (`idempotent_replay=true`); **When** User B submits `UTR123456789`, **Then** it returns `409` (`Duplicate Claim / UTR`) and emits a `duplicate_utr_cross_user` alert. |
| `AT-PAY-013` | `REQ-PAY-017` | **Given** a `PENDING_VERIFICATION` manual claim whose `expires_at` (72h) has passed, **When** the expiry worker runs, **Then** the claim and order transition to `EXPIRED` and subsequent approval attempts with the expired 72h token are rejected. |
| `AT-PAY-014` | `REQ-PAY-024`, `REQ-PAY-028` | **Given** a completed order and ledger entries for `user_id`, **When** an operator calls `POST /v1/admin/credits/adjust` with a reason and `X-Operator-Id`, **Then** an immutable `ADMIN_ADJUSTMENT`/`REFUND_REVERSAL` entry is written; **When** manual anonymization runs, **Then** ledger totals remain intact under an anonymized `anon_*` ID. |
| `AT-PAY-015` | `REQ-PAY-003`, `004`, `008`, `023`, `025`–`027` | **Given** standalone boot defaults, **When** calling `PATCH /v1/admin/config`, `GET /v1/users/{id}/balance-history` (cursor paginated; virtual 0-balance wallet for unknown user), `GET /v1/admin/metrics`, and `POST /v1/holds/{id}/release` (including when `service_enabled=false`), **Then** catalog/config updates apply immediately, `entitlement_pipeline` runs `[DailyPassStubStep, WalletBalanceStep]`, `credits.released` (`release_reason="caller_release"`, `note` from request `reason`) is enqueued in `callback_outbox`, and all 8 `OrdersStatus` codes map to their documented HTTP statuses. |
| `AT-PAY-16` | `REQ-PAY-016`, `D-021` | **Given** a valid Razorpay webhook whose initial credit-grant attempt fails transiently, **When** the `webhook_jobs` worker retries, **Then** credits are granted exactly once and `payment.confirmed` is enqueued; **When** a verified webhook arrives for an `EXPIRED` order or with a mismatched amount, **Then** 0 credits are granted, the job is marked `NEEDS_REVIEW`, a `critical` ops alert is emitted, and HTTP `200` is returned. |
| `AT-PAY-17` | `REQ-PAY-018` | **Given** `active_payment_mode="razorpay"` and `razorpay_to_manual_fallback=true`, **When** `RazorpayAdapter` fails during `POST /v1/payments/start`, **Then** a Manual UPI deep link (`payment_mode="manual_upi"`) is returned and a `razorpay_fallback_triggered` ops alert is emitted. |
| `AT-PAY-18` | `REQ-PAY-017`, `D-025` | **Given** a `PENDING_VERIFICATION` manual claim with action-bound 72h HMAC tokens `{claim_id, action, exp}`, **When** the `approve` token is sent to `/reject`, **Then** it returns `401`; **When** the `approve` token is sent to `/approve`, **Then** the claim is approved, credits are granted, and `operator_id="signed_link_operator"` is recorded. |
| `AT-PAY-19` | `REQ-PAY-024`, `D-020` | **Given** a `PAID` `PaymentOrder`, **When** `POST /v1/admin/orders/{order_id}/refund` is called within `<= 3600s` of `paid_at` with `remaining_credits == initial_credits`, **Then** the order transitions to `REFUNDED` and credits are revoked; **When** called after `> 3600s` or after `>= 1` credit has been spent, **Then** it is rejected with `409`. |

---

## 14. Open Questions

*None — all technical decisions and contracts are approved and complete for v1 build.*
