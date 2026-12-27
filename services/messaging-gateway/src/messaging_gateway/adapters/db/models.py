"""SQLAlchemy 2.1 ORM models for db_gateway (all 10 tables)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import text as sa_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Declarative base for messaging-gateway ORM models."""


class ServiceConfigModel(Base):
    __tablename__ = "service_config"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value_json: Mapped[Any] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=sa_text("now()")
    )
    updated_by: Mapped[str] = mapped_column(
        String(100), nullable=False, server_default=sa_text("'system'")
    )


class BlocklistEntryModel(Base):
    __tablename__ = "blocklist_entries"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    channel_user_id: Mapped[str] = mapped_column(
        String(128), nullable=False, unique=True
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=sa_text("now()")
    )
    created_by: Mapped[str] = mapped_column(String(100), nullable=False)


class AllowlistEntryModel(Base):
    __tablename__ = "allowlist_entries"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    channel_user_id: Mapped[str] = mapped_column(
        String(128), nullable=False, unique=True
    )
    is_tester: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sa_text("false")
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=sa_text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=sa_text("now()")
    )
    updated_by: Mapped[str] = mapped_column(String(100), nullable=False)


class ChannelSessionStateModel(Base):
    __tablename__ = "channel_session_states"

    channel: Mapped[str] = mapped_column(String(32), primary_key=True)
    channel_user_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    last_inbound_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_activity_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_inbound_provider_msg_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=sa_text("now()")
    )


class InboundDedupRecordModel(Base):
    __tablename__ = "inbound_dedup_records"
    __table_args__ = (Index("idx_inbound_dedup_received_at", "received_at"),)

    channel: Mapped[str] = mapped_column(String(32), primary_key=True)
    provider_message_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=sa_text("now()")
    )


class BurstBufferModel(Base):
    __tablename__ = "burst_buffers"
    __table_args__ = (
        Index(
            "uq_burst_collecting_user",
            "channel",
            "channel_user_id",
            unique=True,
            postgresql_where=sa_text("status = 'collecting'"),
        ),
        Index("idx_burst_due", "status", "run_at"),
        Index(
            "idx_burst_stuck_stt",
            "status",
            "stt_started_at",
            postgresql_where=sa_text("status = 'transcribing'"),
        ),
    )

    burst_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    turn_id: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    channel_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    item_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=sa_text("0")
    )
    voice_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=sa_text("0")
    )
    first_item_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    last_item_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    stt_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    trace_id: Mapped[str] = mapped_column(String(40), nullable=False)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=sa_text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=sa_text("now()")
    )


class BurstItemModel(Base):
    __tablename__ = "burst_items"
    __table_args__ = (
        UniqueConstraint("burst_id", "item_index", name="uq_burst_items_burst_index"),
        Index(
            "idx_burst_items_pending_fetch",
            "arrived_at",
            postgresql_where=sa_text("media_fetch_status = 'pending'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    burst_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("burst_buffers.burst_id", ondelete="CASCADE"),
        nullable=False,
    )
    item_index: Mapped[int] = mapped_column(Integer, nullable=False)
    provider_message_id: Mapped[str] = mapped_column(String(128), nullable=False)
    original_modality: Mapped[str] = mapped_column(String(32), nullable=False)
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    audio_media_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    provider_media_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    media_fetch_status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=sa_text("'stored'")
    )
    fetch_locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    audio_duration_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    detected_language: Mapped[str | None] = mapped_column(String(32), nullable=True)
    interactive_reply_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True
    )
    arrived_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class OutboundMessageModel(Base):
    __tablename__ = "outbound_messages"
    __table_args__ = (
        Index(
            "idx_outbound_provider_msg_id",
            "channel",
            "provider_message_id",
            postgresql_where=sa_text("provider_message_id IS NOT NULL"),
        ),
        Index(
            "idx_outbound_user_created",
            "channel",
            "channel_user_id",
            sa_text("created_at DESC"),
        ),
    )

    message_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(
        String(128), nullable=False, unique=True
    )
    turn_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    channel_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    message_type: Mapped[str] = mapped_column(String(32), nullable=False)
    media_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    provider_message_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    used_text_fallback: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sa_text("false")
    )
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    response_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    trace_id: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=sa_text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=sa_text("now()")
    )


class NoticeCooldownModel(Base):
    __tablename__ = "notice_cooldowns"

    channel: Mapped[str] = mapped_column(String(32), primary_key=True)
    channel_user_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    notice_category: Mapped[str] = mapped_column(String(64), primary_key=True)
    last_sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class CallbackOutboxModel(Base):
    __tablename__ = "callback_outbox"
    __table_args__ = (
        Index(
            "idx_outbox_due",
            "status",
            "run_at",
            postgresql_where=sa_text("status = 'pending'"),
        ),
    )

    event_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_path: Mapped[str] = mapped_column(String(128), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    trace_id: Mapped[str] = mapped_column(String(40), nullable=False)
    turn_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=sa_text("'pending'")
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=sa_text("0")
    )
    run_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=sa_text("now()")
    )
    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=sa_text("now()")
    )
