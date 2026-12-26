"""Initial orders-payments schema (all 14 tables & partial unique indexes).

Revision ID: 0001_initial_orders_schema
Revises: None
Create Date: 2026-12-26 00:00:00+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_initial_orders_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. catalog_items
    op.create_table(
        "catalog_items",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("item_kind", sa.String(length=16), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("badge", sa.String(length=48), nullable=True),
        sa.Column(
            "display_order", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("TRUE")
        ),
        sa.Column("price_minor", sa.BigInteger(), nullable=True),
        sa.Column("mrp_minor", sa.BigInteger(), nullable=True),
        sa.Column(
            "currency",
            sa.CHAR(length=3),
            nullable=False,
            server_default=sa.text("'INR'"),
        ),
        sa.Column("credits_amount", sa.Integer(), nullable=False),
        sa.Column("default_expiry_days", sa.Integer(), nullable=True),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "price_minor IS NULL OR price_minor >= 0",
            name="ck_catalog_items_price_minor_non_negative",
        ),
        sa.CheckConstraint(
            "mrp_minor IS NULL OR mrp_minor >= 0",
            name="ck_catalog_items_mrp_minor_non_negative",
        ),
        sa.CheckConstraint(
            "credits_amount >= 0",
            name="ck_catalog_items_credits_amount_non_negative",
        ),
    )
    op.create_index(
        "ix_catalog_items_kind_active_order",
        "catalog_items",
        ["item_kind", "is_active", "display_order"],
    )

    # 2. discount_rules
    op.create_table(
        "discount_rules",
        sa.Column("id", sa.String(length=40), primary_key=True),
        sa.Column("code", sa.String(length=48), nullable=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("rule_type", sa.String(length=24), nullable=False),
        sa.Column("applies_to_kind", sa.String(length=16), nullable=False),
        sa.Column(
            "target_item_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column("discount_mode", sa.String(length=16), nullable=False),
        sa.Column("discount_value", sa.Integer(), nullable=False),
        sa.Column(
            "is_stackable",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column(
            "allow_stack_with_exclusive",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column(
            "priority", sa.Integer(), nullable=False, server_default=sa.text("100")
        ),
        sa.Column(
            "min_floor_minor",
            sa.BigInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "min_floor_credits",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("1"),
        ),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("TRUE")
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "discount_value > 0",
            name="ck_discount_rules_discount_value_positive",
        ),
        sa.CheckConstraint(
            "applies_to_kind != 'billable_action' OR min_floor_credits >= 1",
            name="ck_discount_rules_action_floor_credits",
        ),
    )
    op.create_index(
        "ix_discount_rules_active_kind_window",
        "discount_rules",
        ["is_active", "applies_to_kind", "starts_at", "ends_at"],
    )
    op.create_index(
        "uq_discount_rules_code",
        "discount_rules",
        ["code"],
        unique=True,
        postgresql_where=sa.text("code IS NOT NULL"),
    )

    # 3. user_wallets
    op.create_table(
        "user_wallets",
        sa.Column("user_id", sa.String(length=48), primary_key=True),
        sa.Column(
            "available_credits",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "held_credits", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column(
            "welcome_granted",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column(
            "free_edits_used",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "paid_orders_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "locked_first_time_discount_id",
            sa.String(length=40),
            sa.ForeignKey("discount_rules.id"),
            nullable=True,
        ),
        sa.Column(
            "is_anonymized",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "available_credits >= 0",
            name="ck_user_wallets_available_non_negative",
        ),
        sa.CheckConstraint(
            "held_credits >= 0",
            name="ck_user_wallets_held_non_negative",
        ),
        sa.CheckConstraint(
            "free_edits_used >= 0",
            name="ck_user_wallets_free_edits_non_negative",
        ),
        sa.CheckConstraint(
            "paid_orders_count >= 0",
            name="ck_user_wallets_paid_orders_non_negative",
        ),
    )

    # 4. service_orders (FK to credit_holds added after credit_holds is created)
    op.create_table(
        "service_orders",
        sa.Column("id", sa.String(length=48), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(length=48),
            sa.ForeignKey("user_wallets.user_id"),
            nullable=False,
        ),
        sa.Column("hold_id", sa.String(length=48), nullable=True),
        sa.Column("action_type", sa.String(length=48), nullable=False),
        sa.Column("profile_id", sa.String(length=64), nullable=True),
        sa.Column("turn_id", sa.String(length=48), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("original_credits", sa.Integer(), nullable=False),
        sa.Column("discount_credits", sa.Integer(), nullable=False),
        sa.Column("final_credits", sa.Integer(), nullable=False),
        sa.Column(
            "applied_discounts_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("reversal_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_service_orders_user_created",
        "service_orders",
        ["user_id", sa.text("created_at DESC")],
    )

    # 5. unlocked_profiles
    op.create_table(
        "unlocked_profiles",
        sa.Column(
            "user_id",
            sa.String(length=48),
            sa.ForeignKey("user_wallets.user_id"),
            primary_key=True,
        ),
        sa.Column("profile_id", sa.String(length=64), primary_key=True),
        sa.Column(
            "service_order_id",
            sa.String(length=48),
            sa.ForeignKey("service_orders.id"),
            nullable=False,
        ),
        sa.Column("unlocked_at", sa.DateTime(timezone=True), nullable=False),
    )

    # 6. credit_grants
    op.create_table(
        "credit_grants",
        sa.Column("id", sa.String(length=48), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(length=48),
            sa.ForeignKey("user_wallets.user_id"),
            nullable=False,
        ),
        sa.Column("source_type", sa.String(length=24), nullable=False),
        sa.Column("source_ref_id", sa.String(length=64), nullable=True),
        sa.Column("initial_credits", sa.Integer(), nullable=False),
        sa.Column("remaining_credits", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "initial_credits > 0",
            name="ck_credit_grants_initial_positive",
        ),
        sa.CheckConstraint(
            "remaining_credits >= 0 AND remaining_credits <= initial_credits",
            name="ck_credit_grants_remaining_bounds",
        ),
    )
    op.create_index(
        "ix_credit_grants_fifo",
        "credit_grants",
        ["user_id", sa.text("expires_at ASC NULLS LAST"), "created_at"],
        postgresql_where=sa.text("remaining_credits > 0"),
    )

    # 7. credit_holds
    op.create_table(
        "credit_holds",
        sa.Column("id", sa.String(length=48), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(length=48),
            sa.ForeignKey("user_wallets.user_id"),
            nullable=False,
        ),
        sa.Column(
            "service_order_id",
            sa.String(length=48),
            sa.ForeignKey("service_orders.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("action_type", sa.String(length=48), nullable=False),
        sa.Column("profile_id", sa.String(length=64), nullable=True),
        sa.Column("turn_id", sa.String(length=48), nullable=True),
        sa.Column("credits_held", sa.Integer(), nullable=False),
        sa.Column(
            "lot_allocations_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("release_reason", sa.String(length=32), nullable=True),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "credits_held > 0",
            name="ck_credit_holds_credits_positive",
        ),
    )
    op.create_index(
        "uq_credit_holds_single_active",
        "credit_holds",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )
    op.create_index(
        "ix_credit_holds_active_sweep",
        "credit_holds",
        ["status", "last_heartbeat_at", "expires_at"],
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )
    op.create_foreign_key(
        "fk_service_orders_hold_id",
        "service_orders",
        "credit_holds",
        ["hold_id"],
        ["id"],
        deferrable=True,
        initially="DEFERRED",
    )

    # 8. payment_orders
    op.create_table(
        "payment_orders",
        sa.Column("id", sa.String(length=48), primary_key=True),
        sa.Column("reference_code", sa.String(length=24), nullable=False, unique=True),
        sa.Column(
            "user_id",
            sa.String(length=48),
            sa.ForeignKey("user_wallets.user_id"),
            nullable=False,
        ),
        sa.Column(
            "channel",
            sa.String(length=24),
            nullable=False,
            server_default=sa.text("'whatsapp'"),
        ),
        sa.Column(
            "pack_id",
            sa.String(length=64),
            sa.ForeignKey("catalog_items.id"),
            nullable=False,
        ),
        sa.Column("credits_to_grant", sa.Integer(), nullable=False),
        sa.Column("original_amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("discount_amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("final_amount_minor", sa.BigInteger(), nullable=False),
        sa.Column(
            "currency",
            sa.CHAR(length=3),
            nullable=False,
            server_default=sa.text("'INR'"),
        ),
        sa.Column(
            "applied_discounts_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("payment_mode", sa.String(length=24), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("provider_link_id", sa.String(length=128), nullable=True),
        sa.Column(
            "provider_payment_id", sa.String(length=128), nullable=True, unique=True
        ),
        sa.Column("payment_url", sa.Text(), nullable=True),
        sa.Column("link_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verification_source", sa.String(length=32), nullable=True),
        sa.Column("verified_by", sa.String(length=64), nullable=True),
        sa.Column("refund_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "credits_to_grant > 0",
            name="ck_payment_orders_credits_positive",
        ),
        sa.CheckConstraint(
            "original_amount_minor >= 0",
            name="ck_payment_orders_original_amount_non_negative",
        ),
        sa.CheckConstraint(
            "discount_amount_minor >= 0",
            name="ck_payment_orders_discount_amount_non_negative",
        ),
        sa.CheckConstraint(
            "final_amount_minor >= 0",
            name="ck_payment_orders_final_amount_non_negative",
        ),
    )
    op.create_index(
        "ix_payment_orders_reuse",
        "payment_orders",
        [
            "user_id",
            "pack_id",
            "payment_mode",
            "status",
            sa.text("link_expires_at DESC"),
        ],
    )
    op.create_index(
        "ix_payment_orders_user_created",
        "payment_orders",
        ["user_id", sa.text("created_at DESC")],
    )

    # 9. manual_payment_claims
    op.create_table(
        "manual_payment_claims",
        sa.Column("id", sa.String(length=48), primary_key=True),
        sa.Column(
            "order_id",
            sa.String(length=48),
            sa.ForeignKey("payment_orders.id"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.String(length=48),
            sa.ForeignKey("user_wallets.user_id"),
            nullable=False,
        ),
        sa.Column("utr_normalized", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("operator_id", sa.String(length=64), nullable=True),
        sa.Column("operator_note", sa.Text(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "uq_manual_claims_active_utr",
        "manual_payment_claims",
        ["utr_normalized"],
        unique=True,
        postgresql_where=sa.text("status IN ('PENDING_VERIFICATION', 'APPROVED')"),
    )
    op.create_index(
        "uq_manual_claims_active_order",
        "manual_payment_claims",
        ["order_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('PENDING_VERIFICATION', 'APPROVED')"),
    )
    op.create_index(
        "ix_manual_claims_pending_expiry",
        "manual_payment_claims",
        ["status", "expires_at"],
        postgresql_where=sa.text("status = 'PENDING_VERIFICATION'"),
    )

    # 10. credit_ledger_entries
    op.create_table(
        "credit_ledger_entries",
        sa.Column("id", sa.String(length=48), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(length=48),
            sa.ForeignKey("user_wallets.user_id"),
            nullable=False,
        ),
        sa.Column("entry_type", sa.String(length=24), nullable=False),
        sa.Column("credits_delta", sa.Integer(), nullable=False),
        sa.Column("held_delta", sa.Integer(), nullable=False),
        sa.Column("balance_available_after", sa.Integer(), nullable=False),
        sa.Column("balance_held_after", sa.Integer(), nullable=False),
        sa.Column("hold_id", sa.String(length=48), nullable=True),
        sa.Column("payment_order_id", sa.String(length=48), nullable=True),
        sa.Column("service_order_id", sa.String(length=48), nullable=True),
        sa.Column("actor", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_credit_ledger_user_id_desc",
        "credit_ledger_entries",
        ["user_id", sa.text("id DESC")],
    )

    # 11. idempotency_records
    op.create_table(
        "idempotency_records",
        sa.Column("operation", sa.String(length=48), primary_key=True),
        sa.Column("idempotency_key", sa.String(length=128), primary_key=True),
        sa.Column("request_hash", sa.CHAR(length=64), nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=False),
        sa.Column(
            "response_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )

    # 12. webhook_jobs
    op.create_table(
        "webhook_jobs",
        sa.Column("id", sa.String(length=48), primary_key=True),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column(
            "provider_event_id", sa.String(length=128), nullable=False, unique=True
        ),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column(
            "payload_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column(
            "attempts", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column("run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    # 13. callback_outbox
    op.create_table(
        "callback_outbox",
        sa.Column("id", sa.String(length=48), primary_key=True),
        sa.Column("event_id", sa.String(length=48), nullable=False, unique=True),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("target_endpoint", sa.String(length=255), nullable=False),
        sa.Column("trace_id", sa.String(length=64), nullable=False),
        sa.Column("turn_id", sa.String(length=48), nullable=True),
        sa.Column(
            "payload_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column(
            "attempts", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column("run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    # 14. service_config
    op.create_table(
        "service_config",
        sa.Column("key", sa.String(length=128), primary_key=True),
        sa.Column(
            "value_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "updated_by",
            sa.String(length=64),
            nullable=False,
            server_default=sa.text("'system'"),
        ),
    )


def downgrade() -> None:
    op.drop_table("service_config")
    op.drop_table("callback_outbox")
    op.drop_table("webhook_jobs")
    op.drop_table("idempotency_records")
    op.drop_table("credit_ledger_entries")
    op.drop_table("manual_payment_claims")
    op.drop_table("payment_orders")
    op.drop_constraint(
        "fk_service_orders_hold_id", "service_orders", type_="foreignkey"
    )
    op.drop_table("credit_holds")
    op.drop_table("credit_grants")
    op.drop_table("unlocked_profiles")
    op.drop_table("service_orders")
    op.drop_table("user_wallets")
    op.drop_table("discount_rules")
    op.drop_table("catalog_items")
