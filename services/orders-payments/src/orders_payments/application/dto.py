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


@dataclass(frozen=True, slots=True)
class SubmitManualClaimCommand:
    user_id: str
    utr: str
    order_id: str | None = None
    caller_service: str = "conversation-brain"
    trace_id: str = ""
    turn_id: str | None = None


@dataclass(frozen=True, slots=True)
class SubmitManualClaimResult:
    claim_id: str
    order_id: str
    status: str
    utr_normalized: str
    expires_at: datetime
    idempotent_replay: bool


@dataclass(frozen=True, slots=True)
class ApproveManualClaimCommand:
    claim_id: str
    operator_id: str
    note: str | None = None
    trace_id: str = ""


@dataclass(frozen=True, slots=True)
class ApproveManualClaimResult:
    claim_id: str
    order_id: str
    status: str
    credits_granted: int
    new_available_balance: int


@dataclass(frozen=True, slots=True)
class RejectManualClaimCommand:
    claim_id: str
    operator_id: str
    note: str | None = None
    trace_id: str = ""


@dataclass(frozen=True, slots=True)
class RejectManualClaimResult:
    claim_id: str
    order_id: str
    status: str


@dataclass(frozen=True, slots=True)
class ExpireStaleClaimsAndOrdersResult:
    expired_claims_count: int
    expired_orders_count: int


@dataclass(frozen=True, slots=True)
class ExpireCreditLotsResult:
    expired_lots_count: int
    expired_credits_total: int
    affected_users_count: int


@dataclass(frozen=True, slots=True)
class PruneHousekeepingResult:
    idempotency_pruned: int
    webhook_jobs_pruned: int
    outbox_pruned: int


@dataclass(frozen=True, slots=True)
class RefundPaymentOrderCommand:
    order_id: str
    reason: str
    operator_id: str
    idempotency_key: str
    trace_id: str = ""


@dataclass(frozen=True, slots=True)
class RefundPaymentOrderResult:
    order_id: str
    status: str
    credits_revoked: int
    available_credits: int
    ledger_entry_id: str


@dataclass(frozen=True, slots=True)
class ReverseServiceOrderCommand:
    service_order_id: str
    reason: str
    operator_id: str
    idempotency_key: str
    emit_released_signal: bool = True
    trace_id: str = ""


@dataclass(frozen=True, slots=True)
class ReverseServiceOrderResult:
    service_order_id: str
    status: str
    credits_restored: int
    available_credits: int
    ledger_entry_id: str


@dataclass(frozen=True, slots=True)
class AdjustCreditsCommand:
    user_id: str
    credits_delta: int
    reason: str
    operator_id: str
    idempotency_key: str
    reference_id: str | None = None
    emit_released_signal: bool = False
    trace_id: str = ""


@dataclass(frozen=True, slots=True)
class AdjustCreditsResult:
    ledger_entry_id: str
    available_credits: int
    held_credits: int


@dataclass(frozen=True, slots=True)
class PatchConfigCommand:
    updates: dict[str, Any]
    operator_id: str


@dataclass(frozen=True, slots=True)
class AdminMetricsResult:
    total_revenue: MoneyDTO
    pending_claims_count: int
    active_holds_count: int
    credits_granted: int
    credits_spent: int
    credits_released: int
    credits_refunded: int


@dataclass(frozen=True, slots=True)
class AnonymizeUserCommand:
    user_id: str
    force: bool = False


@dataclass(frozen=True, slots=True)
class AnonymizeUserResult:
    original_user_id: str
    anonymized_user_id: str
    rows_updated: dict[str, int]
