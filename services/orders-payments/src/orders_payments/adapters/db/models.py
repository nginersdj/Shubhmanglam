"""SQLAlchemy 2.1 ORM models for all 14 tables in db_orders."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Declarative base for orders-payments ORM models."""


class CatalogItemModel(Base):
    __tablename__ = "catalog_items"
    __table_args__ = (
        CheckConstraint(
            "price_minor IS NULL OR price_minor >= 0",
            name="ck_catalog_items_price_minor_non_negative",
        ),
        CheckConstraint(
            "mrp_minor IS NULL OR mrp_minor >= 0",
            name="ck_catalog_items_mrp_minor_non_negative",
        ),
        CheckConstraint(
            "credits_amount >= 0",
            name="ck_catalog_items_credits_amount_non_negative",
        ),
        Index(
            "ix_catalog_items_kind_active_order",
            "item_kind",
            "is_active",
            "display_order",
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    item_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    badge: Mapped[str | None] = mapped_column(String(48), nullable=True)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    price_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mrp_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False, default="INR")
    credits_amount: Mapped[int] = mapped_column(Integer, nullable=False)
    default_expiry_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class DiscountRuleModel(Base):
    __tablename__ = "discount_rules"
    __table_args__ = (
        CheckConstraint(
            "discount_value > 0",
            name="ck_discount_rules_discount_value_positive",
        ),
        CheckConstraint(
            "applies_to_kind != 'billable_action' OR min_floor_credits >= 1",
            name="ck_discount_rules_action_floor_credits",
        ),
        Index(
            "ix_discount_rules_active_kind_window",
            "is_active",
            "applies_to_kind",
            "starts_at",
            "ends_at",
        ),
        Index(
            "uq_discount_rules_code",
            "code",
            unique=True,
            postgresql_where=text("code IS NOT NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    code: Mapped[str | None] = mapped_column(String(48), nullable=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    rule_type: Mapped[str] = mapped_column(String(24), nullable=False)
    applies_to_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    target_item_ids: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    discount_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    discount_value: Mapped[int] = mapped_column(Integer, nullable=False)
    is_stackable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    allow_stack_with_exclusive: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    min_floor_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    min_floor_credits: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    starts_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ends_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class UserWalletModel(Base):
    __tablename__ = "user_wallets"
    __table_args__ = (
        CheckConstraint(
            "available_credits >= 0",
            name="ck_user_wallets_available_non_negative",
        ),
        CheckConstraint(
            "held_credits >= 0",
            name="ck_user_wallets_held_non_negative",
        ),
        CheckConstraint(
            "free_edits_used >= 0",
            name="ck_user_wallets_free_edits_non_negative",
        ),
        CheckConstraint(
            "paid_orders_count >= 0",
            name="ck_user_wallets_paid_orders_non_negative",
        ),
    )

    user_id: Mapped[str] = mapped_column(String(48), primary_key=True)
    available_credits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    held_credits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    welcome_granted: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    free_edits_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    paid_orders_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_first_time_discount_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("discount_rules.id"), nullable=True
    )
    is_anonymized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class ServiceOrderModel(Base):
    __tablename__ = "service_orders"
    __table_args__ = (
        Index("ix_service_orders_user_created", "user_id", text("created_at DESC")),
    )

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(48), ForeignKey("user_wallets.user_id"), nullable=False
    )
    hold_id: Mapped[str | None] = mapped_column(
        String(48),
        ForeignKey(
            "credit_holds.id",
            name="fk_service_orders_hold_id",
            deferrable=True,
            initially="DEFERRED",
        ),
        nullable=True,
    )
    action_type: Mapped[str] = mapped_column(String(48), nullable=False)
    profile_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    turn_id: Mapped[str | None] = mapped_column(String(48), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    original_credits: Mapped[int] = mapped_column(Integer, nullable=False)
    discount_credits: Mapped[int] = mapped_column(Integer, nullable=False)
    final_credits: Mapped[int] = mapped_column(Integer, nullable=False)
    applied_discounts_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    reversal_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class UnlockedProfileModel(Base):
    __tablename__ = "unlocked_profiles"

    user_id: Mapped[str] = mapped_column(
        String(48), ForeignKey("user_wallets.user_id"), primary_key=True
    )
    profile_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    service_order_id: Mapped[str] = mapped_column(
        String(48), ForeignKey("service_orders.id"), nullable=False
    )
    unlocked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class CreditGrantModel(Base):
    __tablename__ = "credit_grants"
    __table_args__ = (
        CheckConstraint(
            "initial_credits > 0", name="ck_credit_grants_initial_positive"
        ),
        CheckConstraint(
            "remaining_credits >= 0 AND remaining_credits <= initial_credits",
            name="ck_credit_grants_remaining_bounds",
        ),
        Index(
            "ix_credit_grants_fifo",
            "user_id",
            text("expires_at ASC NULLS LAST"),
            "created_at",
            postgresql_where=text("remaining_credits > 0"),
        ),
    )

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(48), ForeignKey("user_wallets.user_id"), nullable=False
    )
    source_type: Mapped[str] = mapped_column(String(24), nullable=False)
    source_ref_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    initial_credits: Mapped[int] = mapped_column(Integer, nullable=False)
    remaining_credits: Mapped[int] = mapped_column(Integer, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class CreditHoldModel(Base):
    __tablename__ = "credit_holds"
    __table_args__ = (
        CheckConstraint("credits_held > 0", name="ck_credit_holds_credits_positive"),
        Index(
            "uq_credit_holds_single_active",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
        Index(
            "ix_credit_holds_active_sweep",
            "status",
            "last_heartbeat_at",
            "expires_at",
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(48), ForeignKey("user_wallets.user_id"), nullable=False
    )
    service_order_id: Mapped[str] = mapped_column(
        String(48), ForeignKey("service_orders.id"), nullable=False, unique=True
    )
    action_type: Mapped[str] = mapped_column(String(48), nullable=False)
    profile_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    turn_id: Mapped[str | None] = mapped_column(String(48), nullable=True)
    credits_held: Mapped[int] = mapped_column(Integer, nullable=False)
    lot_allocations_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    release_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_heartbeat_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class PaymentOrderModel(Base):
    __tablename__ = "payment_orders"
    __table_args__ = (
        CheckConstraint(
            "credits_to_grant > 0", name="ck_payment_orders_credits_positive"
        ),
        CheckConstraint(
            "original_amount_minor >= 0",
            name="ck_payment_orders_original_amount_non_negative",
        ),
        CheckConstraint(
            "discount_amount_minor >= 0",
            name="ck_payment_orders_discount_amount_non_negative",
        ),
        CheckConstraint(
            "final_amount_minor >= 0",
            name="ck_payment_orders_final_amount_non_negative",
        ),
        Index(
            "ix_payment_orders_reuse",
            "user_id",
            "pack_id",
            "payment_mode",
            "status",
            text("link_expires_at DESC"),
        ),
        Index("ix_payment_orders_user_created", "user_id", text("created_at DESC")),
    )

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    reference_code: Mapped[str] = mapped_column(String(24), nullable=False, unique=True)
    user_id: Mapped[str] = mapped_column(
        String(48), ForeignKey("user_wallets.user_id"), nullable=False
    )
    channel: Mapped[str] = mapped_column(String(24), nullable=False, default="whatsapp")
    pack_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("catalog_items.id"), nullable=False
    )
    credits_to_grant: Mapped[int] = mapped_column(Integer, nullable=False)
    original_amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    discount_amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    final_amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False, default="INR")
    applied_discounts_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    payment_mode: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    provider_link_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    provider_payment_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True, unique=True
    )
    payment_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    link_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    verification_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    verified_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    refund_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    paid_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ManualPaymentClaimModel(Base):
    __tablename__ = "manual_payment_claims"
    __table_args__ = (
        Index(
            "uq_manual_claims_active_utr",
            "utr_normalized",
            unique=True,
            postgresql_where=text("status IN ('PENDING_VERIFICATION', 'APPROVED')"),
        ),
        Index(
            "uq_manual_claims_active_order",
            "order_id",
            unique=True,
            postgresql_where=text("status IN ('PENDING_VERIFICATION', 'APPROVED')"),
        ),
        Index(
            "ix_manual_claims_pending_expiry",
            "status",
            "expires_at",
            postgresql_where=text("status = 'PENDING_VERIFICATION'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    order_id: Mapped[str] = mapped_column(
        String(48), ForeignKey("payment_orders.id"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(48), ForeignKey("user_wallets.user_id"), nullable=False
    )
    utr_normalized: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    operator_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    operator_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class CreditLedgerEntryModel(Base):
    __tablename__ = "credit_ledger_entries"
    __table_args__ = (
        Index("ix_credit_ledger_user_id_desc", "user_id", text("id DESC")),
    )

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(48), ForeignKey("user_wallets.user_id"), nullable=False
    )
    entry_type: Mapped[str] = mapped_column(String(24), nullable=False)
    credits_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    held_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    balance_available_after: Mapped[int] = mapped_column(Integer, nullable=False)
    balance_held_after: Mapped[int] = mapped_column(Integer, nullable=False)
    hold_id: Mapped[str | None] = mapped_column(String(48), nullable=True)
    payment_order_id: Mapped[str | None] = mapped_column(String(48), nullable=True)
    service_order_id: Mapped[str | None] = mapped_column(String(48), nullable=True)
    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class IdempotencyRecordModel(Base):
    __tablename__ = "idempotency_records"

    operation: Mapped[str] = mapped_column(String(48), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    request_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    http_status: Mapped[int] = mapped_column(Integer, nullable=False)
    response_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class WebhookJobModel(Base):
    __tablename__ = "webhook_jobs"

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_event_id: Mapped[str] = mapped_column(
        String(128), nullable=False, unique=True
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class CallbackOutboxModel(Base):
    __tablename__ = "callback_outbox"

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    event_id: Mapped[str] = mapped_column(String(48), nullable=False, unique=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_endpoint: Mapped[str] = mapped_column(String(255), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    turn_id: Mapped[str | None] = mapped_column(String(48), nullable=True)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class ServiceConfigModel(Base):
    __tablename__ = "service_config"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value_json: Mapped[Any] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    updated_by: Mapped[str] = mapped_column(
        String(64), nullable=False, default="system"
    )
