"""Pydantic v2 HTTP request/response schemas for orders-payments."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from shared.envelope import Money

from orders_payments.domain.entities import ActionType


class EntitlementCheckRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    user_id: str = Field(min_length=1)
    action_type: ActionType
    profile_id: str | None = None


class EntitlementCheckData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    eligible: bool
    credits_required: int
    available_credits: int
    held_credits: int
    shortfall_credits: int
    resolved_action_type: ActionType
    is_free_allowance: bool
    welcome_just_granted: bool
    profile_already_unlocked: bool


class DirectSpendRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    user_id: str = Field(min_length=1)
    action_type: Literal["post_confirm_edit", "profile_unlock"]
    profile_id: str | None = None


class DirectSpendData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    service_order_id: str
    credits_spent: int
    is_free_allowance: bool
    available_credits: int
    held_credits: int


class PackOfferSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    display_name: str
    description: str | None = None
    badge: str | None = None
    display_order: int
    credits_amount: int
    original_amount: Money
    discount_amount: Money
    final_amount: Money
    applied_discounts: list[dict[str, Any]] = Field(default_factory=list)


class ActionOfferSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    display_name: str
    description: str | None = None
    display_order: int
    original_credits: int
    discount_credits: int
    final_credits: int
    discount_amount: Money
    applied_discounts: list[dict[str, Any]] = Field(default_factory=list)


class CatalogOffersData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    packs: list[PackOfferSchema]
    actions: list[ActionOfferSchema]


class WalletSummarySchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    user_id: str
    available_credits: int
    held_credits: int
    welcome_granted: bool


class LedgerEntrySchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    entry_type: str
    credits_delta: int
    held_delta: int
    balance_available_after: int
    balance_held_after: int
    hold_id: str | None = None
    payment_order_id: str | None = None
    service_order_id: str | None = None
    actor: str
    reason: str
    created_at: datetime


class BalanceHistoryData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    wallet: WalletSummarySchema
    items: list[LedgerEntrySchema]
    next_cursor: str | None = None
    has_more: bool


class ReserveHoldRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    user_id: str = Field(min_length=1)
    action_type: Literal[
        "initial_overview", "deep_question", "profile_unlock_and_reading"
    ]
    profile_id: str | None = None
    turn_id: str | None = None


class ReserveHoldData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    hold_id: str
    service_order_id: str
    credits_held: int
    available_credits: int
    held_credits: int
    expires_at: datetime
    orphan_timeout_sec: int


class HeartbeatHoldData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    hold_id: str
    status: str
    last_heartbeat_at: datetime
    expires_at: datetime
    remaining_ceiling_sec: int


class CommitHoldData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    hold_id: str
    service_order_id: str
    status: str
    credits_committed: int
    available_credits: int
    held_credits: int


class ReleaseHoldRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    reason: str | None = None


class ReleaseHoldData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    hold_id: str
    service_order_id: str
    status: str
    credits_released: int
    available_credits: int
    held_credits: int


class StartPaymentRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    user_id: str = Field(min_length=1)
    pack_id: str = Field(min_length=1)
    channel: str = "whatsapp"
    promo_code: str | None = None


class StartPaymentData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    order_id: str
    reference_code: str
    payment_mode: str
    payment_url: str
    amount: Money
    original_amount: Money
    discount_amount: Money
    credits_to_grant: int
    reused_existing_link: bool
    link_expires_at: datetime


class WebhookAcceptedResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    accepted: bool = True
