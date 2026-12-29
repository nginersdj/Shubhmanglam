"""Use case for credits.released callback."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from shared.logging import get_logger

from conversation_brain.domain.copy import MessageKey, render_reply
from conversation_brain.domain.errors import UserNotFoundError
from conversation_brain.ports.clients import MessagingGatewayClient
from conversation_brain.ports.repositories import BrainUnitOfWork

logger = get_logger("conversation_brain.application.credits_released")

_EVENT_TYPE = "credits.released"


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
    """Handles credits.released with caller_release/timeout_auto_release dedup."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], BrainUnitOfWork],
        gateway_client: MessagingGatewayClient,
    ) -> None:
        self._uow_factory = uow_factory
        self._gateway_client = gateway_client

    async def execute(self, command: CreditsReleasedCommand) -> str:
        async with self._uow_factory() as uow:
            user = await uow.users.get_by_id(command.user_id)
            if user is None:
                raise UserNotFoundError(command.user_id)

            if await uow.processed_events.exists(command.event_id):
                logger.info(
                    "credits_released_deduplicated",
                    trace_id=command.trace_id,
                    user_id=command.user_id,
                    status="deduplicated",
                )
                return "deduplicated"

            if (
                command.release_reason in ("caller_release", "timeout_auto_release")
                and command.hold_id is not None
                and await uow.notified_released_holds.exists(command.hold_id)
            ):
                await uow.processed_events.record(command.event_id, _EVENT_TYPE)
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
                await uow.processed_events.record(command.event_id, _EVENT_TYPE)
                await uow.commit()
                logger.info(
                    "credits_released_dropped_opted_out",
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
                "credits_released_reachability_error",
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
                "credits_released_dropped_window_closed",
                trace_id=command.trace_id,
                user_id=command.user_id,
                status="dropped_unreachable",
            )
            return "dropped_unreachable"

        if command.release_reason == "admin_refund":
            text = render_reply(
                MessageKey.PAYMENTS_CREDITS_RELEASED_REFUND,
                credits_released=command.credits_released,
                new_available_balance=command.new_available_balance,
            ).text
        else:
            text = render_reply(
                MessageKey.PAYMENTS_CREDITS_RELEASED_AUTO,
                credits_released=command.credits_released,
                new_available_balance=command.new_available_balance,
            ).text

        await self._gateway_client.send_message(
            channel=channel,
            channel_user_id=channel_user_id,
            message_type="text",
            idempotency_key=f"msg:credrel:{command.event_id}:a1",
            text=text,
        )

        async with self._uow_factory() as uow:
            if (
                command.release_reason == "timeout_auto_release"
                and command.hold_id is not None
            ):
                await uow.notified_released_holds.record(command.hold_id)
            await uow.processed_events.record(command.event_id, _EVENT_TYPE)
            await uow.commit()

        logger.info(
            "credits_released_notified",
            trace_id=command.trace_id,
            user_id=command.user_id,
            status="notified",
        )
        return "notified"
