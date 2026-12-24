"""SQLAlchemy 2.1 ORM models for db_media."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    CHAR,
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Declarative base for media-storage ORM models."""


class MediaRecordModel(Base):
    """ORM model for media_records."""

    __tablename__ = "media_records"
    __table_args__ = (
        CheckConstraint("size_bytes > 0", name="ck_media_records_size_bytes_positive"),
        CheckConstraint(
            "ttl_seconds IS NULL OR ttl_seconds > 0",
            name="ck_media_records_ttl_seconds_positive",
        ),
        Index(
            "idx_media_records_cleanup",
            "status",
            "expires_at",
            postgresql_where=text("status = 'active' AND expires_at IS NOT NULL"),
        ),
        Index("idx_media_records_category_status", "category", "status"),
    )

    media_id: Mapped[str] = mapped_column(String(48), primary_key=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    file_type: Mapped[str] = mapped_column(String(128), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    storage_backend: Mapped[str] = mapped_column(String(32), nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    source_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    ttl_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class TempAccessLinkModel(Base):
    """ORM model for temp_access_links (0..1 per media_id)."""

    __tablename__ = "temp_access_links"
    __table_args__ = (
        Index("uq_temp_access_links_token", "token", unique=True),
        Index("idx_temp_access_links_expires_at", "expires_at"),
    )

    media_id: Mapped[str] = mapped_column(
        String(48),
        ForeignKey("media_records.media_id", ondelete="CASCADE"),
        primary_key=True,
    )
    token: Mapped[str] = mapped_column(String(96), nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    last_extended_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    access_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )


class IdempotencyRecordModel(Base):
    """ORM model for idempotency_records."""

    __tablename__ = "idempotency_records"

    idempotency_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    operation: Mapped[str] = mapped_column(String(32), nullable=False)
    request_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    http_status: Mapped[int] = mapped_column(Integer, nullable=False)
    response_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CleanupRunModel(Base):
    """ORM model for cleanup_runs."""

    __tablename__ = "cleanup_runs"

    run_id: Mapped[str] = mapped_column(String(48), primary_key=True)
    scheduled_for: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, unique=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    files_deleted: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    bytes_reclaimed: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    error_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class ServiceConfigModel(Base):
    """ORM model for service_config."""

    __tablename__ = "service_config"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value_json: Mapped[Any] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_by: Mapped[str] = mapped_column(String(128), nullable=False)
