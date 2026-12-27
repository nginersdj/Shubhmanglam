"""PruneRecordsUseCase — idempotent daily 03:00 IST retention cleanup."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from shared.logging import get_logger

from messaging_gateway.ports.repositories import GatewayUnitOfWork

logger = get_logger("messaging_gateway.pruning")


class PruneRecordsUseCase:
    """Deletes expired historical rows while keeping active buffers/outbox intact."""

    def __init__(
        self,
        uow_factory: Callable[[], GatewayUnitOfWork],
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock or (lambda: datetime.now(UTC))

    async def execute(self, *, now: datetime | None = None) -> dict[str, int]:
        ref = now or self._clock()
        async with self._uow_factory() as uow:
            dedup_deleted = await uow.dedup.prune_older_than(ref - timedelta(days=7))
            bursts_deleted = await uow.bursts.prune_older_than(ref - timedelta(days=30))
            outbox_deleted = await uow.outbox.prune_older_than(ref - timedelta(days=30))
            outbound_deleted = await uow.outbound.prune_older_than(
                ref - timedelta(days=90)
            )
            await uow.commit()

        counts = {
            "inbound_dedup_records": dedup_deleted,
            "burst_buffers": bursts_deleted,
            "callback_outbox": outbox_deleted,
            "outbound_messages": outbound_deleted,
        }
        logger.info("daily_retention_prune_completed", **counts)
        return counts
