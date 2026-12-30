"""Initial db_brain schema for all 14 conversation-brain tables.

Revision ID: 0001_initial_brain_schema
Revises:
Create Date: 2026-12-26 18:00:00+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_initial_brain_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_accounts",
        sa.Column("user_id", sa.String(40), primary_key=True),
        sa.Column("channel", sa.String(32), nullable=False),
        sa.Column("channel_user_id", sa.String(128), nullable=False),
        sa.Column(
            "consent_status",
            sa.String(24),
            nullable=False,
            server_default=sa.text("'pending'"),
        ),
        sa.Column("consent_accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consent_declined_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("held_first_message", sa.Text(), nullable=True),
        sa.Column(
            "is_underage_blocked",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column(
            "is_opted_out",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column("opted_out_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "abuse_strike_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("abuse_last_strike_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "abuse_paused",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column(
            "language",
            sa.String(16),
            nullable=False,
            server_default=sa.text("'hinglish'"),
        ),
        sa.Column(
            "language_locked",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column(
            "non_hinglish_streak",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("last_detected_non_hinglish", sa.String(16), nullable=True),
        sa.Column(
            "reply_mode",
            sa.String(16),
            nullable=False,
            server_default=sa.text("'voice'"),
        ),
        sa.Column("tester_group", sa.String(64), nullable=True),
        sa.Column("flow_override", sa.String(32), nullable=True),
        sa.Column("active_profile_id", sa.String(40), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "channel",
            "channel_user_id",
            name="uq_user_accounts_channel_user",
        ),
    )
    op.create_index(
        "ix_user_accounts_abuse_paused",
        "user_accounts",
        ["abuse_paused"],
        postgresql_where=sa.text("abuse_paused = TRUE"),
    )

    op.create_table(
        "birth_profiles",
        sa.Column("profile_id", sa.String(40), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(40),
            sa.ForeignKey("user_accounts.user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "relationship",
            sa.String(32),
            nullable=False,
            server_default=sa.text("'self'"),
        ),
        sa.Column("display_name", sa.String(120), nullable=True),
        sa.Column("gender", sa.String(16), nullable=True),
        sa.Column("birth_date", sa.Date(), nullable=True),
        sa.Column(
            "birth_date_is_estimated",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column("birth_time", sa.Time(), nullable=True),
        sa.Column(
            "time_accuracy",
            sa.String(16),
            nullable=False,
            server_default=sa.text("'Exact'"),
        ),
        sa.Column("raw_birthplace", sa.String(255), nullable=True),
        sa.Column("resolved_city", sa.String(128), nullable=True),
        sa.Column("resolved_state", sa.String(128), nullable=True),
        sa.Column("latitude", sa.Double(), nullable=True),
        sa.Column("longitude", sa.Double(), nullable=True),
        sa.Column(
            "timezone",
            sa.String(32),
            nullable=False,
            server_default=sa.text("'Asia/Kolkata'"),
        ),
        sa.Column("kundli_id", sa.String(40), nullable=True),
        sa.Column("chart_media_id", sa.String(40), nullable=True),
        sa.Column(
            "confirmation_status",
            sa.String(24),
            nullable=False,
            server_default=sa.text("'collecting'"),
        ),
        sa.Column(
            "readback_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "boundary_caution",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column(
            "is_under_12",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column("partial_dob_json", postgresql.JSONB(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_birth_profiles_user_confirm",
        "birth_profiles",
        ["user_id", "confirmation_status"],
    )
    op.create_index("ix_birth_profiles_kundli_id", "birth_profiles", ["kundli_id"])

    op.create_table(
        "conversation_states",
        sa.Column(
            "user_id",
            sa.String(40),
            sa.ForeignKey("user_accounts.user_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "active_flow",
            sa.String(32),
            nullable=False,
            server_default=sa.text("'legacy'"),
        ),
        sa.Column(
            "stage",
            sa.String(40),
            nullable=False,
            server_default=sa.text("'onboarding'"),
        ),
        sa.Column(
            "has_received_free_overview",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column(
            "probing_state_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("pending_city_candidates_json", postgresql.JSONB(), nullable=True),
        sa.Column("pending_precautionary_json", postgresql.JSONB(), nullable=True),
        sa.Column(
            "pending_utr_claim",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column("pending_payment_order_id", sa.String(40), nullable=True),
        sa.Column("pending_payment_question", sa.Text(), nullable=True),
        sa.Column("fetched_chart_context_json", postgresql.JSONB(), nullable=True),
        sa.Column("last_reading_cache_json", postgresql.JSONB(), nullable=True),
        sa.Column("live_sheet_json", postgresql.JSONB(), nullable=True),
        sa.Column("active_turn_id", sa.String(40), nullable=True),
        sa.Column(
            "active_turn_locked_until",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "active_turn_is_paid",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column("active_hold_id", sa.String(40), nullable=True),
        sa.Column(
            "suppress_delivery",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column("last_wait_notice_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "paywall_pitches_today",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("paywall_pitch_date_ist", sa.Date(), nullable=True),
        sa.Column("last_paywall_pitch_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "non_ack_turns_since_pitch",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("last_angry_alert_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    op.create_table(
        "turn_queue_items",
        sa.Column("turn_id", sa.String(40), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(40),
            sa.ForeignKey("user_accounts.user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("channel", sa.String(32), nullable=False),
        sa.Column("channel_user_id", sa.String(128), nullable=False),
        sa.Column("payload_json", postgresql.JSONB(), nullable=False),
        sa.Column(
            "status",
            sa.String(24),
            nullable=False,
            server_default=sa.text("'queued'"),
        ),
        sa.Column(
            "attempts",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("trace_id", sa.String(40), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_turn_queue_items_active_status",
        "turn_queue_items",
        ["status", "created_at"],
        postgresql_where=sa.text("status IN ('queued', 'processing')"),
    )
    op.create_index(
        "ix_turn_queue_items_user_created",
        "turn_queue_items",
        ["user_id", "created_at"],
    )

    op.create_table(
        "user_long_term_memories",
        sa.Column(
            "user_id",
            sa.String(40),
            sa.ForeignKey("user_accounts.user_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "facts_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("core_worry", sa.Text(), nullable=True),
        sa.Column("current_mood", sa.String(32), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    op.create_table(
        "chat_messages",
        sa.Column("id", sa.String(48), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(40),
            sa.ForeignKey("user_accounts.user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("turn_id", sa.String(40), nullable=True),
        sa.Column("gateway_message_id", sa.String(64), nullable=True),
        sa.Column("direction", sa.String(16), nullable=False),
        sa.Column(
            "original_modality",
            sa.String(16),
            nullable=False,
            server_default=sa.text("'text'"),
        ),
        sa.Column("content_text", sa.Text(), nullable=False),
        sa.Column("audio_media_id", sa.String(40), nullable=True),
        sa.Column("chart_media_id", sa.String(40), nullable=True),
        sa.Column("delivery_status", sa.String(24), nullable=True),
        sa.Column(
            "is_compacted",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column(
            "token_estimate",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_chat_messages_user_created",
        "chat_messages",
        ["user_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "ix_chat_messages_gateway_msg_id",
        "chat_messages",
        ["gateway_message_id"],
    )
    op.create_index(
        "ix_chat_messages_user_compacted",
        "chat_messages",
        ["user_id", "is_compacted"],
    )

    op.create_table(
        "compacted_summaries",
        sa.Column("id", sa.String(48), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(40),
            sa.ForeignKey("user_accounts.user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("summary_text", sa.Text(), nullable=False),
        sa.Column("compacted_through_message_id", sa.String(48), nullable=False),
        sa.Column(
            "token_estimate",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    op.create_table(
        "shadow_trial_logs",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(40),
            sa.ForeignKey("user_accounts.user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("turn_id", sa.String(40), nullable=False),
        sa.Column("trial_mode", sa.String(16), nullable=False),
        sa.Column("live_reply_text", sa.Text(), nullable=True),
        sa.Column("shadow_reply_text", sa.Text(), nullable=True),
        sa.Column(
            "shadow_actions_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "guardrail_flags_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("reasoning_summary", sa.Text(), nullable=True),
        sa.Column(
            "cost_usd_micros",
            sa.BigInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "latency_ms",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    op.create_table(
        "crisis_checkin_jobs",
        sa.Column("job_id", sa.String(40), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(40),
            sa.ForeignKey("user_accounts.user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("turn_id", sa.String(40), nullable=False),
        sa.Column("channel", sa.String(32), nullable=False),
        sa.Column("channel_user_id", sa.String(128), nullable=False),
        sa.Column("run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "status",
            sa.String(24),
            nullable=False,
            server_default=sa.text("'pending'"),
        ),
        sa.Column(
            "attempts",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_crisis_checkin_jobs_due",
        "crisis_checkin_jobs",
        ["status", "run_at"],
        postgresql_where=sa.text("status IN ('pending', 'processing')"),
    )

    op.create_table(
        "delayed_flow_jobs",
        sa.Column("job_id", sa.String(48), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(40),
            sa.ForeignKey("user_accounts.user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("job_type", sa.String(32), nullable=False),
        sa.Column(
            "payload_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "status",
            sa.String(24),
            nullable=False,
            server_default=sa.text("'pending'"),
        ),
        sa.Column(
            "attempts",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_delayed_flow_jobs_due",
        "delayed_flow_jobs",
        ["status", "run_at"],
        postgresql_where=sa.text("status IN ('pending', 'processing')"),
    )

    op.create_table(
        "processed_events",
        sa.Column("event_id", sa.String(40), primary_key=True),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column(
            "processed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    op.create_table(
        "hold_settlement_outbox",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("hold_id", sa.String(40), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("reason", sa.String(64), nullable=True),
        sa.Column(
            "status",
            sa.String(24),
            nullable=False,
            server_default=sa.text("'pending'"),
        ),
        sa.Column(
            "attempts",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "run_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("idempotency_key", name="uq_hold_settlement_outbox_idem"),
    )
    op.create_index(
        "ix_hold_settlement_outbox_pending",
        "hold_settlement_outbox",
        ["status", "run_at"],
        postgresql_where=sa.text("status = 'pending'"),
    )

    op.create_table(
        "notified_released_holds",
        sa.Column("hold_id", sa.String(40), primary_key=True),
        sa.Column(
            "notified_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    op.create_table(
        "outbound_notifications",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(40),
            sa.ForeignKey("user_accounts.user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("channel", sa.String(32), nullable=False),
        sa.Column("channel_user_id", sa.String(128), nullable=False),
        sa.Column("notification_type", sa.String(48), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column(
            "payload_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "status",
            sa.String(24),
            nullable=False,
            server_default=sa.text("'pending'"),
        ),
        sa.Column(
            "attempts",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "run_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("idempotency_key", name="uq_outbound_notifications_idem"),
    )
    op.create_index(
        "ix_outbound_notifications_pending",
        "outbound_notifications",
        ["status", "run_at"],
        postgresql_where=sa.text("status = 'pending'"),
    )

    op.create_table(
        "service_config",
        sa.Column("key", sa.String(128), primary_key=True),
        sa.Column("value_json", postgresql.JSONB(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("updated_by", sa.String(128), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("service_config")
    op.drop_index(
        "ix_outbound_notifications_pending", table_name="outbound_notifications"
    )
    op.drop_table("outbound_notifications")
    op.drop_table("notified_released_holds")
    op.drop_index(
        "ix_hold_settlement_outbox_pending", table_name="hold_settlement_outbox"
    )
    op.drop_table("hold_settlement_outbox")
    op.drop_table("processed_events")
    op.drop_index("ix_delayed_flow_jobs_due", table_name="delayed_flow_jobs")
    op.drop_table("delayed_flow_jobs")
    op.drop_index("ix_crisis_checkin_jobs_due", table_name="crisis_checkin_jobs")
    op.drop_table("crisis_checkin_jobs")
    op.drop_table("shadow_trial_logs")
    op.drop_table("compacted_summaries")
    op.drop_index("ix_chat_messages_user_compacted", table_name="chat_messages")
    op.drop_index("ix_chat_messages_gateway_msg_id", table_name="chat_messages")
    op.drop_index("ix_chat_messages_user_created", table_name="chat_messages")
    op.drop_table("chat_messages")
    op.drop_table("user_long_term_memories")
    op.drop_index("ix_turn_queue_items_user_created", table_name="turn_queue_items")
    op.drop_index("ix_turn_queue_items_active_status", table_name="turn_queue_items")
    op.drop_table("turn_queue_items")
    op.drop_table("conversation_states")
    op.drop_index("ix_birth_profiles_kundli_id", table_name="birth_profiles")
    op.drop_index("ix_birth_profiles_user_confirm", table_name="birth_profiles")
    op.drop_table("birth_profiles")
    op.drop_index("ix_user_accounts_abuse_paused", table_name="user_accounts")
    op.drop_table("user_accounts")
