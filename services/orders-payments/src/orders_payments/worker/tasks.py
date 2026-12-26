"""Thin periodic worker task wrappers calling application/ use cases."""

from __future__ import annotations

from shared.logging import get_logger

from orders_payments.application.dto import (
    DispatchOutboxBatchResult,
    ExpireCreditLotsResult,
    ExpireStaleClaimsAndOrdersResult,
    ProcessWebhookJobResult,
    PruneHousekeepingResult,
    ReleaseOrphanHoldsResult,
)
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


async def run_webhook_retry_once(
    use_case: ProcessWebhookJobUseCase,
) -> ProcessWebhookJobResult:
    result = await use_case.execute()
    if result.claimed_count > 0:
        get_logger("orders_payments.worker").info(
            "webhook_jobs_processed",
            service="orders-payments",
            claimed_count=result.claimed_count,
            completed_count=result.completed_count,
            retried_count=result.retried_count,
            needs_review_count=result.needs_review_count,
        )
    return result


async def run_stale_claims_and_orders_expiry_once(
    use_case: ExpireStaleClaimsAndOrdersUseCase,
) -> ExpireStaleClaimsAndOrdersResult:
    result = await use_case.execute()
    if result.expired_claims_count > 0 or result.expired_orders_count > 0:
        get_logger("orders_payments.worker").info(
            "stale_claims_and_orders_expired",
            service="orders-payments",
            expired_claims_count=result.expired_claims_count,
            expired_orders_count=result.expired_orders_count,
        )
    return result


async def run_credit_lot_expiry_once(
    use_case: ExpireCreditLotsUseCase,
) -> ExpireCreditLotsResult:
    result = await use_case.execute()
    if result.expired_lots_count > 0:
        get_logger("orders_payments.worker").info(
            "credit_lots_expired",
            service="orders-payments",
            expired_lots_count=result.expired_lots_count,
            expired_credits_total=result.expired_credits_total,
            affected_users_count=result.affected_users_count,
        )
    return result


async def run_housekeeping_prune_once(
    use_case: PruneHousekeepingUseCase,
) -> PruneHousekeepingResult:
    result = await use_case.execute()
    if (
        result.idempotency_pruned > 0
        or result.webhook_jobs_pruned > 0
        or result.outbox_pruned > 0
    ):
        get_logger("orders_payments.worker").info(
            "housekeeping_pruned",
            service="orders-payments",
            idempotency_pruned=result.idempotency_pruned,
            webhook_jobs_pruned=result.webhook_jobs_pruned,
            outbox_pruned=result.outbox_pruned,
        )
    return result
