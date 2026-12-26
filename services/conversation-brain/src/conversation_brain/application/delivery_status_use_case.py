"""Use case for message.delivery.updated callback."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from shared.alerts import AlertPayload, AlertSink
from shared.logging import get_logger

from conversation_brain.ports.repositories import BrainUnitOfWork

logger = get_logger("conversation_brain.application.delivery_status")

_EVENT_TYPE = "message.delivery.updated"

_MONOTONIC_RANK: dict[str, int] = {
    "Pending": 0,
    "Accepted": 1,
    "Delivered": 2,
    "Read": 3,
}


@dataclass(frozen=True)
class DeliveryStatusCommand:
    event_id: str
    message_id: str
    status: str
    trace_id: str
    turn_id: str | None = None
    channel: str | None = None
    channel_user_id: str | None = None
    failure_reason: str | None = None
    updated_at: datetime | None = None


class DeliveryStatusUseCase:
    """Applies deduplicated monotonic delivery status updates."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], BrainUnitOfWork],
        alert_sink: AlertSink,
    ) -> None:
        self._uow_factory = uow_factory
        self._alert_sink = alert_sink

    async def execute(self, command: DeliveryStatusCommand) -> str:
        should_alert_failed = False
        outcome = "ignored"
        user_id: str | None = None

        async with self._uow_factory() as uow:
            inserted = await uow.processed_events.record(command.event_id, _EVENT_TYPE)
            if not inserted:
                await uow.commit()
                logger.info(
                    "delivery_status_deduplicated",
                    trace_id=command.trace_id,
                    turn_id=command.turn_id,
                    status="deduplicated",
                )
                return "deduplicated"

            msg = await uow.chat_messages.get_by_gateway_message_id(command.message_id)
            if msg is None:
                await uow.commit()
                logger.info(
                    "delivery_status_message_not_found",
                    trace_id=command.trace_id,
                    turn_id=command.turn_id,
                    status=command.status,
                )
                return "not_found"

            user_id = msg.user_id
            current = msg.delivery_status or "Pending"
            incoming = command.status

            if incoming == "Failed":
                # Record Failed even after Accepted/Delivered/Read and alert Ops
                # (no auto-refund).
                if current in ("Accepted", "Delivered", "Read"):
                    should_alert_failed = True
                msg.delivery_status = "Failed"
                await uow.chat_messages.save(msg)
                outcome = "failed_recorded"
            else:
                current_rank = _MONOTONIC_RANK.get(current, -1)
                incoming_rank = _MONOTONIC_RANK.get(incoming, -1)
                if incoming_rank > current_rank:
                    msg.delivery_status = incoming
                    await uow.chat_messages.save(msg)
                    outcome = "updated"
                else:
                    outcome = "regression_ignored"

            await uow.commit()

        if should_alert_failed:
            await self._alert_sink.emit(
                AlertPayload(
                    service="conversation-brain",
                    severity="warning",
                    category="post_accepted_delivery_failed",
                    message=(
                        f"Outbound message {command.message_id} failed after Accepted"
                    ),
                    context={
                        "trace_id": command.trace_id,
                        "turn_id": command.turn_id,
                        "user_id": user_id,
                        "message_id": command.message_id,
                        "failure_reason": command.failure_reason,
                    },
                )
            )

        logger.info(
            "delivery_status_processed",
            trace_id=command.trace_id,
            turn_id=command.turn_id,
            user_id=user_id,
            status=outcome,
        )
        return outcome
