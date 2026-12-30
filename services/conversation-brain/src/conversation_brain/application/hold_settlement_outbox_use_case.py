"""HoldSettlementOutboxUseCase: retries hold commits/releases with dead-lettering."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.logging import get_logger

from conversation_brain.application.dto import OutboxBatchResult
from conversation_brain.domain.entities import HoldSettlementOutboxItem
from conversation_brain.domain.errors import OrdersPermanentError, OrdersTransientError
from conversation_brain.domain.state_machine import (
    OutboxAction,
    OutboxStatus,
    compute_backoff_seconds,
)
from conversation_brain.ports.clients import OrdersClient
from conversation_brain.ports.repositories import BrainUnitOfWork

MAX_OUTBOX_ATTEMPTS = 20
BASE_BACKOFF_SECONDS = 5
MAX_BACKOFF_SECONDS = 300
_OUTBOX_LEASE_SECONDS = 60

logger = get_logger("conversation_brain.application.hold_settlement_outbox")


class HoldSettlementOutboxUseCase:
    """Processes pending hold_settlement_outbox rows with backoff & dead-lettering."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], BrainUnitOfWork],
        orders_client: OrdersClient,
        alert_sink: AlertSink,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._orders_client = orders_client
        self._alert_sink = alert_sink
        self._clock = clock

    async def process_due_items(self, *, limit: int = 20) -> OutboxBatchResult:
        now = self._clock()
        async with self._uow_factory() as uow:
            items = await uow.hold_settlement_outbox.claim_due_items(
                now=now,
                lease_seconds=_OUTBOX_LEASE_SECONDS,
                limit=limit,
            )
            await uow.commit()

        if not items:
            return OutboxBatchResult(
                processed=0,
                delivered=0,
                retried=0,
                dead_lettered=0,
            )

        delivered = 0
        retried = 0
        dead_lettered = 0

        for item in items:
            item.attempts += 1
            try:
                if item.action is OutboxAction.RELEASE:
                    await self._orders_client.release_hold(
                        hold_id=item.hold_id,
                        idempotency_key=item.idempotency_key,
                        reason=item.reason,
                    )
                else:
                    await self._orders_client.commit_hold(
                        hold_id=item.hold_id,
                        idempotency_key=item.idempotency_key,
                    )
            except OrdersPermanentError as exc:
                await self._dead_letter(
                    item,
                    last_error=str(exc),
                    message=(
                        f"Hold {item.action.value} permanently failed "
                        f"(HTTP {exc.http_status})"
                    ),
                    http_status=exc.http_status,
                )
                dead_lettered += 1
                continue
            except (OrdersTransientError, Exception) as exc:
                if item.attempts >= MAX_OUTBOX_ATTEMPTS:
                    await self._dead_letter(
                        item,
                        last_error=str(exc),
                        message=(
                            f"Hold {item.action.value} exhausted "
                            f"{MAX_OUTBOX_ATTEMPTS} retry attempts"
                        ),
                    )
                    dead_lettered += 1
                else:
                    delay_seconds = compute_backoff_seconds(
                        item.attempts,
                        base_seconds=BASE_BACKOFF_SECONDS,
                        max_seconds=MAX_BACKOFF_SECONDS,
                    )
                    item.status = OutboxStatus.PENDING
                    item.locked_until = None
                    item.last_error = str(exc)
                    item.run_at = now + timedelta(seconds=delay_seconds)
                    async with self._uow_factory() as uow:
                        await uow.hold_settlement_outbox.save(item)
                        await uow.commit()
                    retried += 1
                continue

            item.status = OutboxStatus.DELIVERED
            item.locked_until = None
            item.last_error = None
            async with self._uow_factory() as uow:
                await uow.hold_settlement_outbox.save(item)
                await uow.commit()
            delivered += 1

        logger.info(
            "hold_settlement_outbox_batch",
            processed=len(items),
            delivered=delivered,
            retried=retried,
            dead_lettered=dead_lettered,
        )
        return OutboxBatchResult(
            processed=len(items),
            delivered=delivered,
            retried=retried,
            dead_lettered=dead_lettered,
        )

    async def _dead_letter(
        self,
        item: HoldSettlementOutboxItem,
        *,
        last_error: str,
        message: str,
        http_status: int | None = None,
    ) -> None:
        item.status = OutboxStatus.DEAD_LETTER
        item.locked_until = None
        item.last_error = last_error
        async with self._uow_factory() as uow:
            await uow.hold_settlement_outbox.save(item)
            await uow.commit()

        context: dict[str, Any] = {
            "outbox_id": item.id,
            "hold_id": item.hold_id,
            "action": item.action.value,
            "attempts": item.attempts,
        }
        if http_status is not None:
            context["http_status"] = http_status

        await self._alert_sink.emit(
            AlertPayload(
                service="conversation-brain",
                severity="critical",
                category="hold_settlement_dead_letter",
                message=message,
                context=context,
            )
        )
