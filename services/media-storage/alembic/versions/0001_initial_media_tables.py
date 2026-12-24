"""Initial media-storage tables (db_media).

Revision ID: 0001_initial_media_tables
Revises:
Create Date: 2026-12-25
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_media_tables"
down_revision: str | None = None
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "media_records",
        sa.Column("media_id", sa.String(length=48), primary_key=True),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("file_type", sa.String(length=128), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.CHAR(length=64), nullable=False),
        sa.Column("storage_backend", sa.String(length=32), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False, unique=True),
        sa.Column("source_mode", sa.String(length=16), nullable=False),
        sa.Column("ttl_seconds", sa.Integer(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "size_bytes > 0",
            name="ck_media_records_size_bytes_positive",
        ),
        sa.CheckConstraint(
            "ttl_seconds IS NULL OR ttl_seconds > 0",
            name="ck_media_records_ttl_seconds_positive",
        ),
    )
    op.create_index(
        "idx_media_records_cleanup",
        "media_records",
        ["status", "expires_at"],
        unique=False,
        postgresql_where=sa.text("status = 'active' AND expires_at IS NOT NULL"),
    )
    op.create_index(
        "idx_media_records_category_status",
        "media_records",
        ["category", "status"],
        unique=False,
    )

    op.create_table(
        "temp_access_links",
        sa.Column(
            "media_id",
            sa.String(length=48),
            sa.ForeignKey("media_records.media_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("token", sa.String(length=96), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_extended_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "access_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.create_index(
        "uq_temp_access_links_token",
        "temp_access_links",
        ["token"],
        unique=True,
    )
    op.create_index(
        "idx_temp_access_links_expires_at",
        "temp_access_links",
        ["expires_at"],
        unique=False,
    )

    op.create_table(
        "idempotency_records",
        sa.Column("idempotency_key", sa.String(length=128), primary_key=True),
        sa.Column("operation", sa.String(length=32), nullable=False),
        sa.Column("request_hash", sa.CHAR(length=64), nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=False),
        sa.Column(
            "response_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )

    op.create_table(
        "cleanup_runs",
        sa.Column("run_id", sa.String(length=48), primary_key=True),
        sa.Column(
            "scheduled_for",
            sa.DateTime(timezone=True),
            nullable=False,
            unique=True,
        ),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "attempts",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "files_deleted",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "bytes_reclaimed",
            sa.BigInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "error_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
    )

    op.create_table(
        "service_config",
        sa.Column("key", sa.String(length=128), primary_key=True),
        sa.Column(
            "value_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("updated_by", sa.String(length=128), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("service_config")
    op.drop_table("cleanup_runs")
    op.drop_table("idempotency_records")
    op.drop_index("idx_temp_access_links_expires_at", table_name="temp_access_links")
    op.drop_index("uq_temp_access_links_token", table_name="temp_access_links")
    op.drop_table("temp_access_links")
    op.drop_index("idx_media_records_category_status", table_name="media_records")
    op.drop_index("idx_media_records_cleanup", table_name="media_records")
    op.drop_table("media_records")
