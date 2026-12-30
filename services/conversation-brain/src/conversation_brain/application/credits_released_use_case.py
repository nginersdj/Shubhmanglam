"""Use case for credits.released callback."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from shared.ids import generate_id
from shared.logging import get_logger

from conversation_brain.domain.entities import OutboundNotification
from conversation_brain.domain.errors import UserNotFoundError
from conversation_brain.domain.state_machine import OutboundNotificationStatus
from conversation_brain.ports.clients import MessagingGatewayClient
from conversation_brain.ports.repositories import BrainUnitOfWork

logger = get_logger("conversation_brain.application.credits_released")

_EVENT_TYPE = "credits.released"
_DEDUPED_RELEASE_REASONS = frozenset({"caller_release", "timeout_auto_release"})


@dataclass(frozen=True)
class CreditsReleasedCommand:
    event_id: str
    user_id: str
    credits_released: int
    new_available_balance: int
    release_reason: str
    trace_id: str
    hold_id: str | None = None
    note: str | None = None


class CreditsReleasedUseCase:
    """Atomically handles credits.released with caller/timeout dedup & outbox."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], BrainUnitOfWork],
        gateway_client: MessagingGatewayClient,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._gateway_client = gateway_client
        self._clock = clock

    async def execute(self, command: CreditsReleasedCommand) -> str:
        now = self._clock()
        async with self._uow_factory() as uow:
            user = await uow.users.get_by_id(command.user_id)
            if user is None:
                raise UserNotFoundError(command.user_id)

            inserted = await uow.processed_events.record(command.event_id, _EVENT_TYPE)
            if not inserted:
                await uow.commit()
                logger.info(
                    "credits_released_deduplicated",
                    trace_id=command.trace_id,
                    user_id=command.user_id,
                    status="deduplicated",
                )
                return "deduplicated"

            should_dedup_hold = (
                command.release_reason in _DEDUPED_RELEASE_REASONS
                and command.hold_id is not None
            )
            if (
                should_dedup_hold
                and command.hold_id is not None
                and await uow.notified_released_holds.exists(command.hold_id)
            ):
                await uow.commit()
                logger.info(
                    "credits_released_duplicate_suppressed",
                    trace_id=command.trace_id,
                    user_id=command.user_id,
                    hold_id=command.hold_id,
                    status="suppressed_duplicate",
                )
                return "suppressed_duplicate"

            if user.is_opted_out:
                await uow.commit()
                logger.info(
                    "credits_released_dropped_opted_out",
                    trace_id=command.trace_id,
                    user_id=command.user_id,
                    status="dropped_opted_out",
                )
                return "dropped_opted_out"

            if should_dedup_hold and command.hold_id is not None:
                await uow.notified_released_holds.record(command.hold_id)

            await uow.outbound_notifications.enqueue(
                OutboundNotification(
                    id=generate_id("ntf_"),
                    user_id=command.user_id,
                    channel=user.channel,
                    channel_user_id=user.channel_user_id,
                    notification_type="credits_released",
                    idempotency_key=f"msg:credrel:{command.event_id}:a1",
                    payload_json={
                        "hold_id": command.hold_id,
                        "credits_released": command.credits_released,
                        "new_available_balance": command.new_available_balance,
                        "release_reason": command.release_reason,
                    },
                    status=OutboundNotificationStatus.PENDING,
                    run_at=now,
                    created_at=now,
                )
            )
            await uow.commit()

        logger.info(
            "credits_released_enqueued",
            trace_id=command.trace_id,
            user_id=command.user_id,
            status="enqueued",
        )
        return "enqueued"
