---
doc: modules/orders-payments-adapters-1
title: Orders-Payments Adapters (Schema, Defaults, Callbacks, Fake UoW)
kind: module
covers:
  - services/orders-payments/alembic/env.py
  - services/orders-payments/alembic/versions/0001_initial_orders_schema.py
  - services/orders-payments/src/orders_payments/adapters/__init__.py
  - services/orders-payments/src/orders_payments/adapters/clients/__init__.py
  - services/orders-payments/src/orders_payments/adapters/clients/brain_callback_client.py
  - services/orders-payments/src/orders_payments/adapters/db/__init__.py
  - services/orders-payments/src/orders_payments/adapters/db/defaults.py
  - services/orders-payments/src/orders_payments/adapters/db/fake_uow.py
  - services/orders-payments/src/orders_payments/adapters/db/models.py
verified: true
---

# Orders-Payments Adapters (Schema, Defaults, Callbacks, Fake UoW)

## 1. Purpose
This area defines the PostgreSQL ORM models and initial Alembic migration for the 14 tables in `db_orders`, the shared default catalog and runtime configuration values, the outbound HTTP and fake callback clients for `conversation-brain`, and the transactional in-memory fake UnitOfWork and test harness. [services/orders-payments/src/orders_payments/adapters/db/models.py:1-1] [services/orders-payments/alembic/versions/0001_initial_orders_schema.py:1-1] [services/orders-payments/src/orders_payments/adapters/db/defaults.py:1-1] [services/orders-payments/src/orders_payments/adapters/clients/brain_callback_client.py:1-1] [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:1-1]

Package marker modules [services/orders-payments/src/orders_payments/adapters/__init__.py:1-1], [services/orders-payments/src/orders_payments/adapters/clients/__init__.py:1-1], and [services/orders-payments/src/orders_payments/adapters/db/__init__.py:1-1] contain docstrings only.

## 2. Responsibilities and behaviour
- The Alembic environment configures `target_metadata = Base.metadata` and selects offline or online async migration execution based on `context.is_offline_mode()`. [services/orders-payments/alembic/env.py:20-20] [services/orders-payments/alembic/env.py:72-75]
- Online migrations build an async engine with `pool.NullPool` and run `do_run_migrations` via `connection.run_sync`. [services/orders-payments/alembic/env.py:55-64]
- The initial migration (revision 0001_initial_orders_schema) creates all 14 tables, adds the deferred foreign key `fk_service_orders_hold_id` after `credit_holds`, and drops them in reverse order in `downgrade()`. [services/orders-payments/alembic/versions/0001_initial_orders_schema.py:14-14] [services/orders-payments/alembic/versions/0001_initial_orders_schema.py:340-348] [services/orders-payments/alembic/versions/0001_initial_orders_schema.py:594-611]
- `HttpConversationBrainCallbackClient` posts JSON-serialized `SignalEnvelope` payloads via `SharedHttpClient` to `/v1/callbacks/payment-confirmed` and `/v1/callbacks/credits-released`. [services/orders-payments/src/orders_payments/adapters/clients/brain_callback_client.py:26-47] [services/orders-payments/src/orders_payments/adapters/clients/brain_callback_client.py:58-64]
- `HttpConversationBrainCallbackClient._post` sets `X-Trace-Id` from `envelope.trace_id`, optionally sets `X-Turn-Id` when `envelope.turn_id is not None`, and binds both in `bind_log_context`. [services/orders-payments/src/orders_payments/adapters/clients/brain_callback_client.py:54-63]
- `FakeBrainCallbackClient` records envelopes in `sent_payment_confirmed` and `sent_credits_released` and pops the next entry from `_outcomes`, raising it if not `None`. [services/orders-payments/src/orders_payments/adapters/clients/brain_callback_client.py:87-110]
- The defaults module exposes `DEFAULT_CATALOG_ITEMS` (3 `CREDIT_PACK` entries and 5 `BILLABLE_ACTION` entries) and `DEFAULT_SERVICE_CONFIG` (11 keys), with deep-copying factory functions `default_catalog_items()` and `default_service_config()`. [services/orders-payments/src/orders_payments/adapters/db/defaults.py:10-145] [services/orders-payments/src/orders_payments/adapters/db/defaults.py:148-172]
- `FakeOrdersUnitOfWork` snapshots `self._db` with `deepcopy` on `__aenter__` and restores `self._db.__dict__` on `rollback()` or when exiting uncommitted or with an exception. [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:826-845]
- `FakeWalletRepository.list_active_lots_for_update` returns unexpired lots with `remaining_credits > 0` sorted with non-null `expires_at` ascending before null `expires_at`, then `created_at`, then `id`. [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:146-167]
- `FakeWalletRepository.anonymize_user_records` clones the wallet under `anon_id` with `is_anonymized = True`, reassigns `user_id` across unlocks, lots, holds, service orders, payment orders, manual claims, and ledger entries, deletes the original wallet key, and returns per-table row counts. [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:238-290]
- `FakeCreditHoldRepository.add` enforces one `ACTIVE` hold per user by raising `HoldAlreadyActiveError()`. [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:344-352]
- `FakeManualClaimRepository.add` rejects duplicate active `utr_normalized` with `DuplicateClaimOrUtrError` and duplicate active `order_id` with `InvalidInputError`. [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:530-548]
- `FakeCallbackOutboxRepository.claim_due_batch` claims unlocked due `PENDING` or `FAILED_RETRY` entries sorted by `(e.run_at, e.id)` and sets `locked_until`. [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:394-413]
- `FakeWebhookJobRepository.claim_due_batch` claims unlocked due `PENDING`, `FAILED_RETRY`, or `PROCESSING` jobs, marks them `PROCESSING`, and updates `locked_until` and `updated_at`. [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:625-651]
- `FakeIdempotencyRepository.get` treats records with `rec.expires_at <= now` as absent, and `save` returns `False` if a non-expired record already exists. [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:671-691]
- `build_test_harness` wires `FakeOrdersDatabase`, `FakeAlertSink`, `FakeRazorpayAdapter`, and all application use cases into an `OrdersContainer` inside `OrdersTestHarness`. [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:854-931]

## 3. Public interface
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `run_migrations_offline` | function | `() -> None` | Configures Alembic offline with `literal_binds=True` and runs migrations. | [services/orders-payments/alembic/env.py:30-40] |
| `run_migrations_online` | function | `() -> None` | Calls `asyncio.run(run_async_migrations())`. | [services/orders-payments/alembic/env.py:67-69] |
| `upgrade` | function | `() -> None` | Creates the 14 tables, indexes, and deferred FK. | [services/orders-payments/alembic/versions/0001_initial_orders_schema.py:1-1] [services/orders-payments/alembic/versions/0001_initial_orders_schema.py:20-25] [services/orders-payments/alembic/versions/0001_initial_orders_schema.py:340-348] |
| `downgrade` | function | `() -> None` | Drops `fk_service_orders_hold_id` and all 14 tables. | [services/orders-payments/alembic/versions/0001_initial_orders_schema.py:594-611] |
| `HttpConversationBrainCallbackClient` | class | `(*, base_url, internal_api_key, timeout_seconds=10.0, transport=None)` | Sends `send_payment_confirmed`, `send_credits_released`, and supports `aclose`. | [services/orders-payments/src/orders_payments/adapters/clients/brain_callback_client.py:15-47] |
| `FakeBrainCallbackClient` | class | `(outcomes: list[Exception \| None] \| None = None)` | Records sent envelopes and replays queued exceptions or `None`. | [services/orders-payments/src/orders_payments/adapters/clients/brain_callback_client.py:84-110] |
| `DEFAULT_CATALOG_ITEMS` | const | `tuple[dict[str, Any], ...]` | 8 default catalog definitions (`pack_1_question` .. `profile_unlock_and_reading`). | [services/orders-payments/src/orders_payments/adapters/db/defaults.py:10-131] |
| `DEFAULT_SERVICE_CONFIG` | const | `dict[str, Any]` | 11 default `service_config` entries. | [services/orders-payments/src/orders_payments/adapters/db/defaults.py:1-1] [services/orders-payments/src/orders_payments/adapters/db/defaults.py:133-145] |
| `default_catalog_items` | function | `() -> list[CatalogItem]` | Returns fresh `CatalogItem` instances from `DEFAULT_CATALOG_ITEMS`. | [services/orders-payments/src/orders_payments/adapters/db/defaults.py:148-167] |
| `default_service_config` | function | `() -> dict[str, Any]` | Returns `deepcopy(DEFAULT_SERVICE_CONFIG)`. | [services/orders-payments/src/orders_payments/adapters/db/defaults.py:170-172] |
| `Base` | class | `(DeclarativeBase)` | SQLAlchemy declarative base for ORM models. | [services/orders-payments/src/orders_payments/adapters/db/models.py:25-26] |
| `FakeOrdersDatabase` | class | `()` | In-memory dicts/lists seeded with `default_catalog_items()` and `default_service_config()`. | [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:103-123] |
| `FakeAlertSink` | class | `()` | Appends emitted `AlertPayload` items to `self.alerts`. | [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:657-664] |
| `FakeOrdersUnitOfWork` | class | `(db: FakeOrdersDatabase)` | Exposes 13 repository attributes with snapshot rollback semantics. | [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:805-845] |
| `OrdersTestHarness` | class | `(db: FakeOrdersDatabase, container: OrdersContainer)` | Dataclass pairing in-memory DB and wired container. | [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:848-851] |
| `build_test_harness` | function | `(*, settings: OrdersSettings \| None = None) -> OrdersTestHarness` | Builds an isolated in-memory test harness with `razorpay_mode="fake"`. | [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:854-931] |

## 4. Data and state
All 14 ORM models inherit from `Base` and map to the tables created in the initial migration. [services/orders-payments/src/orders_payments/adapters/db/models.py:1-1] [services/orders-payments/src/orders_payments/adapters/db/models.py:25-26]

| Model | Table | Key constraints / indexes | Source |
|---|---|---|---|
| `CatalogItemModel` | `catalog_items` | PK `id`; non-negative checks on `price_minor`, `mrp_minor`, `credits_amount`; `ix_catalog_items_kind_active_order`. | [services/orders-payments/src/orders_payments/adapters/db/models.py:29-72] |
| `DiscountRuleModel` | `discount_rules` | PK `id`; `discount_value > 0`; `min_floor_credits >= 1` for `billable_action`; partial unique `uq_discount_rules_code` (`code IS NOT NULL`); `ix_discount_rules_active_kind_window`. | [services/orders-payments/src/orders_payments/adapters/db/models.py:75-128] |
| `UserWalletModel` | `user_wallets` | PK `user_id`; FK `locked_first_time_discount_id` → `discount_rules.id`; non-negative checks on credit/edit/order counters; `is_anonymized`. | [services/orders-payments/src/orders_payments/adapters/db/models.py:131-169] |
| `ServiceOrderModel` | `service_orders` | PK `id`; FK `user_id` → `user_wallets.user_id`; deferred FK `hold_id` → `credit_holds.id` (`fk_service_orders_hold_id`); `ix_service_orders_user_created`. | [services/orders-payments/src/orders_payments/adapters/db/models.py:172-208] |
| `UnlockedProfileModel` | `unlocked_profiles` | Composite PK `(user_id, profile_id)`; FKs to `user_wallets.user_id` and `service_orders.id`. | [services/orders-payments/src/orders_payments/adapters/db/models.py:211-223] |
| `CreditGrantModel` | `credit_grants` | PK `id`; `initial_credits > 0`; `remaining_credits` bounded; partial FIFO index `ix_credit_grants_fifo` (`remaining_credits > 0`). | [services/orders-payments/src/orders_payments/adapters/db/models.py:226-258] |
| `CreditHoldModel` | `credit_holds` | PK `id`; unique `service_order_id`; `credits_held > 0`; partial unique `uq_credit_holds_single_active` and index `ix_credit_holds_active_sweep` (`status = 'ACTIVE'`). | [services/orders-payments/src/orders_payments/adapters/db/models.py:261-310] |
| `PaymentOrderModel` | `payment_orders` | PK `id`; unique `reference_code` and `provider_payment_id`; non-negative amount checks; `credits_to_grant > 0`; `ix_payment_orders_reuse` and `ix_payment_orders_user_created`. | [services/orders-payments/src/orders_payments/adapters/db/models.py:313-380] |
| `ManualPaymentClaimModel` | `manual_payment_claims` | PK `id`; partial unique `uq_manual_claims_active_utr` and `uq_manual_claims_active_order` on `('PENDING_VERIFICATION', 'APPROVED')`; `ix_manual_claims_pending_expiry`. | [services/orders-payments/src/orders_payments/adapters/db/models.py:383-428] |
| `CreditLedgerEntryModel` | `credit_ledger_entries` | PK `id`; FK `user_id` → `user_wallets.user_id`; `ix_credit_ledger_user_id_desc`. | [services/orders-payments/src/orders_payments/adapters/db/models.py:431-456] |
| `IdempotencyRecordModel` | `idempotency_records` | Composite PK `(operation, idempotency_key)`; `request_hash` (`CHAR(64)`), `response_json` (`JSONB`), `expires_at`. | [services/orders-payments/src/orders_payments/adapters/db/models.py:459-472] |
| `WebhookJobModel` | `webhook_jobs` | PK `id`; unique `provider_event_id`; `payload_json`, `status`, `attempts`, `run_at`, `locked_until`. | [services/orders-payments/src/orders_payments/adapters/db/models.py:475-497] |
| `CallbackOutboxModel` | `callback_outbox` | PK `id`; unique `event_id`; `target_endpoint`, `trace_id`, `turn_id`, `payload_json`, `status`, `attempts`, `run_at`, `locked_until`. | [services/orders-payments/src/orders_payments/adapters/db/models.py:500-522] |
| `ServiceConfigModel` | `service_config` | PK `key`; `value_json` (`JSONB`), `updated_at`, `updated_by` (default `"system"`). | [services/orders-payments/src/orders_payments/adapters/db/models.py:525-535] |

`FakeOrdersDatabase` mirrors these tables in memory (dicts/lists) plus `db_ready: bool = True`. [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:106-123]

`FakeMetricsRepository.get_operational_metrics` computes `total_revenue_minor` (for `PAID` orders), `pending_claims_count`, `active_holds_count`, and ledger-derived `credits_granted`, `credits_spent`, `credits_released`, and `credits_refunded` with `currency="INR"`. [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:723-774]

`FakeHousekeepingRepository` deletes expired `idempotency` records and removes `COMPLETED` webhook jobs and `DELIVERED` outbox entries with `updated_at <= cutoff`. [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:781-802]

## 5. Key flows
### HTTP callback delivery (`HttpConversationBrainCallbackClient._post`)
1. Builds `headers` with `X-Trace-Id` and optional `X-Turn-Id`, then serializes `envelope.model_dump(mode="json")`. [services/orders-payments/src/orders_payments/adapters/clients/brain_callback_client.py:54-58]
2. Binds `trace_id` and `turn_id` with `bind_log_context` and awaits `self._http.post(path, headers=headers, json=payload)`. [services/orders-payments/src/orders_payments/adapters/clients/brain_callback_client.py:60-64]
3. On `httpx.HTTPError`, raises `CallbackDeliveryError` with `status_code=None` and `is_transient=True`. [services/orders-payments/src/orders_payments/adapters/clients/brain_callback_client.py:65-70]
4. Returns when `response.is_success`; otherwise raises `CallbackDeliveryError` with `is_transient = status_code == 429 or status_code >= 500`. [services/orders-payments/src/orders_payments/adapters/clients/brain_callback_client.py:72-81]

### In-memory transaction (`FakeOrdersUnitOfWork`)
1. `__aenter__` stores `deepcopy(self._db)` in `self._snapshot` and sets `self._committed = False`. [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:826-829]
2. `commit()` sets `self._committed = True`. [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:840-841]
3. `__aexit__` calls `rollback()` if an exception occurred or `commit()` was not called, restoring `self._db.__dict__` from `self._snapshot.__dict__`. [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:831-845]

## 6. Dependencies
- Internal (alembic env): imports `Base` from `orders_payments.adapters.db.models`. [services/orders-payments/alembic/env.py:10-10]
- Internal (callback client): imports `SignalEnvelope`, `SharedHttpClient`, `bind_log_context`, and `CallbackDeliveryError`. [services/orders-payments/src/orders_payments/adapters/clients/brain_callback_client.py:8-12]
- Internal (defaults): imports `CatalogItem` and `ItemKind` from `orders_payments.domain.entities`. [services/orders-payments/src/orders_payments/adapters/db/defaults.py:8-8]
- Internal (fake UoW): imports `AlertPayload`, `FakeBrainCallbackClient`, `default_catalog_items`, `default_service_config`, `FakeRazorpayAdapter`, application use cases, `OrdersContainer`, domain entities/errors, `OperationalMetricsSnapshot`, and `OrdersSettings`. [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:11-91]
- External: `alembic` and `sqlalchemy` (alembic env, initial migration, ORM models), and `httpx` (callback client). [services/orders-payments/alembic/env.py:9-13] [services/orders-payments/alembic/versions/0001_initial_orders_schema.py:10-12] [services/orders-payments/src/orders_payments/adapters/db/models.py:8-22] [services/orders-payments/src/orders_payments/adapters/clients/brain_callback_client.py:7-7]

## 7. Configuration
- `DATABASE_URL` env var read in `_get_database_url()`, defaulting to `"postgresql+asyncpg://postgres:postgres@localhost:5433/db_orders"`. [services/orders-payments/alembic/env.py:23-27]
- `DEFAULT_SERVICE_CONFIG` keys and defaults: `service_enabled=True`, `active_payment_mode="razorpay"`, `razorpay_to_manual_fallback=False`, `upi_vpa="shubhmanglam@upi"`, `upi_payee_name="Shubhmanglam"`, `payment_link_reuse_minutes=30`, `manual_claim_expiry_hours=72`, `hold_orphan_timeout_minutes=10`, `hold_max_ceiling_minutes=15`, `welcome_credits_amount=1`, `free_post_confirm_edits_limit=1`. [services/orders-payments/src/orders_payments/adapters/db/defaults.py:133-145]
- `HttpConversationBrainCallbackClient` defaults `timeout_seconds: float = 10.0` and `transport: httpx.AsyncBaseTransport | None = None`. [services/orders-payments/src/orders_payments/adapters/clients/brain_callback_client.py:23-24]
- `build_test_harness` defaults `OrdersSettings` with `razorpay_mode="fake"` and test placeholder keys (`"test-internal-key"`, `"test-admin-key"`, `"test-approval-secret"`, `"test-anon-salt"`). [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:859-865]

## 8. Errors and edge cases handled
- `HttpConversationBrainCallbackClient._post` catches `httpx.HTTPError` and maps it to a transient `CallbackDeliveryError`; HTTP `429` and `>= 500` set `is_transient = status_code == 429 or status_code >= 500` (true for `429` and `>= 500`, false otherwise). [services/orders-payments/src/orders_payments/adapters/clients/brain_callback_client.py:65-81]
- `FakeWalletRepository.anonymize_user_records` raises `ResourceNotFoundError` if `user_id` has no wallet. [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:245-247]
- `FakeCreditHoldRepository.add` raises `HoldAlreadyActiveError()` if an `ACTIVE` hold already exists for the user. [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:345-351]
- `FakeManualClaimRepository.add` raises `DuplicateClaimOrUtrError` for duplicate active UTRs and `InvalidInputError` for duplicate active claims on the same order. [services/orders-payments/src/orders_payments/adapters/db/fake_uow.py:531-547]

## 9. Tests
- `services/orders-payments/tests/unit/test_callback_client_anonymize_cli_and_settings.py`: `test_1_6_fix1_06_http_callback_client_headers_and_errors` asserts `HttpConversationBrainCallbackClient` paths, headers, and error mapping. [services/orders-payments/tests/unit/test_callback_client_anonymize_cli_and_settings.py:44-45]
- `FakeBrainCallbackClient` and `build_test_harness` are imported and used in unit, contract, and integration test suites under `services/orders-payments/tests/`. [services/orders-payments/tests/unit/test_hold_lifecycle_and_outbox_use_cases.py:10-12] [services/orders-payments/tests/contract/test_orders_api_contract.py:13-13] [services/orders-payments/tests/integration/test_postgres_holds_and_outbox_integration.py:15-15]

## 10. Unknowns and gaps
- NOT_IN_CODE: No retry loop or backoff in `brain_callback_client.py`; callers/outbox handle retries. searched: grep "retry|backoff|sleep|attempt" --path services/orders-payments/src/orders_payments/adapters/clients/brain_callback_client.py
- NOT_IN_CODE: No async locks or concurrency primitives in `fake_uow.py`; it is single-process test state. searched: grep "Lock|Semaphore|mutex|asyncio" --path services/orders-payments/src/orders_payments/adapters/db/fake_uow.py
- UNKNOWN: Runtime behaviour of `SharedHttpClient` (`shared.http_client`) and `httpx.AsyncBaseTransport` is defined outside this shard.
- UNKNOWN: Exact PostgreSQL `server_default` equivalence across all 14 tables in `0001_initial_orders_schema.py` vs ORM `default=` in `models.py` was not diffed column-by-column.
