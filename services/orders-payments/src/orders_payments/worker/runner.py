"""In-process asyncio worker runner for orders-payments periodic loops."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress

from shared.logging import get_logger

from orders_payments.application.expiry_use_case import (
    ExpireCreditLotsUseCase,
    PruneHousekeepingUseCase,
)
from orders_payments.application.hold_use_case import ReleaseOrphanHoldsUseCase
from orders_payments.application.manual_claim_use_case import (
    ExpireStaleClaimsAndOrdersUseCase,
)
from orders_payments.application.outbox_use_case import DispatchOutboxBatchUseCase
from orders_payments.application.webhook_use_case import ProcessWebhookJobUseCase
from orders_payments.worker.tasks import (
    run_credit_lot_expiry_once,
    run_housekeeping_prune_once,
    run_orphan_hold_sweep_once,
    run_outbox_dispatch_once,
    run_stale_claims_and_orders_expiry_once,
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
        expire_stale_claims_and_orders: (
            ExpireStaleClaimsAndOrdersUseCase | None
        ) = None,
        expire_credit_lots: ExpireCreditLotsUseCase | None = None,
        prune_housekeeping: PruneHousekeepingUseCase | None = None,
        orphan_sweep_interval_sec: float = 30.0,
        outbox_poll_interval_sec: float = 5.0,
        webhook_retry_interval_sec: float = 5.0,
        claim_expiry_interval_sec: float = 300.0,
        lot_expiry_interval_sec: float = 86400.0,
        housekeeping_interval_sec: float = 86400.0,
    ) -> None:
        self._release_orphan_holds = release_orphan_holds
        self._dispatch_outbox = dispatch_outbox
        self._process_webhook_jobs = process_webhook_jobs
        self._expire_stale_claims_and_orders = expire_stale_claims_and_orders
        self._expire_credit_lots = expire_credit_lots
        self._prune_housekeeping = prune_housekeeping
        self._orphan_sweep_interval_sec = orphan_sweep_interval_sec
        self._outbox_poll_interval_sec = outbox_poll_interval_sec
        self._webhook_retry_interval_sec = webhook_retry_interval_sec
        self._claim_expiry_interval_sec = claim_expiry_interval_sec
        self._lot_expiry_interval_sec = lot_expiry_interval_sec
        self._housekeeping_interval_sec = housekeeping_interval_sec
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
        if self._expire_stale_claims_and_orders is not None:
            claim_expirer = self._expire_stale_claims_and_orders
            self._tasks.append(
                asyncio.create_task(
                    self._run_periodic(
                        "stale_claims_and_orders_expiry",
                        self._claim_expiry_interval_sec,
                        lambda: run_stale_claims_and_orders_expiry_once(claim_expirer),
                    ),
                    name="orders-stale-claims-expiry",
                )
            )
        if self._expire_credit_lots is not None:
            lot_expirer = self._expire_credit_lots
            self._tasks.append(
                asyncio.create_task(
                    self._run_periodic(
                        "credit_lot_expiry",
                        self._lot_expiry_interval_sec,
                        lambda: run_credit_lot_expiry_once(lot_expirer),
                    ),
                    name="orders-credit-lot-expiry",
                )
            )
        if self._prune_housekeeping is not None:
            pruner = self._prune_housekeeping
            self._tasks.append(
                asyncio.create_task(
                    self._run_periodic(
                        "housekeeping_prune",
                        self._housekeeping_interval_sec,
                        lambda: run_housekeeping_prune_once(pruner),
                    ),
                    name="orders-housekeeping-prune",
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
