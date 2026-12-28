---
doc: modules/orders-payments-entry
title: Orders & Payments Entry Layer, HTTP API, Settings, and Workers
kind: module
covers:
  - services/orders-payments/*
  - services/orders-payments/src/*/*.py
  - services/orders-payments/src/*/api/**
  - services/orders-payments/src/*/worker/**
verified: true
---

# Orders & Payments Entry Layer, HTTP API, Settings, and Workers

## 1. Purpose
This shard contains the service packaging, configuration, FastAPI composition root, HTTP API routers and schemas, periodic background worker runner, and anonymization CLI entrypoint for `orders-payments` (`Orders, Payments & Credits Service`). [services/orders-payments/pyproject.toml:1-5] [services/orders-payments/src/orders_payments/__init__.py:1-1] [services/orders-payments/src/orders_payments/main.py:45-49]
The container image runs `alembic upgrade head` and starts `uvicorn --factory orders_payments.main:create_app --host 0.0.0.0 --port 8006` as non-root `appuser`. [services/orders-payments/Dockerfile:24-35]

## 2. Responsibilities and behaviour
- `create_app` configures structured logging for `"orders-payments"`, uses an injected `OrdersContainer` or calls `build_container(settings, enable_background_workers=True)`, attaches `app.state.container`, registers shared exception handlers, and mounts `health_router`, `orders_router`, `webhook_router`, and `admin_router`. [services/orders-payments/src/orders_payments/main.py:21-56]
- The FastAPI `lifespan` seeds database defaults via `seed_defaults(session)` when `resolved_container.session_factory` is not `None`, starts `resolved_container.worker_runner` when present, and calls `await resolved_container.close()` on shutdown. [services/orders-payments/src/orders_payments/main.py:32-43]
- `build_container` constructs the async SQLAlchemy engine (`pool_pre_ping=True`), `ServiceConfigCache(ttl_seconds=30.0)`, `uow_factory`, `check_db_ready`, `alert_sink`, and `HttpConversationBrainCallbackClient`. [services/orders-payments/src/orders_payments/bootstrap.py:118-148]
- `build_container` selects `RazorpayAdapter` when `razorpay_mode` is `"real"` and `FakeRazorpayAdapter` when `"fake"`, wires application use cases, and creates `OrdersWorkerRunner` when `enable_background_workers` is truthy. [services/orders-payments/src/orders_payments/bootstrap.py:158-231]
- `OrdersContainer.close` stops `worker_runner`, closes `callback_client`, closes `payment_gateway` if it is a `RazorpayAdapter`, and disposes `engine`. [services/orders-payments/src/orders_payments/bootstrap.py:107-115]
- Internal `/v1` routes require `CallerServiceDep` (`verify_internal_api_key`) and wrap handlers in `_traced_request`. [services/orders-payments/src/orders_payments/api/router.py:52-55] [services/orders-payments/src/orders_payments/api/router.py:68-73]
- Admin `/v1/admin` routes require `AdminOperatorDep` (`verify_admin_api_key`), except manual-claim approve and reject which call `resolve_claim_decision_operator` to accept either a `token` query parameter (verified via `verify_approval_token`, returning `"signed_link_operator"`) or admin headers. [services/orders-payments/src/orders_payments/api/_deps.py:30-30] [services/orders-payments/src/orders_payments/api/_deps.py:108-130] [services/orders-payments/src/orders_payments/api/admin_router.py:48-116]
- The Razorpay webhook route (`@webhook_router.post("/razorpay")`) reads raw request bytes via `request.body()`, forwards `X-Razorpay-Signature` and `X-Razorpay-Event-Id` to `container.ingest_razorpay_webhook.execute`, returns `WebhookAcceptedResponse`, and logs `"orders_webhook_completed"`. [services/orders-payments/src/orders_payments/api/webhook_router.py:19-63]
- `/healthz` returns `{"status": "ok"}`, and `/readyz` executes `container.check_db_ready()` returning HTTP `200` `{"status": "ok"}` or `503` `{"status": "unavailable"}`. [services/orders-payments/src/orders_payments/api/health_router.py:13-24]
- `OrdersWorkerRunner.start` spawns periodic `asyncio` tasks for `orphan_hold_sweep`, `outbox_dispatch`, and (when provided) `webhook_retry`, `stale_claims_and_orders_expiry`, `credit_lot_expiry`, and `housekeeping_prune`. [services/orders-payments/src/orders_payments/worker/runner.py:67-136]
- Each task wrapper in `services/orders-payments/src/orders_payments/worker/tasks.py` calls its use case `execute()` method and emits an `info` log only when its processed/affected count is greater than `0`. [services/orders-payments/src/orders_payments/worker/tasks.py:27-118]
- `python -m orders_payments.worker.anonymize <user_id> [--force]` builds a container with `enable_background_workers=False`, executes `container.anonymize_user.execute`, prints JSON to stdout returning `0`, or prints JSON error to `sys.stderr` returning `1` on `DomainError`. [services/orders-payments/src/orders_payments/worker/anonymize.py:1-69]

## 3. Public interface

### Entrypoints, DI, Settings, and Workers
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `create_app` | function | `(container: OrdersContainer \| None = None, *, settings: OrdersSettings \| None = None) -> FastAPI` | Creates FastAPI app, wires lifespan, exception handlers, and 4 routers | [services/orders-payments/src/orders_payments/main.py:21-56] |
| `OrdersContainer` | dataclass | `@dataclass(slots=True)` | Holds settings, use cases, clients, worker runner, engine, and `session_factory` | [services/orders-payments/src/orders_payments/bootstrap.py:71-106] |
| `OrdersContainer.close` | method | `async def close(self) -> None` | Stops worker runner and closes HTTP clients and DB engine | [services/orders-payments/src/orders_payments/bootstrap.py:107-115] |
| `build_container` | function | `(settings: OrdersSettings \| None = None, *, enable_background_workers: bool = False) -> OrdersContainer` | Composition root building DB engine, adapters, use cases, and optional worker runner | [services/orders-payments/src/orders_payments/bootstrap.py:118-123] |
| `OrdersSettings` | class | `(BaseSettings)` | Pydantic settings loading env vars with defaults (`extra="ignore"`) | [services/orders-payments/src/orders_payments/settings.py:8-26] |
| `get_container` | function | `(request: Request) -> OrdersContainer` | Extracts `request.app.state.container` | [services/orders-payments/src/orders_payments/api/_deps.py:24-26] |
| `resolve_trace_id` | function | `(x_trace_id: str \| None) -> str` | Strips non-empty header or calls `generate_id("trc_")` | [services/orders-payments/src/orders_payments/api/_deps.py:40-43] |
| `TraceContext` | dataclass | `(trace_id, hold_id=None, order_id=None, claim_id=None)` | Mutable per-request trace metadata | [services/orders-payments/src/orders_payments/api/_deps.py:46-51] |
| `traced_request` | contextmanager | `(*, endpoint, x_trace_id, x_turn_id=None, user_id=None, hold_id=None, order_id=None, claim_id=None) -> Iterator[TraceContext]` | Binds log context, measures `latency_ms`, logs `"orders_request_completed"` | [services/orders-payments/src/orders_payments/api/_deps.py:54-105] |
| `resolve_claim_decision_operator` | async function | `(*, claim_id, action, token, x_admin_api_key, x_operator_id, container) -> str` | Authenticates via signed `token` query param or `verify_admin_api_key` | [services/orders-payments/src/orders_payments/api/_deps.py:108-130] |
| `OrdersWorkerRunner` | class | `(__init__, start, stop, _run_periodic)` | Runs periodic asyncio background tasks during FastAPI lifespan | [services/orders-payments/src/orders_payments/worker/runner.py:31-169] |
| `run_orphan_hold_sweep_once` | async function | `(use_case: ReleaseOrphanHoldsUseCase) -> ReleaseOrphanHoldsResult` | Runs orphan hold sweep and logs `"orphan_holds_released"` if `released_count > 0` | [services/orders-payments/src/orders_payments/worker/tasks.py:27-38] |
| `run_outbox_dispatch_once` | async function | `(use_case: DispatchOutboxBatchUseCase) -> DispatchOutboxBatchResult` | Runs outbox dispatch and logs `"outbox_batch_dispatched"` if `claimed_count > 0` | [services/orders-payments/src/orders_payments/worker/tasks.py:41-54] |
| `run_webhook_retry_once` | async function | `(use_case: ProcessWebhookJobUseCase) -> ProcessWebhookJobResult` | Runs webhook retry and logs `"webhook_jobs_processed"` if `claimed_count > 0` | [services/orders-payments/src/orders_payments/worker/tasks.py:57-70] |
| `run_stale_claims_and_orders_expiry_once` | async function | `(use_case: ExpireStaleClaimsAndOrdersUseCase) -> ExpireStaleClaimsAndOrdersResult` | Expires stale claims/orders and logs if any expired | [services/orders-payments/src/orders_payments/worker/tasks.py:73-84] |
| `run_credit_lot_expiry_once` | async function | `(use_case: ExpireCreditLotsUseCase) -> ExpireCreditLotsResult` | Expires credit lots and logs `"credit_lots_expired"` if `expired_lots_count > 0` | [services/orders-payments/src/orders_payments/worker/tasks.py:87-99] |
| `run_housekeeping_prune_once` | async function | `(use_case: PruneHousekeepingUseCase) -> PruneHousekeepingResult` | Prunes housekeeping tables and logs `"housekeeping_pruned"` if any pruned | [services/orders-payments/src/orders_payments/worker/tasks.py:102-118] |
| `main` | function | `(argv: list[str] \| None = None) -> int` | CLI parser for `<user_id>` and `--force`, runs `_run` via `asyncio.run` | [services/orders-payments/src/orders_payments/worker/anonymize.py:54-65] |

### HTTP Routes
Header aliases `X-Trace-Id`, `X-Turn-Id`, and `X-Idempotency-Key` are defined in `services/orders-payments/src/orders_payments/api/_deps.py`. [services/orders-payments/src/orders_payments/api/_deps.py:31-37]

| Method & Path | Handler | Auth | Key Headers/Query | Source |
|---|---|---|---|---|
| GET `/healthz` | `healthz` | None | — | [services/orders-payments/src/orders_payments/api/health_router.py:13-15] |
| GET `/readyz` | `readyz` | None | — | [services/orders-payments/src/orders_payments/api/health_router.py:18-24] |
| POST `/v1/entitlements/check` | `check_entitlement` | `CallerServiceDep` | `x_trace_id`, `x_turn_id` | [services/orders-payments/src/orders_payments/api/router.py:57-96] |
| POST `/v1/holds` | `reserve_hold` | `CallerServiceDep` | `x_idempotency_key`, `x_trace_id`, `x_turn_id` | [services/orders-payments/src/orders_payments/api/router.py:99-141] |
| POST `/v1/holds/{hold_id}/heartbeat` | `heartbeat_hold` | `CallerServiceDep` | `x_trace_id`, `x_turn_id` | [services/orders-payments/src/orders_payments/api/router.py:144-177] |
| POST `/v1/holds/{hold_id}/commit` | `commit_hold` | `CallerServiceDep` | `x_idempotency_key`, `x_trace_id`, `x_turn_id` | [services/orders-payments/src/orders_payments/api/router.py:180-218] |
| POST `/v1/holds/{hold_id}/release` | `release_hold` | `CallerServiceDep` | `x_idempotency_key`, `x_trace_id`, `x_turn_id` | [services/orders-payments/src/orders_payments/api/router.py:221-261] |
| POST `/v1/credits/spend` | `direct_spend_credits` | `CallerServiceDep` | `x_idempotency_key`, `x_trace_id`, `x_turn_id` | [services/orders-payments/src/orders_payments/api/router.py:264-301] |
| GET `/v1/catalog/offers` | `get_catalog_offers` | `CallerServiceDep` | `user_id`, `promo_code`, `x_trace_id`, `x_turn_id` | [services/orders-payments/src/orders_payments/api/router.py:304-372] |
| GET `/v1/users/{user_id}/balance-history` | `get_balance_history` | `CallerServiceDep` | `limit` (`1..100`, default `20`), `cursor`, `x_trace_id`, `x_turn_id` | [services/orders-payments/src/orders_payments/api/router.py:375-429] |
| POST `/v1/payments/start` | `start_payment` | `CallerServiceDep` | `x_trace_id`, `x_turn_id` | [services/orders-payments/src/orders_payments/api/router.py:432-485] |
| POST `/v1/manual-claims` | `submit_manual_claim` | `CallerServiceDep` | `x_trace_id`, `x_turn_id` | [services/orders-payments/src/orders_payments/api/router.py:488-529] |
| POST `/v1/webhooks/razorpay` | `ingest_razorpay_webhook` | Signature header in use case | `x_razorpay_signature`, `x_razorpay_event_id`, `x_trace_id` | [services/orders-payments/src/orders_payments/api/webhook_router.py:23-63] |
| POST `/v1/admin/manual-claims/{claim_id}/approve` | `approve_manual_claim` | `token` query OR admin headers | `token`, `x_admin_api_key`, `x_operator_id`, `x_trace_id` | [services/orders-payments/src/orders_payments/api/admin_router.py:48-93] |
| POST `/v1/admin/manual-claims/{claim_id}/reject` | `reject_manual_claim` | `token` query OR admin headers | `token`, `x_admin_api_key`, `x_operator_id`, `x_trace_id` | [services/orders-payments/src/orders_payments/api/admin_router.py:96-139] |
| POST `/v1/admin/orders/{order_id}/refund` | `refund_payment_order` | `AdminOperatorDep` | `x_idempotency_key`, `x_trace_id` | [services/orders-payments/src/orders_payments/api/admin_router.py:142-178] |
| POST `/v1/admin/service-orders/{service_order_id}/reverse` | `reverse_service_order` | `AdminOperatorDep` | `x_idempotency_key`, `x_trace_id` | [services/orders-payments/src/orders_payments/api/admin_router.py:181-217] |
| POST `/v1/admin/credits/adjust` | `adjust_credits` | `AdminOperatorDep` | `x_idempotency_key`, `x_trace_id` | [services/orders-payments/src/orders_payments/api/admin_router.py:220-256] |
| GET `/v1/admin/config` | `get_admin_config` | `AdminOperatorDep` | `x_trace_id` | [services/orders-payments/src/orders_payments/api/admin_router.py:259-277] |
| PATCH `/v1/admin/config` | `patch_admin_config` | `AdminOperatorDep` | `x_trace_id` | [services/orders-payments/src/orders_payments/api/admin_router.py:280-302] |
| GET `/v1/admin/metrics` | `get_admin_metrics` | `AdminOperatorDep` | `x_trace_id` | [services/orders-payments/src/orders_payments/api/admin_router.py:305-334] |

## 4. Data and state
HTTP DTOs in `services/orders-payments/src/orders_payments/api/schemas.py` subclass `BaseModel` with `ConfigDict(extra="ignore")`: [services/orders-payments/src/orders_payments/api/schemas.py:14-16]
- Entitlement & spend schemas: `EntitlementCheckRequest`, `EntitlementCheckData`, `DirectSpendRequest` (`action_type: Literal["post_confirm_edit", "profile_unlock"]`), `DirectSpendData`. [services/orders-payments/src/orders_payments/api/schemas.py:14-51]
- Catalog & balance schemas: `PackOfferSchema`, `ActionOfferSchema`, `CatalogOffersData`, `WalletSummarySchema`, `LedgerEntrySchema`, `BalanceHistoryData`. [services/orders-payments/src/orders_payments/api/schemas.py:54-122]
- Hold schemas: `ReserveHoldRequest` (`action_type: Literal["initial_overview", "deep_question", "profile_unlock_and_reading"]`), `ReserveHoldData`, `HeartbeatHoldData`, `CommitHoldData`, `ReleaseHoldRequest`, `ReleaseHoldData`. [services/orders-payments/src/orders_payments/api/schemas.py:125-183]
- Payment, webhook & manual-claim schemas: `StartPaymentRequest` (`channel: str = "whatsapp"`), `StartPaymentData`, `WebhookAcceptedResponse` (`accepted: bool = True`), `SubmitManualClaimRequest`, `SubmitManualClaimData`, `ManualClaimDecisionRequest`, `ApproveManualClaimData`, `RejectManualClaimData`. [services/orders-payments/src/orders_payments/api/schemas.py:186-256]
- Admin schemas: `AdminRefundOrderRequest`, `AdminRefundOrderData`, `AdminReverseServiceOrderRequest` (`emit_released_signal: bool = True`), `AdminReverseServiceOrderData`, `AdminAdjustCreditsRequest` (`emit_released_signal: bool = False`, validator `_validate_non_zero` rejects `credits_delta == 0`), `AdminAdjustCreditsData`, `AdminConfigPatchRequest` (11 optional fields; 6 numeric fields have `ge=1` or `ge=0` constraints), `AdminMetricsData`. [services/orders-payments/src/orders_payments/api/schemas.py:259-342]
- `OrdersWorkerRunner` holds in-memory `self._tasks: list[asyncio.Task[None]]` and `self._stop_event = asyncio.Event()`. [services/orders-payments/src/orders_payments/worker/runner.py:64-65]

## 5. Key flows

### Application startup and shutdown
1. `create_app` calls `configure_logging("orders-payments")` and builds or reuses `OrdersContainer` with `enable_background_workers=True` when constructing the default container. [services/orders-payments/src/orders_payments/main.py:21-30]
2. On lifespan enter, if `session_factory` is present, it opens a session, calls `await seed_defaults(session)`, and commits. [services/orders-payments/src/orders_payments/main.py:34-37]
3. If `worker_runner` is present, it calls `resolved_container.worker_runner.start()`. [services/orders-payments/src/orders_payments/main.py:38-39]
4. On lifespan exit, `await resolved_container.close()` stops worker tasks, closes `callback_client` and `RazorpayAdapter`, and disposes `engine`. [services/orders-payments/src/orders_payments/main.py:42-43] [services/orders-payments/src/orders_payments/bootstrap.py:107-115]

### Periodic worker loop
1. `start` is a no-op if `self._tasks` is already populated; otherwise it clears `_stop_event` and creates asyncio tasks for configured jobs. [services/orders-payments/src/orders_payments/worker/runner.py:67-136]
2. `_run_periodic` runs `await fn()` while `_stop_event` is unset; `asyncio.CancelledError` is re-raised; other `Exception` instances are logged via `logger.exception("orders_worker_loop_error", ...)`. [services/orders-payments/src/orders_payments/worker/runner.py:149-167]
3. Between iterations it waits on `self._stop_event.wait()` with `timeout=interval_sec`, suppressing `TimeoutError`. [services/orders-payments/src/orders_payments/worker/runner.py:168-169]
4. `stop` sets `_stop_event`, cancels every task, awaits each with `suppress(asyncio.CancelledError)`, and clears `self._tasks`. [services/orders-payments/src/orders_payments/worker/runner.py:138-147]

### Traced HTTP request
1. `traced_request` resolves `trace_id`, binds `trace_id`, `turn_id`, and `user_id` into log context, and records `time.perf_counter()`. [services/orders-payments/src/orders_payments/api/_deps.py:65-78]
2. On `DomainError`, it sets `status = exc.domain_status` and re-raises for the shared FastAPI exception handler. [services/orders-payments/src/orders_payments/api/_deps.py:81-83] [services/orders-payments/src/orders_payments/main.py:51-51]
3. In `finally`, it computes `latency_ms` and logs `"orders_request_completed"` with optional `user_id`, `hold_id`, `order_id`, and `claim_id`. [services/orders-payments/src/orders_payments/api/_deps.py:84-105]

## 6. Dependencies
- Internal (`libs/shared`): `shared.alerts` (`AlertSink`, `build_alert_sink`), `shared.auth` (`verify_admin_api_key`, `verify_internal_api_key`), `shared.envelope` (`ApiResponse`, `Money`), `shared.errors` (`DomainError`, `register_exception_handlers`), `shared.ids` (`generate_id`), `shared.logging` (`bind_log_context`, `configure_logging`, `get_logger`). [services/orders-payments/src/orders_payments/bootstrap.py:8-8] [services/orders-payments/src/orders_payments/api/_deps.py:14-17] [services/orders-payments/src/orders_payments/api/router.py:8-9] [services/orders-payments/src/orders_payments/main.py:9-10]
- Internal (`orders_payments`): `adapters.clients.brain_callback_client`, `adapters.db.defaults`, `adapters.db.repositories`, `adapters.db.seed`, `adapters.db.uow`, `adapters.providers.fake_razorpay_adapter`, `adapters.providers.razorpay_adapter`, `application.*`, `domain.approval_token`, `domain.discount_engine`, `domain.entities`, `domain.entitlement_pipeline`, and `ports.providers`. [services/orders-payments/src/orders_payments/bootstrap.py:17-68] [services/orders-payments/src/orders_payments/main.py:12-18] [services/orders-payments/src/orders_payments/api/_deps.py:20-21]
- External packages from `pyproject.toml`: `alembic>=1.14`, `pydantic-settings>=2.7`, `shared` (workspace), `uvicorn>=0.34`, Python `>=3.13,<3.14`. [services/orders-payments/pyproject.toml:5-14]
- External libraries imported directly in this shard: `fastapi`, `pydantic`, `pydantic_settings`, `sqlalchemy`. [services/orders-payments/src/orders_payments/main.py:8-8] [services/orders-payments/src/orders_payments/api/_deps.py:13-13] [services/orders-payments/src/orders_payments/settings.py:5-5] [services/orders-payments/src/orders_payments/bootstrap.py:9-15]

## 7. Configuration
`OrdersSettings` (`extra="ignore"`) declares: [services/orders-payments/src/orders_payments/settings.py:8-26]
- `database_url`: `"postgresql+asyncpg://postgres:postgres@localhost:5433/db_orders"` [services/orders-payments/src/orders_payments/settings.py:11-13]
- `port`: `8006` [services/orders-payments/src/orders_payments/settings.py:14-14]
- `internal_api_key`: `""` [services/orders-payments/src/orders_payments/settings.py:15-15]
- `admin_api_key`: `""` [services/orders-payments/src/orders_payments/settings.py:16-16]
- `conversation_brain_base_url`: `"http://conversation-brain:8004"` [services/orders-payments/src/orders_payments/settings.py:17-17]
- `razorpay_mode`: `"real"` (`"fake"` falls back to `"test-razorpay-webhook-secret"` when `razorpay_webhook_secret` is empty) [services/orders-payments/src/orders_payments/settings.py:18-18] [services/orders-payments/src/orders_payments/bootstrap.py:166-171]
- `razorpay_key_id`: `""`, `razorpay_key_secret`: `""`, `razorpay_webhook_secret`: `""` [services/orders-payments/src/orders_payments/settings.py:19-21]
- `approval_token_secret`: `""`, `anonymization_salt`: `""` [services/orders-payments/src/orders_payments/settings.py:22-23]
- `public_admin_base_url`: `"http://localhost:8006"` [services/orders-payments/src/orders_payments/settings.py:24-24]
- `alert_webhook_url`: `""`, `log_level`: `"INFO"` [services/orders-payments/src/orders_payments/settings.py:25-26]

`OrdersWorkerRunner.__init__` interval defaults: `orphan_sweep_interval_sec=30.0`, `outbox_poll_interval_sec=5.0`, `webhook_retry_interval_sec=5.0`, `claim_expiry_interval_sec=300.0`, `lot_expiry_interval_sec=86400.0`, `housekeeping_interval_sec=86400.0`. [services/orders-payments/src/orders_payments/worker/runner.py:45-50]
`services/orders-payments/alembic.ini` sets `script_location = alembic` and `prepend_sys_path = src`. [services/orders-payments/alembic.ini:1-4]

## 8. Errors and edge cases handled
- Unsupported `RAZORPAY_MODE` raises `ValueError` in `build_container`. [services/orders-payments/src/orders_payments/bootstrap.py:172-176]
- `check_db_ready` catches any `Exception` during `SELECT 1` and returns `False`, causing `/readyz` to respond `503`. [services/orders-payments/src/orders_payments/bootstrap.py:134-140] [services/orders-payments/src/orders_payments/api/health_router.py:22-23]
- `IdempotencyKeyHeader` enforces `strip_whitespace=True, min_length=1`. [services/orders-payments/src/orders_payments/api/_deps.py:33-37]
- `AdminAdjustCreditsRequest._validate_non_zero` raises `ValueError("credits_delta must be non-zero")`. [services/orders-payments/src/orders_payments/api/schemas.py:301-306]
- `_run` in `services/orders-payments/src/orders_payments/worker/anonymize.py` catches `DomainError`, prints JSON error output to `sys.stderr`, returns exit code `1`, and closes the container in `finally`. [services/orders-payments/src/orders_payments/worker/anonymize.py:21-51]
- `OrdersWorkerRunner._run_periodic` catches non-cancellation `Exception` instances so a single failing iteration does not terminate the loop. [services/orders-payments/src/orders_payments/worker/runner.py:159-167]
- `services/orders-payments/src/orders_payments/worker/__init__.py` and `services/orders-payments/src/orders_payments/api/__init__.py` contain only module docstrings. [services/orders-payments/src/orders_payments/worker/__init__.py:1-1] [services/orders-payments/src/orders_payments/api/__init__.py:1-1]

## 9. Tests
- `services/orders-payments/tests/contract/test_orders_api_contract.py`: `test_1_5a_03_entitlements_check_ineligible_returns_http_200_envelope`, `test_1_5a_15_auth_validation_service_disabled_and_8_status_mappings`, `test_1_5a_18_health_readyz_and_structured_logs_zero_secret_leak`. [services/orders-payments/tests/contract/test_orders_api_contract.py:47-47] [services/orders-payments/tests/contract/test_orders_api_contract.py:93-93] [services/orders-payments/tests/contract/test_orders_api_contract.py:216-216]
- `services/orders-payments/tests/contract/test_holds_api_contract.py`: `test_1_5b_08_service_disabled_kill_switch_on_holds`, `test_1_5b_11_holds_auth_validation_insufficient_credits_and_structured_logs`. [services/orders-payments/tests/contract/test_holds_api_contract.py:49-49] [services/orders-payments/tests/contract/test_holds_api_contract.py:147-147]
- `services/orders-payments/tests/contract/test_payments_and_webhooks_contract.py`: `test_1_6a_08_payments_start_and_webhook_auth_validation_kill_switch_logs`. [services/orders-payments/tests/contract/test_payments_and_webhooks_contract.py:42-42]
- `services/orders-payments/tests/contract/test_admin_and_manual_claims_contract.py`: `test_1_6b_11_status_codes_admin_auth_validation_logs_and_docker`. [services/orders-payments/tests/contract/test_admin_and_manual_claims_contract.py:48-48]
- `services/orders-payments/tests/unit/test_callback_client_anonymize_cli_and_settings.py`: `test_1_6_fix1_07_anonymize_cli_main_success_force_and_failure` and `OrdersSettings` defaults check. [services/orders-payments/tests/unit/test_callback_client_anonymize_cli_and_settings.py:178-178] [services/orders-payments/tests/unit/test_callback_client_anonymize_cli_and_settings.py:248-248]
- `services/orders-payments/tests/unit/test_manual_claims_admin_expiry_and_anonymize_use_cases.py`: `test_1_6b_10f_worker_runner_lifecycle_and_task_registration`. [services/orders-payments/tests/unit/test_manual_claims_admin_expiry_and_anonymize_use_cases.py:682-682]

## 10. Unknowns and gaps
- NOT_IN_CODE: no rate limiting or CORS middleware in `services/orders-payments/src/orders_payments/api`. searched: `grep.py "rate.?limit|throttle|CORSMiddleware|cors" --path services/orders-payments/src/orders_payments/api` (0 matches).
- `services/orders-payments/README.md`: lines 121-147 not analysed; lines 1-120 describe architecture and environment variables. [services/orders-payments/README.md:1-3]
- UNKNOWN: `shared.auth`, `shared.errors`, `shared.alerts`, and downstream `orders_payments.application.*` / `adapters.*` / `domain.*` behaviours are outside this shard's `covers`.
- `services/orders-payments/src/orders_payments/api/admin_router.py`: `patch_admin_config` passes `body.model_dump(exclude_none=True)` to `config_use_case.patch_config`; allowed-key validation is performed inside `ConfigUseCase`, outside this shard. [services/orders-payments/src/orders_payments/api/admin_router.py:294-297] [services/orders-payments/src/orders_payments/bootstrap.py:211-214]
