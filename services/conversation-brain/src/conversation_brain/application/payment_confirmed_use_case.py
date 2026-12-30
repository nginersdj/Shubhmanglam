"""Use case for payment.confirmed callback."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id
from shared.logging import get_logger

from conversation_brain.domain.entities import DelayedFlowJob, OutboundNotification
from conversation_brain.domain.errors import UserNotFoundError
from conversation_brain.domain.state_machine import (
    DelayedJobStatus,
    OutboundNotificationStatus,
)
from conversation_brain.ports.clients import MessagingGatewayClient
from conversation_brain.ports.repositories import BrainUnitOfWork

logger = get_logger("conversation_brain.application.payment_confirmed")

_EVENT_TYPE = "payment.confirmed"


@dataclass(frozen=True)
class PaymentConfirmedCommand:
    event_id: str
    order_id: str
    user_id: str
    pack_id: str
    credits_granted: int
    new_available_balance: int
    verification_source: str
    amount_minor: int
    currency: str
    trace_id: str


class PaymentConfirmedUseCase:
    """Atomically records payment.confirmed, enqueues notice & delayed settle job."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], BrainUnitOfWork],
        gateway_client: MessagingGatewayClient,
        config_store: RuntimeConfigStore,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._gateway_client = gateway_client
        self._config_store = config_store
        self._clock = clock

    async def execute(self, command: PaymentConfirmedCommand) -> str:
        now = self._clock()
        settle_sec = int(await self._config_store.get("post_payment_settle_sec"))

        async with self._uow_factory() as uow:
            user = await uow.users.get_by_id(command.user_id)
            if user is None:
                raise UserNotFoundError(command.user_id)

            inserted = await uow.processed_events.record(command.event_id, _EVENT_TYPE)
            if not inserted:
                await uow.commit()
                logger.info(
                    "payment_confirmed_deduplicated",
                    trace_id=command.trace_id,
                    user_id=command.user_id,
                    status="deduplicated",
                )
                return "deduplicated"

            if user.is_opted_out:
                await uow.commit()
                logger.info(
                    "payment_confirmed_dropped_opted_out",
                    trace_id=command.trace_id,
                    user_id=command.user_id,
                    status="dropped_opted_out",
                )
                return "dropped_opted_out"

            await uow.outbound_notifications.enqueue(
                OutboundNotification(
                    id=generate_id("ntf_"),
                    user_id=command.user_id,
                    channel=user.channel,
                    channel_user_id=user.channel_user_id,
                    notification_type="payment_confirmed",
                    idempotency_key=f"msg:payconfirm:{command.order_id}:a1",
                    payload_json={
                        "order_id": command.order_id,
                        "credits_granted": command.credits_granted,
                        "new_available_balance": command.new_available_balance,
                    },
                    status=OutboundNotificationStatus.PENDING,
                    run_at=now,
                    created_at=now,
                )
            )
            await uow.delayed_jobs.create(
                DelayedFlowJob(
                    job_id=generate_id("djob_"),
                    user_id=command.user_id,
                    job_type="post_payment_settle",
                    payload_json={
                        "order_id": command.order_id,
                        "pack_id": command.pack_id,
                        "credits_granted": command.credits_granted,
                        "pre_payment_confirmed": False,
                    },
                    run_at=now + timedelta(seconds=settle_sec),
                    status=DelayedJobStatus.PENDING,
                    created_at=now,
                )
            )
            await uow.commit()

        logger.info(
            "payment_confirmed_scheduled",
            trace_id=command.trace_id,
            user_id=command.user_id,
            status="scheduled",
        )
        return "scheduled"
