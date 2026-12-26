"""SQLAlchemy 2.1 ORM models for db_astrology (zero user PII)."""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CHAR,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Index,
    Integer,
    Numeric,
    String,
    Time,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Declarative base for astrology-kundli ORM models."""


class KundliSnapshotModel(Base):
    """Immutable deduplicated birth-chart snapshots (zero PII)."""

    __tablename__ = "kundli_snapshots"
    __table_args__ = (
        CheckConstraint(
            "birth_date >= DATE '1900-01-01'",
            name="ck_kundli_snapshots_birth_date_min",
        ),
        CheckConstraint(
            "time_accuracy IN ('Exact', 'Approximate')",
            name="ck_kundli_snapshots_time_accuracy",
        ),
        CheckConstraint(
            "latitude BETWEEN 6.0 AND 38.0",
            name="ck_kundli_snapshots_latitude_india",
        ),
        CheckConstraint(
            "longitude BETWEEN 68.0 AND 98.0",
            name="ck_kundli_snapshots_longitude_india",
        ),
        Index("ix_kundli_snapshots_created_at", "created_at"),
    )

    kundli_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    birth_fingerprint: Mapped[str] = mapped_column(
        CHAR(64), unique=True, nullable=False
    )
    birth_date: Mapped[date] = mapped_column(Date, nullable=False)
    birth_time: Mapped[time] = mapped_column(Time, nullable=False)
    time_accuracy: Mapped[str] = mapped_column(String(16), nullable=False)
    latitude: Mapped[Decimal] = mapped_column(Numeric(7, 4), nullable=False)
    longitude: Mapped[Decimal] = mapped_column(Numeric(7, 4), nullable=False)
    timezone: Mapped[str] = mapped_column(
        String(64), nullable=False, server_default=text("'Asia/Kolkata'")
    )
    ayanamsa: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'lahiri'")
    )
    source_provider: Mapped[str] = mapped_column(String(32), nullable=False)
    boundary_caution: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    boundary_caution_reasons: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    raw_positions_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    chart_data_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    chart_image_media_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    chart_image_version: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    chart_image_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DailyTransitCacheModel(Base):
    """Global daily slow-planet transit positions per IST calendar date."""

    __tablename__ = "daily_transit_cache"

    transit_date_ist: Mapped[date] = mapped_column(Date, primary_key=True)
    ayanamsa: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'lahiri'")
    )
    source_provider: Mapped[str] = mapped_column(String(32), nullable=False)
    positions_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ApiQuotaCounterModel(Base):
    """Daily/monthly provider call, error, fallback, and threshold-alert counters."""

    __tablename__ = "api_quota_counters"

    period_type: Mapped[str] = mapped_column(String(16), primary_key=True)
    period_key: Mapped[str] = mapped_column(String(16), primary_key=True)
    provider_name: Mapped[str] = mapped_column(String(32), primary_key=True)
    call_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    error_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    fallback_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    alert_75_sent: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    alert_90_sent: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ServiceConfigModel(Base):
    """Runtime configuration table per D-009."""

    __tablename__ = "service_config"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value_json: Mapped[Any] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_by: Mapped[str] = mapped_column(String(128), nullable=False)
