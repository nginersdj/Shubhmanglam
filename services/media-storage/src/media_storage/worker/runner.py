"""In-process async background worker runner for media-storage (D-015)."""

from __future__ import annotations

import asyncio
import contextlib
import time

from shared.logging import get_logger

from media_storage.application.cleanup_expired_use_case import CleanupExpiredUseCase
from media_storage.worker.tasks import (
    run_scheduled_cleanup_task,
    run_temp_link_hygiene_task,
)

_logger = get_logger("media_storage.worker")


class CleanupWorkerRunner:
    """Runs daily cleanup polling and periodic expired-link hygiene in lifespan."""

    def __init__(
        self,
        *,
        use_case: CleanupExpiredUseCase,
        cleanup_poll_seconds: float = 60.0,
        link_hygiene_interval_seconds: float = 900.0,
    ) -> None:
        self._use_case = use_case
        self._cleanup_poll_seconds = cleanup_poll_seconds
        self._link_hygiene_interval_seconds = link_hygiene_interval_seconds
        self._task: asyncio.Task[None] | None = None

    async def run_forever(self) -> None:
        """Poll scheduled cleanup and link hygiene until cancelled."""
        next_cleanup = time.monotonic()
        next_hygiene = time.monotonic()

        while True:
            now_mono = time.monotonic()
            if now_mono >= next_cleanup:
                await run_scheduled_cleanup_task(self._use_case)
                next_cleanup = time.monotonic() + self._cleanup_poll_seconds

            now_mono = time.monotonic()
            if now_mono >= next_hygiene:
                await run_temp_link_hygiene_task(self._use_case)
                next_hygiene = time.monotonic() + self._link_hygiene_interval_seconds

            sleep_for = max(
                0.0,
                min(next_cleanup, next_hygiene) - time.monotonic(),
            )
            await asyncio.sleep(sleep_for)

    async def start(self) -> asyncio.Task[None]:
        """Start the background asyncio task."""
        if self._task is None or self._task.done():
            _logger.info(
                "cleanup_worker_starting",
                cleanup_poll_seconds=self._cleanup_poll_seconds,
                link_hygiene_interval_seconds=self._link_hygiene_interval_seconds,
            )
            self._task = asyncio.create_task(
                self.run_forever(),
                name="media-storage-cleanup-worker",
            )
        return self._task

    async def stop(self) -> None:
        """Cancel and await the background asyncio task cleanly."""
        if self._task is not None:
            task = self._task
            self._task = None
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            _logger.info("cleanup_worker_stopped")
