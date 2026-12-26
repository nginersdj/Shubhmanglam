"""Background worker task for daily slow-planet transit cache warm & pruning."""

from __future__ import annotations

from datetime import datetime

from shared.logging import get_logger

from astrology_kundli.application.refresh_daily_transits_use_case import (
    RefreshDailyTransitsUseCase,
)
from astrology_kundli.domain.validation import IST

logger = get_logger("astrology_kundli.worker")


async def run_daily_transit_refresh(
    use_case: RefreshDailyTransitsUseCase,
    *,
    prune_old: bool = True,
) -> None:
    """Refresh today's IST transit cache and optionally prune rows > 365 days."""
    today_ist = datetime.now(IST).date()
    try:
        await use_case.execute(today_ist, prune_old=prune_old)
        logger.info(
            "daily_transit_refresh_completed",
            transit_date_ist=today_ist.isoformat(),
            prune_old=prune_old,
        )
    except Exception as exc:
        logger.warning(
            "daily_transit_refresh_failed",
            transit_date_ist=today_ist.isoformat(),
            error_type=type(exc).__name__,
        )
