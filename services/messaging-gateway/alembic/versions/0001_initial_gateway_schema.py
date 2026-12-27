"""Initial db_gateway schema (all 10 tables).

Revision ID: 0001_initial_gateway_schema
Revises:
Create Date: 2026-12-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_initial_gateway_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "service_config",
        sa.Column("key", sa.String(100), primary_key=True),
        sa.Column("value_json", postgresql.JSONB(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_by",
            sa.String(100),
            nullable=False,
            server_default=sa.text("'system'"),
        ),
    )

    op.create_table(
        "blocklist_entries",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("channel_user_id", sa.String(128), nullable=False, unique=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("created_by", sa.String(100), nullable=False),
    )

    op.create_table(
        "allowlist_entries",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("channel_user_id", sa.String(128), nullable=False, unique=True),
        sa.Column(
            "is_tester",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("updated_by", sa.String(100), nullable=False),
    )

    op.create_table(
        "channel_session_states",
        sa.Column("channel", sa.String(32), primary_key=True),
        sa.Column("channel_user_id", sa.String(128), primary_key=True),
        sa.Column("last_inbound_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_inbound_provider_msg_id", sa.String(128), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )

    op.create_table(
        "inbound_dedup_records",
        sa.Column("channel", sa.String(32), primary_key=True),
        sa.Column("provider_message_id", sa.String(128), primary_key=True),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index(
        "idx_inbound_dedup_received_at",
        "inbound_dedup_records",
        ["received_at"],
    )

    op.create_table(
        "burst_buffers",
        sa.Column("burst_id", sa.String(40), primary_key=True),
        sa.Column("turn_id", sa.String(40), nullable=False, unique=True),
        sa.Column("channel", sa.String(32), nullable=False),
        sa.Column("channel_user_id", sa.String(128), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column(
            "item_count", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column(
            "voice_count", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column("first_item_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_item_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("stt_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("trace_id", sa.String(40), nullable=False),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index(
        "uq_burst_collecting_user",
        "burst_buffers",
        ["channel", "channel_user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'collecting'"),
    )
    op.create_index("idx_burst_due", "burst_buffers", ["status", "run_at"])
    op.create_index(
        "idx_burst_stuck_stt",
        "burst_buffers",
        ["status", "stt_started_at"],
        postgresql_where=sa.text("status = 'transcribing'"),
    )

    op.create_table(
        "burst_items",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column(
            "burst_id",
            sa.String(40),
            sa.ForeignKey("burst_buffers.burst_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("item_index", sa.Integer(), nullable=False),
        sa.Column("provider_message_id", sa.String(128), nullable=False),
        sa.Column("original_modality", sa.String(32), nullable=False),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("audio_media_id", sa.String(40), nullable=True),
        sa.Column("provider_media_id", sa.String(128), nullable=True),
        sa.Column(
            "media_fetch_status",
            sa.String(16),
            nullable=False,
            server_default=sa.text("'stored'"),
        ),
        sa.Column("fetch_locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("audio_duration_sec", sa.Float(), nullable=True),
        sa.Column("detected_language", sa.String(32), nullable=True),
        sa.Column("interactive_reply_json", postgresql.JSONB(), nullable=True),
        sa.Column("arrived_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "burst_id", "item_index", name="uq_burst_items_burst_index"
        ),
    )
    op.create_index(
        "idx_burst_items_pending_fetch",
        "burst_items",
        ["arrived_at"],
        postgresql_where=sa.text("media_fetch_status = 'pending'"),
    )

    op.create_table(
        "outbound_messages",
        sa.Column("message_id", sa.String(40), primary_key=True),
        sa.Column("idempotency_key", sa.String(128), nullable=False, unique=True),
        sa.Column("turn_id", sa.String(40), nullable=True),
        sa.Column("channel", sa.String(32), nullable=False),
        sa.Column("channel_user_id", sa.String(128), nullable=False),
        sa.Column("message_type", sa.String(32), nullable=False),
        sa.Column("media_id", sa.String(40), nullable=True),
        sa.Column("provider_message_id", sa.String(128), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column(
            "used_text_fallback",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("response_json", postgresql.JSONB(), nullable=True),
        sa.Column("trace_id", sa.String(40), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index(
        "idx_outbound_provider_msg_id",
        "outbound_messages",
        ["channel", "provider_message_id"],
        postgresql_where=sa.text("provider_message_id IS NOT NULL"),
    )
    op.create_index(
        "idx_outbound_user_created",
        "outbound_messages",
        ["channel", "channel_user_id", sa.text("created_at DESC")],
    )

    op.create_table(
        "notice_cooldowns",
        sa.Column("channel", sa.String(32), primary_key=True),
        sa.Column("channel_user_id", sa.String(128), primary_key=True),
        sa.Column("notice_category", sa.String(64), primary_key=True),
        sa.Column("last_sent_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "callback_outbox",
        sa.Column("event_id", sa.String(40), primary_key=True),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("target_path", sa.String(128), nullable=False),
        sa.Column("payload_json", postgresql.JSONB(), nullable=False),
        sa.Column("trace_id", sa.String(40), nullable=False),
        sa.Column("turn_id", sa.String(40), nullable=True),
        sa.Column(
            "status",
            sa.String(32),
            nullable=False,
            server_default=sa.text("'pending'"),
        ),
        sa.Column(
            "attempts", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column(
            "run_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index(
        "idx_outbox_due",
        "callback_outbox",
        ["status", "run_at"],
        postgresql_where=sa.text("status = 'pending'"),
    )


def downgrade() -> None:
    op.drop_index("idx_outbox_due", table_name="callback_outbox")
    op.drop_table("callback_outbox")
    op.drop_table("notice_cooldowns")
    op.drop_index("idx_outbound_user_created", table_name="outbound_messages")
    op.drop_index("idx_outbound_provider_msg_id", table_name="outbound_messages")
    op.drop_table("outbound_messages")
    op.drop_index("idx_burst_items_pending_fetch", table_name="burst_items")
    op.drop_table("burst_items")
    op.drop_index("idx_burst_stuck_stt", table_name="burst_buffers")
    op.drop_index("idx_burst_due", table_name="burst_buffers")
    op.drop_index("uq_burst_collecting_user", table_name="burst_buffers")
    op.drop_table("burst_buffers")
    op.drop_index("idx_inbound_dedup_received_at", table_name="inbound_dedup_records")
    op.drop_table("inbound_dedup_records")
    op.drop_table("channel_session_states")
    op.drop_table("allowlist_entries")
    op.drop_table("blocklist_entries")
    op.drop_table("service_config")
