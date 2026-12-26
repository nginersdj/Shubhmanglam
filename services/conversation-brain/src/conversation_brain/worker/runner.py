"""In-process async worker loops for turn queue, outbox, and 30m crisis check-in."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable

from shared.logging import get_logger

from conversation_brain.application.crisis_checkin_use_case import CrisisCheckInUseCase
from conversation_brain.application.delayed_flow_use_case import DelayedFlowUseCase
from conversation_brain.application.hold_settlement_outbox_use_case import (
    HoldSettlementOutboxUseCase,
)
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.worker.tasks import (
    run_crisis_checkin_tick,
    run_delayed_flow_tick,
    run_outbox_tick,
    run_turn_queue_tick,
)

logger = get_logger("conversation_brain.worker.runner")


class BrainWorkerRunner:
    """Manages periodic background loops with graceful shutdown."""

    def __init__(
        self,
        *,
        process_turn_use_case: ProcessTurnUseCase,
        outbox_use_case: HoldSettlementOutboxUseCase,
        crisis_checkin_use_case: CrisisCheckInUseCase,
        delayed_flow_use_case: DelayedFlowUseCase | None = None,
        turn_poll_interval_sec: float = 1.0,
        outbox_poll_interval_sec: float = 5.0,
        checkin_poll_interval_sec: float = 30.0,
        delayed_flow_poll_interval_sec: float = 15.0,
    ) -> None:
        self._process_turn_use_case = process_turn_use_case
        self._outbox_use_case = outbox_use_case
        self._crisis_checkin_use_case = crisis_checkin_use_case
        self._delayed_flow_use_case = delayed_flow_use_case
        self._turn_poll_interval_sec = turn_poll_interval_sec
        self._outbox_poll_interval_sec = outbox_poll_interval_sec
        self._checkin_poll_interval_sec = checkin_poll_interval_sec
        self._delayed_flow_poll_interval_sec = delayed_flow_poll_interval_sec
        self._stop_event = asyncio.Event()
        self._tasks: list[asyncio.Task[None]] = []

    def start(self) -> None:
        if self._tasks:
            return
        self._stop_event.clear()
        self._tasks = [
            asyncio.create_task(
                self._loop(
                    "turn_queue",
                    self._turn_poll_interval_sec,
                    self._tick_turn_queue,
                ),
                name="brain-turn-queue-worker",
            ),
            asyncio.create_task(
                self._loop(
                    "hold_settlement_outbox",
                    self._outbox_poll_interval_sec,
                    self._tick_outbox,
                ),
                name="brain-outbox-worker",
            ),
            asyncio.create_task(
                self._loop(
                    "crisis_checkin",
                    self._checkin_poll_interval_sec,
                    self._tick_checkin,
                ),
                name="brain-crisis-checkin-worker",
            ),
        ]
        if self._delayed_flow_use_case is not None:
            self._tasks.append(
                asyncio.create_task(
                    self._loop(
                        "delayed_flow",
                        self._delayed_flow_poll_interval_sec,
                        self._tick_delayed_flow,
                    ),
                    name="brain-delayed-flow-worker",
                )
            )

    async def stop(self) -> None:
        self._stop_event.set()
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks.clear()

    async def _tick_turn_queue(self) -> None:
        await run_turn_queue_tick(self._process_turn_use_case)

    async def _tick_outbox(self) -> None:
        await run_outbox_tick(self._outbox_use_case)

    async def _tick_checkin(self) -> None:
        await run_crisis_checkin_tick(self._crisis_checkin_use_case)

    async def _tick_delayed_flow(self) -> None:
        if self._delayed_flow_use_case is not None:
            await run_delayed_flow_tick(self._delayed_flow_use_case)

    async def _loop(
        self,
        name: str,
        interval_sec: float,
        tick_fn: Callable[[], Awaitable[None]],
    ) -> None:
        while not self._stop_event.is_set():
            try:
                await tick_fn()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "worker_tick_error",
                    worker=name,
                    error_type=type(exc).__name__,
                )
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(
                    self._stop_event.wait(),
                    timeout=interval_sec,
                )
