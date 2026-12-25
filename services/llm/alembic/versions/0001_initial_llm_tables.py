"""Create initial db_llm tables (7 tables + indexes).

Revision ID: 0001_initial_llm_tables
Revises:
Create Date: 2026-12-26
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_initial_llm_tables"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "llm_provider_keys",
        sa.Column("provider_name", sa.String(length=32), primary_key=True),
        sa.Column("encrypted_api_key", sa.Text(), nullable=False),
        sa.Column("key_fingerprint", sa.String(length=16), nullable=False),
        sa.Column(
            "status",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'active'"),
        ),
        sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "llm_task_profiles",
        sa.Column("task_type", sa.String(length=64), primary_key=True),
        sa.Column(
            "is_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column("live_chain_json", postgresql.JSONB(), nullable=False),
        sa.Column("offline_chain_json", postgresql.JSONB(), nullable=False),
        sa.Column("default_timeout_sec", sa.Integer(), nullable=False),
        sa.Column("max_timeout_sec", sa.Integer(), nullable=False),
        sa.Column("request_ceiling_sec", sa.Integer(), nullable=False),
        sa.Column("default_max_output_tokens", sa.Integer(), nullable=False),
        sa.Column("max_input_chars", sa.Integer(), nullable=False),
        sa.Column("default_variability", sa.Double(), nullable=False),
        sa.Column(
            "thinking_effort",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'off'"),
        ),
        sa.Column(
            "cache_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "cache_ttl_sec",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("86400"),
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=64), nullable=False),
    )

    op.create_table(
        "llm_budget_policies",
        sa.Column("policy_id", sa.String(length=40), primary_key=True),
        sa.Column("scope_type", sa.String(length=24), nullable=False),
        sa.Column("scope_value", sa.String(length=64), nullable=False),
        sa.Column("period_type", sa.String(length=16), nullable=False),
        sa.Column("max_spend_usd_micros", sa.BigInteger(), nullable=True),
        sa.Column("max_call_count", sa.Integer(), nullable=True),
        sa.Column(
            "warn_threshold_1_pct",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("75"),
        ),
        sa.Column(
            "warn_threshold_2_pct",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("90"),
        ),
        sa.Column(
            "is_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "uq_budget_policy_scope_period",
        "llm_budget_policies",
        ["scope_type", "scope_value", "period_type"],
        unique=True,
    )

    op.create_table(
        "llm_budget_counters",
        sa.Column(
            "policy_id",
            sa.String(length=40),
            sa.ForeignKey("llm_budget_policies.policy_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("period_key", sa.String(length=16), primary_key=True),
        sa.Column(
            "spend_usd_micros",
            sa.BigInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "call_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("warn_1_alerted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("warn_2_alerted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("hard_stop_alerted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "llm_usage_logs",
        sa.Column("log_id", sa.String(length=40), primary_key=True),
        sa.Column("trace_id", sa.String(length=64), nullable=False),
        sa.Column("turn_id", sa.String(length=64), nullable=True),
        sa.Column("caller_service", sa.String(length=64), nullable=False),
        sa.Column("task_type", sa.String(length=64), nullable=False),
        sa.Column("execution_mode", sa.String(length=16), nullable=False),
        sa.Column("source_tag", sa.String(length=64), nullable=False),
        sa.Column("provider_used", sa.String(length=32), nullable=True),
        sa.Column("model_used", sa.String(length=128), nullable=True),
        sa.Column(
            "used_backup",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "attempts_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "from_cache",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("status", sa.String(length=48), nullable=False),
        sa.Column("failure_reason", sa.String(length=128), nullable=True),
        sa.Column(
            "input_tokens",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "cached_input_tokens",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "output_tokens",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "estimated_cost_usd_micros",
            sa.BigInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "idx_usage_logs_created_at",
        "llm_usage_logs",
        [sa.text("created_at DESC")],
    )
    op.create_index(
        "idx_usage_logs_task_mode_created",
        "llm_usage_logs",
        ["task_type", "execution_mode", sa.text("created_at DESC")],
    )
    op.create_index(
        "idx_usage_logs_trace_id",
        "llm_usage_logs",
        ["trace_id"],
    )

    op.create_table(
        "kv_store",
        sa.Column("key", sa.String(length=255), primary_key=True),
        sa.Column("value_json", postgresql.JSONB(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "idx_kv_store_expires_at",
        "kv_store",
        ["expires_at"],
        postgresql_where=sa.text("expires_at IS NOT NULL"),
    )

    op.create_table(
        "service_config",
        sa.Column("key", sa.String(length=128), primary_key=True),
        sa.Column("value_json", postgresql.JSONB(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=64), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("service_config")
    op.drop_index("idx_kv_store_expires_at", table_name="kv_store")
    op.drop_table("kv_store")
    op.drop_index("idx_usage_logs_trace_id", table_name="llm_usage_logs")
    op.drop_index("idx_usage_logs_task_mode_created", table_name="llm_usage_logs")
    op.drop_index("idx_usage_logs_created_at", table_name="llm_usage_logs")
    op.drop_table("llm_usage_logs")
    op.drop_table("llm_budget_counters")
    op.drop_index("uq_budget_policy_scope_period", table_name="llm_budget_policies")
    op.drop_table("llm_budget_policies")
    op.drop_table("llm_task_profiles")
    op.drop_table("llm_provider_keys")
