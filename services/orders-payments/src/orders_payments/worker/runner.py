"""In-process asyncio worker runner for orders-payments periodic loops."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress

from shared.logging import get_logger

from orders_payments.application.hold_use_case import ReleaseOrphanHoldsUseCase
from orders_payments.application.outbox_use_case import DispatchOutboxBatchUseCase
from orders_payments.application.webhook_use_case import ProcessWebhookJobUseCase
from orders_payments.worker.tasks import (
    run_orphan_hold_sweep_once,
    run_outbox_dispatch_once,
    run_webhook_retry_once,
)


class OrdersWorkerRunner:
    """Manages periodic background loops on FastAPI lifespan."""

    def __init__(
        self,
        *,
        release_orphan_holds: ReleaseOrphanHoldsUseCase,
        dispatch_outbox: DispatchOutboxBatchUseCase,
        process_webhook_jobs: ProcessWebhookJobUseCase | None = None,
        orphan_sweep_interval_sec: float = 30.0,
        outbox_poll_interval_sec: float = 5.0,
        webhook_retry_interval_sec: float = 5.0,
    ) -> None:
        self._release_orphan_holds = release_orphan_holds
        self._dispatch_outbox = dispatch_outbox
        self._process_webhook_jobs = process_webhook_jobs
        self._orphan_sweep_interval_sec = orphan_sweep_interval_sec
        self._outbox_poll_interval_sec = outbox_poll_interval_sec
        self._webhook_retry_interval_sec = webhook_retry_interval_sec
        self._tasks: list[asyncio.Task[None]] = []
        self._stop_event = asyncio.Event()

    def start(self) -> None:
        if self._tasks:
            return
        self._stop_event.clear()
        self._tasks = [
            asyncio.create_task(
                self._run_periodic(
                    "orphan_hold_sweep",
                    self._orphan_sweep_interval_sec,
                    lambda: run_orphan_hold_sweep_once(self._release_orphan_holds),
                ),
                name="orders-orphan-hold-sweep",
            ),
            asyncio.create_task(
                self._run_periodic(
                    "outbox_dispatch",
                    self._outbox_poll_interval_sec,
                    lambda: run_outbox_dispatch_once(self._dispatch_outbox),
                ),
                name="orders-outbox-dispatch",
            ),
        ]
        if self._process_webhook_jobs is not None:
            processor = self._process_webhook_jobs
            self._tasks.append(
                asyncio.create_task(
                    self._run_periodic(
                        "webhook_retry",
                        self._webhook_retry_interval_sec,
                        lambda: run_webhook_retry_once(processor),
                    ),
                    name="orders-webhook-retry",
                )
            )

    async def stop(self) -> None:
        if not self._tasks:
            return
        self._stop_event.set()
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with suppress(asyncio.CancelledError):
                await task
        self._tasks.clear()

    async def _run_periodic(
        self,
        job_name: str,
        interval_sec: float,
        fn: Callable[[], Awaitable[object]],
    ) -> None:
        logger = get_logger("orders_payments.worker")
        while not self._stop_event.is_set():
            try:
                await fn()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception(
                    "orders_worker_loop_error",
                    service="orders-payments",
                    job=job_name,
                    error_type=type(exc).__name__,
                )
            with suppress(TimeoutError):
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval_sec)
