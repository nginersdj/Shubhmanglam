"""SQLAlchemy 2.1 ORM models for db_llm."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Double,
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
    """Declarative base for llm_service ORM models."""


class ProviderKeyModel(Base):
    """ORM model for llm_provider_keys."""

    __tablename__ = "llm_provider_keys"

    provider_name: Mapped[str] = mapped_column(String(32), primary_key=True)
    encrypted_api_key: Mapped[str] = mapped_column(Text, nullable=False)
    key_fingerprint: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'active'")
    )
    rotated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    updated_by: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class TaskProfileModel(Base):
    """ORM model for llm_task_profiles."""

    __tablename__ = "llm_task_profiles"

    task_type: Mapped[str] = mapped_column(String(64), primary_key=True)
    is_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    live_chain_json: Mapped[list[dict[str, str]]] = mapped_column(JSONB, nullable=False)
    offline_chain_json: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB, nullable=False
    )
    default_timeout_sec: Mapped[int] = mapped_column(Integer, nullable=False)
    max_timeout_sec: Mapped[int] = mapped_column(Integer, nullable=False)
    request_ceiling_sec: Mapped[int] = mapped_column(Integer, nullable=False)
    default_max_output_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    max_input_chars: Mapped[int] = mapped_column(Integer, nullable=False)
    default_variability: Mapped[float] = mapped_column(Double, nullable=False)
    thinking_effort: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'off'")
    )
    cache_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    cache_ttl_sec: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("86400")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    updated_by: Mapped[str] = mapped_column(String(64), nullable=False)


class BudgetPolicyModel(Base):
    """ORM model for llm_budget_policies."""

    __tablename__ = "llm_budget_policies"
    __table_args__ = (
        Index(
            "uq_budget_policy_scope_period",
            "scope_type",
            "scope_value",
            "period_type",
            unique=True,
        ),
    )

    policy_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    scope_type: Mapped[str] = mapped_column(String(24), nullable=False)
    scope_value: Mapped[str] = mapped_column(String(64), nullable=False)
    period_type: Mapped[str] = mapped_column(String(16), nullable=False)
    max_spend_usd_micros: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    max_call_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    warn_threshold_1_pct: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("75")
    )
    warn_threshold_2_pct: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("90")
    )
    is_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class BudgetCounterModel(Base):
    """ORM model for llm_budget_counters."""

    __tablename__ = "llm_budget_counters"

    policy_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("llm_budget_policies.policy_id", ondelete="CASCADE"),
        primary_key=True,
    )
    period_key: Mapped[str] = mapped_column(String(16), primary_key=True)
    spend_usd_micros: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    call_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    warn_1_alerted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    warn_2_alerted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    hard_stop_alerted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class UsageLogModel(Base):
    """ORM model for llm_usage_logs (strictly PII-safe)."""

    __tablename__ = "llm_usage_logs"
    __table_args__ = (
        Index("idx_usage_logs_created_at", text("created_at DESC")),
        Index(
            "idx_usage_logs_task_mode_created",
            "task_type",
            "execution_mode",
            text("created_at DESC"),
        ),
        Index("idx_usage_logs_trace_id", "trace_id"),
    )

    log_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    turn_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    caller_service: Mapped[str] = mapped_column(String(64), nullable=False)
    task_type: Mapped[str] = mapped_column(String(64), nullable=False)
    execution_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    source_tag: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_used: Mapped[str | None] = mapped_column(String(32), nullable=True)
    model_used: Mapped[str | None] = mapped_column(String(128), nullable=True)
    used_backup: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    attempts_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    from_cache: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    status: Mapped[str] = mapped_column(String(48), nullable=False)
    failure_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
    input_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    cached_input_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    output_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    estimated_cost_usd_micros: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class KvStoreModel(Base):
    """ORM model for kv_store (Postgres-backed KeyValueStore, D-004/D-030)."""

    __tablename__ = "kv_store"
    __table_args__ = (
        Index(
            "idx_kv_store_expires_at",
            "expires_at",
            postgresql_where=text("expires_at IS NOT NULL"),
        ),
    )

    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    value_json: Mapped[Any] = mapped_column(JSONB, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class ServiceConfigModel(Base):
    """ORM model for service_config (D-009)."""

    __tablename__ = "service_config"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value_json: Mapped[Any] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    updated_by: Mapped[str] = mapped_column(String(64), nullable=False)
