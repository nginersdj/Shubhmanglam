"""Pydantic v2 HTTP request/response schemas for orders-payments."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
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


class SubmitManualClaimRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    user_id: str = Field(min_length=1)
    utr: str = Field(min_length=1)
    order_id: str | None = None


class SubmitManualClaimData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    claim_id: str
    order_id: str
    status: str
    utr_normalized: str
    expires_at: datetime
    idempotent_replay: bool


class ManualClaimDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    note: str | None = None


class ApproveManualClaimData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    claim_id: str
    order_id: str
    status: str
    credits_granted: int
    new_available_balance: int


class RejectManualClaimData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    claim_id: str
    order_id: str
    status: str


class AdminRefundOrderRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    reason: str = Field(min_length=1)


class AdminRefundOrderData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    order_id: str
    status: str
    credits_revoked: int
    available_credits: int
    ledger_entry_id: str


class AdminReverseServiceOrderRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    reason: str = Field(min_length=1)
    emit_released_signal: bool = True


class AdminReverseServiceOrderData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    service_order_id: str
    status: str
    credits_restored: int
    available_credits: int
    ledger_entry_id: str


class AdminAdjustCreditsRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    user_id: str = Field(min_length=1)
    credits_delta: int
    reason: str = Field(min_length=1)
    reference_id: str | None = None
    emit_released_signal: bool = False

    @field_validator("credits_delta")
    @classmethod
    def _validate_non_zero(cls, value: int) -> int:
        if value == 0:
            raise ValueError("credits_delta must be non-zero")
        return value


class AdminAdjustCreditsData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    ledger_entry_id: str
    available_credits: int
    held_credits: int


class AdminConfigPatchRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    service_enabled: bool | None = None
    active_payment_mode: Literal["razorpay", "manual_upi"] | None = None
    razorpay_to_manual_fallback: bool | None = None
    upi_vpa: str | None = None
    upi_payee_name: str | None = None
    payment_link_reuse_minutes: int | None = Field(default=None, ge=1)
    manual_claim_expiry_hours: int | None = Field(default=None, ge=1)
    hold_orphan_timeout_minutes: int | None = Field(default=None, ge=1)
    hold_max_ceiling_minutes: int | None = Field(default=None, ge=1)
    welcome_credits_amount: int | None = Field(default=None, ge=0)
    free_post_confirm_edits_limit: int | None = Field(default=None, ge=0)


class AdminMetricsData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    total_revenue: Money
    pending_claims_count: int
    active_holds_count: int
    credits_granted: int
    credits_spent: int
    credits_released: int
    credits_refunded: int
