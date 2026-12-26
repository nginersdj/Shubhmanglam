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
