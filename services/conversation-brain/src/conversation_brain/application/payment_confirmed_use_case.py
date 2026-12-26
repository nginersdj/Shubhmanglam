"""Use case for payment.confirmed callback."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id
from shared.logging import get_logger

from conversation_brain.domain.entities import DelayedFlowJob
from conversation_brain.domain.errors import UserNotFoundError
from conversation_brain.domain.state_machine import DelayedJobStatus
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
    """Handles payment.confirmed callbacks and schedules post_payment_settle jobs."""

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

            if await uow.processed_events.exists(command.event_id):
                logger.info(
                    "payment_confirmed_deduplicated",
                    trace_id=command.trace_id,
                    user_id=command.user_id,
                    status="deduplicated",
                )
                return "deduplicated"

            if user.is_opted_out:
                await uow.processed_events.record(command.event_id, _EVENT_TYPE)
                await uow.commit()
                logger.info(
                    "payment_confirmed_dropped_opted_out",
                    trace_id=command.trace_id,
                    user_id=command.user_id,
                    status="dropped_opted_out",
                )
                return "dropped_opted_out"

            channel = user.channel
            channel_user_id = user.channel_user_id

        try:
            reach = await self._gateway_client.check_reachability(
                channel=channel,
                channel_user_id=channel_user_id,
            )
        except Exception as exc:
            logger.warning(
                "payment_confirmed_reachability_error",
                trace_id=command.trace_id,
                user_id=command.user_id,
                error_type=type(exc).__name__,
            )
            return "dropped_unreachable"

        if not reach.reachable:
            async with self._uow_factory() as uow:
                await uow.processed_events.record(command.event_id, _EVENT_TYPE)
                await uow.commit()
            logger.info(
                "payment_confirmed_dropped_window_closed",
                trace_id=command.trace_id,
                user_id=command.user_id,
                status="dropped_unreachable",
            )
            return "dropped_unreachable"

        await self._gateway_client.send_message(
            channel=channel,
            channel_user_id=channel_user_id,
            message_type="text",
            idempotency_key=f"msg:payconfirm:{command.order_id}:a1",
            text=(
                f"Dhanyawad! Aapka payment safal raha aur {command.credits_granted} "
                f"credits aapke wallet mein jud gaye hain (kul balance: "
                f"{command.new_available_balance}). Main abhi aapki reading taiyaar "
                "kar raha hoon."
            ),
        )

        # Record processed_events atomically with the delayed job insert so a
        # mid-flight failure before commit lets orders-payments safely retry.
        async with self._uow_factory() as uow:
            inserted = await uow.processed_events.record(command.event_id, _EVENT_TYPE)
            if not inserted:
                await uow.commit()
                return "deduplicated"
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
