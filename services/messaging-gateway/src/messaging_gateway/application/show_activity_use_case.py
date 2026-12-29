"""ShowActivityUseCase — best-effort read receipt + typing indicator."""

from __future__ import annotations

from collections.abc import Callable

from shared.logging import get_logger

from messaging_gateway.domain.rules import mask_channel_user_id
from messaging_gateway.ports.providers import ChannelAdapterRegistry
from messaging_gateway.ports.repositories import GatewayUnitOfWork

logger = get_logger("messaging_gateway.activity")


class ShowActivityUseCase:
    """Marks the latest inbound message as read and shows typing indicator."""

    def __init__(
        self,
        uow_factory: Callable[[], GatewayUnitOfWork],
        adapter_registry: ChannelAdapterRegistry,
    ) -> None:
        self._uow_factory = uow_factory
        self._adapter_registry = adapter_registry

    async def execute(self, *, channel: str, channel_user_id: str) -> dict[str, bool]:
        adapter = self._adapter_registry.get(channel)
        canonical_channel = adapter.channel_name
        normalized_user_id = adapter.normalize_user_id(channel_user_id)
        async with self._uow_factory() as uow:
            session = await uow.sessions.get(canonical_channel, normalized_user_id)
            await uow.commit()

        if session is None or not session.last_inbound_provider_msg_id:
            return {"sent": False}

        try:
            await adapter.mark_read_and_typing(
                normalized_user_id, session.last_inbound_provider_msg_id
            )
        except Exception as exc:
            logger.warning(
                "activity_typing_failed",
                channel=canonical_channel,
                channel_user_id=mask_channel_user_id(normalized_user_id),
                error_type=type(exc).__name__,
            )
            return {"sent": False}
        return {"sent": True}
