"""Background asyncio worker loop for messaging-gateway."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress

from shared.logging import get_logger

from messaging_gateway.application.dispatch_outbox_use_case import (
    DispatchOutboxUseCase,
)
from messaging_gateway.application.fetch_voice_media_use_case import (
    FetchVoiceMediaUseCase,
)
from messaging_gateway.application.flush_burst_use_case import (
    FlushBurstUseCase,
)
from messaging_gateway.worker.tasks import (
    run_dispatch_outbox,
    run_fetch_pending_voice,
    run_flush_due_bursts,
    run_sweep_stuck_voice,
)

logger = get_logger("messaging_gateway.worker")


class GatewayWorkerRunner:
    """Runs polling loops for pending voice, burst flush, outbox, and stuck sweep."""

    def __init__(
        self,
        *,
        fetch_voice_media: FetchVoiceMediaUseCase,
        flush_burst: FlushBurstUseCase,
        dispatch_outbox: DispatchOutboxUseCase,
        voice_poll_sec: float = 1.0,
        burst_poll_sec: float = 1.0,
        outbox_poll_sec: float = 2.0,
        stuck_sweep_sec: float = 15.0,
    ) -> None:
        self._fetch_voice_media = fetch_voice_media
        self._flush_burst = flush_burst
        self._dispatch_outbox = dispatch_outbox
        self._voice_poll_sec = voice_poll_sec
        self._burst_poll_sec = burst_poll_sec
        self._outbox_poll_sec = outbox_poll_sec
        self._stuck_sweep_sec = stuck_sweep_sec
        self._stop_event = asyncio.Event()
        self._tasks: list[asyncio.Task[None]] = []

    async def _poll_loop(
        self,
        name: str,
        interval_sec: float,
        fn: Callable[[], Awaitable[int]],
    ) -> None:
        while not self._stop_event.is_set():
            try:
                await fn()
            except Exception as exc:
                logger.exception(
                    "worker_loop_error",
                    loop=name,
                    error_type=type(exc).__name__,
                )
            with suppress(TimeoutError):
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval_sec)

    async def start(self) -> None:
        if self._tasks:
            return
        self._stop_event.clear()
        self._tasks = [
            asyncio.create_task(
                self._poll_loop(
                    "fetch_pending_voice",
                    self._voice_poll_sec,
                    lambda: run_fetch_pending_voice(self._fetch_voice_media),
                ),
                name="gw-fetch-pending-voice",
            ),
            asyncio.create_task(
                self._poll_loop(
                    "flush_due_bursts",
                    self._burst_poll_sec,
                    lambda: run_flush_due_bursts(self._flush_burst),
                ),
                name="gw-flush-due-bursts",
            ),
            asyncio.create_task(
                self._poll_loop(
                    "dispatch_outbox",
                    self._outbox_poll_sec,
                    lambda: run_dispatch_outbox(self._dispatch_outbox),
                ),
                name="gw-dispatch-outbox",
            ),
            asyncio.create_task(
                self._poll_loop(
                    "sweep_stuck_voice",
                    self._stuck_sweep_sec,
                    lambda: run_sweep_stuck_voice(self._flush_burst),
                ),
                name="gw-sweep-stuck-voice",
            ),
        ]

    async def stop(self) -> None:
        self._stop_event.set()
        for task in self._tasks:
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
