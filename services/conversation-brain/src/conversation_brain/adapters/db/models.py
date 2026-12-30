"""SQLAlchemy 2.1 ORM models for all 14 db_brain tables."""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Double,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Declarative base for conversation-brain ORM models."""


class UserAccountModel(Base):
    __tablename__ = "user_accounts"
    __table_args__ = (
        UniqueConstraint(
            "channel",
            "channel_user_id",
            name="uq_user_accounts_channel_user",
        ),
        Index(
            "ix_user_accounts_abuse_paused",
            "abuse_paused",
            postgresql_where=text("abuse_paused = TRUE"),
        ),
    )

    user_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    channel_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    consent_status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'pending'")
    )
    consent_accepted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    consent_declined_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    held_first_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_underage_blocked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    is_opted_out: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    opted_out_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    abuse_strike_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    abuse_last_strike_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    abuse_paused: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    language: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'hinglish'")
    )
    language_locked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    non_hinglish_streak: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    last_detected_non_hinglish: Mapped[str | None] = mapped_column(
        String(16), nullable=True
    )
    reply_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'voice'")
    )
    tester_group: Mapped[str | None] = mapped_column(String(64), nullable=True)
    flow_override: Mapped[str | None] = mapped_column(String(32), nullable=True)
    active_profile_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class BirthProfileModel(Base):
    __tablename__ = "birth_profiles"
    __table_args__ = (
        Index("ix_birth_profiles_user_confirm", "user_id", "confirmation_status"),
        Index("ix_birth_profiles_kundli_id", "kundli_id"),
    )

    profile_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("user_accounts.user_id", ondelete="CASCADE"),
        nullable=False,
    )
    relationship: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'self'")
    )
    display_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    gender: Mapped[str | None] = mapped_column(String(16), nullable=True)
    birth_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    birth_date_is_estimated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    birth_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    time_accuracy: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'Exact'")
    )
    raw_birthplace: Mapped[str | None] = mapped_column(String(255), nullable=True)
    resolved_city: Mapped[str | None] = mapped_column(String(128), nullable=True)
    resolved_state: Mapped[str | None] = mapped_column(String(128), nullable=True)
    latitude: Mapped[float | None] = mapped_column(Double, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Double, nullable=True)
    timezone: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'Asia/Kolkata'")
    )
    kundli_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    chart_media_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    confirmation_status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'collecting'")
    )
    readback_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    boundary_caution: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    is_under_12: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    partial_dob_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ConversationStateModel(Base):
    __tablename__ = "conversation_states"

    user_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("user_accounts.user_id", ondelete="CASCADE"),
        primary_key=True,
    )
    active_flow: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'legacy'")
    )
    stage: Mapped[str] = mapped_column(
        String(40), nullable=False, server_default=text("'onboarding'")
    )
    has_received_free_overview: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    probing_state_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    pending_city_candidates_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True
    )
    pending_precautionary_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True
    )
    pending_utr_claim: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    pending_payment_order_id: Mapped[str | None] = mapped_column(
        String(40), nullable=True
    )
    pending_payment_question: Mapped[str | None] = mapped_column(Text, nullable=True)
    fetched_chart_context_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True
    )
    last_reading_cache_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True
    )
    live_sheet_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    active_turn_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    active_turn_locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    active_turn_is_paid: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    active_hold_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    suppress_delivery: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    last_wait_notice_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    paywall_pitches_today: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    paywall_pitch_date_ist: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_paywall_pitch_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    non_ack_turns_since_pitch: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    last_angry_alert_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class TurnQueueItemModel(Base):
    __tablename__ = "turn_queue_items"
    __table_args__ = (
        Index(
            "ix_turn_queue_items_active_status",
            "status",
            "created_at",
            postgresql_where=text("status IN ('queued', 'processing')"),
        ),
        Index("ix_turn_queue_items_user_created", "user_id", "created_at"),
    )

    turn_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("user_accounts.user_id", ondelete="CASCADE"),
        nullable=False,
    )
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    channel_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'queued'")
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    trace_id: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    processed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class UserLongTermMemoryModel(Base):
    __tablename__ = "user_long_term_memories"

    user_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("user_accounts.user_id", ondelete="CASCADE"),
        primary_key=True,
    )
    facts_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    core_worry: Mapped[str | None] = mapped_column(Text, nullable=True)
    current_mood: Mapped[str | None] = mapped_column(String(32), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ChatMessageModel(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        Index("ix_chat_messages_user_created", "user_id", text("created_at DESC")),
        Index("ix_chat_messages_gateway_msg_id", "gateway_message_id"),
        Index("ix_chat_messages_user_compacted", "user_id", "is_compacted"),
    )

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("user_accounts.user_id", ondelete="CASCADE"),
        nullable=False,
    )
    turn_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    gateway_message_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    original_modality: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'text'")
    )
    content_text: Mapped[str] = mapped_column(Text, nullable=False)
    audio_media_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    chart_media_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    delivery_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    is_compacted: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    token_estimate: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CompactedSummaryModel(Base):
    __tablename__ = "compacted_summaries"

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("user_accounts.user_id", ondelete="CASCADE"),
        nullable=False,
    )
    summary_text: Mapped[str] = mapped_column(Text, nullable=False)
    compacted_through_message_id: Mapped[str] = mapped_column(
        String(48), nullable=False
    )
    token_estimate: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ShadowTrialLogModel(Base):
    __tablename__ = "shadow_trial_logs"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("user_accounts.user_id", ondelete="CASCADE"),
        nullable=False,
    )
    turn_id: Mapped[str] = mapped_column(String(40), nullable=False)
    trial_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    live_reply_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    shadow_reply_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    shadow_actions_json: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    guardrail_flags_json: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    reasoning_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    cost_usd_micros: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    latency_ms: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CrisisCheckInJobModel(Base):
    __tablename__ = "crisis_checkin_jobs"
    __table_args__ = (
        Index(
            "ix_crisis_checkin_jobs_due",
            "status",
            "run_at",
            postgresql_where=text("status IN ('pending', 'processing')"),
        ),
    )

    job_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("user_accounts.user_id", ondelete="CASCADE"),
        nullable=False,
    )
    turn_id: Mapped[str] = mapped_column(String(40), nullable=False)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    channel_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'pending'")
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class DelayedFlowJobModel(Base):
    __tablename__ = "delayed_flow_jobs"
    __table_args__ = (
        Index(
            "ix_delayed_flow_jobs_due",
            "status",
            "run_at",
            postgresql_where=text("status IN ('pending', 'processing')"),
        ),
    )

    job_id: Mapped[str] = mapped_column(String(48), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("user_accounts.user_id", ondelete="CASCADE"),
        nullable=False,
    )
    job_type: Mapped[str] = mapped_column(String(32), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'pending'")
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ProcessedEventModel(Base):
    __tablename__ = "processed_events"

    event_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class HoldSettlementOutboxModel(Base):
    __tablename__ = "hold_settlement_outbox"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_hold_settlement_outbox_idem"),
        Index(
            "ix_hold_settlement_outbox_pending",
            "status",
            "run_at",
            postgresql_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    hold_id: Mapped[str] = mapped_column(String(40), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'pending'")
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    run_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class NotifiedReleasedHoldModel(Base):
    __tablename__ = "notified_released_holds"

    hold_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    notified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class OutboundNotificationModel(Base):
    __tablename__ = "outbound_notifications"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_outbound_notifications_idem"),
        Index(
            "ix_outbound_notifications_pending",
            "status",
            "run_at",
            postgresql_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("user_accounts.user_id", ondelete="CASCADE"),
        nullable=False,
    )
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    channel_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    notification_type: Mapped[str] = mapped_column(String(48), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'pending'")
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    run_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ServiceConfigModel(Base):
    __tablename__ = "service_config"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value_json: Mapped[Any] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_by: Mapped[str] = mapped_column(String(128), nullable=False)
