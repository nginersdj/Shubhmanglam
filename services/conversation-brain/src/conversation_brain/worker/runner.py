"""Async worker pools for turns, outbox, notifications, crisis & delayed jobs."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from types import TracebackType
from typing import Any

from shared.logging import get_logger

from conversation_brain.application.crisis_checkin_use_case import CrisisCheckInUseCase
from conversation_brain.application.delayed_flow_use_case import DelayedFlowUseCase
from conversation_brain.application.hold_settlement_outbox_use_case import (
    HoldSettlementOutboxUseCase,
)
from conversation_brain.application.outbound_notification_use_case import (
    OutboundNotificationUseCase,
)
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.worker.tasks import (
    run_crisis_checkin_tick,
    run_delayed_flow_tick,
    run_outbound_notification_tick,
    run_outbox_tick,
)

logger = get_logger("conversation_brain.worker.runner")

_MAX_TURN_IDLE_BACKOFF_SEC = 1.0


class ReadingBulkhead:
    """Bounded semaphore isolating heavy readings from fast turn traffic."""

    def __init__(self, max_concurrency: int = 5) -> None:
        self._max_concurrency = max(1, max_concurrency)
        self._semaphore = asyncio.Semaphore(self._max_concurrency)

    @property
    def max_concurrency(self) -> int:
        return self._max_concurrency

    async def __aenter__(self) -> ReadingBulkhead:
        await self._semaphore.acquire()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._semaphore.release()


class BrainWorkerRunner:
    """Manages bounded concurrent turn pool and periodic background loops."""

    def __init__(
        self,
        *,
        process_turn_use_case: ProcessTurnUseCase,
        outbox_use_case: HoldSettlementOutboxUseCase,
        crisis_checkin_use_case: CrisisCheckInUseCase,
        delayed_flow_use_case: DelayedFlowUseCase | None = None,
        outbound_notification_use_case: OutboundNotificationUseCase | None = None,
        turn_worker_concurrency: int = 20,
        reading_concurrency: int = 5,
        shutdown_drain_sec: float = 30.0,
        turn_poll_interval_sec: float = 0.1,
        outbox_poll_interval_sec: float = 5.0,
        checkin_poll_interval_sec: float = 30.0,
        delayed_flow_poll_interval_sec: float = 15.0,
        outbound_notification_poll_interval_sec: float = 2.0,
    ) -> None:
        self._process_turn_use_case = process_turn_use_case
        self._outbox_use_case = outbox_use_case
        self._crisis_checkin_use_case = crisis_checkin_use_case
        self._delayed_flow_use_case = delayed_flow_use_case
        self._outbound_notification_use_case = outbound_notification_use_case
        self._turn_worker_concurrency = max(1, turn_worker_concurrency)
        self._reading_bulkhead = ReadingBulkhead(reading_concurrency)
        self._shutdown_drain_sec = max(0.0, shutdown_drain_sec)
        self._turn_poll_interval_sec = min(
            max(0.01, turn_poll_interval_sec), _MAX_TURN_IDLE_BACKOFF_SEC
        )
        self._outbox_poll_interval_sec = outbox_poll_interval_sec
        self._checkin_poll_interval_sec = checkin_poll_interval_sec
        self._delayed_flow_poll_interval_sec = delayed_flow_poll_interval_sec
        self._outbound_notification_poll_interval_sec = (
            outbound_notification_poll_interval_sec
        )
        self._idle_backoff_sec = self._turn_poll_interval_sec
        self._stop_event = asyncio.Event()
        self._tasks: list[asyncio.Task[None]] = []
        self._active_turns: dict[asyncio.Task[None], str] = {}
        self._turn_semaphore = asyncio.Semaphore(self._turn_worker_concurrency)

    @property
    def reading_bulkhead(self) -> ReadingBulkhead:
        return self._reading_bulkhead

    def start(self) -> None:
        if self._tasks:
            return
        self._stop_event.clear()
        self._idle_backoff_sec = self._turn_poll_interval_sec
        self._tasks = [
            asyncio.create_task(
                self._turn_pool_loop(),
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
        if self._outbound_notification_use_case is not None:
            self._tasks.append(
                asyncio.create_task(
                    self._loop(
                        "outbound_notifications",
                        self._outbound_notification_poll_interval_sec,
                        self._tick_outbound_notifications,
                    ),
                    name="brain-outbound-notifications-worker",
                )
            )

    async def stop(self) -> None:
        self._stop_event.set()
        if self._tasks:
            loop_grace_sec = min(2.0, self._shutdown_drain_sec)
            _, still_running = await asyncio.wait(
                self._tasks,
                timeout=loop_grace_sec,
            )
            for task in still_running:
                task.cancel()
            for task in self._tasks:
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            self._tasks.clear()

        if self._active_turns:
            pending_tasks = list(self._active_turns.keys())
            _, still_pending = await asyncio.wait(
                pending_tasks,
                timeout=self._shutdown_drain_sec,
            )
            release_fn = getattr(self._process_turn_use_case, "release_lease", None)
            for task in still_pending:
                turn_id = self._active_turns.get(task)
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
                if turn_id is not None and callable(release_fn):
                    try:
                        await release_fn(turn_id)
                    except Exception as exc:
                        logger.warning(
                            "worker_lease_release_error",
                            turn_id=turn_id,
                            error_type=type(exc).__name__,
                        )
            self._active_turns.clear()

    async def _run_claimed_turn(self, item: Any, turn_id: str | None) -> None:
        try:
            await self._process_turn_use_case.process_claimed(item)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(
                "worker_turn_error",
                turn_id=turn_id,
                error_type=type(exc).__name__,
            )
        finally:
            self._turn_semaphore.release()
            current = asyncio.current_task()
            if current is not None:
                self._active_turns.pop(current, None)

    async def _turn_pool_loop(self) -> None:
        claim_fn: Callable[[], Awaitable[Any]] | None = getattr(
            self._process_turn_use_case, "claim_next_due", None
        )
        process_fn: Callable[[Any], Awaitable[Any]] | None = getattr(
            self._process_turn_use_case, "process_claimed", None
        )
        use_split_api = claim_fn is not None and process_fn is not None

        while not self._stop_event.is_set():
            did_work = False
            try:
                if use_split_api and claim_fn is not None:
                    await self._turn_semaphore.acquire()
                    transferred = False
                    try:
                        if self._stop_event.is_set():
                            break
                        item = await claim_fn()
                        if item is not None:
                            did_work = True
                            turn_id = getattr(item, "turn_id", None)
                            task = asyncio.create_task(
                                self._run_claimed_turn(item, turn_id),
                                name=f"brain-turn-{turn_id or 'item'}",
                            )
                            transferred = True
                            if turn_id is not None:
                                self._active_turns[task] = str(turn_id)
                    finally:
                        if not transferred:
                            self._turn_semaphore.release()
                else:
                    result = await self._process_turn_use_case.claim_and_process_next()
                    did_work = result is not None
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "worker_tick_error",
                    worker="turn_queue",
                    error_type=type(exc).__name__,
                )

            if did_work:
                self._idle_backoff_sec = self._turn_poll_interval_sec
                await asyncio.sleep(0)
            else:
                sleep_for = self._idle_backoff_sec
                self._idle_backoff_sec = min(
                    _MAX_TURN_IDLE_BACKOFF_SEC,
                    self._idle_backoff_sec * 2.0,
                )
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(
                        self._stop_event.wait(),
                        timeout=sleep_for,
                    )

    async def _tick_outbox(self) -> None:
        await run_outbox_tick(self._outbox_use_case)

    async def _tick_checkin(self) -> None:
        await run_crisis_checkin_tick(self._crisis_checkin_use_case)

    async def _tick_delayed_flow(self) -> None:
        if self._delayed_flow_use_case is not None:
            await run_delayed_flow_tick(self._delayed_flow_use_case)

    async def _tick_outbound_notifications(self) -> None:
        if self._outbound_notification_use_case is not None:
            await run_outbound_notification_tick(self._outbound_notification_use_case)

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
