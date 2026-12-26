"""Pure domain entities and value objects for orders-payments."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any


class OrdersStatus(StrEnum):
    """Exact 8-status vocabulary from docs/tech/contracts/api/orders-payments.yaml."""

    SUCCESS = "Success"
    INSUFFICIENT_CREDITS = "Insufficient Credits"
    HOLD_ALREADY_ACTIVE = "Hold Already Active"
    HOLD_EXPIRED_OR_NOT_FOUND = "Hold Expired / Not Found"
    DUPLICATE_CLAIM_OR_UTR = "Duplicate Claim / UTR"
    INVALID_INPUT = "Invalid Input"
    PAYMENT_PROVIDER_UNAVAILABLE = "Payment Provider Unavailable"
    SERVICE_DISABLED = "Service Disabled"


class ItemKind(StrEnum):
    CREDIT_PACK = "credit_pack"
    BILLABLE_ACTION = "billable_action"


class ActionType(StrEnum):
    INITIAL_OVERVIEW = "initial_overview"
    DEEP_QUESTION = "deep_question"
    POST_CONFIRM_EDIT = "post_confirm_edit"
    PROFILE_UNLOCK = "profile_unlock"
    PROFILE_UNLOCK_AND_READING = "profile_unlock_and_reading"


class GrantSourceType(StrEnum):
    WELCOME = "welcome"
    PURCHASE = "purchase"
    ADMIN_BONUS = "admin_bonus"
    ADMIN_REFUND = "admin_refund"


class LedgerEntryType(StrEnum):
    WELCOME_GRANT = "WELCOME_GRANT"
    PURCHASE_GRANT = "PURCHASE_GRANT"
    ADMIN_ADJUSTMENT = "ADMIN_ADJUSTMENT"
    HOLD = "HOLD"
    COMMIT = "COMMIT"
    RELEASE = "RELEASE"
    DIRECT_SPEND = "DIRECT_SPEND"
    REFUND_REVERSAL = "REFUND_REVERSAL"
    EXPIRY = "EXPIRY"


class CreditHoldStatus(StrEnum):
    ACTIVE = "ACTIVE"
    COMMITTED = "COMMITTED"
    RELEASED = "RELEASED"
    EXPIRED_RELEASED = "EXPIRED_RELEASED"


class ServiceOrderStatus(StrEnum):
    HELD = "HELD"
    PREPARING = "PREPARING"
    DELIVERED = "DELIVERED"
    RELEASED = "RELEASED"
    REVERSED = "REVERSED"


class PaymentOrderStatus(StrEnum):
    CREATED = "CREATED"
    AWAITING_PAYMENT = "AWAITING_PAYMENT"
    PENDING_VERIFICATION = "PENDING_VERIFICATION"
    PAID = "PAID"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    REFUNDED = "REFUNDED"


class ManualClaimStatus(StrEnum):
    PENDING_VERIFICATION = "PENDING_VERIFICATION"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


class OutboxStatus(StrEnum):
    PENDING = "PENDING"
    DELIVERED = "DELIVERED"
    FAILED_RETRY = "FAILED_RETRY"
    FAILED_PERMANENT = "FAILED_PERMANENT"


class PaymentMode(StrEnum):
    RAZORPAY = "razorpay"
    MANUAL_UPI = "manual_upi"


class WebhookJobStatus(StrEnum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED_RETRY = "FAILED_RETRY"
    FAILED_PERMANENT = "FAILED_PERMANENT"
    NEEDS_REVIEW = "NEEDS_REVIEW"


@dataclass(slots=True)
class CatalogItem:
    id: str
    item_kind: ItemKind
    display_name: str
    credits_amount: int
    description: str | None = None
    badge: str | None = None
    display_order: int = 0
    is_active: bool = True
    price_minor: int | None = None
    mrp_minor: int | None = None
    currency: str = "INR"
    default_expiry_days: int | None = None
    metadata_json: dict[str, Any] = field(default_factory=dict)
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass(slots=True)
class DiscountRule:
    id: str
    name: str
    rule_type: str
    applies_to_kind: ItemKind
    discount_mode: str
    discount_value: int
    code: str | None = None
    target_item_ids: list[str] | None = None
    is_stackable: bool = False
    allow_stack_with_exclusive: bool = False
    priority: int = 100
    min_floor_minor: int = 0
    min_floor_credits: int = 1
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    is_active: bool = True


@dataclass(slots=True)
class UserWallet:
    user_id: str
    available_credits: int = 0
    held_credits: int = 0
    welcome_granted: bool = False
    free_edits_used: int = 0
    paid_orders_count: int = 0
    locked_first_time_discount_id: str | None = None
    is_anonymized: bool = False
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass(slots=True)
class CreditLot:
    id: str
    user_id: str
    source_type: GrantSourceType
    initial_credits: int
    remaining_credits: int
    created_at: datetime
    source_ref_id: str | None = None
    expires_at: datetime | None = None


@dataclass(slots=True)
class UnlockedProfile:
    user_id: str
    profile_id: str
    service_order_id: str
    unlocked_at: datetime


@dataclass(slots=True)
class ServiceOrder:
    id: str
    user_id: str
    action_type: str
    status: ServiceOrderStatus
    original_credits: int
    discount_credits: int
    final_credits: int
    hold_id: str | None = None
    profile_id: str | None = None
    turn_id: str | None = None
    applied_discounts_json: list[dict[str, Any]] = field(default_factory=list)
    reversal_reason: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass(slots=True)
class CreditLedgerEntry:
    id: str
    user_id: str
    entry_type: LedgerEntryType
    credits_delta: int
    held_delta: int
    balance_available_after: int
    balance_held_after: int
    actor: str
    reason: str
    created_at: datetime
    hold_id: str | None = None
    payment_order_id: str | None = None
    service_order_id: str | None = None
    metadata_json: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class IdempotencyRecord:
    operation: str
    idempotency_key: str
    request_hash: str
    http_status: int
    response_json: dict[str, Any]
    created_at: datetime
    expires_at: datetime


@dataclass(slots=True)
class CreditHold:
    id: str
    user_id: str
    service_order_id: str
    action_type: str
    credits_held: int
    lot_allocations_json: list[dict[str, Any]]
    status: CreditHoldStatus
    last_heartbeat_at: datetime
    expires_at: datetime
    created_at: datetime
    updated_at: datetime
    profile_id: str | None = None
    turn_id: str | None = None
    release_reason: str | None = None
    closed_at: datetime | None = None


@dataclass(slots=True)
class CallbackOutboxEntry:
    id: str
    event_id: str
    event_type: str
    target_endpoint: str
    trace_id: str
    payload_json: dict[str, Any]
    status: OutboxStatus
    attempts: int
    run_at: datetime
    created_at: datetime
    updated_at: datetime
    turn_id: str | None = None
    locked_until: datetime | None = None
    last_error: str | None = None


@dataclass(slots=True)
class PaymentOrder:
    id: str
    reference_code: str
    user_id: str
    pack_id: str
    credits_to_grant: int
    original_amount_minor: int
    discount_amount_minor: int
    final_amount_minor: int
    payment_mode: str
    status: PaymentOrderStatus
    created_at: datetime
    updated_at: datetime
    channel: str = "whatsapp"
    currency: str = "INR"
    applied_discounts_json: list[dict[str, Any]] = field(default_factory=list)
    provider_link_id: str | None = None
    provider_payment_id: str | None = None
    payment_url: str | None = None
    link_expires_at: datetime | None = None
    verification_source: str | None = None
    verified_by: str | None = None
    refund_note: str | None = None
    paid_at: datetime | None = None


@dataclass(slots=True)
class WebhookJob:
    id: str
    provider: str
    provider_event_id: str
    event_type: str
    payload_json: dict[str, Any]
    status: WebhookJobStatus
    attempts: int
    run_at: datetime
    created_at: datetime
    updated_at: datetime
    locked_until: datetime | None = None
    last_error: str | None = None


@dataclass(slots=True)
class ManualPaymentClaim:
    id: str
    order_id: str
    user_id: str
    utr_normalized: str
    status: ManualClaimStatus
    expires_at: datetime
    created_at: datetime
    updated_at: datetime
    operator_id: str | None = None
    operator_note: str | None = None
    decided_at: datetime | None = None
