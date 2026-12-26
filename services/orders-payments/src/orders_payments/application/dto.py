"""Internal application commands and result DTOs."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from orders_payments.domain.entities import ActionType


@dataclass(frozen=True, slots=True)
class CheckEntitlementCommand:
    user_id: str
    action_type: ActionType
    profile_id: str | None = None
    caller_service: str = "conversation-brain"


@dataclass(frozen=True, slots=True)
class CheckEntitlementResult:
    eligible: bool
    credits_required: int
    available_credits: int
    held_credits: int
    shortfall_credits: int
    resolved_action_type: ActionType
    is_free_allowance: bool
    welcome_just_granted: bool
    profile_already_unlocked: bool


@dataclass(frozen=True, slots=True)
class DirectSpendCommand:
    user_id: str
    action_type: ActionType
    idempotency_key: str
    profile_id: str | None = None
    caller_service: str = "conversation-brain"


@dataclass(frozen=True, slots=True)
class DirectSpendResult:
    service_order_id: str
    credits_spent: int
    is_free_allowance: bool
    available_credits: int
    held_credits: int


@dataclass(frozen=True, slots=True)
class MoneyDTO:
    amount_minor: int
    currency: str = "INR"


@dataclass(frozen=True, slots=True)
class PackOfferDTO:
    id: str
    display_name: str
    description: str | None
    badge: str | None
    display_order: int
    credits_amount: int
    original_amount: MoneyDTO
    discount_amount: MoneyDTO
    final_amount: MoneyDTO
    applied_discounts: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class ActionOfferDTO:
    id: str
    display_name: str
    description: str | None
    display_order: int
    original_credits: int
    discount_credits: int
    final_credits: int
    discount_amount: MoneyDTO = field(
        default_factory=lambda: MoneyDTO(amount_minor=0, currency="INR")
    )
    applied_discounts: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class PersonalizedOffersResult:
    packs: list[PackOfferDTO]
    actions: list[ActionOfferDTO]


@dataclass(frozen=True, slots=True)
class WalletSummaryDTO:
    user_id: str
    available_credits: int
    held_credits: int
    welcome_granted: bool


@dataclass(frozen=True, slots=True)
class LedgerEntryDTO:
    id: str
    entry_type: str
    credits_delta: int
    held_delta: int
    balance_available_after: int
    balance_held_after: int
    hold_id: str | None
    payment_order_id: str | None
    service_order_id: str | None
    actor: str
    reason: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class BalanceHistoryResult:
    wallet: WalletSummaryDTO
    items: list[LedgerEntryDTO]
    next_cursor: str | None
    has_more: bool


@dataclass(frozen=True, slots=True)
class ReserveHoldCommand:
    user_id: str
    action_type: ActionType
    idempotency_key: str
    profile_id: str | None = None
    turn_id: str | None = None
    caller_service: str = "conversation-brain"
    trace_id: str = ""


@dataclass(frozen=True, slots=True)
class ReserveHoldResult:
    hold_id: str
    service_order_id: str
    credits_held: int
    available_credits: int
    held_credits: int
    expires_at: datetime
    orphan_timeout_sec: int


@dataclass(frozen=True, slots=True)
class HeartbeatHoldCommand:
    hold_id: str
    caller_service: str = "conversation-brain"


@dataclass(frozen=True, slots=True)
class HeartbeatHoldResult:
    hold_id: str
    status: str
    last_heartbeat_at: datetime
    expires_at: datetime
    remaining_ceiling_sec: int


@dataclass(frozen=True, slots=True)
class CommitHoldCommand:
    hold_id: str
    idempotency_key: str
    caller_service: str = "conversation-brain"
    trace_id: str = ""
    turn_id: str | None = None


@dataclass(frozen=True, slots=True)
class CommitHoldResult:
    hold_id: str
    service_order_id: str
    status: str
    credits_committed: int
    available_credits: int
    held_credits: int


@dataclass(frozen=True, slots=True)
class ReleaseHoldCommand:
    hold_id: str
    idempotency_key: str
    reason: str | None = None
    caller_service: str = "conversation-brain"
    trace_id: str = ""
    turn_id: str | None = None


@dataclass(frozen=True, slots=True)
class ReleaseHoldResult:
    hold_id: str
    service_order_id: str
    status: str
    credits_released: int
    available_credits: int
    held_credits: int


@dataclass(frozen=True, slots=True)
class ReleaseOrphanHoldsResult:
    released_count: int
    released_hold_ids: list[str]


@dataclass(frozen=True, slots=True)
class DispatchOutboxBatchResult:
    claimed_count: int
    delivered_count: int
    retried_count: int
    failed_permanent_count: int


@dataclass(frozen=True, slots=True)
class StartPaymentCommand:
    user_id: str
    pack_id: str
    channel: str = "whatsapp"
    promo_code: str | None = None
    caller_service: str = "conversation-brain"
    trace_id: str = ""
    turn_id: str | None = None


@dataclass(frozen=True, slots=True)
class StartPaymentResult:
    order_id: str
    reference_code: str
    payment_mode: str
    payment_url: str
    amount: MoneyDTO
    original_amount: MoneyDTO
    discount_amount: MoneyDTO
    credits_to_grant: int
    reused_existing_link: bool
    link_expires_at: datetime


@dataclass(frozen=True, slots=True)
class IngestRazorpayWebhookCommand:
    raw_body: bytes
    signature: str | None
    provider_event_id: str | None = None
    trace_id: str = ""


@dataclass(frozen=True, slots=True)
class IngestRazorpayWebhookResult:
    accepted: bool = True
    job_id: str | None = None
    ignored: bool = False


@dataclass(frozen=True, slots=True)
class ProcessWebhookJobResult:
    claimed_count: int
    completed_count: int
    retried_count: int
    needs_review_count: int
