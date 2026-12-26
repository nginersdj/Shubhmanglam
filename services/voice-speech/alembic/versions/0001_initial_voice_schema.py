"""Initial db_voice schema with all 7 tables and indexes."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_initial_voice_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "persona_profiles",
        sa.Column("persona_id", sa.String(length=64), primary_key=True),
        sa.Column("display_name", sa.String(length=128), nullable=False),
        sa.Column(
            "is_default",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("TRUE"),
        ),
        sa.Column("tone_description", sa.Text(), nullable=False),
        sa.Column(
            "speaking_pace",
            sa.Numeric(4, 2),
            nullable=False,
            server_default=sa.text("0.85"),
        ),
        sa.Column(
            "pronunciation_dict_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("pause_timings_json", postgresql.JSONB(), nullable=False),
        sa.Column(
            "language_rules_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "provider_voice_map_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_by",
            sa.String(length=128),
            nullable=False,
            server_default=sa.text("'system'"),
        ),
        sa.CheckConstraint(
            "speaking_pace BETWEEN 0.50 AND 2.00",
            name="ck_persona_speaking_pace_range",
        ),
    )
    op.create_index(
        "uq_persona_single_default",
        "persona_profiles",
        ["is_default"],
        unique=True,
        postgresql_where=sa.text("is_default = TRUE"),
    )

    op.create_table(
        "stt_transcript_cache",
        sa.Column("audio_media_id", sa.String(length=64), primary_key=True),
        sa.Column("status", sa.String(length=48), nullable=False),
        sa.Column("transcript", sa.Text(), nullable=True),
        sa.Column("detected_language", sa.String(length=32), nullable=True),
        sa.Column("audio_duration_sec", sa.Numeric(8, 2), nullable=True),
        sa.Column("provider_id", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "idx_stt_cache_expires_at",
        "stt_transcript_cache",
        ["expires_at"],
    )

    op.create_table(
        "stt_dedup_leases",
        sa.Column("audio_media_id", sa.String(length=64), primary_key=True),
        sa.Column("holder_id", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    op.create_table(
        "daily_voice_counters",
        sa.Column("ist_date", sa.Date(), primary_key=True),
        sa.Column(
            "tts_chars_used_total",
            sa.BigInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "tts_chars_used_paid",
            sa.BigInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "tts_chars_used_free",
            sa.BigInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "stt_seconds_used",
            sa.Numeric(12, 2),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "tts_requests_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "stt_requests_count",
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
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "tts_chars_used_total >= 0",
            name="ck_daily_voice_tts_total_nonneg",
        ),
        sa.CheckConstraint(
            "tts_chars_used_paid >= 0",
            name="ck_daily_voice_tts_paid_nonneg",
        ),
        sa.CheckConstraint(
            "tts_chars_used_free >= 0",
            name="ck_daily_voice_tts_free_nonneg",
        ),
        sa.CheckConstraint(
            "stt_seconds_used >= 0",
            name="ck_daily_voice_stt_sec_nonneg",
        ),
    )

    op.create_table(
        "voice_usage_logs",
        sa.Column("log_id", sa.String(length=64), primary_key=True),
        sa.Column("operation", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=48), nullable=False),
        sa.Column("provider_id", sa.String(length=64), nullable=True),
        sa.Column("priority", sa.String(length=16), nullable=True),
        sa.Column("language", sa.String(length=32), nullable=True),
        sa.Column("persona_id", sa.String(length=64), nullable=True),
        sa.Column(
            "chars_billed",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("audio_duration_sec", sa.Numeric(8, 2), nullable=True),
        sa.Column(
            "estimated_cost_usd_micros",
            sa.BigInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column(
            "attempts_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("1"),
        ),
        sa.Column(
            "from_cache",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column("trace_id", sa.String(length=64), nullable=False),
        sa.Column("turn_id", sa.String(length=64), nullable=True),
        sa.Column("part_index", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "idx_voice_usage_created_op",
        "voice_usage_logs",
        [sa.text("created_at DESC"), "operation"],
    )
    op.create_index(
        "idx_voice_usage_trace",
        "voice_usage_logs",
        ["trace_id"],
    )

    op.create_table(
        "voice_provider_health",
        sa.Column("provider_id", sa.String(length=64), primary_key=True),
        sa.Column("operation", sa.String(length=16), nullable=False),
        sa.Column(
            "state",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'healthy'"),
        ),
        sa.Column(
            "consecutive_failures",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("cooldown_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.String(length=64), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    op.create_table(
        "service_config",
        sa.Column("key", sa.String(length=128), primary_key=True),
        sa.Column("value_json", postgresql.JSONB(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_by",
            sa.String(length=128),
            nullable=False,
            server_default=sa.text("'system'"),
        ),
    )


def downgrade() -> None:
    op.drop_table("service_config")
    op.drop_table("voice_provider_health")
    op.drop_index("idx_voice_usage_trace", table_name="voice_usage_logs")
    op.drop_index("idx_voice_usage_created_op", table_name="voice_usage_logs")
    op.drop_table("voice_usage_logs")
    op.drop_table("daily_voice_counters")
    op.drop_table("stt_dedup_leases")
    op.drop_index("idx_stt_cache_expires_at", table_name="stt_transcript_cache")
    op.drop_table("stt_transcript_cache")
    op.drop_index("uq_persona_single_default", table_name="persona_profiles")
    op.drop_table("persona_profiles")
