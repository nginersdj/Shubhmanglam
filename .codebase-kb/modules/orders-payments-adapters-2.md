---
doc: modules/orders-payments-adapters-2
title: Orders & Payments SQLAlchemy Repositories, UoW, Seeder, and Razorpay Adapters
kind: module
covers:
  - services/orders-payments/src/orders_payments/adapters/db/repositories.py
  - services/orders-payments/src/orders_payments/adapters/db/seed.py
  - services/orders-payments/src/orders_payments/adapters/db/uow.py
  - services/orders-payments/src/orders_payments/adapters/providers/__init__.py
  - services/orders-payments/src/orders_payments/adapters/providers/fake_razorpay_adapter.py
  - services/orders-payments/src/orders_payments/adapters/providers/razorpay_adapter.py
verified: true
---

# Orders & Payments SQLAlchemy Repositories, UoW, Seeder, and Razorpay Adapters

## 1. Purpose
Implements the async SQLAlchemy repositories and Unit of Work for `db_orders`, the idempotent default catalog and `service_config` seeder, and the Razorpay payment gateway adapters (real HTTP and deterministic fake). [services/orders-payments/src/orders_payments/adapters/db/repositories.py:1-1] [services/orders-payments/src/orders_payments/adapters/db/uow.py:1-1] [services/orders-payments/src/orders_payments/adapters/db/seed.py:1-1] [services/orders-payments/src/orders_payments/adapters/providers/__init__.py:1-1]

## 2. Responsibilities and behaviour
- `ServiceConfigCache` provides an in-process TTL cache (`ttl_seconds: float = 30.0`) using `time.monotonic()` with a monotonic `_version` counter that drops writes whose `expected_version` no longer matches `_version`. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:294-320]
- `SqlAlchemyWalletRepository` reads/locks/upserts/updates `UserWalletModel`, manages `CreditGrantModel` lots (including active FIFO/FEFO ordering with `nullslast(CreditGrantModel.expires_at.asc())`, `created_at.asc()`, `id.asc()` and `skip_locked=True` expiry scans), appends and cursor-paginates `CreditLedgerEntryModel`, manages `UnlockedProfileModel` idempotently, and anonymizes a user's wallet and 7 child tables. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:323-593]
- `SqlAlchemyCatalogRepository` fetches a single `CatalogItemModel` by `id` or lists active items optionally filtered by `ItemKind`, ordered by `display_order.asc()`, `id.asc()`. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:596-617]
- `SqlAlchemyDiscountRepository` lists active `DiscountRuleModel` rows ordered by `priority.asc()`, `id.asc()`. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:620-631]
- `SqlAlchemyServiceOrderRepository` adds (with `flush()`), fetches (plain or `with_for_update()`), and updates `ServiceOrderModel`. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:634-686]
- `SqlAlchemyCreditHoldRepository` adds (mapping `uq_credit_holds_single_active` `IntegrityError` to `HoldAlreadyActiveError`), fetches, updates, and lists expired/orphaned active holds with `skip_locked=True`. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:689-778]
- `SqlAlchemyCallbackOutboxRepository` adds entries, claims due `PENDING`/`FAILED_RETRY` batches using `with_for_update(skip_locked=True)` by setting `locked_until` and `updated_at`, and updates entries. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:781-851]
- `SqlAlchemyIdempotencyRepository` gets records (optionally filtering `expires_at > now`) and upserts only when the existing row is expired (`expires_at <= record.created_at`), returning `True` if written. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:854-896]
- `SqlAlchemyConfigRepository` reads `ServiceConfigModel` rows (using optional `ServiceConfigCache` with version check), upserts multiple keys, and invalidates the cache on write. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:899-964]
- `SqlAlchemyPaymentOrderRepository` adds (with `flush()`), fetches (by `id`, `provider_link_id`, or `reference_code`), finds reusable `AWAITING_PAYMENT` orders, finds latest awaiting `MANUAL_UPI` order, lists expired awaiting-payment orders for both `RAZORPAY` and `MANUAL_UPI` with `skip_locked=True`, and updates orders. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:967-1143]
- `SqlAlchemyWebhookJobRepository` inserts jobs idempotently on `provider_event_id`, fetches by `provider_event_id`, claims due `PENDING`/`FAILED_RETRY`/`PROCESSING` batches with `skip_locked=True` (transitioning them to `PROCESSING`), and updates jobs. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:1146-1234]
- `SqlAlchemyManualClaimRepository` adds claims (translating `uq_manual_claims_active_utr` to `DuplicateClaimOrUtrError` and `uq_manual_claims_active_order` to `InvalidInputError`), queries active claims by UTR/order or pending claim for user, lists expired pending claims with `skip_locked=True`, and updates claims. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:1237-1378]
- `SqlAlchemyMetricsRepository` aggregates operational metrics across `PaymentOrderModel`, `ManualPaymentClaimModel`, `CreditHoldModel`, and `CreditLedgerEntryModel` into `OperationalMetricsSnapshot` with `currency="INR"`. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:1381-1487]
- `SqlAlchemyHousekeepingRepository` deletes expired `IdempotencyRecordModel` rows and deletes `COMPLETED` `WebhookJobModel` and `DELIVERED` `CallbackOutboxModel` rows at or before `cutoff`. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:1490-1518]
- `seed_defaults` idempotently inserts `DEFAULT_CATALOG_ITEMS` (on conflict `id` do nothing) and `DEFAULT_SERVICE_CONFIG` (on conflict `key` do nothing, `updated_by="system"`). [services/orders-payments/src/orders_payments/adapters/db/seed.py:17-39]
- `SqlAlchemyOrdersUnitOfWork` opens one `AsyncSession` on `__aenter__`, instantiates all 13 repositories, guards repository properties and `commit()`/`rollback()` with `RuntimeError`, rolls back on exception in `__aexit__`, and always closes and clears session/repository references. [services/orders-payments/src/orders_payments/adapters/db/uow.py:27-186]
- `RazorpayAdapter` posts to `/payment_links` via `httpx.AsyncClient` with HTTP Basic auth `(self._key_id, self._key_secret)`, retries once (`_MAX_TRANSIENT_RETRIES = 1`) on `TimeoutException`, `TransportError`, HTTP `429`, or HTTP `>= 500`, validates JSON and `id`/`short_url`, verifies webhooks via `verify_razorpay_signature`, and exposes `aclose()`. [services/orders-payments/src/orders_payments/adapters/providers/razorpay_adapter.py:14-128]
- `FakeRazorpayAdapter` records each `create_payment_link` call in `self.calls`, optionally raises `self.fail_with`, returns deterministic `plink_fake_{self._counter:04d}_{order_id[-6:]}` URLs, and verifies webhooks via `verify_razorpay_signature`. [services/orders-payments/src/orders_payments/adapters/providers/fake_razorpay_adapter.py:13-67]

## 3. Public interface
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `ServiceConfigCache` | class | `(ttl_seconds: float = 30.0)` | In-process TTL cache for `service_config` with `version()`, `get()`, `set(..., expected_version)`, `invalidate()` | [services/orders-payments/src/orders_payments/adapters/db/repositories.py:294-320] |
| `SqlAlchemyWalletRepository` | class | `(session: AsyncSession)` | Wallet, lot, ledger, unlocked profile, and anonymization persistence | [services/orders-payments/src/orders_payments/adapters/db/repositories.py:323-593] |
| `SqlAlchemyCatalogRepository` | class | `(session: AsyncSession)` | `get_item(item_id)` and `list_active_items(kind)` | [services/orders-payments/src/orders_payments/adapters/db/repositories.py:596-617] |
| `SqlAlchemyDiscountRepository` | class | `(session: AsyncSession)` | `list_active_rules()` | [services/orders-payments/src/orders_payments/adapters/db/repositories.py:620-631] |
| `SqlAlchemyServiceOrderRepository` | class | `(session: AsyncSession)` | `add`, `get`, `get_for_update`, `save` for `ServiceOrder` | [services/orders-payments/src/orders_payments/adapters/db/repositories.py:634-686] |
| `SqlAlchemyCreditHoldRepository` | class | `(session: AsyncSession)` | `add`, `get`, `get_for_update`, `get_active_for_user`, `save`, `list_expired_active_for_update` | [services/orders-payments/src/orders_payments/adapters/db/repositories.py:689-778] |
| `SqlAlchemyCallbackOutboxRepository` | class | `(session: AsyncSession)` | `add`, `claim_due_batch`, `save` for `CallbackOutboxEntry` | [services/orders-payments/src/orders_payments/adapters/db/repositories.py:781-851] |
| `SqlAlchemyIdempotencyRepository` | class | `(session: AsyncSession)` | `get` and conditional-expiry upsert `save` for `IdempotencyRecord` | [services/orders-payments/src/orders_payments/adapters/db/repositories.py:854-896] |
| `SqlAlchemyConfigRepository` | class | `(session: AsyncSession, cache: ServiceConfigCache \| None = None)` | `get_all`, `get_value`, `upsert_many`, `invalidate_cache` | [services/orders-payments/src/orders_payments/adapters/db/repositories.py:899-964] |
| `SqlAlchemyPaymentOrderRepository` | class | `(session: AsyncSession)` | `add`, `get`, `get_for_update`, `find_reusable_awaiting_payment`, `find_latest_awaiting_manual_upi_for_update`, `list_expired_awaiting_payment_for_update`, `find_by_provider_link_id_for_update`, `find_by_reference_code_for_update`, `save` | [services/orders-payments/src/orders_payments/adapters/db/repositories.py:967-1143] |
| `SqlAlchemyWebhookJobRepository` | class | `(session: AsyncSession)` | `insert_if_absent`, `get_by_provider_event_id`, `claim_due_batch`, `save` | [services/orders-payments/src/orders_payments/adapters/db/repositories.py:1146-1234] |
| `SqlAlchemyManualClaimRepository` | class | `(session: AsyncSession)` | `add`, `get`, `get_for_update`, `find_active_by_utr`, `find_active_by_order`, `find_pending_for_user`, `list_expired_pending_for_update`, `save` | [services/orders-payments/src/orders_payments/adapters/db/repositories.py:1237-1378] |
| `SqlAlchemyMetricsRepository` | class | `(session: AsyncSession)` | `get_operational_metrics() -> OperationalMetricsSnapshot` | [services/orders-payments/src/orders_payments/adapters/db/repositories.py:1381-1487] |
| `SqlAlchemyHousekeepingRepository` | class | `(session: AsyncSession)` | `prune_expired_idempotency(*, now)` and `prune_completed_jobs(*, cutoff)` | [services/orders-payments/src/orders_payments/adapters/db/repositories.py:1490-1518] |
| `seed_defaults` | async function | `(session: AsyncSession) -> None` | Idempotently inserts default catalog items and service config rows | [services/orders-payments/src/orders_payments/adapters/db/seed.py:17-39] |
| `SqlAlchemyOrdersUnitOfWork` | class | `(session_factory: async_sessionmaker[AsyncSession], *, config_cache: ServiceConfigCache \| None = None)` | Async context manager exposing 13 repository properties plus `commit()` and `rollback()` | [services/orders-payments/src/orders_payments/adapters/db/uow.py:27-186] |
| `FakeRazorpayAdapter` | class | `(*, webhook_secret: str = "test-razorpay-webhook-secret", fail_with: Exception \| None = None)` | Deterministic in-memory `create_payment_link` and `verify_webhook_signature` | [services/orders-payments/src/orders_payments/adapters/providers/fake_razorpay_adapter.py:13-67] |
| `RazorpayAdapter` | class | `(*, key_id: str, key_secret: str, webhook_secret: str, base_url: str = "https://api.razorpay.com/v1", timeout_sec: float = 10.0, transport: httpx.AsyncBaseTransport \| None = None)` | HTTP client for Razorpay `/payment_links`, `verify_webhook_signature`, and `aclose()` | [services/orders-payments/src/orders_payments/adapters/providers/razorpay_adapter.py:17-128] |

Note: Internal row-mapper helpers `_to_wallet` through `_to_manual_claim` (`_to_wallet`, `_to_lot`, `_to_ledger`, `_to_catalog_item`, `_to_discount_rule`, `_to_service_order`, `_to_unlocked_profile`, `_to_idempotency`, `_to_credit_hold`, `_to_outbox_entry`, `_to_payment_order`, `_to_webhook_job`, `_to_manual_claim`) are module-private converters. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:64-291]

## 4. Data and state
- ORM models read/written: `UserWalletModel`, `CreditGrantModel`, `CreditLedgerEntryModel`, `CatalogItemModel`, `DiscountRuleModel`, `ServiceOrderModel`, `UnlockedProfileModel`, `IdempotencyRecordModel`, `CreditHoldModel`, `CallbackOutboxModel`, `PaymentOrderModel`, `WebhookJobModel`, `ManualPaymentClaimModel`, `ServiceConfigModel`. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:14-29]
- In-memory state in `ServiceConfigCache`: `_ttl_seconds`, `_data`, `_expires_monotonic`, `_version`. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:297-301]
- In-memory state in `FakeRazorpayAdapter`: `webhook_secret`, `fail_with`, `calls`, `_counter`. [services/orders-payments/src/orders_payments/adapters/providers/fake_razorpay_adapter.py:22-25]
- `SqlAlchemyOrdersUnitOfWork` exposes properties: `wallets`, `catalog`, `discounts`, `service_orders`, `holds`, `outbox`, `payment_orders`, `manual_claims`, `webhook_jobs`, `idempotency`, `config`, `metrics`, `housekeeping`. [services/orders-payments/src/orders_payments/adapters/db/uow.py:53-129]
- `currency` on `CatalogItemModel`, `PaymentOrderModel`, and `request_hash` on `IdempotencyRecordModel` are `.strip()`ped when mapped to domain entities. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:111-122] [services/orders-payments/src/orders_payments/adapters/db/repositories.py:182-186] [services/orders-payments/src/orders_payments/adapters/db/repositories.py:233-244]

## 5. Key flows
### User anonymization (`anonymize_user_records`)
1. Locks `UserWalletModel` for `user_id` via `with_for_update()`; raises `ResourceNotFoundError` if absent. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:548-555]
2. Inserts a new `UserWalletModel` row for `anon_id` copying balances/flags with `is_anonymized=True` and `on_conflict_do_nothing(index_elements=["user_id"])`. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:557-572]
3. Updates `user_id` to `anon_id` across `unlocked_profiles`, `credit_grants`, `credit_holds`, `service_orders`, `payment_orders`, `manual_payment_claims`, and `credit_ledger_entries`, recording each `rowcount`. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:574-588]
4. Deletes the original `UserWalletModel` row for `user_id` and returns `rows_updated`. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:590-593]

### Razorpay payment link creation (`RazorpayAdapter.create_payment_link`)
1. Builds JSON payload with `amount`, `currency`, `description`, `reference_id`, `expire_by` (`int(expire_at.timestamp())`), `customer` (`{"name": user_id}`), and `notes`. [services/orders-payments/src/orders_payments/adapters/providers/razorpay_adapter.py:54-62]
2. Sends `self._client.post("/payment_links", json=payload)` up to `_MAX_TRANSIENT_RETRIES + 1` (2) times; retries once on `httpx.TimeoutException` or `httpx.TransportError`, otherwise raises `PaymentProviderUnavailableError`. [services/orders-payments/src/orders_payments/adapters/providers/razorpay_adapter.py:64-74]
3. On `200 <= response.status_code < 300`, parses JSON, checks `id` and `short_url` are strings (raising `PaymentProviderUnavailableError` on invalid JSON or missing fields), resolves `expire_by` if numeric non-bool else falls back to `expire_at`, and returns `PaymentLinkResult`. [services/orders-payments/src/orders_payments/adapters/providers/razorpay_adapter.py:76-103]
4. On HTTP `429` or `>= 500`, retries once; otherwise raises `PaymentProviderUnavailableError` with `details={"provider_http_status": response.status_code}`. [services/orders-payments/src/orders_payments/adapters/providers/razorpay_adapter.py:105-113]

## 6. Dependencies
### Internal
- `orders_payments.adapters.db.models` (ORM models) [services/orders-payments/src/orders_payments/adapters/db/repositories.py:14-29] [services/orders-payments/src/orders_payments/adapters/db/seed.py:14-14]
- `orders_payments.adapters.db.defaults` (`DEFAULT_CATALOG_ITEMS`, `DEFAULT_SERVICE_CONFIG`) [services/orders-payments/src/orders_payments/adapters/db/seed.py:10-13]
- `orders_payments.adapters.db.repositories` (imported by uow.py) [services/orders-payments/src/orders_payments/adapters/db/uow.py:9-24]
- `orders_payments.domain.entities`, `orders_payments.domain.errors`, `orders_payments.ports.repositories` [services/orders-payments/src/orders_payments/adapters/db/repositories.py:30-61]
- `orders_payments.domain.errors` (`PaymentProviderUnavailableError`) [services/orders-payments/src/orders_payments/adapters/providers/razorpay_adapter.py:11-11]
- `orders_payments.ports.providers` (`PaymentLinkResult`) [services/orders-payments/src/orders_payments/adapters/providers/fake_razorpay_adapter.py:10-10] [services/orders-payments/src/orders_payments/adapters/providers/razorpay_adapter.py:12-12]
- `shared.auth` (`verify_razorpay_signature`) [services/orders-payments/src/orders_payments/adapters/providers/fake_razorpay_adapter.py:8-8] [services/orders-payments/src/orders_payments/adapters/providers/razorpay_adapter.py:9-9]

### External
- `sqlalchemy` (`AsyncSession`, `async_sessionmaker`, `select`, `update`, `delete`, `func`, `case`, `postgresql.insert`, `IntegrityError`) [services/orders-payments/src/orders_payments/adapters/db/repositories.py:9-12] [services/orders-payments/src/orders_payments/adapters/db/seed.py:7-8] [services/orders-payments/src/orders_payments/adapters/db/uow.py:7-7]
- `httpx` (`AsyncClient`, `AsyncBaseTransport`, `TimeoutException`, `TransportError`) [services/orders-payments/src/orders_payments/adapters/providers/razorpay_adapter.py:8-8] [services/orders-payments/src/orders_payments/adapters/providers/razorpay_adapter.py:28-35] [services/orders-payments/src/orders_payments/adapters/providers/razorpay_adapter.py:68-68]

## 7. Configuration
- Constructor defaults only: `ServiceConfigCache(ttl_seconds=30.0)`, `FakeRazorpayAdapter(webhook_secret="test-razorpay-webhook-secret")`, `RazorpayAdapter(base_url="https://api.razorpay.com/v1", timeout_sec=10.0)`, and `_MAX_TRANSIENT_RETRIES = 1`. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:297-297] [services/orders-payments/src/orders_payments/adapters/providers/fake_razorpay_adapter.py:19-19] [services/orders-payments/src/orders_payments/adapters/providers/razorpay_adapter.py:14-14] [services/orders-payments/src/orders_payments/adapters/providers/razorpay_adapter.py:26-27]
- NOT_IN_CODE: no environment variable reads or settings lookups in these 6 files. searched: `grep.py "os\.getenv|os\.environ|settings\.|logger\.|logging\."` across each file/dir.

## 8. Errors and edge cases handled
- `SqlAlchemyCreditHoldRepository.add` raises `HoldAlreadyActiveError` on `IntegrityError` containing `"uq_credit_holds_single_active"`; re-raises all other `IntegrityError`s. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:713-718]
- `SqlAlchemyManualClaimRepository.add` raises `DuplicateClaimOrUtrError` on `uq_manual_claims_active_utr` and `InvalidInputError` on `uq_manual_claims_active_order`; re-raises others. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:1257-1269]
- `SqlAlchemyWalletRepository.anonymize_user_records` raises `ResourceNotFoundError` when `user_id` wallet does not exist. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:554-555]
- `SqlAlchemyOrdersUnitOfWork` raises `RuntimeError` if a repository property is accessed before `__aenter__` or after `__aexit__`, or if `commit()`/`rollback()` is called when inactive. [services/orders-payments/src/orders_payments/adapters/db/uow.py:55-56] [services/orders-payments/src/orders_payments/adapters/db/uow.py:131-186]
- `RazorpayAdapter.create_payment_link` translates timeouts, transport errors, non-2xx HTTP responses, invalid JSON, and missing `id`/`short_url` into `PaymentProviderUnavailableError`. [services/orders-payments/src/orders_payments/adapters/providers/razorpay_adapter.py:68-117]
- `SqlAlchemyConfigRepository.get_all` skips caching results if `ServiceConfigCache.invalidate()` incremented `_version` during the DB query. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:311-315] [services/orders-payments/src/orders_payments/adapters/db/repositories.py:914-919]

## 9. Tests
### Files referencing shard symbols (from grep.py --kind test; bodies not read in full)
- `services/orders-payments/tests/integration/test_postgres_schema_wallet_and_spend_integration.py` (calls `seed_defaults` twice for idempotency) [services/orders-payments/tests/integration/test_postgres_schema_wallet_and_spend_integration.py:15-15] [services/orders-payments/tests/integration/test_postgres_schema_wallet_and_spend_integration.py:181-182]
- `services/orders-payments/tests/integration/test_postgres_fix1_contract_idempotency_and_cutoff_integration.py` (`seed_defaults`) [services/orders-payments/tests/integration/test_postgres_fix1_contract_idempotency_and_cutoff_integration.py:17-17]
- `services/orders-payments/tests/integration/test_postgres_holds_and_outbox_integration.py` (`seed_defaults`, `SqlAlchemyOrdersUnitOfWork`) [services/orders-payments/tests/integration/test_postgres_holds_and_outbox_integration.py:16-17]
- `services/orders-payments/tests/integration/test_postgres_manual_claims_admin_expiry_and_anonymize_integration.py` (`seed_defaults`, `SqlAlchemyOrdersUnitOfWork`) [services/orders-payments/tests/integration/test_postgres_manual_claims_admin_expiry_and_anonymize_integration.py:18-19]
- `services/orders-payments/tests/integration/test_postgres_payments_and_webhooks_integration.py` (`seed_defaults`, `SqlAlchemyOrdersUnitOfWork`, `FakeRazorpayAdapter`) [services/orders-payments/tests/integration/test_postgres_payments_and_webhooks_integration.py:20-23]
- `services/orders-payments/tests/unit/test_payments_and_webhooks_use_cases.py` (`FakeRazorpayAdapter`, `RazorpayAdapter` retry on 5xx/connect and no-retry on 400/401) [services/orders-payments/tests/unit/test_payments_and_webhooks_use_cases.py:20-22] [services/orders-payments/tests/unit/test_payments_and_webhooks_use_cases.py:132-132] [services/orders-payments/tests/unit/test_payments_and_webhooks_use_cases.py:174-174]

## 10. Unknowns and gaps
- UNKNOWN: external library behaviour of SQLAlchemy async session/PostgreSQL `ON CONFLICT` / `FOR UPDATE SKIP LOCKED` locking semantics and `httpx.AsyncClient` connection pooling.
- UNKNOWN: exact implementation of `shared.auth.verify_razorpay_signature` (outside this shard).
- UNKNOWN: exact contents of `DEFAULT_CATALOG_ITEMS` and `DEFAULT_SERVICE_CONFIG` in `orders_payments.adapters.db.defaults` (outside this shard).
- UNKNOWN: `SqlAlchemyMetricsRepository.get_operational_metrics` hardcodes `currency="INR"` regardless of payment order currency. [services/orders-payments/src/orders_payments/adapters/db/repositories.py:1478-1481]
- NOT_IN_CODE: no logging statements in any of the 6 files. searched: `grep.py "os\.getenv|os\.environ|settings\.|logger\.|logging\."` across each file/dir.
