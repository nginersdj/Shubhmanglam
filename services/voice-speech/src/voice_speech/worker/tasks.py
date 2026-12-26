"""Daily retention cleanup task for db_voice (02:30 IST)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from shared.logging import get_logger
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from voice_speech.adapters.db.models import (
    DailyVoiceCounterModel,
    SttTranscriptCacheModel,
    VoiceUsageLogModel,
)

_LOG = get_logger("voice_speech.worker.tasks")

_USAGE_LOG_RETENTION_DAYS = 90
_DAILY_COUNTER_RETENTION_DAYS = 365


async def run_daily_cleanup(
    engine: AsyncEngine,
    *,
    now: datetime | None = None,
) -> dict[str, int]:
    """Delete expired STT cache rows, >90d usage logs, and >365d daily counters."""
    ref_now = now if now is not None else datetime.now(UTC)
    usage_cutoff = ref_now - timedelta(days=_USAGE_LOG_RETENTION_DAYS)
    counter_cutoff = (ref_now - timedelta(days=_DAILY_COUNTER_RETENTION_DAYS)).date()

    async with engine.begin() as conn:
        cache_res = await conn.execute(
            delete(SttTranscriptCacheModel).where(
                SttTranscriptCacheModel.expires_at <= ref_now
            )
        )
        logs_res = await conn.execute(
            delete(VoiceUsageLogModel).where(
                VoiceUsageLogModel.created_at < usage_cutoff
            )
        )
        counters_res = await conn.execute(
            delete(DailyVoiceCounterModel).where(
                DailyVoiceCounterModel.ist_date < counter_cutoff
            )
        )

    counts = {
        "stt_cache_deleted": int(cache_res.rowcount or 0),
        "usage_logs_deleted": int(logs_res.rowcount or 0),
        "daily_counters_deleted": int(counters_res.rowcount or 0),
    }
    _LOG.info("voice_daily_cleanup_completed", **counts)
    return counts
