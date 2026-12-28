---
doc: modules/orders-payments-domain
title: Orders & Payments Domain and Ports
kind: module
covers:
  - services/orders-payments/src/*/domain/**
  - services/orders-payments/src/*/ports/**
verified: true
---

# Orders & Payments Domain and Ports

## 1. Purpose
Pure domain layer for orders-payments. [services/orders-payments/src/orders_payments/domain/__init__.py:1-1]
Ports package for orders-payments defining async repository, unit-of-work, payment gateway, and callback protocols. [services/orders-payments/src/orders_payments/ports/__init__.py:1-1]

## 2. Responsibilities and behaviour
- Defines `OrdersStatus` as the 8-status `StrEnum` vocabulary (`Success`, `Insufficient Credits`, `Hold Already Active`, `Hold Expired / Not Found`, `Duplicate Claim / UTR`, `Invalid Input`, `Payment Provider Unavailable`, `Service Disabled`). [services/orders-payments/src/orders_payments/domain/entities.py:11-21]
- Maps domain failures to typed `DomainError` subclasses with fixed `http_status`, `domain_status`, and `code` values. [services/orders-payments/src/orders_payments/domain/errors.py:12-24]
- Enforces explicit state transitions for `CreditHoldStatus`, `ServiceOrderStatus`, `PaymentOrderStatus`, and `ManualClaimStatus` via `_CREDIT_HOLD_TRANSITIONS`, `_SERVICE_ORDER_TRANSITIONS`, `_PAYMENT_ORDER_TRANSITIONS`, and `_MANUAL_CLAIM_TRANSITIONS`. [services/orders-payments/src/orders_payments/domain/state_machine.py:13-85]
- Explicitly forbids `EXPIRED` -> `PAID` on `PaymentOrderStatus` per comment `D-021`. [services/orders-payments/src/orders_payments/domain/state_machine.py:46-72]
- Allocates credits across non-expired `CreditLot` rows using `expires_at ASC NULLS LAST`, breaking ties by `created_at` then `id`. [services/orders-payments/src/orders_payments/domain/ledger_rules.py:21-51]
- Computes canonical SHA-256 request hashes, exponential outbox backoff delays capped at `1800` seconds, hold-ceiling checks, and parses persisted `lot_allocations_json` entries. [services/orders-payments/src/orders_payments/domain/ledger_rules.py:72-114]
- Signs and verifies action-bound HMAC-SHA256 approval tokens for manual claim `approve` or `reject` actions, validating signature via `hmac.compare_digest`, `claim_id`, `action`, and expiry. [services/orders-payments/src/orders_payments/domain/approval_token.py:33-123]
- Formats integer paise as rupee strings without floats, builds `upi://pay?` deep links, derives concise `SM-` reference codes up to 24 chars, and normalizes/validates UTR strings against `^[A-Z0-9]{12,22}$`. [services/orders-payments/src/orders_payments/domain/upi_link.py:10-71]
- Provides `DiscountEngine` as a v1 no-op returning `discount_minor=0`, `discount_credits=0`, `applied_discounts=[]`. [services/orders-payments/src/orders_payments/domain/discount_engine.py:18-34]
- Provides `EntitlementPipeline` running ordered `EntitlementStep` instances where the first non-`None` decision wins, defaulting to `(DailyPassStubStep(), WalletBalanceStep())`. [services/orders-payments/src/orders_payments/domain/entitlement_pipeline.py:58-73]
- Declares `OrdersUnitOfWork` protocol exposing 13 repository properties plus async context manager, `commit`, and `rollback`. [services/orders-payments/src/orders_payments/ports/repositories.py:297-348]
- Declares `PaymentGatewayAdapter` protocol for external payment link creation and webhook signature verification. [services/orders-payments/src/orders_payments/ports/providers.py:17-38]
- Declares `ConversationBrainCallbackClient` protocol and `CallbackDeliveryError` exception for outbound callbacks. [services/orders-payments/src/orders_payments/ports/clients.py:10-36]

## 3. Public interface
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `sign_approval_token` | function | `(*, claim_id: str, action: str, expires_at: datetime, secret: str) -> str` | Builds base64url JSON payload signed with HMAC-SHA256; rejects blank `claim_id`, invalid `action`, or empty `secret`. | [services/orders-payments/src/orders_payments/domain/approval_token.py:33-66] |
| `verify_approval_token` | function | `(*, token: str, expected_claim_id: str, expected_action: str, secret: str, now: datetime) -> ApprovalTokenPayload` | Checks token structure, HMAC signature, JSON schema, `claim_id`, `action`, and expiry (`int(now.timestamp()) > exp`). | [services/orders-payments/src/orders_payments/domain/approval_token.py:69-123] |
| `ApprovalTokenPayload` | dataclass | `(claim_id: str, action: str, exp: int)` | Frozen slotted payload dataclass for decoded approval tokens. | [services/orders-payments/src/orders_payments/domain/approval_token.py:17-21] |
| `DiscountEvaluation` | dataclass | `(discount_minor: int = 0, discount_credits: int = 0, applied_discounts: list[dict[str, Any]])` | Frozen slotted discount evaluation result. | [services/orders-payments/src/orders_payments/domain/discount_engine.py:11-15] |
| `DiscountEngine.evaluate_item` | method | `(self, *, item: CatalogItem, rules: list[DiscountRule], user_id: str, promo_code: str | None = None) -> DiscountEvaluation` | Ignores inputs and returns zero discount (comment cites `D-021`). | [services/orders-payments/src/orders_payments/domain/discount_engine.py:21-34] |
| `EntitlementContext` | dataclass | `(user_id, action_type, credits_required, available_credits, held_credits, is_free_allowance=False)` | Frozen slotted input to entitlement evaluation steps. | [services/orders-payments/src/orders_payments/domain/entitlement_pipeline.py:12-19] |
| `EntitlementDecision` | dataclass | `(eligible: bool, credits_required: int, shortfall_credits: int)` | Frozen slotted output of entitlement evaluation. | [services/orders-payments/src/orders_payments/domain/entitlement_pipeline.py:22-26] |
| `EntitlementStep` | Protocol | `evaluate(self, ctx: EntitlementContext) -> EntitlementDecision | None` | Step contract evaluated by the entitlement pipeline. | [services/orders-payments/src/orders_payments/domain/entitlement_pipeline.py:29-30] |
| `DailyPassStubStep` | class | `evaluate(self, ctx: EntitlementContext) -> EntitlementDecision | None` | Pass-through stub always returning `None`. | [services/orders-payments/src/orders_payments/domain/entitlement_pipeline.py:33-37] |
| `WalletBalanceStep` | class | `evaluate(self, ctx: EntitlementContext) -> EntitlementDecision | None` | Grants immediately if `is_free_allowance` or `credits_required <= 0`; else computes `shortfall`. | [services/orders-payments/src/orders_payments/domain/entitlement_pipeline.py:40-55] |
| `EntitlementPipeline` | class | `__init__(steps=None)`, `evaluate(ctx) -> EntitlementDecision` | Evaluates steps in order; falls back to `WalletBalanceStep` if all return `None`. | [services/orders-payments/src/orders_payments/domain/entitlement_pipeline.py:58-73] |
| `LotAllocation` | dataclass | `(lot_id: str, credits_taken: int)` | Frozen slotted allocation from a single lot. | [services/orders-payments/src/orders_payments/domain/ledger_rules.py:14-18] |
| `allocate_fifo_lots` | function | `(lots: list[CreditLot], credits_needed: int, *, now: datetime) -> list[LotAllocation]` | Allocates oldest-expiring eligible lots; raises `InsufficientCreditsError` on shortfall. | [services/orders-payments/src/orders_payments/domain/ledger_rules.py:21-69] |
| `compute_request_hash` | function | `(payload: dict[str, Any]) -> str` | Returns SHA-256 hex digest of sorted, compact, ASCII-escaped JSON. | [services/orders-payments/src/orders_payments/domain/ledger_rules.py:72-80] |
| `OUTBOX_BACKOFF_SCHEDULE_SEC` | const | `tuple[int, ...]` | `(5, 15, 45, 120, 300, 900, 1800)` seconds. | [services/orders-payments/src/orders_payments/domain/ledger_rules.py:83-83] |
| `compute_outbox_backoff_seconds` | function | `(attempt_number: int) -> int` | Indexes `OUTBOX_BACKOFF_SCHEDULE_SEC` clamping at first/last element. | [services/orders-payments/src/orders_payments/domain/ledger_rules.py:86-91] |
| `is_hold_ceiling_exceeded` | function | `(expires_at: datetime, *, now: datetime) -> bool` | Returns `now >= expires_at`. | [services/orders-payments/src/orders_payments/domain/ledger_rules.py:94-96] |
| `parse_lot_allocations` | function | `(raw: list[dict[str, Any]]) -> list[LotAllocation]` | Validates `lot_id` (non-blank `str`) and `credits` (positive non-bool `int`). | [services/orders-payments/src/orders_payments/domain/ledger_rules.py:99-114] |
| `assert_credit_hold_transition` | function | `(current: CreditHoldStatus, target: CreditHoldStatus) -> None` | Raises `InvalidStateTransitionError` if `target` is not in `_CREDIT_HOLD_TRANSITIONS[current]`. | [services/orders-payments/src/orders_payments/domain/state_machine.py:88-93] |
| `assert_service_order_transition` | function | `(current: ServiceOrderStatus, target: ServiceOrderStatus) -> None` | Raises `InvalidStateTransitionError` if `target` is not in `_SERVICE_ORDER_TRANSITIONS[current]`. | [services/orders-payments/src/orders_payments/domain/state_machine.py:96-101] |
| `assert_payment_order_transition` | function | `(current: PaymentOrderStatus, target: PaymentOrderStatus) -> None` | Raises `InvalidStateTransitionError` if `target` is not in `_PAYMENT_ORDER_TRANSITIONS[current]`. | [services/orders-payments/src/orders_payments/domain/state_machine.py:104-109] |
| `assert_manual_claim_transition` | function | `(current: ManualClaimStatus, target: ManualClaimStatus) -> None` | Raises `InvalidStateTransitionError` if `target` is not in `_MANUAL_CLAIM_TRANSITIONS[current]`. | [services/orders-payments/src/orders_payments/domain/state_machine.py:112-119] |
| `format_paise_as_rupees` | function | `(amount_minor: int) -> str` | Converts non-negative non-bool integer paise via `divmod(amount_minor, 100)`. | [services/orders-payments/src/orders_payments/domain/upi_link.py:13-18] |
| `build_upi_deep_link` | function | `(*, vpa, payee_name, amount_minor, reference_code, currency='INR') -> str` | Encodes `upi://pay?` URI with `pa`, `pn`, `am`, `cu`, `tn`, `tr` query params. | [services/orders-payments/src/orders_payments/domain/upi_link.py:21-54] |
| `generate_reference_code` | function | `(order_id: str) -> str` | Strips `ord_` and `-`, uppercases, takes first 4 + last 12 chars if len >= 16, prefixes `SM-`, caps at 24. | [services/orders-payments/src/orders_payments/domain/upi_link.py:57-61] |
| `normalize_and_validate_utr` | function | `(raw_utr: str) -> str` | Strips whitespace and `-`, uppercases, validates `^[A-Z0-9]{12,22}$`. | [services/orders-payments/src/orders_payments/domain/upi_link.py:64-71] |
| `CallbackDeliveryError` | exception | `(message: str, *, status_code: int | None = None, is_transient: bool = True)` | Raised on callback HTTP delivery failure. | [services/orders-payments/src/orders_payments/ports/clients.py:10-22] |
| `ConversationBrainCallbackClient` | Protocol | `send_payment_confirmed`, `send_credits_released` | Outbound async callback contract accepting `SignalEnvelope[dict[str, Any]]`. | [services/orders-payments/src/orders_payments/ports/clients.py:25-36] |
| `PaymentLinkResult` | dataclass | `(provider_link_id: str, payment_url: str, expires_at: datetime)` | Frozen slotted result from gateway link creation. | [services/orders-payments/src/orders_payments/ports/providers.py:10-14] |
| `PaymentGatewayAdapter` | Protocol | `create_payment_link`, `verify_webhook_signature` | External payment gateway port for link creation and signature checks. | [services/orders-payments/src/orders_payments/ports/providers.py:17-38] |
| `OperationalMetricsSnapshot` | dataclass | `(total_revenue_minor, currency, pending_claims_count, active_holds_count, credits_granted, credits_spent, credits_released, credits_refunded)` | Frozen slotted aggregate metrics dataclass. | [services/orders-payments/src/orders_payments/ports/repositories.py:28-37] |
| `OrdersUnitOfWork` | Protocol | async context manager + `commit`/`rollback` + 13 repo properties | Exposes `wallets`, `catalog`, `discounts`, `service_orders`, `holds`, `outbox`, `payment_orders`, `manual_claims`, `webhook_jobs`, `idempotency`, `config`, `metrics`, `housekeeping`. | [services/orders-payments/src/orders_payments/ports/repositories.py:297-348] |

## 4. Data and state
All enums inherit `StrEnum` in `services/orders-payments/src/orders_payments/domain/entities.py`. [services/orders-payments/src/orders_payments/domain/entities.py:1-11]
All entity classes use `@dataclass(slots=True)`. [services/orders-payments/src/orders_payments/domain/entities.py:109-110]

- Enums: `OrdersStatus` (8 values), `ItemKind` (`credit_pack`, `billable_action`), `ActionType` (5 values), `GrantSourceType` (4 values), `LedgerEntryType` (9 values), `CreditHoldStatus` (4 values), `ServiceOrderStatus` (5 values), `PaymentOrderStatus` (7 values), `ManualClaimStatus` (4 values), `OutboxStatus` (4 values), `PaymentMode` (`razorpay`, `manual_upi`), `WebhookJobStatus` (6 values). [services/orders-payments/src/orders_payments/domain/entities.py:11-106]
- `CatalogItem`: `id`, `item_kind`, `display_name`, `credits_amount`, `description`, `badge`, `display_order`, `is_active`, `price_minor`, `mrp_minor`, `currency` (`"INR"`), `default_expiry_days`, `metadata_json`, `created_at`, `updated_at`. [services/orders-payments/src/orders_payments/domain/entities.py:109-125]
- `DiscountRule`: `id`, `name`, `rule_type`, `applies_to_kind`, `discount_mode`, `discount_value`, `code`, `target_item_ids`, `is_stackable`, `allow_stack_with_exclusive`, `priority` (`100`), `min_floor_minor` (`0`), `min_floor_credits` (`1`), `starts_at`, `ends_at`, `is_active`. [services/orders-payments/src/orders_payments/domain/entities.py:128-145]
- `UserWallet`: `user_id`, `available_credits`, `held_credits`, `welcome_granted`, `free_edits_used`, `paid_orders_count`, `locked_first_time_discount_id`, `is_anonymized`, `created_at`, `updated_at`. [services/orders-payments/src/orders_payments/domain/entities.py:148-159]
- `CreditLot`: `id`, `user_id`, `source_type`, `initial_credits`, `remaining_credits`, `created_at`, `source_ref_id`, `expires_at`. [services/orders-payments/src/orders_payments/domain/entities.py:162-171]
- `UnlockedProfile`: `user_id`, `profile_id`, `service_order_id`, `unlocked_at`. [services/orders-payments/src/orders_payments/domain/entities.py:174-179]
- `ServiceOrder`: `id`, `user_id`, `action_type`, `status`, `original_credits`, `discount_credits`, `final_credits`, `hold_id`, `profile_id`, `turn_id`, `applied_discounts_json`, `reversal_reason`, `created_at`, `updated_at`. [services/orders-payments/src/orders_payments/domain/entities.py:182-197]
- `CreditLedgerEntry`: `id`, `user_id`, `entry_type`, `credits_delta`, `held_delta`, `balance_available_after`, `balance_held_after`, `actor`, `reason`, `created_at`, `hold_id`, `payment_order_id`, `service_order_id`, `metadata_json`. [services/orders-payments/src/orders_payments/domain/entities.py:200-215]
- `IdempotencyRecord`: `operation`, `idempotency_key`, `request_hash`, `http_status`, `response_json`, `created_at`, `expires_at`. [services/orders-payments/src/orders_payments/domain/entities.py:218-226]
- `CreditHold`: `id`, `user_id`, `service_order_id`, `action_type`, `credits_held`, `lot_allocations_json`, `status`, `last_heartbeat_at`, `expires_at`, `created_at`, `updated_at`, `profile_id`, `turn_id`, `release_reason`, `closed_at`. [services/orders-payments/src/orders_payments/domain/entities.py:229-245]
- `CallbackOutboxEntry`: `id`, `event_id`, `event_type`, `target_endpoint`, `trace_id`, `payload_json`, `status`, `attempts`, `run_at`, `created_at`, `updated_at`, `turn_id`, `locked_until`, `last_error`. [services/orders-payments/src/orders_payments/domain/entities.py:248-263]
- `PaymentOrder`: `id`, `reference_code`, `user_id`, `pack_id`, `credits_to_grant`, `original_amount_minor`, `discount_amount_minor`, `final_amount_minor`, `payment_mode`, `status`, `created_at`, `updated_at`, `channel` (`"whatsapp"`), `currency` (`"INR"`), `applied_discounts_json`, `provider_link_id`, `provider_payment_id`, `payment_url`, `link_expires_at`, `verification_source`, `verified_by`, `refund_note`, `paid_at`. [services/orders-payments/src/orders_payments/domain/entities.py:266-290]
- `WebhookJob`: `id`, `provider`, `provider_event_id`, `event_type`, `payload_json`, `status`, `attempts`, `run_at`, `created_at`, `updated_at`, `locked_until`, `last_error`. [services/orders-payments/src/orders_payments/domain/entities.py:293-306]
- `ManualPaymentClaim`: `id`, `order_id`, `user_id`, `utr_normalized`, `status`, `expires_at`, `created_at`, `updated_at`, `operator_id`, `operator_note`, `decided_at`. [services/orders-payments/src/orders_payments/domain/entities.py:309-321]

Repository protocols declared in `services/orders-payments/src/orders_payments/ports/repositories.py`: [services/orders-payments/src/orders_payments/ports/repositories.py:1-1]
- `WalletRepository` [services/orders-payments/src/orders_payments/ports/repositories.py:40-99]
- `CatalogRepository` [services/orders-payments/src/orders_payments/ports/repositories.py:102-108]
- `DiscountRepository` [services/orders-payments/src/orders_payments/ports/repositories.py:111-112]
- `ServiceOrderRepository` [services/orders-payments/src/orders_payments/ports/repositories.py:115-122]
- `CreditHoldRepository` [services/orders-payments/src/orders_payments/ports/repositories.py:125-142]
- `CallbackOutboxRepository` [services/orders-payments/src/orders_payments/ports/repositories.py:145-156]
- `PaymentOrderRepository` [services/orders-payments/src/orders_payments/ports/repositories.py:159-200]
- `ManualClaimRepository` [services/orders-payments/src/orders_payments/ports/repositories.py:203-232]
- `WebhookJobRepository` [services/orders-payments/src/orders_payments/ports/repositories.py:235-251]
- `IdempotencyRepository` [services/orders-payments/src/orders_payments/ports/repositories.py:254-268]
- `ConfigRepository` [services/orders-payments/src/orders_payments/ports/repositories.py:271-284]
- `MetricsRepository` [services/orders-payments/src/orders_payments/ports/repositories.py:287-288]
- `HousekeepingRepository` [services/orders-payments/src/orders_payments/ports/repositories.py:291-294]

## 5. Key flows
### FIFO lot allocation (`allocate_fifo_lots`)
1. Reject negative `credits_needed` with `InvalidInputError`; return `[]` if `0`. [services/orders-payments/src/orders_payments/domain/ledger_rules.py:33-36]
2. Filter to lots with `remaining_credits > 0` and either `expires_at is None` or `expires_at > now`. [services/orders-payments/src/orders_payments/domain/ledger_rules.py:38-43]
3. Sort by `(lot.expires_at is None, lot.expires_at or datetime.max.replace(tzinfo=UTC), lot.created_at, lot.id)`. [services/orders-payments/src/orders_payments/domain/ledger_rules.py:44-51]
4. Greedily take `min(lot.remaining_credits, remaining)` until `remaining == 0` or lots are exhausted. [services/orders-payments/src/orders_payments/domain/ledger_rules.py:53-61]
5. If `remaining > 0`, raise `InsufficientCreditsError` with `details={"shortfall_credits": remaining}`. [services/orders-payments/src/orders_payments/domain/ledger_rules.py:63-67]

### Approval token sign and verify
1. `sign_approval_token` validates non-empty `claim_id`, `action` in `_VALID_ACTIONS`, and non-empty `secret`, raising `InvalidInputError` otherwise. [services/orders-payments/src/orders_payments/domain/approval_token.py:41-48]
2. Serializes `action`, `claim_id`, `exp` with compact sorted JSON, base64url-encodes it without padding, and appends `.` plus base64url HMAC-SHA256 digest. [services/orders-payments/src/orders_payments/domain/approval_token.py:50-66]
3. `verify_approval_token` rejects missing tokens/secret, malformed `.`-split parts, or mismatched signatures (using `hmac.compare_digest`) with `InvalidApprovalTokenError`. [services/orders-payments/src/orders_payments/domain/approval_token.py:77-96]
4. Base64url-decodes and JSON-parses the payload, checks field types (excluding `bool` for `exp`), matches `expected_claim_id` and `expected_action`, and rejects `int(now.timestamp()) > exp`. [services/orders-payments/src/orders_payments/domain/approval_token.py:98-123]

## 6. Dependencies
- Internal: `shared.errors.DomainError` imported by `services/orders-payments/src/orders_payments/domain/errors.py`. [services/orders-payments/src/orders_payments/domain/errors.py:7-7]
- Internal: `shared.envelope.SignalEnvelope` imported by `services/orders-payments/src/orders_payments/ports/clients.py`. [services/orders-payments/src/orders_payments/ports/clients.py:7-7]
- Intra-shard: `services/orders-payments/src/orders_payments/ports/repositories.py` imports entities from `orders_payments.domain.entities`. [services/orders-payments/src/orders_payments/ports/repositories.py:10-25]
- External: Python standard library only (`base64`, `hashlib`, `hmac`, `json`, `dataclasses`, `datetime`). [services/orders-payments/src/orders_payments/domain/approval_token.py:5-10]
- NOT_IN_CODE: No database drivers, HTTP clients, or logging libraries are imported in `domain/`. searched: `grep.py "sqlalchemy|asyncpg|httpx|logging|logger" --path services/orders-payments/src/orders_payments/domain`

## 7. Configuration
- NOT_IN_CODE: No environment variables or settings objects are read in `domain/` or `ports/`. searched: `grep.py "os\.getenv|environ|settings|BaseSettings" --path services/orders-payments/src/orders_payments/domain` and `--path services/orders-payments/src/orders_payments/ports`

## 8. Errors and edge cases handled
| Error class | HTTP | `domain_status` | `code` | Source |
|---|---|---|---|---|
| `InsufficientCreditsError` | `409` | `OrdersStatus.INSUFFICIENT_CREDITS` | `INSUFFICIENT_CREDITS` | [services/orders-payments/src/orders_payments/domain/errors.py:12-24] |
| `HoldAlreadyActiveError` | `409` | `OrdersStatus.HOLD_ALREADY_ACTIVE` | `HOLD_ALREADY_ACTIVE` | [services/orders-payments/src/orders_payments/domain/errors.py:27-39] |
| `HoldExpiredOrNotFoundError` | `404` | `OrdersStatus.HOLD_EXPIRED_OR_NOT_FOUND` | `HOLD_EXPIRED_OR_NOT_FOUND` | [services/orders-payments/src/orders_payments/domain/errors.py:42-54] |
| `DuplicateClaimOrUtrError` | `409` | `OrdersStatus.DUPLICATE_CLAIM_OR_UTR` | `DUPLICATE_CLAIM_OR_UTR` | [services/orders-payments/src/orders_payments/domain/errors.py:57-69] |
| `InvalidInputError` | `400` | `OrdersStatus.INVALID_INPUT` | `INVALID_INPUT` | [services/orders-payments/src/orders_payments/domain/errors.py:72-84] |
| `PaymentProviderUnavailableError` | `503` | `OrdersStatus.PAYMENT_PROVIDER_UNAVAILABLE` | `PAYMENT_PROVIDER_UNAVAILABLE` | [services/orders-payments/src/orders_payments/domain/errors.py:87-99] |
| `ServiceDisabledError` | `503` | `OrdersStatus.SERVICE_DISABLED` | `SERVICE_DISABLED` | [services/orders-payments/src/orders_payments/domain/errors.py:102-114] |
| `InvalidStateTransitionError` | `409` | `OrdersStatus.INVALID_INPUT` | `INVALID_STATE_TRANSITION` | [services/orders-payments/src/orders_payments/domain/errors.py:117-131] |
| `InvalidWebhookSignatureError` | `401` | `OrdersStatus.INVALID_INPUT` | `INVALID_WEBHOOK_SIGNATURE` | [services/orders-payments/src/orders_payments/domain/errors.py:133-145] |
| `ResourceNotFoundError` | `404` | `OrdersStatus.INVALID_INPUT` | `NOT_FOUND` | [services/orders-payments/src/orders_payments/domain/errors.py:148-160] |
| `RefundIneligibleError` | `409` | `OrdersStatus.INVALID_INPUT` | `REFUND_INELIGIBLE` | [services/orders-payments/src/orders_payments/domain/errors.py:163-175] |
| `InvalidApprovalTokenError` | `401` | `OrdersStatus.INVALID_INPUT` | `INVALID_APPROVAL_TOKEN` | [services/orders-payments/src/orders_payments/domain/errors.py:178-190] |
| `AnonymizationBlockedError` | `409` | `OrdersStatus.INVALID_INPUT` | `ANONYMIZATION_BLOCKED` | [services/orders-payments/src/orders_payments/domain/errors.py:193-205] |

- `bool` values are explicitly rejected in `format_paise_as_rupees`. [services/orders-payments/src/orders_payments/domain/upi_link.py:15-16]
- `bool` values are explicitly rejected for `credits` in `parse_lot_allocations`. [services/orders-payments/src/orders_payments/domain/ledger_rules.py:105-112]
- `bool` values are explicitly rejected for `exp` in `verify_approval_token`. [services/orders-payments/src/orders_payments/domain/approval_token.py:109-115]
- `EntitlementPipeline.evaluate` falls back to `WalletBalanceStep().evaluate(ctx)` when every configured step returns `None`. [services/orders-payments/src/orders_payments/domain/entitlement_pipeline.py:66-73]

## 9. Tests
- `test_1_5a_02_entitlement_pipeline_default_and_active_pass_short_circuit`, `test_1_5a_08_fifo_lot_allocation_skips_expired_and_orders_nulls_last`, and `test_1_5a_16_state_machine_valid_and_disallowed_transitions`. [services/orders-payments/tests/unit/test_domain_rules_and_state_machines.py:45-151]
- `test_1_6b_02_utr_normalizer_and_approval_token_sign_verify` exercises `normalize_and_validate_utr`, `sign_approval_token`, and `verify_approval_token`. [services/orders-payments/tests/unit/test_manual_claims_admin_expiry_and_anonymize_use_cases.py:73-166]
- `build_upi_deep_link` is invoked in unit payment tests. [services/orders-payments/tests/unit/test_payments_and_webhooks_use_cases.py:294-294]
- `sign_approval_token` is imported in postgres integration tests. [services/orders-payments/tests/integration/test_postgres_fix1_contract_idempotency_and_cutoff_integration.py:19-19]

## 10. Unknowns and gaps
- UNKNOWN: Default expiry duration (docstring mentions `72h`) and secret source for approval tokens are not enforced inside `approval_token.py`; callers pass `expires_at` and `secret`. [services/orders-payments/src/orders_payments/domain/approval_token.py:1-1]
- UNKNOWN: Absolute hold ceiling value (docstring mentions `15m default`) is not defined in `ledger_rules.py`; callers pass `expires_at`. [services/orders-payments/src/orders_payments/domain/ledger_rules.py:94-96]
- UNKNOWN: Runtime discount evaluation logic is intentionally absent in v1 (`DiscountEngine` docstring cites `D-021`). [services/orders-payments/src/orders_payments/domain/discount_engine.py:18-34]
- UNKNOWN: Concrete implementations of `OrdersUnitOfWork` live outside this shard. [services/orders-payments/src/orders_payments/ports/repositories.py:297-348]
