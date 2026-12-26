"""Thin periodic worker task wrappers calling application/ use cases."""

from __future__ import annotations

from shared.logging import get_logger

from orders_payments.application.dto import (
    DispatchOutboxBatchResult,
    ReleaseOrphanHoldsResult,
)
from orders_payments.application.hold_use_case import ReleaseOrphanHoldsUseCase
from orders_payments.application.outbox_use_case import DispatchOutboxBatchUseCase


async def run_orphan_hold_sweep_once(
    use_case: ReleaseOrphanHoldsUseCase,
) -> ReleaseOrphanHoldsResult:
    result = await use_case.execute()
    if result.released_count > 0:
        get_logger("orders_payments.worker").info(
            "orphan_holds_released",
            service="orders-payments",
            released_count=result.released_count,
            released_hold_ids=result.released_hold_ids,
        )
    return result


async def run_outbox_dispatch_once(
    use_case: DispatchOutboxBatchUseCase,
) -> DispatchOutboxBatchResult:
    result = await use_case.execute()
    if result.claimed_count > 0:
        get_logger("orders_payments.worker").info(
            "outbox_batch_dispatched",
            service="orders-payments",
            claimed_count=result.claimed_count,
            delivered_count=result.delivered_count,
            retried_count=result.retried_count,
            failed_permanent_count=result.failed_permanent_count,
        )
    return result
