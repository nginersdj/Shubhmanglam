"""In-process async scheduler loop for daily 00:05 IST transit cache warm."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from shared.logging import get_logger

from astrology_kundli.application.refresh_daily_transits_use_case import (
    RefreshDailyTransitsUseCase,
)
from astrology_kundli.domain.validation import IST
from astrology_kundli.worker.tasks import run_daily_transit_refresh

logger = get_logger("astrology_kundli.worker")

SCHEDULE_HOUR_IST = 0
SCHEDULE_MINUTE_IST = 5


def seconds_until_next_run(now_ist: datetime | None = None) -> float:
    """Return positive seconds until the next 00:05 IST trigger."""
    current = now_ist if now_ist is not None else datetime.now(IST)
    target = current.replace(
        hour=SCHEDULE_HOUR_IST,
        minute=SCHEDULE_MINUTE_IST,
        second=0,
        microsecond=0,
    )
    if target <= current:
        target = target + timedelta(days=1)
    return max(1.0, (target - current).total_seconds())


async def daily_transit_worker_loop(
    use_case: RefreshDailyTransitsUseCase,
) -> None:
    """Sleep until 00:05 IST daily, refresh transit cache, and prune > 365 days."""
    logger.info("daily_transit_worker_started", schedule_ist="00:05")
    try:
        while True:
            wait_seconds = seconds_until_next_run()
            await asyncio.sleep(wait_seconds)
            await run_daily_transit_refresh(use_case, prune_old=True)
    except asyncio.CancelledError:
        logger.info("daily_transit_worker_stopped")
        raise
