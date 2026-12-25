"""Async background worker loop for periodic expired cache cleanup (every 15m)."""

from __future__ import annotations

import asyncio
import contextlib

from llm_service.application.cache_cleanup_use_case import CacheCleanupUseCase
from llm_service.worker.tasks import run_cache_cleanup_once

DEFAULT_CLEANUP_INTERVAL_SECONDS = 900.0


class CacheCleanupWorker:
    """Runs CacheCleanupUseCase every 15 minutes until stopped."""

    def __init__(
        self,
        use_case: CacheCleanupUseCase,
        *,
        interval_seconds: float = DEFAULT_CLEANUP_INTERVAL_SECONDS,
    ) -> None:
        self._use_case = use_case
        self._interval_seconds = interval_seconds
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        """Start the periodic background cleanup loop."""
        if self._task is not None and not self._task.done():
            return
        self._task = asyncio.create_task(self._loop(), name="llm-cache-cleanup")

    async def stop(self) -> None:
        """Cancel and await the background cleanup loop cleanly."""
        if self._task is None:
            return
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._task
        self._task = None

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(self._interval_seconds)
            await run_cache_cleanup_once(self._use_case)
