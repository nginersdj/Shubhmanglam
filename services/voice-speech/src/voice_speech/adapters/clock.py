"""System clock adapter providing UTC and Asia/Kolkata wall time plus monotonic."""

from __future__ import annotations

import time
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


class SystemClock:
    """Production Clock implementation."""

    def now_utc(self) -> datetime:
        return datetime.now(UTC)

    def today_ist(self) -> date:
        return datetime.now(IST).date()

    def monotonic(self) -> float:
        return time.monotonic()
