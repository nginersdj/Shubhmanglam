"""Initial astrology-kundli schema (db_astrology).

Revision ID: 0001_initial_astrology_schema
Revises:
Create Date: 2026-12-26 00:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_initial_astrology_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "kundli_snapshots",
        sa.Column("kundli_id", sa.String(length=40), nullable=False),
        sa.Column("birth_fingerprint", sa.CHAR(length=64), nullable=False),
        sa.Column("birth_date", sa.Date(), nullable=False),
        sa.Column("birth_time", sa.Time(), nullable=False),
        sa.Column("time_accuracy", sa.String(length=16), nullable=False),
        sa.Column("latitude", sa.Numeric(precision=7, scale=4), nullable=False),
        sa.Column("longitude", sa.Numeric(precision=7, scale=4), nullable=False),
        sa.Column(
            "timezone",
            sa.String(length=64),
            server_default=sa.text("'Asia/Kolkata'"),
            nullable=False,
        ),
        sa.Column(
            "ayanamsa",
            sa.String(length=32),
            server_default=sa.text("'lahiri'"),
            nullable=False,
        ),
        sa.Column("source_provider", sa.String(length=32), nullable=False),
        sa.Column(
            "boundary_caution",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "boundary_caution_reasons",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "raw_positions_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "chart_data_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("chart_image_media_id", sa.String(length=40), nullable=True),
        sa.Column(
            "chart_image_version",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("chart_image_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("kundli_id"),
        sa.UniqueConstraint(
            "birth_fingerprint", name="uq_kundli_snapshots_fingerprint"
        ),
        sa.CheckConstraint(
            "birth_date >= DATE '1900-01-01'",
            name="ck_kundli_snapshots_birth_date_min",
        ),
        sa.CheckConstraint(
            "time_accuracy IN ('Exact', 'Approximate')",
            name="ck_kundli_snapshots_time_accuracy",
        ),
        sa.CheckConstraint(
            "latitude BETWEEN 6.0 AND 38.0",
            name="ck_kundli_snapshots_latitude_india",
        ),
        sa.CheckConstraint(
            "longitude BETWEEN 68.0 AND 98.0",
            name="ck_kundli_snapshots_longitude_india",
        ),
    )
    op.create_index(
        "ix_kundli_snapshots_created_at", "kundli_snapshots", ["created_at"]
    )

    op.create_table(
        "daily_transit_cache",
        sa.Column("transit_date_ist", sa.Date(), nullable=False),
        sa.Column(
            "ayanamsa",
            sa.String(length=32),
            server_default=sa.text("'lahiri'"),
            nullable=False,
        ),
        sa.Column("source_provider", sa.String(length=32), nullable=False),
        sa.Column(
            "positions_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "fetched_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("transit_date_ist"),
    )

    op.create_table(
        "api_quota_counters",
        sa.Column("period_type", sa.String(length=16), nullable=False),
        sa.Column("period_key", sa.String(length=16), nullable=False),
        sa.Column("provider_name", sa.String(length=32), nullable=False),
        sa.Column(
            "call_count", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "error_count", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "fallback_count", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "alert_75_sent",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "alert_90_sent",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("period_type", "period_key", "provider_name"),
    )

    op.create_table(
        "service_config",
        sa.Column("key", sa.String(length=128), nullable=False),
        sa.Column(
            "value_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_by", sa.String(length=128), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )


def downgrade() -> None:
    op.drop_table("service_config")
    op.drop_table("api_quota_counters")
    op.drop_table("daily_transit_cache")
    op.drop_index("ix_kundli_snapshots_created_at", table_name="kundli_snapshots")
    op.drop_table("kundli_snapshots")
