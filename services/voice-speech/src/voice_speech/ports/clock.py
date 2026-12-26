"""Clock protocol for deterministic UTC and Asia/Kolkata time."""

from __future__ import annotations

from datetime import date, datetime
from typing import Protocol


class Clock(Protocol):
    """Wall-clock and monotonic time provider."""

    def now_utc(self) -> datetime: ...

    def today_ist(self) -> date: ...

    def monotonic(self) -> float: ...
