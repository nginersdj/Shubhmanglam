"""Asyncio background scheduler for voice-speech daily 02:30 IST cleanup."""

from __future__ import annotations

import asyncio
import contextlib
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from shared.logging import get_logger
from sqlalchemy.ext.asyncio import AsyncEngine

from voice_speech.worker.tasks import run_daily_cleanup

_LOG = get_logger("voice_speech.worker.runner")
_IST = ZoneInfo("Asia/Kolkata")
_CLEANUP_HOUR = 2
_CLEANUP_MINUTE = 30


def seconds_until_next_cleanup(now: datetime | None = None) -> float:
    """Return seconds from ``now`` until the next 02:30 Asia/Kolkata occurrence."""
    ref = (now if now is not None else datetime.now(_IST)).astimezone(_IST)
    target = ref.replace(
        hour=_CLEANUP_HOUR, minute=_CLEANUP_MINUTE, second=0, microsecond=0
    )
    if target <= ref:
        target = target + timedelta(days=1)
    return max(1.0, (target - ref).total_seconds())


async def _cleanup_loop(engine: AsyncEngine, stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        wait_sec = seconds_until_next_cleanup()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop_event.wait(), timeout=wait_sec)
            return
        try:
            await run_daily_cleanup(engine)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _LOG.warning(
                "voice_daily_cleanup_failed",
                error_type=type(exc).__name__,
            )


class DailyCleanupRunner:
    """Manages lifecycle of the daily 02:30 IST cleanup background task."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop_event.clear()
            self._task = asyncio.create_task(
                _cleanup_loop(self._engine, self._stop_event)
            )

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
