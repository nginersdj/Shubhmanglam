"""SQLAlchemy 2.1 ORM models for db_voice."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Declarative base for all db_voice tables."""


class PersonaProfileModel(Base):
    """ORM model for persona_profiles."""

    __tablename__ = "persona_profiles"
    __table_args__ = (
        CheckConstraint(
            "speaking_pace BETWEEN 0.50 AND 2.00",
            name="ck_persona_speaking_pace_range",
        ),
        Index(
            "uq_persona_single_default",
            "is_default",
            unique=True,
            postgresql_where=text("is_default = TRUE"),
        ),
    )

    persona_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    is_default: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("TRUE")
    )
    tone_description: Mapped[str] = mapped_column(Text, nullable=False)
    speaking_pace: Mapped[Decimal] = mapped_column(
        Numeric(4, 2), nullable=False, server_default=text("0.85")
    )
    pronunciation_dict_json: Mapped[dict[str, str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    pause_timings_json: Mapped[dict[str, float]] = mapped_column(JSONB, nullable=False)
    language_rules_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    provider_voice_map_json: Mapped[dict[str, str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_by: Mapped[str] = mapped_column(
        String(128), nullable=False, server_default=text("'system'")
    )


class SttTranscriptCacheModel(Base):
    """ORM model for stt_transcript_cache."""

    __tablename__ = "stt_transcript_cache"
    __table_args__ = (Index("idx_stt_cache_expires_at", "expires_at"),)

    audio_media_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String(48), nullable=False)
    transcript: Mapped[str | None] = mapped_column(Text, nullable=True)
    detected_language: Mapped[str | None] = mapped_column(String(32), nullable=True)
    audio_duration_sec: Mapped[Decimal | None] = mapped_column(
        Numeric(8, 2), nullable=True
    )
    provider_id: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class SttDedupLeaseModel(Base):
    """ORM model for stt_dedup_leases."""

    __tablename__ = "stt_dedup_leases"

    audio_media_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    holder_id: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DailyVoiceCounterModel(Base):
    """ORM model for daily_voice_counters."""

    __tablename__ = "daily_voice_counters"
    __table_args__ = (
        CheckConstraint(
            "tts_chars_used_total >= 0",
            name="ck_daily_voice_tts_total_nonneg",
        ),
        CheckConstraint(
            "tts_chars_used_paid >= 0",
            name="ck_daily_voice_tts_paid_nonneg",
        ),
        CheckConstraint(
            "tts_chars_used_free >= 0",
            name="ck_daily_voice_tts_free_nonneg",
        ),
        CheckConstraint(
            "stt_seconds_used >= 0",
            name="ck_daily_voice_stt_sec_nonneg",
        ),
    )

    ist_date: Mapped[date] = mapped_column(Date, primary_key=True)
    tts_chars_used_total: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    tts_chars_used_paid: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    tts_chars_used_free: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    stt_seconds_used: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("0")
    )
    tts_requests_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    stt_requests_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    estimated_cost_usd_micros: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class VoiceUsageLogModel(Base):
    """ORM model for voice_usage_logs."""

    __tablename__ = "voice_usage_logs"
    __table_args__ = (
        Index(
            "idx_voice_usage_created_op",
            text("created_at DESC"),
            "operation",
        ),
        Index("idx_voice_usage_trace", "trace_id"),
    )

    log_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    operation: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(48), nullable=False)
    provider_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    priority: Mapped[str | None] = mapped_column(String(16), nullable=True)
    language: Mapped[str | None] = mapped_column(String(32), nullable=True)
    persona_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    chars_billed: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    audio_duration_sec: Mapped[Decimal | None] = mapped_column(
        Numeric(8, 2), nullable=True
    )
    estimated_cost_usd_micros: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    attempts_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )
    from_cache: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    turn_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    part_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class VoiceProviderHealthModel(Base):
    """ORM model for voice_provider_health."""

    __tablename__ = "voice_provider_health"

    provider_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    operation: Mapped[str] = mapped_column(String(16), nullable=False)
    state: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'healthy'")
    )
    consecutive_failures: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    cooldown_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ServiceConfigModel(Base):
    """ORM model for service_config runtime configuration table."""

    __tablename__ = "service_config"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value_json: Mapped[Any] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_by: Mapped[str] = mapped_column(
        String(128), nullable=False, server_default=text("'system'")
    )
